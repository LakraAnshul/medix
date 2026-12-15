-- ============================================================================
-- 023_medical_record_vault.sql
--
-- A patient's own, organised store of medical records: folders (e.g. one per
-- treatment) containing uploaded files, with both folders and files
-- renamable.
--
-- WHAT LIVES WHERE
--   * File BYTES live in the existing private `medical-reports` bucket
--     (migration 012), at <patient_id>/<random_uuid>.<ext>. That bucket was
--     designed for exactly this: patient-owned, owner-only write, MIME- and
--     size-restricted. Its policies are unchanged by this migration.
--   * Folders, display names and ownership live in the two tables below. The
--     stored path is random and never derived from a name, so RENAMING is a
--     metadata update only: it cannot break a path, cannot collide, and cannot
--     be used to smuggle path components.
--
-- SECURITY MODEL
--   * Only a patient can create folders/files, and only for themselves.
--     patient_id is derived from auth.uid() by the guard trigger; column-level
--     INSERT grants reject a payload that tries to name it.
--   * Nobody else has a policy on either table - no doctor, no admin. Record
--     metadata (folder and file names can themselves be sensitive, e.g.
--     "HIV treatment 2025") is therefore not browsable by anyone else.
--   * A file can only be filed into one of the SAME patient's folders. That is
--     a composite foreign key (folder_id, patient_id), not application logic.
--     Pointing at someone else's folder and pointing at a folder that does not
--     exist fail identically (23503), so it cannot be used to probe for ids.
--   * No DELETE anywhere (matches migration 011). "Removing" a file sets
--     removed_at, one-way, using the server clock. The object is retained.
--   * Caps bound abuse: 50 folders and 300 active files per patient, enforced
--     under an advisory lock so concurrent requests cannot race past them.
--   * Audit rows (RECORD_FOLDER_*, RECORD_FILE_*) carry ids only - never a
--     folder or file name.
--
-- NOT CHANGED, BUT WORTH KNOWING
--   `medical-reports` already has the policies from migration 012: a doctor
--   holding a patient-granted `reports`/`medical_records`/`general` consent can
--   read objects in that patient's folder, and admins can read the bucket. No
--   screen grants that consent today, so nothing here is shared with anyone,
--   and this migration deliberately adds no new way to share.
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

-- ----------------------------------------------------------------------------
-- 1. Folders
-- ----------------------------------------------------------------------------

create table if not exists public.record_folders (
  id         uuid primary key default gen_random_uuid(),
  patient_id uuid not null references public.profiles (id) on delete restrict,
  name       text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint record_folders_name_length
    check (char_length(btrim(name)) between 1 and 100),
  constraint record_folders_name_clean
    check (name !~ '[[:cntrl:]]'),

  -- Target of the composite foreign key from record_files.
  constraint record_folders_id_patient_key unique (id, patient_id)
);

comment on table public.record_folders is
  'A patient''s named folders for organising medical record files (e.g. one per treatment). Visible to the owning patient only.';

-- One folder name per patient, ignoring case and surrounding spaces.
create unique index if not exists record_folders_patient_name_key
  on public.record_folders (patient_id, lower(btrim(name)));

drop trigger if exists record_folders_set_updated_at on public.record_folders;
create trigger record_folders_set_updated_at
  before update on public.record_folders
  for each row execute function public.set_updated_at();

-- ----------------------------------------------------------------------------
-- 2. Files
-- ----------------------------------------------------------------------------

create table if not exists public.record_files (
  id           uuid primary key default gen_random_uuid(),
  patient_id   uuid not null references public.profiles (id) on delete restrict,
  -- NULL = "unfiled". When set, the folder must belong to the same patient.
  folder_id    uuid,
  file_path    text not null,
  display_name text not null,
  mime_type    text not null,
  size_bytes   integer not null,
  removed_at   timestamptz,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),

  -- MATCH SIMPLE: skipped when folder_id is NULL; otherwise (folder_id,
  -- patient_id) must be an existing pair, i.e. the patient's OWN folder.
  constraint record_files_folder_same_patient_fk
    foreign key (folder_id, patient_id)
    references public.record_folders (id, patient_id)
    on delete restrict,

  constraint record_files_name_length
    check (char_length(btrim(display_name)) between 1 and 255),
  constraint record_files_name_clean
    check (display_name !~ '[[:cntrl:]]'),

  constraint record_files_mime_allowed
    check (mime_type in ('application/pdf', 'image/png', 'image/jpeg', 'image/webp')),
  -- Matches the medical-reports bucket limit (20 MB).
  constraint record_files_size_range
    check (size_bytes > 0 and size_bytes <= 20971520),

  -- <patient_id>/<uuid>.<ext> exactly: pinned to the owner's folder in the
  -- bucket, no nesting, no traversal, no name-derived components.
  constraint record_files_path_is_owned
    check (
      file_path ~ (
        '^' || patient_id::text
        || '/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(pdf|png|jpg|webp)$'
      )
    ),
  -- The stored extension must agree with the declared type.
  constraint record_files_ext_matches_mime
    check (
      (mime_type = 'application/pdf' and file_path ~ '\.pdf$')
      or (mime_type = 'image/png'    and file_path ~ '\.png$')
      or (mime_type = 'image/jpeg'   and file_path ~ '\.jpg$')
      or (mime_type = 'image/webp'   and file_path ~ '\.webp$')
    ),

  constraint record_files_removed_after_created
    check (removed_at is null or removed_at >= created_at)
);

comment on table public.record_files is
  'Metadata for medical record files kept in the private medical-reports bucket. The display name is renamable; the stored path is random and never changes.';
comment on column public.record_files.display_name is
  'User-chosen label. Display text only - never used to build a path.';
comment on column public.record_files.removed_at is
  'One-way soft removal by the owner. Row and object are retained.';

create unique index if not exists record_files_file_path_key
  on public.record_files (file_path);

create index if not exists record_files_patient_folder_idx
  on public.record_files (patient_id, folder_id)
  where removed_at is null;

-- The composite FK's referencing columns, for efficient RESTRICT checks.
create index if not exists record_files_folder_idx
  on public.record_files (folder_id, patient_id);

drop trigger if exists record_files_set_updated_at on public.record_files;
create trigger record_files_set_updated_at
  before update on public.record_files
  for each row execute function public.set_updated_at();

-- ----------------------------------------------------------------------------
-- 3. Guard triggers
--    (RLS cannot derive columns or compare OLD to NEW - see migration 010.)
-- ----------------------------------------------------------------------------

create or replace function public.guard_record_folders_write()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_uid        uuid    := (select auth.uid());
  v_privileged boolean := public.is_admin() or public.is_trusted_context();
  v_count      integer;
begin
  if tg_op = 'INSERT' then
    if not v_privileged then
      if public.current_app_role() is distinct from 'patient'::public.app_role then
        raise exception 'only patients can keep a medical records vault'
          using errcode = '42501';
      end if;
      -- Derived, never accepted from the client.
      new.patient_id := v_uid;
    elsif new.patient_id is null then
      raise exception 'patient_id is required' using errcode = '23502';
    end if;

    new.name := btrim(new.name);

    perform pg_advisory_xact_lock(hashtextextended('record_folders:' || new.patient_id::text, 0));
    select count(*) into v_count
    from public.record_folders f
    where f.patient_id = new.patient_id;

    if v_count >= 50 then
      raise exception 'you can have at most 50 folders'
        using errcode = '23514';
    end if;

    new.created_at := now();
    new.updated_at := now();

  else
    if not v_privileged and (
         new.patient_id is distinct from old.patient_id
      or new.created_at is distinct from old.created_at
    ) then
      raise exception 'only the folder name can be changed'
        using errcode = '42501';
    end if;

    new.id   := old.id;
    new.name := btrim(new.name);
  end if;

  return new;
end;
$$;

comment on function public.guard_record_folders_write() is
  'Derives patient_id from the session, caps folders per patient, and limits updates to the name.';

create or replace function public.guard_record_files_write()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_uid        uuid    := (select auth.uid());
  v_privileged boolean := public.is_admin() or public.is_trusted_context();
  v_count      integer;
begin
  if tg_op = 'INSERT' then
    if not v_privileged then
      if public.current_app_role() is distinct from 'patient'::public.app_role then
        raise exception 'only patients can keep a medical records vault'
          using errcode = '42501';
      end if;
      new.patient_id := v_uid;
    elsif new.patient_id is null then
      raise exception 'patient_id is required' using errcode = '23502';
    end if;

    new.display_name := btrim(new.display_name);

    perform pg_advisory_xact_lock(hashtextextended('record_files:' || new.patient_id::text, 0));
    select count(*) into v_count
    from public.record_files f
    where f.patient_id = new.patient_id
      and f.removed_at is null;

    if v_count >= 300 then
      raise exception 'you can keep at most 300 files in your records'
        using errcode = '23514';
    end if;

    new.removed_at := null;
    new.created_at := now();
    new.updated_at := now();

  else
    if not v_privileged and (
         new.patient_id is distinct from old.patient_id
      or new.folder_id  is distinct from old.folder_id
      or new.file_path  is distinct from old.file_path
      or new.mime_type  is distinct from old.mime_type
      or new.size_bytes is distinct from old.size_bytes
      or new.created_at is distinct from old.created_at
    ) then
      raise exception 'only the name of a record file can be changed'
        using errcode = '42501';
    end if;

    new.id := old.id;

    if old.removed_at is not null then
      -- A removed file is frozen: no un-removing, no renaming.
      new.removed_at   := old.removed_at;
      new.display_name := old.display_name;
    else
      new.display_name := btrim(new.display_name);
      if new.removed_at is not null then
        -- Server clock, not the client's.
        new.removed_at := now();
      end if;
    end if;
  end if;

  return new;
end;
$$;

comment on function public.guard_record_files_write() is
  'Derives patient_id from the session, caps active files per patient, and limits updates to renaming and one-way soft removal.';

drop trigger if exists record_folders_guard_write on public.record_folders;
create trigger record_folders_guard_write
  before insert or update on public.record_folders
  for each row execute function public.guard_record_folders_write();

drop trigger if exists record_files_guard_write on public.record_files;
create trigger record_files_guard_write
  before insert or update on public.record_files
  for each row execute function public.guard_record_files_write();

-- ----------------------------------------------------------------------------
-- 4. Audit - ids only, never a folder or file name
-- ----------------------------------------------------------------------------

create or replace function public.audit_record_vault_change()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_action   text;
  v_metadata jsonb := '{}'::jsonb;
begin
  if tg_table_name = 'record_folders' then
    if tg_op = 'INSERT' then
      v_action := 'RECORD_FOLDER_CREATED';
    elsif new.name is distinct from old.name then
      v_action := 'RECORD_FOLDER_RENAMED';
    else
      return new;
    end if;
  else
    if tg_op = 'INSERT' then
      v_action   := 'RECORD_FILE_UPLOADED';
      v_metadata := jsonb_build_object('folder_id', new.folder_id);
    elsif old.removed_at is null and new.removed_at is not null then
      v_action := 'RECORD_FILE_REMOVED';
    elsif new.display_name is distinct from old.display_name then
      v_action := 'RECORD_FILE_RENAMED';
    else
      return new;
    end if;
  end if;

  insert into public.audit_logs (actor_id, action, resource_type, resource_id, metadata)
  values (
    coalesce((select auth.uid()), new.patient_id),
    v_action,
    tg_table_name,
    new.id,
    v_metadata
  );

  return new;
end;
$$;

drop trigger if exists record_folders_audit on public.record_folders;
create trigger record_folders_audit
  after insert or update on public.record_folders
  for each row execute function public.audit_record_vault_change();

drop trigger if exists record_files_audit on public.record_files;
create trigger record_files_audit
  after insert or update on public.record_files
  for each row execute function public.audit_record_vault_change();

-- ----------------------------------------------------------------------------
-- 5. Privileges and RLS
--    Default privileges hand table access to anon/authenticated on CREATE
--    (see migration 021), so revoke everything and grant back the minimum.
--    Column-level grants are mass-assignment defence on top of the triggers.
-- ----------------------------------------------------------------------------

alter table public.record_folders enable row level security;
alter table public.record_files   enable row level security;

revoke all on public.record_folders from anon, authenticated;
revoke all on public.record_files   from anon, authenticated;

grant select on public.record_folders to authenticated;
grant insert (name) on public.record_folders to authenticated;
grant update (name) on public.record_folders to authenticated;

grant select on public.record_files to authenticated;
grant insert (folder_id, file_path, display_name, mime_type, size_bytes)
  on public.record_files to authenticated;
grant update (display_name, removed_at)
  on public.record_files to authenticated;

drop policy if exists record_folders_select_owner on public.record_folders;
drop policy if exists record_folders_insert_owner on public.record_folders;
drop policy if exists record_folders_update_owner on public.record_folders;

create policy record_folders_select_owner
  on public.record_folders for select to authenticated
  using (patient_id = (select auth.uid()));

create policy record_folders_insert_owner
  on public.record_folders for insert to authenticated
  with check (patient_id = (select auth.uid()));

create policy record_folders_update_owner
  on public.record_folders for update to authenticated
  using (patient_id = (select auth.uid()))
  with check (patient_id = (select auth.uid()));

drop policy if exists record_files_select_owner on public.record_files;
drop policy if exists record_files_insert_owner on public.record_files;
drop policy if exists record_files_update_owner on public.record_files;

create policy record_files_select_owner
  on public.record_files for select to authenticated
  using (patient_id = (select auth.uid()));

create policy record_files_insert_owner
  on public.record_files for insert to authenticated
  with check (patient_id = (select auth.uid()));

create policy record_files_update_owner
  on public.record_files for update to authenticated
  using (patient_id = (select auth.uid()) and removed_at is null)
  with check (patient_id = (select auth.uid()));

-- Trigger functions: nobody calls these directly.
revoke all on function public.guard_record_folders_write()   from public;
revoke all on function public.guard_record_files_write()     from public;
revoke all on function public.audit_record_vault_change()    from public;
revoke execute on function public.guard_record_folders_write()  from anon;
revoke execute on function public.guard_record_files_write()    from anon;
revoke execute on function public.audit_record_vault_change()   from anon;
