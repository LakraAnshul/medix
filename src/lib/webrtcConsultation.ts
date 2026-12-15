/**
 * Browser-native WebRTC signaling over a Supabase Realtime private Broadcast
 * channel, for the two-party consultation room.
 *
 * WHY NO VIDEO SDK / NO NEW DEPENDENCY
 *   The task explicitly asked to avoid an unnecessary paid dependency and to
 *   prefer a free approach if it does not compromise security. `RTCPeerConnection`
 *   is a browser built-in (no npm package at all), and the signaling side —
 *   the only part that needs a server — reuses infrastructure this project
 *   already pays for and already trusts: Supabase Realtime, authorized by the
 *   RLS policies in migration 015. No Twilio/Daily/Agora account, no per-minute
 *   billing, no new secret to manage.
 *
 * WHAT THIS MODULE DOES NOT DO
 *   It does not implement a TURN relay. Two peers behind symmetric NATs or
 *   restrictive corporate firewalls may fail to establish a direct connection
 *   with STUN alone — this is a known, documented limitation (see the Phase 4
 *   report), not a silently swallowed failure: connection state changes are
 *   surfaced to the caller so the UI can show "Connection failed" rather than
 *   hang on a black video tile. A production deployment would add a TURN
 *   server; this phase deliberately does not add a paid one to stay within
 *   "no unnecessary paid dependency".
 *
 * SECURITY
 *   - The signaling channel topic is `consultation:<appointmentId>`, and
 *     opening it with `{config: {private: true}}` makes Realtime enforce the
 *     RLS policies in migration 015 when the client joins — a signed-in user
 *     who is not a party to that specific appointment (or whose appointment
 *     is not pending/confirmed) is refused at the Realtime layer itself, not
 *     merely hidden by the UI.
 *   - `join_consultation()` (migration 014) is called before any signaling
 *     starts, and its identical-error-for-both-cases design (nonexistent
 *     appointment vs. not-a-participant) is preserved end to end: this module
 *     never distinguishes the two failure modes to the caller.
 *   - SDP offers/answers and ICE candidates are relayed verbatim through the
 *     broadcast channel; they contain network addresses/codecs, not
 *     credentials, and only reach the channel's two authorized participants.
 */
import type {RealtimeChannel} from '@supabase/supabase-js';
import {supabase} from './supabase';

/** Google's public STUN server. No account, no cost, no data plane involvement — it only helps a peer discover its own reachable address. */
const ICE_SERVERS: RTCIceServer[] = [{urls: 'stun:stun.l.google.com:19302'}];

export type ConsultationConnectionState =
  | 'idle'
  | 'connecting'
  | 'waiting_for_peer'
  | 'connected'
  | 'failed'
  | 'ended';

interface SignalPayload {
  from: string;
  sdp?: RTCSessionDescriptionInit;
  candidate?: RTCIceCandidateInit;
}

export interface ConsultationSessionHandlers {
  onLocalStream: (stream: MediaStream) => void;
  onRemoteStream: (stream: MediaStream | null) => void;
  onStateChange: (state: ConsultationConnectionState) => void;
  /** A safe, user-facing message — never the raw browser/DOMException detail. */
  onError: (message: string) => void;
}

/**
 * Runs one consultation call end to end: local media, the peer connection,
 * and the signaling channel. Returns a `stop()` you must call on unmount —
 * it tears down the media tracks, the peer connection and the channel
 * subscription, in that order, so nothing keeps the camera/mic light on or
 * the channel subscribed after the user leaves the page.
 */
export async function startConsultationSession(
  appointmentId: string,
  handlers: ConsultationSessionHandlers,
): Promise<() => void> {
  const localId = crypto.randomUUID();
  let stopped = false;
  let pc: RTCPeerConnection | null = null;
  let channel: RealtimeChannel | null = null;
  let localStream: MediaStream | null = null;
  // Buffers ICE candidates that arrive before the remote description is set —
  // RTCPeerConnection.addIceCandidate() throws if called too early.
  let remoteDescriptionSet = false;
  const pendingCandidates: RTCIceCandidateInit[] = [];

  function safeStop() {
    if (stopped) return;
    stopped = true;
    localStream?.getTracks().forEach((t) => t.stop());
    pc?.close();
    if (channel) void supabase.removeChannel(channel);
  }

  try {
    handlers.onStateChange('connecting');

    localStream = await navigator.mediaDevices.getUserMedia({video: true, audio: true});
    if (stopped) {
      localStream.getTracks().forEach((t) => t.stop());
      return safeStop;
    }
    handlers.onLocalStream(localStream);

    pc = new RTCPeerConnection({iceServers: ICE_SERVERS});
    for (const track of localStream.getTracks()) {
      pc.addTrack(track, localStream);
    }

    pc.ontrack = (event) => {
      handlers.onRemoteStream(event.streams[0] ?? null);
    };

    pc.onconnectionstatechange = () => {
      if (!pc) return;
      if (pc.connectionState === 'connected') handlers.onStateChange('connected');
      else if (pc.connectionState === 'failed' || pc.connectionState === 'closed') {
        handlers.onStateChange(pc.connectionState === 'closed' ? 'ended' : 'failed');
      }
    };

    // Realtime enforces migration 015's RLS here: a caller who is not a
    // party to this appointment id, or whose appointment is not
    // pending/confirmed, is refused when the channel joins — not merely
    // hidden by this page's own logic.
    channel = supabase.channel(`consultation:${appointmentId}`, {
      config: {broadcast: {self: false}, private: true},
    });

    const sendSignal = async (payload: SignalPayload) => {
      if (!channel) return;
      await channel.send({type: 'broadcast', event: 'signal', payload});
    };

    channel.on('broadcast', {event: 'signal'}, async ({payload}) => {
      const signal = payload as SignalPayload;
      if (!pc || signal.from === localId) return;

      try {
        if (signal.sdp) {
          if (signal.sdp.type === 'offer' && pc.signalingState !== 'stable') {
            // Both sides raced to make an offer — the lexicographically
            // smaller localId yields, the other proceeds, so exactly one side
            // answers. Deterministic without any extra coordination message.
            if (localId < signal.from) return;
          }

          await pc.setRemoteDescription(new RTCSessionDescription(signal.sdp));
          remoteDescriptionSet = true;
          while (pendingCandidates.length > 0) {
            const candidate = pendingCandidates.shift();
            if (candidate) await pc.addIceCandidate(new RTCIceCandidate(candidate));
          }

          if (signal.sdp.type === 'offer') {
            const answer = await pc.createAnswer();
            await pc.setLocalDescription(answer);
            await sendSignal({from: localId, sdp: pc.localDescription?.toJSON()});
          }
        } else if (signal.candidate) {
          if (remoteDescriptionSet) {
            await pc.addIceCandidate(new RTCIceCandidate(signal.candidate));
          } else {
            pendingCandidates.push(signal.candidate);
          }
        }
      } catch {
        // A stray/late signal (e.g. after the peer already hung up) is not a
        // fatal error for this session — surface nothing to the user for a
        // single malformed message, only for a connection that never forms.
      }
    });

    pc.onicecandidate = (event) => {
      if (event.candidate) {
        void sendSignal({from: localId, candidate: event.candidate.toJSON()});
      }
    };

    await new Promise<void>((resolve, reject) => {
      channel!.subscribe((status, err) => {
        if (status === 'SUBSCRIBED') resolve();
        else if (status === 'CHANNEL_ERROR' || status === 'TIMED_OUT') {
          reject(err ?? new Error(`channel ${status}`));
        }
      });
    });

    if (stopped) return safeStop;

    handlers.onStateChange('waiting_for_peer');

    // Both peers offer on join; the collision-avoidance in the offer handler
    // above resolves the race deterministically without a separate
    // "who goes first" message.
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    await sendSignal({from: localId, sdp: pc.localDescription?.toJSON()});

    return safeStop;
  } catch (caught) {
    safeStop();
    const message =
      caught instanceof DOMException && caught.name === 'NotAllowedError'
        ? 'Camera and microphone access was blocked. Allow access in your browser settings and try again.'
        : caught instanceof DOMException && caught.name === 'NotFoundError'
          ? 'No camera or microphone was found on this device.'
          : 'Could not start the consultation. Please try again.';
    handlers.onError(message);
    handlers.onStateChange('failed');
    return safeStop;
  }
}
