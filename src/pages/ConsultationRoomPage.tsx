/**
 * /appointments/:id/room — the telemedicine consultation room.
 *
 * JOIN GATE (SECURITY)
 *   Before any camera/microphone permission is requested or any signaling
 *   starts, this page calls `join_consultation(appointmentId)` (migration
 *   014). That RPC is the sole authority on whether this session may proceed:
 *     - It is SECURITY DEFINER and independently re-derives the caller from
 *       auth.uid(), never trusting the `:id` route param's meaning beyond "the
 *       id to look up".
 *     - A nonexistent appointment id and an appointment the caller does not
 *       participate in produce the IDENTICAL error message ("this
 *       consultation is not available") — so a URL-tampering attempt (e.g. a
 *       patient who is party to appointment A editing the URL to appointment
 *       B) cannot even distinguish "wrong id" from "not yours". This page
 *       renders both as the same generic "not available" state; it never
 *       tries to be more specific than the RPC itself is willing to be.
 *     - A cancelled/completed/no_show appointment is refused with its own
 *       specific (but still safe) message, because that status is already
 *       visible to a genuine participant via a plain SELECT, so it discloses
 *       nothing a participant couldn't already see.
 *   Only once `join_consultation()` succeeds does this page request media
 *   permissions and open the signaling channel — so a rejected join never
 *   turns on the camera light or subscribes to any Realtime topic.
 *
 * VIDEO APPROACH
 *   Browser-native WebRTC (`RTCPeerConnection`) with signaling over a
 *   Supabase Realtime private Broadcast channel — see
 *   src/lib/webrtcConsultation.ts for the full rationale (no paid SDK, no new
 *   npm dependency) and supabase/migrations/015_realtime_consultation_signaling.sql
 *   for the RLS that makes the channel itself participant-only.
 *
 * WHAT THIS DOES NOT COVER
 *   No TURN relay is configured (STUN only) — see webrtcConsultation.ts's own
 *   header and the Phase 4 report's "known issues" section. Two peers behind
 *   restrictive NATs may fail to connect; that failure is surfaced to the
 *   user as "Connection failed", not hidden.
 */
import React, {useCallback, useEffect, useRef, useState} from 'react';
import {Link, useNavigate, useParams} from 'react-router-dom';
import {
  ArrowLeft,
  Mic,
  MicOff,
  PhoneOff,
  Video,
  VideoOff,
} from 'lucide-react';
import {useAuth} from '../auth/AuthProvider';
import {supabase} from '../lib/supabase';
import {toSafeError, type SafeError} from '../lib/errors';
import {
  startConsultationSession,
  type ConsultationConnectionState,
} from '../lib/webrtcConsultation';
import {Banner, Card, EmptyState, secondaryButtonClass} from './DashboardLayout';

const STATE_COPY: Record<ConsultationConnectionState, string> = {
  idle: 'Preparing…',
  connecting: 'Requesting camera and microphone…',
  waiting_for_peer: 'Waiting for the other participant to join…',
  connected: 'Connected',
  failed: 'Connection failed',
  ended: 'Call ended',
};

export default function ConsultationRoomPage() {
  const {appointmentId} = useParams<{appointmentId: string}>();
  const navigate = useNavigate();
  const {user} = useAuth();

  const localVideoRef = useRef<HTMLVideoElement>(null);
  const remoteVideoRef = useRef<HTMLVideoElement>(null);
  const stopRef = useRef<(() => void) | null>(null);

  const [joinError, setJoinError] = useState<SafeError | null>(null);
  const [joining, setJoining] = useState(true);
  const [connectionState, setConnectionState] = useState<ConsultationConnectionState>('idle');
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [micOn, setMicOn] = useState(true);
  const [cameraOn, setCameraOn] = useState(true);
  const [hasRemote, setHasRemote] = useState(false);

  // ---------------------------------------------------------------------
  // Step 1: the join gate. Nothing below this runs until join_consultation()
  // returns successfully.
  // ---------------------------------------------------------------------
  const join = useCallback(async () => {
    if (!appointmentId || !user) return;
    setJoining(true);
    setJoinError(null);
    try {
      const {error} = await supabase.rpc('join_consultation', {
        p_appointment_id: appointmentId,
      });
      if (error) throw error;
    } catch (caught) {
      setJoinError(toSafeError(caught));
    } finally {
      setJoining(false);
    }
  }, [appointmentId, user]);

  useEffect(() => {
    void join();
  }, [join]);

  // ---------------------------------------------------------------------
  // Step 2: once joined, start the WebRTC session. Cleans up on unmount or
  // if the user navigates away — camera/mic are released, the peer
  // connection is closed, and the Realtime channel is unsubscribed.
  // ---------------------------------------------------------------------
  useEffect(() => {
    if (joining || joinError || !appointmentId) return;

    let cancelled = false;

    void startConsultationSession(appointmentId, {
      onLocalStream: (stream) => {
        if (cancelled) return;
        if (localVideoRef.current) localVideoRef.current.srcObject = stream;
      },
      onRemoteStream: (stream) => {
        if (cancelled) return;
        setHasRemote(Boolean(stream));
        if (remoteVideoRef.current) remoteVideoRef.current.srcObject = stream;
      },
      onStateChange: (state) => {
        if (!cancelled) setConnectionState(state);
      },
      onError: (message) => {
        if (!cancelled) setSessionError(message);
      },
    }).then((stop) => {
      if (cancelled) {
        stop();
        return;
      }
      stopRef.current = stop;
    });

    return () => {
      cancelled = true;
      stopRef.current?.();
      stopRef.current = null;
    };
    // Deliberately re-runs only when the appointment id or the join outcome
    // changes — not on every render — since starting a session has real
    // side effects (camera light, a live peer connection).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [appointmentId, joining, joinError]);

  const toggleMic = () => {
    const stream = localVideoRef.current?.srcObject as MediaStream | null;
    stream?.getAudioTracks().forEach((t) => (t.enabled = !micOn));
    setMicOn((v) => !v);
  };

  const toggleCamera = () => {
    const stream = localVideoRef.current?.srcObject as MediaStream | null;
    stream?.getVideoTracks().forEach((t) => (t.enabled = !cameraOn));
    setCameraOn((v) => !v);
  };

  const leave = () => {
    stopRef.current?.();
    stopRef.current = null;
    setConnectionState('ended');
    navigate(`/appointments/${appointmentId}`);
  };

  return (
    <div className="min-h-screen bg-[#0f172a] text-white font-sans flex flex-col">
      <header className="px-4 sm:px-6 py-4 flex items-center justify-between border-b border-white/10">
        <Link
          to={`/appointments/${appointmentId}`}
          className="text-sm text-white/60 hover:text-white inline-flex items-center gap-1.5"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back to appointment
        </Link>
        <span className="text-xs text-white/50">{STATE_COPY[connectionState]}</span>
      </header>

      <main className="flex-1 px-4 sm:px-6 py-6 max-w-5xl w-full mx-auto flex flex-col">
        {joining ? (
          <div className="flex-1 flex items-center justify-center">
            <div
              className="w-10 h-10 rounded-full border-2 border-white/15 border-t-white animate-spin"
              aria-hidden="true"
            />
          </div>
        ) : joinError ? (
          <div className="flex-1 flex items-center justify-center">
            <Card title="Cannot join this consultation">
              <EmptyState title={joinError.message} />
              <div className="mt-4 flex justify-center">
                <Link to="/dashboard" className={secondaryButtonClass}>
                  Back to dashboard
                </Link>
              </div>
            </Card>
          </div>
        ) : (
          <>
            {sessionError && <Banner tone="error">{sessionError}</Banner>}

            <div className="flex-1 grid grid-cols-1 sm:grid-cols-2 gap-4 min-h-[50vh]">
              <div className="relative rounded-2xl bg-black overflow-hidden aspect-video sm:aspect-auto">
                <video
                  ref={remoteVideoRef}
                  autoPlay
                  playsInline
                  className="w-full h-full object-cover"
                />
                {!hasRemote && (
                  <div className="absolute inset-0 flex items-center justify-center text-white/40 text-sm">
                    {STATE_COPY[connectionState]}
                  </div>
                )}
              </div>

              <div className="relative rounded-2xl bg-black overflow-hidden aspect-video sm:aspect-auto">
                <video
                  ref={localVideoRef}
                  autoPlay
                  playsInline
                  muted
                  className="w-full h-full object-cover"
                />
                <span className="absolute bottom-2 left-2 text-[11px] bg-black/60 rounded-full px-2 py-0.5 text-white/70">
                  You
                </span>
              </div>
            </div>

            <div className="flex items-center justify-center gap-4 mt-6 pb-2">
              <button
                onClick={toggleMic}
                aria-label={micOn ? 'Mute microphone' : 'Unmute microphone'}
                aria-pressed={!micOn}
                className={`w-12 h-12 rounded-full flex items-center justify-center transition ${
                  micOn ? 'bg-white/10 hover:bg-white/20' : 'bg-red-600 hover:bg-red-700'
                }`}
              >
                {micOn ? <Mic className="w-5 h-5" /> : <MicOff className="w-5 h-5" />}
              </button>
              <button
                onClick={toggleCamera}
                aria-label={cameraOn ? 'Turn camera off' : 'Turn camera on'}
                aria-pressed={!cameraOn}
                className={`w-12 h-12 rounded-full flex items-center justify-center transition ${
                  cameraOn ? 'bg-white/10 hover:bg-white/20' : 'bg-red-600 hover:bg-red-700'
                }`}
              >
                {cameraOn ? <Video className="w-5 h-5" /> : <VideoOff className="w-5 h-5" />}
              </button>
              <button
                onClick={leave}
                aria-label="Leave consultation"
                className="w-12 h-12 rounded-full bg-red-600 hover:bg-red-700 flex items-center justify-center transition"
              >
                <PhoneOff className="w-5 h-5" />
              </button>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
