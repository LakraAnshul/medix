-- ============================================================================
-- 020_lock_cancellation_reason_after_final.sql
--
-- SECURITY / INTEGRITY FIX — a real gap found while writing Phase 4's security
-- test suite, not introduced by this phase but present since migration 007
-- added cancellation_reason.
--
-- THE GAP
--   guard_appointments_write() (migrations 010/014) blocks a STATUS change
--   once old.status is final (completed/cancelled/no_show) — see the "status
--   %% is final" checks in both the reschedule branch and the status branch.
--   Neither check, nor any other part of the trigger, ever inspects
--   cancellation_reason. Proven live: after patientA cancels an appointment
--   with reason "original reason", (a) patientA can silently overwrite it
--   with a different reason on a second UPDATE, and (b) doctorA — who did not
--   cancel it and has no cancelled_by claim on the row — can *also* rewrite
--   it, because appointments_update_party's USING/WITH CHECK only requires
--   being A party, not being the party who caused the cancellation.
--
--   cancellation_reason is exactly the kind of field the append-only audit
--   design elsewhere in this schema exists to protect: it is the explanation
--   attached to a decision already made. Letting it be rewritten after the
--   fact — by either party, indefinitely — undermines the same guarantee
--   audit_logs_append_only gives audit_logs, just for this one column.
--
-- THE FIX
--   Once old.status is already final, reject ANY change to
--   cancellation_reason from a non-privileged session, the same way a status
--   change itself is already rejected. An admin/trusted-context caller is
--   still permitted, mirroring every other "admin can still act" exception in
--   this trigger.
--
--   Note this is strictly *tighter* than before, not a new capability: writing
--   cancellation_reason at the moment of cancellation (new.status = 'cancelled'
--   and old.status was still live) is untouched by this migration — only
--   further edits after the appointment is already final are newly blocked.
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

create or replace function public.guard_appointments_write()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_uid        uuid    := (select auth.uid());
  v_privileged boolean := public.is_admin() or public.is_trusted_context();
  v_fee        numeric(10, 2);
begin
  if tg_op = 'INSERT' then
    -- SECURITY: the range backing the exclusion constraints is always derived
    -- server-side. A client cannot submit a narrow range to slip past it.
    new.time_range := tstzrange(
      new.scheduled_at,
      new.scheduled_at + make_interval(mins => new.duration_minutes),
      '[)'
    );

    if not v_privileged and new.patient_id <> v_uid then
      raise exception 'you may only book an appointment for yourself'
        using errcode = '42501';
    end if;

    if not exists (
      select 1 from public.profiles p
      where p.id = new.patient_id and p.role = 'patient'
    ) then
      raise exception 'patient_id must reference a profile with role=patient'
        using errcode = '23514';
    end if;

    -- role=doctor is not enough; the doctor must be verified.
    if not public.is_verified_doctor(new.doctor_id) then
      raise exception 'this doctor is not verified and cannot be booked'
        using errcode = '42501';
    end if;

    if new.scheduled_at <= now() then
      raise exception 'appointments must be scheduled in the future'
        using errcode = '22007';
    end if;

    -- The booking must fall inside a published, open window.
    if not exists (
      select 1
      from public.doctor_availability a
      where a.doctor_id = new.doctor_id
        and a.status = 'available'
        and tstzrange(a.start_time, a.end_time, '[)') @> new.time_range
    ) then
      raise exception 'the requested slot is not inside the doctor''s published availability'
        using errcode = '42501';
    end if;

    -- SECURITY (mass assignment): the fee is authoritative from the doctor's
    -- profile. A client-supplied fee is discarded.
    select d.consultation_fee into v_fee
    from public.doctor_profiles d
    where d.user_id = new.doctor_id;
    new.fee := coalesce(v_fee, 0);

    -- A patient cannot self-confirm.
    if not v_privileged then
      new.status       := 'pending';
      new.cancelled_by := null;
      new.meeting_id   := null;
    end if;

    new.created_at := now();
    new.updated_at := now();

  else
    new.id         := old.id;
    new.created_at := old.created_at;

    if not v_privileged then
      if new.patient_id is distinct from old.patient_id
         or new.doctor_id is distinct from old.doctor_id
         or new.fee       is distinct from old.fee then
        raise exception 'patient, doctor and fee are immutable on an appointment'
          using errcode = '42501';
      end if;
    end if;

    -- SECURITY: meeting_id may only be set by public.join_consultation(),
    -- which flags the single UPDATE it performs with a transaction-local GUC
    -- (medix.assign_meeting_id). Neither party can assign or overwrite it by
    -- issuing an ordinary UPDATE themselves — closing the gap where Phase 2
    -- nulled meeting_id on INSERT but never re-checked it on UPDATE.
    if new.meeting_id is distinct from old.meeting_id
       and not v_privileged
       and coalesce(current_setting('medix.assign_meeting_id', true), '') <> 'true' then
      raise exception 'meeting_id is assigned automatically when a consultation is joined'
        using errcode = '42501';
    end if;

    -- SECURITY / INTEGRITY (migration 020): once an appointment is already in
    -- a final state, cancellation_reason is locked — the explanation attached
    -- to a decision that already happened must not be silently rewritten by
    -- either party afterwards. Setting it for the FIRST time, as part of the
    -- very UPDATE that moves the row into 'cancelled', is unaffected: this
    -- only blocks edits once old.status was ALREADY final.
    if old.status in ('completed', 'cancelled', 'no_show')
       and new.cancellation_reason is distinct from old.cancellation_reason
       and not v_privileged then
      raise exception 'appointment status % is final', old.status
        using errcode = '42501';
    end if;

    -- SECURITY / CORRECTNESS — rescheduling. Restricted to the booking
    -- patient (the treating doctor's authority is over clinical status, not
    -- scheduling — see the symmetric check below), revalidated exactly like a
    -- fresh booking, and forced back to 'pending' so the doctor re-confirms
    -- the new time. The EXCLUDE constraints re-check overlap automatically
    -- because time_range is recomputed below before the row is written.
    if (new.scheduled_at is distinct from old.scheduled_at
        or new.duration_minutes is distinct from old.duration_minutes)
       and not v_privileged then

      if v_uid <> old.patient_id then
        raise exception 'only the booking patient may reschedule this appointment'
          using errcode = '42501';
      end if;

      if old.status in ('completed', 'cancelled', 'no_show') then
        raise exception 'appointment status % is final', old.status
          using errcode = '42501';
      end if;

      if new.scheduled_at <= now() then
        raise exception 'appointments must be scheduled in the future'
          using errcode = '22007';
      end if;

      if not exists (
        select 1
        from public.doctor_availability a
        where a.doctor_id = new.doctor_id
          and a.status = 'available'
          and tstzrange(a.start_time, a.end_time, '[)') @> tstzrange(
                new.scheduled_at,
                new.scheduled_at + make_interval(mins => new.duration_minutes),
                '[)'
              )
      ) then
        raise exception 'the requested slot is not inside the doctor''s published availability'
          using errcode = '42501';
      end if;

      new.status := 'pending';
    end if;

    new.time_range := tstzrange(
      new.scheduled_at,
      new.scheduled_at + make_interval(mins => new.duration_minutes),
      '[)'
    );

    if old.status in ('completed', 'cancelled', 'no_show')
       and new.status is distinct from old.status then
      raise exception 'appointment status % is final', old.status
        using errcode = '42501';
    end if;

    if new.status = 'cancelled' and old.status <> 'cancelled' then
      new.cancelled_by := coalesce(v_uid, new.cancelled_by);
    end if;

    -- Only the treating doctor (or an admin) may advance the clinical status.
    if new.status in ('confirmed', 'completed', 'no_show')
       and new.status is distinct from old.status
       and not v_privileged
       and v_uid <> old.doctor_id then
      raise exception 'only the treating doctor may set status to %', new.status
        using errcode = '42501';
    end if;
  end if;

  return new;
end;
$$;

comment on function public.guard_appointments_write() is
  'Derives time_range and fee server-side, enforces verified-doctor-only booking, published-slot booking, self-booking only, legal status transitions, patient-only reschedule with re-validation, meeting_id assignment only via join_consultation(), and locks cancellation_reason once an appointment is final.';
