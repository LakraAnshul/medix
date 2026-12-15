-- ============================================================================
-- 015_realtime_consultation_signaling.sql
--
-- Authorization for the WebRTC signaling channel used by the consultation
-- room. See docs/PHASE4_TELEMEDICINE.md for the full architecture rationale
-- (no video SDK dependency was added; this is the free, self-hosted path).
--
-- WHY REALTIME BROADCAST, AND WHY IT NEEDS ITS OWN RLS
--   WebRTC needs a signaling side-channel to exchange SDP offers/answers and
--   ICE candidates before a peer-to-peer connection exists. Supabase Realtime
--   Broadcast is that channel. By default any authenticated client can join
--   any Broadcast topic and read/send on it — Realtime's own docs are explicit
--   that "without authorization, any authenticated client can subscribe to any
--   public Channel, to send and receive any messages". That default is not
--   acceptable here: it would let any signed-in user listen to or inject
--   packets into another patient's consultation signaling.
--
--   Supabase's fix for exactly this is to declare the channel `private: true`
--   client-side and add RLS policies on `realtime.messages`. Realtime performs
--   a real query against these policies (then rolls it back) when a client
--   joins a topic, so the check is enforced server-side, not by the client
--   simply choosing not to misbehave.
--
-- TOPIC CONVENTION
--   Channel topic = 'consultation:' || appointments.id. `realtime.topic()` is
--   the helper Realtime exposes inside these policies to read the topic the
--   connecting client requested. The comparison below is a plain string
--   comparison, never a cast of client input to uuid, so a malformed or
--   nonexistent id simply matches no row and is denied — it cannot raise.
--
-- WHO MAY JOIN
--   Exactly the two participants already authorized to read the appointment
--   itself (appointments_select_party in migration 011), further restricted to
--   the same joinable statuses public.join_consultation() enforces
--   (pending/confirmed). A cancelled or completed appointment's channel is
--   unreachable even if a client already knows the topic string.
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

drop policy if exists consultation_broadcast_read on realtime.messages;
drop policy if exists consultation_broadcast_write on realtime.messages;

create policy consultation_broadcast_read
  on realtime.messages
  for select
  to authenticated
  using (
    realtime.messages.extension = 'broadcast'
    and exists (
      select 1
      from public.appointments a
      where 'consultation:' || a.id::text = realtime.topic()
        and a.status in ('pending', 'confirmed')
        and (a.patient_id = (select auth.uid()) or a.doctor_id = (select auth.uid()))
    )
  );

create policy consultation_broadcast_write
  on realtime.messages
  for insert
  to authenticated
  with check (
    realtime.messages.extension = 'broadcast'
    and exists (
      select 1
      from public.appointments a
      where 'consultation:' || a.id::text = realtime.topic()
        and a.status in ('pending', 'confirmed')
        and (a.patient_id = (select auth.uid()) or a.doctor_id = (select auth.uid()))
    )
  );

comment on policy consultation_broadcast_read on realtime.messages is
  'Consultation signaling: only the two appointment participants may listen, and only while the appointment is pending/confirmed.';
comment on policy consultation_broadcast_write on realtime.messages is
  'Consultation signaling: only the two appointment participants may send offer/answer/ICE messages, and only while the appointment is pending/confirmed.';
