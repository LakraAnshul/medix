-- ============================================================================
-- 014_appointment_reschedule_and_consultation_join.sql
--
-- Phase 4 — appointment rescheduling guard + consultation-room join.
--
-- INSPECTION FINDINGS THIS MIGRATION ADDRESSES
--   guard_appointments_write() (migration 010) already derives time_range,
--   enforces booking-for-self, verified-doctor-only, future-only,
--   inside-availability-only, and pins patient_id/doctor_id/fee as immutable
--   on UPDATE. Reading it closely for Phase 4 surfaced two real gaps:
--
--   1. meeting_id was never guarded on UPDATE. It is nulled out on INSERT for
--      non-privileged callers, but nothing stopped a patient or doctor from
--      later running `.update({meeting_id: 'anything'})` on their own
--      appointment. Fixed below: meeting_id can only change through the new
--      join_consultation() RPC, gated by a transaction-local flag the trigger
--      checks for.
--
--   2. Nothing revalidated scheduled_at/duration_minutes on UPDATE — a
--      reschedule could move an appointment into the past, outside the
--      doctor's published availability, or be performed by the treating
--      doctor rather than the booking patient. Fixed below by mirroring the
--      INSERT-path checks and restricting the change to the patient.
--
-- WHY NO SEPARATE "RESCHEDULE" RPC
--   A plain UPDATE of scheduled_at/duration_minutes, subject to this trigger
--   plus the pre-existing GiST EXCLUDE constraints
--   (appointments_no_double_booking, appointments_patient_no_overlap), is
--   already atomic: Postgres evaluates triggers and constraints within the
--   same statement/transaction as the UPDATE itself. There is no window in
--   which a reschedule can partially apply, and the exclusion constraints —
--   which already protect fresh bookings — protect a reschedule identically,
--   because a cancelled row simply drops out of the partial index (`where
--   status in ('pending','confirmed')`), which is also what already makes a
--   cancelled slot rebookable by someone else without any extra code.
--
-- WHY NO SEPARATE ConsultationRoom TABLE
--   appointments.meeting_id (with its existing unique index, migration 007)
--   already is the room identifier, and appointments.status already is the
--   consultation lifecycle (pending -> confirmed -> completed, or ->
--   cancelled/no_show). A second table would duplicate both without adding a
--   capability Phase 4 needs.
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

-- ----------------------------------------------------------------------------
-- 1. guard_appointments_write() — add meeting_id protection and reschedule
--    validation to the existing UPDATE branch. INSERT branch is unchanged
--    from migration 010.
-- ----------------------------------------------------------------------------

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
  'Derives time_range and fee server-side, enforces verified-doctor-only booking, published-slot booking, self-booking only, legal status transitions, patient-only reschedule with re-validation, and meeting_id assignment only via join_consultation().';

-- ----------------------------------------------------------------------------
-- 2. join_consultation() — the sole path by which meeting_id is assigned.
--
-- SECURITY
--   * Returns the SAME error for "no such appointment" and "you are not a
--     participant", so an appointment id cannot be used to probe whether it
--     exists or who it belongs to (closes the classic IDOR enumeration path
--     the task's URL-tampering test targets directly).
--   * Once the caller is confirmed as a participant, a more specific message
--     for an ineligible status is safe to give, because that information is
--     already visible to the caller through the ordinary SELECT policies on
--     appointments — this function reveals nothing a participant could not
--     already read directly with a plain SELECT.
--   * meeting_id is generated once and reused on every subsequent join by
--     either party, via the transaction-local `medix.assign_meeting_id` flag
--     that guard_appointments_write() checks for above.
-- ----------------------------------------------------------------------------

create or replace function public.join_consultation(p_appointment_id uuid)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_uid        uuid := (select auth.uid());
  v_patient_id uuid;
  v_doctor_id  uuid;
  v_status     public.appointment_status;
  v_meeting_id text;
begin
  if v_uid is null then
    raise exception 'authentication required' using errcode = '42501';
  end if;

  select a.patient_id, a.doctor_id, a.status, a.meeting_id
    into v_patient_id, v_doctor_id, v_status, v_meeting_id
    from public.appointments a
   where a.id = p_appointment_id
     and (a.patient_id = v_uid or a.doctor_id = v_uid);

  -- Not found, or found but the caller is neither party: identical error.
  if v_patient_id is null then
    raise exception 'this consultation is not available' using errcode = '42501';
  end if;

  if v_status = 'cancelled' then
    raise exception 'this appointment has been cancelled and cannot be joined'
      using errcode = '42501';
  end if;

  if v_status in ('completed', 'no_show') then
    raise exception 'this appointment has already ended' using errcode = '42501';
  end if;

  -- Only pending/confirmed remain — both are joinable, so a patient is not
  -- forced to wait for the doctor's confirmation before entering the room.
  if v_meeting_id is null then
    v_meeting_id := 'room_' || replace(p_appointment_id::text, '-', '')
                    || '_' || substr(md5(clock_timestamp()::text || random()::text), 1, 8);

    perform set_config('medix.assign_meeting_id', 'true', true);
    update public.appointments
       set meeting_id = v_meeting_id
     where id = p_appointment_id;
  end if;

  perform public.record_audit(
    'CONSULTATION_JOINED',
    'appointments',
    p_appointment_id,
    jsonb_build_object(
      'role', case when v_patient_id = v_uid then 'patient' else 'doctor' end
    )
  );

  return v_meeting_id;
end;
$$;

comment on function public.join_consultation(uuid) is
  'Sole path that assigns appointments.meeting_id. Participant-only, status-gated, audits CONSULTATION_JOINED. Returns the same error for a nonexistent appointment and one the caller does not participate in.';

revoke all on function public.join_consultation(uuid) from public;
grant execute on function public.join_consultation(uuid) to authenticated;
