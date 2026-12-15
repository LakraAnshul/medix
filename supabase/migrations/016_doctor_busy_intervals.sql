-- ============================================================================
-- 016_doctor_busy_intervals.sql
--
-- Phase 4 — a real gap found while designing the booking UI, not anticipated
-- by the Phase 2/3 schema: RLS restricts SELECT on appointments to
-- `patient_id = auth.uid() OR doctor_id = auth.uid()` (appointments_select_party,
-- migration 011). That is correct for medical-record privacy, but it also
-- means a patient *browsing* a doctor's schedule has no legitimate way to
-- learn which slots another patient has already booked — so the booking UI
-- cannot grey them out, and would let a patient attempt (and be told "that
-- slot was just taken" for) a slot that was never available in the first
-- place, contrary to "don't show already-booked slots".
--
-- THE FIX FOLLOWS AN EXISTING PATTERN
--   Migration 013 solved the identical shape of problem for doctor discovery:
--   move the privilege boundary into a SECURITY DEFINER function that returns
--   a deliberately narrow projection, rather than loosening RLS on the base
--   table. Here, the projection is just [start, end) time ranges — no patient
--   name, no patient id, no appointment id, nothing beyond "this doctor is
--   busy then". That is no more sensitive than the doctor's own published
--   availability, which is already public (doctor_availability_select_public).
--
-- BOUNDS
--   The requested window is clamped to at most 90 days to keep this an O(few)
--   query regardless of what a client asks for, consistent with "avoid
--   unnecessary/unbounded queries" — not a security boundary by itself (the
--   function leaks nothing sensitive even unbounded), just a resource-usage
--   guard.
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

create or replace function public.list_doctor_busy_intervals(
  p_doctor_id uuid,
  p_from      timestamptz,
  p_until     timestamptz
)
returns table (starts_at timestamptz, ends_at timestamptz)
language sql
stable
security definer
set search_path = ''
as $$
  select a.scheduled_at,
         a.scheduled_at + make_interval(mins => a.duration_minutes)
    from public.appointments a
   where a.doctor_id = p_doctor_id
     and a.status in ('pending', 'confirmed')
     and a.scheduled_at + make_interval(mins => a.duration_minutes)
           > p_from
     and a.scheduled_at
           < least(p_until, p_from + interval '90 days');
$$;

comment on function public.list_doctor_busy_intervals(uuid, timestamptz, timestamptz) is
  'Public-safe projection of a doctor''s live (pending/confirmed) bookings as bare time ranges, with no patient identity or appointment id, so the booking UI can grey out already-taken slots without any RLS relaxation on appointments itself.';

revoke all on function public.list_doctor_busy_intervals(uuid, timestamptz, timestamptz) from public;
-- Restricted to authenticated: booking itself already requires a patient
-- session, and there is no discovery-page use case (the public availability
-- preview already caps at 5 raw windows and never claims to reflect bookings).
grant execute on function public.list_doctor_busy_intervals(uuid, timestamptz, timestamptz)
  to authenticated;
