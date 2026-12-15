-- ============================================================================
-- 022_appointment_documents.sql
--
-- Lets a patient attach supporting documents (lab reports, scans, earlier
-- prescriptions...) to a specific appointment so the doctor can review them
-- before or during the consultation.
--
-- WHY A NEW BUCKET INSTEAD OF `medical-reports`
--   `medical-reports` (migration 012) is the patient's long-lived record. A
--   doctor reads it only while holding a broad, patient-granted consent, and
--   migration 010 states on purpose that "sharing an appointment is NOT
--   sufficient" for clinical data. That rule is right for the *whole record*.
--   It does not fit "I am sending this report to the doctor I am booking".
--
--   Attaching a document to one appointment is itself an explicit, narrow
--   grant: this file, this doctor, this appointment. So access is scoped to
--   exactly that, and it is NOT routed through `consents` (granting a
--   `reports` consent would expose the patient's entire reports bucket). The
--   UI makes the patient tick an explicit sharing statement before any upload.
--
-- WHO CAN DO WHAT
--   patient (owner)  attach while the appointment is pending/confirmed, read
--                    their own, remove ("soft remove") while pending/confirmed
--   treating doctor  read only, and only while ALL of these hold:
--                      * the appointment is pending, confirmed or completed
--                        (a cancelled/no-show appointment revokes access)
--                      * the document has not been removed by the patient
--                      * the doctor is still verified
--   everyone else    nothing. In particular there is NO admin read path: an
--                    administrator has no need to see a patient's medical
--                    files, so the privilege simply does not exist.
--
-- NO DELETE ANYWHERE (matches migration 011)
--   "Removing" sets removed_at. The row and the Storage object are retained
--   (medical history is never destroyed from the application; erasure is an
--   explicit out-of-band operation). A removed document is immediately
--   invisible to the doctor because both the table policy and the Storage
--   policy require removed_at IS NULL.
--
-- SECURITY NOTES
--   * patient_id / doctor_id are derived from the appointment by the guard
--     trigger. The client cannot name them, and column-level INSERT/UPDATE
--     grants below mean a payload that tries to is rejected outright.
--   * The object path <patient_id>/<appointment_id>/<uuid>.<ext> is pinned by a
--     CHECK constraint and by the Storage insert policy, so the metadata row
--     and the stored object cannot disagree about who owns the file.
--   * The file name is display text only. It is never used in a path, is
--     stripped of control characters by a CHECK, and is rendered as plain
--     React text (escaped) by the client.
--   * Audit rows record ids and the category only - never the file name,
--     which can itself be sensitive ("HIV_test_result.pdf").
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

-- ----------------------------------------------------------------------------
-- 1. Table
-- ----------------------------------------------------------------------------

create table if not exists public.appointment_documents (
  id             uuid primary key default gen_random_uuid(),

  -- RESTRICT: these are part of the medical history and must outlive convenience.
  appointment_id uuid not null references public.appointments (id) on delete restrict,
  patient_id     uuid not null references public.profiles (id) on delete restrict,
  doctor_id      uuid not null references public.doctor_profiles (user_id) on delete restrict,

  category       text not null default 'other',
  document_path  text not null,
  document_name  text not null,
  mime_type      text not null,
  size_bytes     integer not null,

  removed_at     timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),

  constraint appointment_documents_category_valid
    check (category in ('lab_report', 'prescription', 'imaging', 'discharge_summary', 'other')),

  constraint appointment_documents_name_length
    check (char_length(btrim(document_name)) between 1 and 255),
  -- No control characters (newlines, NUL, escape sequences) in a display name.
  constraint appointment_documents_name_clean
    check (document_name !~ '[[:cntrl:]]'),

  constraint appointment_documents_mime_allowed
    check (mime_type in ('application/pdf', 'image/png', 'image/jpeg', 'image/webp')),
  constraint appointment_documents_size_range
    check (size_bytes > 0 and size_bytes <= 10485760),

  -- The object must live in <patient_id>/<appointment_id>/ - the same folder
  -- the Storage insert policy pins the upload to.
  constraint appointment_documents_path_is_owned
    check (document_path like patient_id::text || '/' || appointment_id::text || '/%'),
  constraint appointment_documents_path_safe
    check (
      char_length(document_path) between 3 and 1024
      and document_path not like '%..%'
      and document_path not like '/%'
      and document_path not like '%//%'
    ),
  -- The stored extension must agree with the declared type.
  constraint appointment_documents_ext_matches_mime
    check (
      (mime_type = 'application/pdf' and document_path ~ '\.pdf$')
      or (mime_type = 'image/png'    and document_path ~ '\.png$')
      or (mime_type = 'image/jpeg'   and document_path ~ '\.jpg$')
      or (mime_type = 'image/webp'   and document_path ~ '\.webp$')
    ),

  constraint appointment_documents_removed_after_created
    check (removed_at is null or removed_at >= created_at)
);

comment on table public.appointment_documents is
  'Documents a patient attached to one appointment for the treating doctor. Metadata only; bytes live in the private appointment-documents bucket.';
comment on column public.appointment_documents.removed_at is
  'Soft removal by the patient. Row and object are retained; the doctor loses access immediately.';
comment on column public.appointment_documents.document_name is
  'Display text only. Never used to build a path.';

create unique index if not exists appointment_documents_document_path_key
  on public.appointment_documents (document_path);

create index if not exists appointment_documents_appointment_idx
  on public.appointment_documents (appointment_id)
  where removed_at is null;

create index if not exists appointment_documents_patient_idx
  on public.appointment_documents (patient_id);

create index if not exists appointment_documents_doctor_idx
  on public.appointment_documents (doctor_id);

drop trigger if exists appointment_documents_set_updated_at on public.appointment_documents;
create trigger appointment_documents_set_updated_at
  before update on public.appointment_documents
  for each row execute function public.set_updated_at();

-- ----------------------------------------------------------------------------
-- 2. Authorization helpers (SECURITY DEFINER, pinned search_path, boolean only)
-- ----------------------------------------------------------------------------

-- May the signed-in user read the documents attached to this appointment as
-- its treating doctor?
create or replace function public.doctor_may_access_appointment_documents(p_appointment_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
    from public.appointments a
    where a.id        = p_appointment_id
      and a.doctor_id = (select auth.uid())
      and a.status in ('pending', 'confirmed', 'completed')
      and public.is_verified_doctor(a.doctor_id)
  );
$$;

comment on function public.doctor_may_access_appointment_documents(uuid) is
  'True only for the appointment''s own verified doctor while it is pending/confirmed/completed. Cancelling the appointment closes access.';

-- Storage-side twin of the above: may the signed-in user read this object?
create or replace function public.doctor_may_read_appointment_document_object(p_name text)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
    from public.appointment_documents d
    where d.document_path = p_name
      and d.removed_at is null
      and public.doctor_may_access_appointment_documents(d.appointment_id)
  );
$$;

comment on function public.doctor_may_read_appointment_document_object(text) is
  'Object-level check for the doctor read policy: the object must be registered, not removed, and the appointment must still grant access.';

-- May the signed-in user upload an object with this name?
--
-- `p_name` is attacker-controlled, so every component is validated: exactly
-- three segments, the first is the caller, the second is the canonical text of
-- an appointment the caller booked that is still pending/confirmed, and the
-- last is a random-looking uuid with an allowed extension. A per-appointment
-- object cap bounds how much storage an abusive (or buggy) client can consume
-- with uploads that never get a metadata row; it is deliberately higher than
-- the 10-active-document cap so add/remove churn does not lock a patient out.
create or replace function public.can_upload_appointment_document(p_name text)
returns boolean
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_uid     uuid   := (select auth.uid());
  v_parts   text[] := string_to_array(coalesce(p_name, ''), '/');
  v_appt_id uuid;
  v_objects integer;
begin
  if v_uid is null or coalesce(array_length(v_parts, 1), 0) <> 3 then
    return false;
  end if;

  if v_parts[1] <> v_uid::text then
    return false;
  end if;

  if v_parts[3] !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(pdf|png|jpg|webp)$' then
    return false;
  end if;

  v_appt_id := public.safe_uuid(v_parts[2]);
  if v_appt_id is null or v_parts[2] <> v_appt_id::text then
    return false;
  end if;

  if not exists (
    select 1
    from public.appointments a
    where a.id         = v_appt_id
      and a.patient_id = v_uid
      and a.status in ('pending', 'confirmed')
  ) then
    return false;
  end if;

  select count(*) into v_objects
  from storage.objects o
  where o.bucket_id = 'appointment-documents'
    and o.name like v_parts[1] || '/' || v_parts[2] || '/%';

  return v_objects < 25;
end;
$$;

comment on function public.can_upload_appointment_document(text) is
  'Validates an upload path end to end: caller-owned folder, caller''s own live appointment, well-formed object name, per-appointment object cap.';

-- ----------------------------------------------------------------------------
-- 3. Guard trigger
--    RLS WITH CHECK cannot compare OLD to NEW or derive columns, so the rules
--    that need to live here (see migration 010's header) do.
-- ----------------------------------------------------------------------------

create or replace function public.guard_appointment_documents_write()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_uid        uuid    := (select auth.uid());
  v_privileged boolean := public.is_admin() or public.is_trusted_context();
  v_patient    uuid;
  v_doctor     uuid;
  v_status     public.appointment_status;
  v_active     integer;
begin
  if tg_op = 'INSERT' then
    select a.patient_id, a.doctor_id, a.status
      into v_patient, v_doctor, v_status
    from public.appointments a
    where a.id = new.appointment_id;

    -- Same message whether the appointment does not exist or belongs to
    -- somebody else, so this cannot be used to probe for appointment ids.
    if v_patient is null or (not v_privileged and v_patient <> v_uid) then
      raise exception 'you may only attach documents to your own appointments'
        using errcode = '42501';
    end if;

    if v_status not in ('pending', 'confirmed') then
      raise exception 'documents can only be attached to a pending or confirmed appointment'
        using errcode = '42501';
    end if;

    -- Serialise concurrent attaches to the same appointment so the cap below
    -- cannot be raced past.
    perform pg_advisory_xact_lock(hashtextextended(new.appointment_id::text, 0));

    select count(*) into v_active
    from public.appointment_documents d
    where d.appointment_id = new.appointment_id
      and d.removed_at is null;

    if v_active >= 10 then
      raise exception 'an appointment can have at most 10 documents'
        using errcode = '23514';
    end if;

    -- Derived, never accepted from the client.
    new.patient_id := v_patient;
    new.doctor_id  := v_doctor;
    new.removed_at := null;
    new.created_at := now();
    new.updated_at := now();

  else
    if not v_privileged and (
         new.appointment_id is distinct from old.appointment_id
      or new.patient_id     is distinct from old.patient_id
      or new.doctor_id      is distinct from old.doctor_id
      or new.category       is distinct from old.category
      or new.document_path  is distinct from old.document_path
      or new.document_name  is distinct from old.document_name
      or new.mime_type      is distinct from old.mime_type
      or new.size_bytes     is distinct from old.size_bytes
      or new.created_at     is distinct from old.created_at
    ) then
      raise exception 'an appointment document can only be removed, not edited'
        using errcode = '42501';
    end if;

    new.id := old.id;

    if old.removed_at is not null then
      -- Removal is one-way.
      new.removed_at := old.removed_at;
    elsif new.removed_at is not null then
      if not v_privileged then
        if v_uid is distinct from old.patient_id then
          raise exception 'only the patient who attached a document may remove it'
            using errcode = '42501';
        end if;

        select a.status into v_status
        from public.appointments a
        where a.id = old.appointment_id;

        if v_status is null or v_status not in ('pending', 'confirmed') then
          raise exception 'documents can only be removed while the appointment is pending or confirmed'
            using errcode = '42501';
        end if;
      end if;

      -- Server clock, not the client's.
      new.removed_at := now();
    end if;
  end if;

  return new;
end;
$$;

comment on function public.guard_appointment_documents_write() is
  'Derives patient/doctor from the appointment, caps active documents, and limits updates to one-way soft removal by the patient while the appointment is live.';

drop trigger if exists appointment_documents_guard_write on public.appointment_documents;
create trigger appointment_documents_guard_write
  before insert or update on public.appointment_documents
  for each row execute function public.guard_appointment_documents_write();

-- ----------------------------------------------------------------------------
-- 4. Audit (ids and category only - never the file name)
-- ----------------------------------------------------------------------------

create or replace function public.audit_appointment_document_change()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_action text;
begin
  if tg_op = 'INSERT' then
    v_action := 'APPOINTMENT_DOCUMENT_ATTACHED';
  elsif old.removed_at is null and new.removed_at is not null then
    v_action := 'APPOINTMENT_DOCUMENT_REMOVED';
  else
    return new;
  end if;

  insert into public.audit_logs (actor_id, action, resource_type, resource_id, metadata)
  values (
    coalesce((select auth.uid()), new.patient_id),
    v_action,
    'appointment_documents',
    new.id,
    jsonb_build_object('appointment_id', new.appointment_id, 'category', new.category)
  );

  return new;
end;
$$;

drop trigger if exists appointment_documents_audit on public.appointment_documents;
create trigger appointment_documents_audit
  after insert or update on public.appointment_documents
  for each row execute function public.audit_appointment_document_change();

-- ----------------------------------------------------------------------------
-- 5. Privileges and RLS
--    This project's default privileges hand table access to anon/authenticated
--    on CREATE (see migration 021's header), so start from nothing and grant
--    back the minimum. Column-level INSERT/UPDATE grants are mass-assignment
--    defence in depth on top of the guard trigger.
-- ----------------------------------------------------------------------------

alter table public.appointment_documents enable row level security;

revoke all on public.appointment_documents from anon, authenticated;

grant select on public.appointment_documents to authenticated;
grant insert (appointment_id, category, document_path, document_name, mime_type, size_bytes)
  on public.appointment_documents to authenticated;
grant update (removed_at)
  on public.appointment_documents to authenticated;

drop policy if exists appointment_documents_select_patient on public.appointment_documents;
drop policy if exists appointment_documents_select_doctor  on public.appointment_documents;
drop policy if exists appointment_documents_insert_patient on public.appointment_documents;
drop policy if exists appointment_documents_update_patient on public.appointment_documents;

create policy appointment_documents_select_patient
  on public.appointment_documents for select to authenticated
  using (patient_id = (select auth.uid()));

create policy appointment_documents_select_doctor
  on public.appointment_documents for select to authenticated
  using (
    removed_at is null
    and public.doctor_may_access_appointment_documents(appointment_id)
  );

create policy appointment_documents_insert_patient
  on public.appointment_documents for insert to authenticated
  with check (patient_id = (select auth.uid()));

create policy appointment_documents_update_patient
  on public.appointment_documents for update to authenticated
  using (patient_id = (select auth.uid()) and removed_at is null)
  with check (patient_id = (select auth.uid()));

-- Function privileges. anon never gets EXECUTE (migration 017 fixed the
-- default), and PUBLIC is revoked explicitly.
revoke all on function public.doctor_may_access_appointment_documents(uuid)        from public;
revoke all on function public.doctor_may_read_appointment_document_object(text)    from public;
revoke all on function public.can_upload_appointment_document(text)                from public;
revoke all on function public.guard_appointment_documents_write()                  from public;
revoke all on function public.audit_appointment_document_change()                  from public;

revoke execute on function public.doctor_may_access_appointment_documents(uuid)     from anon;
revoke execute on function public.doctor_may_read_appointment_document_object(text) from anon;
revoke execute on function public.can_upload_appointment_document(text)             from anon;
revoke execute on function public.guard_appointment_documents_write()               from anon;
revoke execute on function public.audit_appointment_document_change()               from anon;

grant execute on function public.doctor_may_access_appointment_documents(uuid)     to authenticated;
grant execute on function public.doctor_may_read_appointment_document_object(text) to authenticated;
grant execute on function public.can_upload_appointment_document(text)             to authenticated;

-- ----------------------------------------------------------------------------
-- 6. Storage: private bucket + policies
--    Path: <patient_id>/<appointment_id>/<random_uuid>.<ext>
-- ----------------------------------------------------------------------------

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'appointment-documents', 'appointment-documents', false, 10485760,
  array['application/pdf', 'image/png', 'image/jpeg', 'image/webp']
)
on conflict (id) do update
  set public             = false,          -- re-assert privacy on every run
      file_size_limit    = excluded.file_size_limit,
      allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists appointment_documents_obj_select_patient on storage.objects;
drop policy if exists appointment_documents_obj_select_doctor  on storage.objects;
drop policy if exists appointment_documents_obj_insert_patient on storage.objects;
drop policy if exists appointment_documents_obj_delete_orphan  on storage.objects;

-- The patient can always read back their own uploads.
create policy appointment_documents_obj_select_patient
  on storage.objects for select to authenticated
  using (
    bucket_id = 'appointment-documents'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

-- The treating doctor, under the conditions documented at the top.
create policy appointment_documents_obj_select_doctor
  on storage.objects for select to authenticated
  using (
    bucket_id = 'appointment-documents'
    and public.doctor_may_read_appointment_document_object(name)
  );

-- Only into the caller's own folder, for the caller's own live appointment.
create policy appointment_documents_obj_insert_patient
  on storage.objects for insert to authenticated
  with check (
    bucket_id = 'appointment-documents'
    and public.can_upload_appointment_document(name)
  );

-- Orphan clean-up ONLY: a patient may delete an object in their own folder
-- that no metadata row refers to (an upload whose metadata insert failed).
-- Once a document is registered the object cannot be deleted from the client,
-- so the doctor can never find a registered file silently missing. There is
-- deliberately no UPDATE policy: objects are immutable.
create policy appointment_documents_obj_delete_orphan
  on storage.objects for delete to authenticated
  using (
    bucket_id = 'appointment-documents'
    and (storage.foldername(name))[1] = (select auth.uid())::text
    and not exists (
      select 1
      from public.appointment_documents d
      where d.document_path = name
    )
  );
