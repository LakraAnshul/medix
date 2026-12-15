-- ============================================================================
-- 017_lock_down_anon_function_execute.sql
--
-- SECURITY FIX — pre-existing gap discovered during Phase 4, not introduced by
-- it, affecting functions from migrations 010/011/013 as well as the two new
-- ones added in this phase (014, 016).
--
-- ROOT CAUSE
--   This Supabase project's schema `public` carries a default privilege (set
--   by the platform's own project bootstrap, not by any of our migrations):
--
--       alter default privileges in schema public
--         grant execute on functions to anon, authenticated, service_role;
--
--   That grants `anon` an EXPLICIT ACL entry on every function the instant it
--   is CREATEd — a separate grant from the implicit "PUBLIC" pseudo-role.
--   Migration 011's `revoke all on function X from public;` only removes the
--   PUBLIC pseudo-grant; it does nothing to `anon`'s own explicit entry.
--   Verified directly: a brand-new throwaway function retained `anon=X` in
--   its ACL even after `revoke all ... from public`, and a live RPC call as
--   `anon` to `record_audit()` — supposedly `authenticated`-only per migration
--   011 — succeeded and wrote a row with a fully anon-forged `actor_id`.
--
-- IMPACT CONFIRMED BY DIRECT TESTING (see the accompanying report)
--   - record_audit(): anon could insert an audit_logs row with an arbitrary
--     forged actor_id — the exact thing the audit design promises is
--     impossible ("Audit actor identity must come from the authenticated
--     context").
--   - has_active_consent() / shares_live_appointment(): both take raw
--     patient_id/doctor_id arguments (not auth.uid()-derived), so anon could
--     use them as a consent/appointment-existence oracle against arbitrary
--     patient/doctor pairs.
--   - join_consultation() / list_doctor_busy_intervals() (this phase's own
--     additions) inherited the same exposure before this fix.
--
--   NOT exploitable, left alone: trigger functions (guard_*, audit_row_change,
--   handle_new_user, set_updated_at, block_audit_log_mutation) cannot be
--   invoked via ordinary SQL/RPC at all — Postgres refuses to call a `returns
--   trigger` function outside trigger context, regardless of EXECUTE grants.
--   is_admin()/current_app_role()/is_trusted_context() only read auth.uid(),
--   which is null for anon, so they already just return false/null for an
--   anonymous caller and disclose nothing.
--
-- THE FIX
--   `revoke execute on function X from anon;` — explicitly targeting the
--   `anon` role itself, which is what actually removes its explicit ACL
--   entry (as opposed to revoking from the PUBLIC pseudo-role, which does
--   not touch it). Applied to every function that must not be anon-callable.
--   The deliberately-public ones — `is_verified_doctor` (doctor discovery),
--   `list_verified_doctors` (backs the public verified_doctors view),
--   `safe_uuid` (evaluated inside anon-facing storage policies) — are left
--   untouched; their anon grant is intentional per migration 011/013 and
--   re-asserted below only for documentation clarity, not because it needs
--   fixing.
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

-- ----------------------------------------------------------------------------
-- 0. Fix the ROOT CAUSE, not just today's symptom.
--
-- Without this, every future migration that creates a new function silently
-- re-acquires the same anon-EXECUTE default the moment it runs `create
-- function`, regardless of any `revoke ... from public` written in that same
-- migration — exactly how migrations 010/011/014/016 ended up here. This
-- removes the platform-set default for anon going forward; authenticated and
-- service_role keep their default (every function this app writes is meant
-- to be reachable by a signed-in user unless a migration explicitly revokes
-- it, same as today).
--
-- This changes the privilege *default* only. It has no effect on privileges
-- already granted on existing functions, which is why the explicit per-function
-- revokes below remain necessary for functions created before this migration.
-- ----------------------------------------------------------------------------

alter default privileges in schema public revoke execute on functions from anon;

revoke execute on function public.current_app_role()                                   from anon;
revoke execute on function public.is_admin()                                           from anon;
revoke execute on function public.is_trusted_context()                                 from anon;
revoke execute on function public.has_active_consent(uuid, uuid, public.consent_scope[]) from anon;
revoke execute on function public.shares_live_appointment(uuid, uuid)                   from anon;
revoke execute on function public.doctor_may_read_patient_identity(uuid)                from anon;
revoke execute on function public.doctor_may_read_patient_clinical(uuid)                from anon;
revoke execute on function public.record_audit(text, text, uuid, jsonb, uuid)           from anon;
revoke execute on function public.is_clean_text_array(text[], integer, integer)         from anon;

-- Phase 4 additions — lock down the same way from the moment they exist.
revoke execute on function public.join_consultation(uuid)                                       from anon;
revoke execute on function public.list_doctor_busy_intervals(uuid, timestamptz, timestamptz)     from anon;

-- ----------------------------------------------------------------------------
-- Defence in depth on the trigger/internal functions.
--
-- None of these are exploitable today: Postgres refuses to invoke a `returns
-- trigger` function via ordinary SQL/RPC regardless of EXECUTE grants, and
-- `redact_audit_metadata` is a pure, side-effect-free helper that reveals
-- nothing about any specific row. Tightened anyway so the ACL itself does not
-- misleadingly suggest anon has a path into privileged internals, and so no
-- future change to any of these functions could turn a currently-harmless
-- grant into a real one.
--
-- `is_clean_text_array` was already revoked from anon above (it is a CHECK-
-- constraint helper, not trigger-only). `rls_auto_enable` is a Supabase
-- platform-internal function that happens to live in schema public — none of
-- our migrations create it, so it is intentionally left alone here.
-- ----------------------------------------------------------------------------

revoke execute on function public.audit_row_change()               from anon;
revoke execute on function public.block_audit_log_mutation()        from anon;
revoke execute on function public.guard_appointments_write()        from anon;
revoke execute on function public.guard_audit_logs_write()          from anon;
revoke execute on function public.guard_consents_write()            from anon;
revoke execute on function public.guard_doctor_availability_write() from anon;
revoke execute on function public.guard_doctor_credentials_write()  from anon;
revoke execute on function public.guard_doctor_profiles_write()     from anon;
revoke execute on function public.guard_patient_profiles_write()    from anon;
revoke execute on function public.guard_profiles_write()            from anon;
revoke execute on function public.handle_new_user()                 from anon;
revoke execute on function public.redact_audit_metadata(jsonb)      from anon;
revoke execute on function public.set_updated_at()                  from anon;

-- Deliberately UNCHANGED (anon retains EXECUTE) — restated for clarity only:
--   public.is_verified_doctor(uuid)  — migration 011, backs public availability browsing
--   public.list_verified_doctors()  — migration 013, backs the public verified_doctors view
--   public.safe_uuid(text)          — migration 011, evaluated inside anon-facing storage policies
grant execute on function public.is_verified_doctor(uuid) to anon;
grant execute on function public.list_verified_doctors()  to anon;
grant execute on function public.safe_uuid(text)          to anon;
