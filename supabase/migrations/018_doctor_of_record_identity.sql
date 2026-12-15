-- ============================================================================
-- 018_doctor_of_record_identity.sql
--
-- Phase 4 — a real gap found while building the patient appointments list:
-- a patient's own appointments page needs to show *who* each booking is with,
-- including a past appointment with a doctor who has since been suspended or
-- whose credentials lapsed. Two things already exist and are NOT enough on
-- their own:
--
--   1. public.verified_doctors — an owner-rights view, but it filters to
--      verification_status = 'verified' (migration 013). A suspended doctor's
--      row disappears from it entirely, which would blank out the doctor's
--      name on every appointment a patient has ever had with them, including
--      appointments that already happened.
--
--   2. doctor_profiles_select_patient_of_record (migration 011) — grants a
--      patient SELECT on the doctor's full doctor_profiles row (specialization,
--      qualification, fee, registration_number, verification audit columns)
--      via public.shares_live_appointment(), but that helper's own definition
--      deliberately excludes 'cancelled'/'no_show' appointments ("True when
--      the pair share a NON-CANCELLED appointment" — see migration 010's
--      comment). A cancelled booking is exactly the kind of thing a patient's
--      "past" list needs to render with a name attached, so reusing that
--      helper here would silently blank out cancelled/no_show history too.
--
-- THE FIX FOLLOWS THE SAME PATTERN AS MIGRATIONS 013/016
--   A narrow, purpose-built SECURITY DEFINER function rather than a new RLS
--   policy on public.profiles. A row policy on profiles would grant access to
--   *every* column (phone, date_of_birth, gender) for the matched row — RLS
--   filters rows, not columns — which is more than a patient's appointment
--   history has ever needed to see about a doctor. This function returns only
--   {doctor_id, full_name, avatar_url}: the exact, narrow projection the
--   appointments list actually renders.
--
--   The membership check here is deliberately its OWN condition (an EXISTS
--   against public.appointments keyed to auth.uid() as patient_id), not a
--   call to shares_live_appointment(), specifically so it is not limited to
--   'pending'/'confirmed'/'completed' — a patient who has (or ever had) *any*
--   appointment row with a doctor, in any status, already has row-level
--   access to that appointment via appointments_select_party. Showing that
--   doctor's name/avatar for their own appointment row discloses nothing the
--   patient does not already know from having booked it.
--
--   Bulk-by-array so the appointments list page makes one round trip for all
--   doctors on the page rather than one per row.
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

create or replace function public.list_doctors_of_record(p_doctor_ids uuid[])
returns table (doctor_id uuid, full_name text, avatar_url text)
language sql
stable
security definer
set search_path = ''
as $$
  select p.id, p.full_name, p.avatar_url
    from public.profiles p
   where p.role = 'doctor'
     and p.id = any(p_doctor_ids)
     and exists (
       select 1
         from public.appointments a
        where a.patient_id = (select auth.uid())
          and a.doctor_id  = p.id
     );
$$;

comment on function public.list_doctors_of_record(uuid[]) is
  'Narrow {doctor_id, full_name, avatar_url} projection for a patient''s own appointment history, covering every appointment status (including cancelled/no_show) and regardless of the doctor''s current verification_status. Membership is proven by an EXISTS against appointments keyed to auth.uid() as patient_id, so a caller cannot pass another patient''s doctor list and learn anything from it.';

revoke all on function public.list_doctors_of_record(uuid[]) from public;
-- Not granted to anon: appointment booking already requires an authenticated
-- patient session, and default privileges for anon were revoked project-wide
-- in migration 017 — this grant is the one authenticated role that needs it.
grant execute on function public.list_doctors_of_record(uuid[]) to authenticated;
