-- ============================================================================
-- 019_patient_of_record_identity.sql
--
-- Phase 4 — the doctor-side mirror of migration 018's gap. A doctor's own
-- appointments list needs to show *who* each booking is with, including a
-- cancelled or no-show appointment, and public.profiles has no RLS path that
-- covers that case for a doctor caller:
--
--   profiles_select_treating_doctor (migration 011) is gated by
--   public.doctor_may_read_patient_identity(), which in turn calls
--   public.shares_live_appointment() — and that function's own definition
--   (migration 010) deliberately checks `a.status in ('pending', 'confirmed',
--   'completed')`, excluding 'cancelled' and 'no_show' on purpose (identity
--   disclosure was designed around an active or completed clinical
--   relationship, not a booking that never happened). A doctor's "past"
--   appointments list is exactly the case that needs a patient's name on a
--   cancelled/no_show row too, which reusing that existing path would
--   silently blank out.
--
-- THE FIX IS THE EXACT MIRROR OF list_doctors_of_record() (migration 018)
--   Same shape, same reasoning, opposite direction: a narrow
--   {patient_id, full_name, avatar_url} projection, membership proven by an
--   EXISTS against appointments keyed to auth.uid() as doctor_id (any
--   status), not a call to shares_live_appointment(). A doctor who has (or
--   ever had) any appointment row with a patient, in any status, already has
--   row-level access to that appointment via appointments_select_party;
--   showing that patient's name/avatar for their own appointment row
--   discloses nothing the doctor does not already know from having been
--   booked by them.
--
--   Bulk-by-array for the same reason: one round trip per page load instead
--   of one per row.
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

create or replace function public.list_patients_of_record(p_patient_ids uuid[])
returns table (patient_id uuid, full_name text, avatar_url text)
language sql
stable
security definer
set search_path = ''
as $$
  select p.id, p.full_name, p.avatar_url
    from public.profiles p
   where p.role = 'patient'
     and p.id = any(p_patient_ids)
     and exists (
       select 1
         from public.appointments a
        where a.doctor_id  = (select auth.uid())
          and a.patient_id = p.id
     );
$$;

comment on function public.list_patients_of_record(uuid[]) is
  'Narrow {patient_id, full_name, avatar_url} projection for a doctor''s own appointment history, covering every appointment status (including cancelled/no_show). Membership is proven by an EXISTS against appointments keyed to auth.uid() as doctor_id, so a caller cannot pass another doctor''s patient list and learn anything from it.';

revoke all on function public.list_patients_of_record(uuid[]) from public;
grant execute on function public.list_patients_of_record(uuid[]) to authenticated;
