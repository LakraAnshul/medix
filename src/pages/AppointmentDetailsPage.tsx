/**
 * /appointments/:id — role-aware shared detail view for a single appointment.
 *
 * SECURITY
 *   - Reachable by any authenticated user (ProtectedRoute has no
 *     `allowedRoles` for this route — see App.tsx), because both the booking
 *     patient and the treating doctor need to view the same appointment. The
 *     route param is NEVER trusted: the query is a plain
 *     `.from('appointments').select('*').eq('id', appointmentId)`, and
 *     appointments_select_party (migration 011) restricts the result set to
 *     `patient_id = auth.uid() OR doctor_id = auth.uid()`. A signed-in user
 *     who is neither party gets zero rows back — the same "not found" state
 *     as a nonexistent id, not a permission error that would confirm the
 *     appointment exists. This is the exact IDOR-safe pattern
 *     AdminDoctorReviewPage already uses for an admin-only route param, just
 *     without the role restriction (any authenticated party, not just admins,
 *     is allowed to try).
 *   - The "other party" identity (name/avatar) is resolved via
 *     list_doctors_of_record() / list_patients_of_record() (migrations
 *     018/019) depending on which side the viewer is on — never
 *     verified_doctors, which would blank out a suspended doctor's name on a
 *     legible past appointment.
 *   - All write actions (confirm/complete/no-show, cancel, reschedule) are the
 *     identical plain `.update()` calls used by PatientAppointmentsPage /
 *     DoctorAppointmentsPage, gated the same way by guard_appointments_write():
 *     this page only decides which buttons to render based on
 *     `viewerRole` (derived from `auth.uid()` vs the row's own
 *     patient_id/doctor_id, never from a route param or client state).
 *   - The documents card (AppointmentDocumentsCard, migration 022) follows the
 *     same rule: it renders for either party, and what each can list, open,
 *     add or remove is decided by RLS and Storage policies, not by this page.
 *   - The "Join consultation" link only appears when isJoinableStatus() says
 *     the status allows it; the actual gate is join_consultation() itself
 *     (migration 014), re-checked independently when the room page calls it.
 */
import React, {useCallback, useEffect, useState} from 'react';
import {Link, useNavigate, useParams} from 'react-router-dom';
import {motion} from 'motion/react';
import {
  ArrowLeft,
  CalendarClock,
  CheckCircle2,
  RefreshCw,
  ShieldAlert,
  Video,
  XCircle,
} from 'lucide-react';
import {useAuth} from '../auth/AuthProvider';
import {supabase} from '../lib/supabase';
import {toSafeError, type SafeError} from '../lib/errors';
import {formatFee} from '../lib/format';
import {isFinalAppointment, isJoinableStatus, isLiveAppointment} from '../lib/appointments';
import {CancelAppointmentModal} from '../components/CancelAppointmentModal';
import {RescheduleAppointmentModal} from '../components/RescheduleAppointmentModal';
import {AppointmentDocumentsCard} from '../components/AppointmentDocumentsCard';
import AppointmentHealthReview from '../components/health/AppointmentHealthReview';
import type {AppointmentRow, AppointmentStatus} from '../lib/database.types';
import {
  Banner,
  Card,
  CardSkeleton,
  DashboardLayout,
  DataRow,
  EmptyState,
  EXPO_EASE,
  FadeUp,
  StatusPill,
  dangerButtonClass,
  primaryButtonClass,
  secondaryButtonClass,
} from './DashboardLayout';

function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
  });
}

export default function AppointmentDetailsPage() {
  const {appointmentId} = useParams<{appointmentId: string}>();
  const navigate = useNavigate();
  const {user} = useAuth();

  const [appointment, setAppointment] = useState<AppointmentRow | null | undefined>(undefined);
  const [otherPartyName, setOtherPartyName] = useState<string | null>(null);
  const [error, setError] = useState<SafeError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [rescheduleOpen, setRescheduleOpen] = useState(false);

  const load = useCallback(async () => {
    if (!appointmentId || !user) return;
    setError(null);
    try {
      const {data, error: fetchError} = await supabase
        .from('appointments')
        .select('*')
        .eq('id', appointmentId)
        .maybeSingle();
      if (fetchError) throw fetchError;

      const row = (data as AppointmentRow) ?? null;
      setAppointment(row);

      if (!row) {
        setOtherPartyName(null);
        return;
      }

      // Which side of this appointment the signed-in user is on determines
      // both which RPC resolves the other party's name and which controls are
      // shown below — never a route param, never client state.
      if (row.patient_id === user.id) {
        const {data: doctorRows, error: doctorsError} = await supabase.rpc(
          'list_doctors_of_record',
          {p_doctor_ids: [row.doctor_id]},
        );
        if (doctorsError) throw doctorsError;
        setOtherPartyName(doctorRows?.[0]?.full_name ?? 'Doctor');
      } else if (row.doctor_id === user.id) {
        const {data: patientRows, error: patientsError} = await supabase.rpc(
          'list_patients_of_record',
          {p_patient_ids: [row.patient_id]},
        );
        if (patientsError) throw patientsError;
        setOtherPartyName(patientRows?.[0]?.full_name ?? 'Patient');
      } else {
        // Should not happen — appointments_select_party would have already
        // returned zero rows for a non-party — but keep the fallback honest.
        setOtherPartyName(null);
      }
    } catch (caught) {
      setError(toSafeError(caught));
      setAppointment(null);
    }
  }, [appointmentId, user]);

  useEffect(() => {
    void load();
  }, [load]);

  const viewerRole: 'patient' | 'doctor' | null =
    appointment && user
      ? appointment.patient_id === user.id
        ? 'patient'
        : appointment.doctor_id === user.id
          ? 'doctor'
          : null
      : null;

  const setStatus = async (status: AppointmentStatus) => {
    if (!appointment) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const {error: updateError} = await supabase
        .from('appointments')
        .update({status})
        .eq('id', appointment.id);
      if (updateError) throw updateError;
      setNotice(
        status === 'confirmed'
          ? 'Appointment confirmed.'
          : status === 'completed'
            ? 'Appointment marked completed.'
            : 'Appointment marked as no-show.',
      );
      await load();
    } catch (caught) {
      setError(toSafeError(caught));
    } finally {
      setBusy(false);
    }
  };

  const handleCancel = async (reason: string) => {
    if (!appointment) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const {error: updateError} = await supabase
        .from('appointments')
        .update({status: 'cancelled', cancellation_reason: reason || null})
        .eq('id', appointment.id);
      if (updateError) throw updateError;
      setNotice('Appointment cancelled.');
      setCancelOpen(false);
      await load();
    } catch (caught) {
      setError(toSafeError(caught));
    } finally {
      setBusy(false);
    }
  };

  const backHref = viewerRole === 'doctor' ? '/doctor/appointments' : '/patient/appointments';

  return (
    <DashboardLayout
      title="Appointment details"
      description="Everything about this consultation, in one place."
    >
      <div className="mb-4">
        <Link
          to={backHref}
          className="text-sm text-slate-500 hover:text-[#0f233a] inline-flex items-center gap-1.5"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back to appointments
        </Link>
      </div>

      {error && <Banner tone="error">{error.message}</Banner>}
      {notice && <Banner tone="success">{notice}</Banner>}

      {appointment === undefined ? (
        <Card title="Loading">
          <CardSkeleton rows={6} />
        </Card>
      ) : !appointment || !viewerRole ? (
        <Card title="Not found">
          <EmptyState
            title="This appointment is not available."
            description="It may not exist, or it may belong to a different account."
          />
        </Card>
      ) : (
        <FadeUp>
          <motion.div
            initial={{opacity: 0, y: 10}}
            animate={{opacity: 1, y: 0}}
            transition={{duration: 0.4, ease: EXPO_EASE}}
            className="grid gap-6 lg:grid-cols-3"
          >
            <div className="lg:col-span-2 space-y-6">
              <Card
                title={viewerRole === 'patient' ? 'Your doctor' : 'Your patient'}
                aside={<StatusPill status={appointment.status} />}
              >
                <dl>
                  <DataRow label="Name" value={otherPartyName ?? '—'} />
                  <DataRow label="Date & time" value={formatWhen(appointment.scheduled_at)} />
                  <DataRow label="Duration" value={`${appointment.duration_minutes} minutes`} />
                  <DataRow label="Fee" value={formatFee(appointment.fee)} />
                  {appointment.status === 'cancelled' && (
                    <DataRow
                      label="Cancellation reason"
                      value={appointment.cancellation_reason || '—'}
                    />
                  )}
                </dl>
              </Card>

              {isJoinableStatus(appointment.status) && (
                <Card title="Consultation room">
                  <div className="flex items-center gap-4 flex-wrap">
                    <div className="w-11 h-11 rounded-full bg-[#d8effa] flex items-center justify-center text-[#0f233a] shrink-0">
                      <Video className="w-5 h-5" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium text-[#0f233a]">
                        {appointment.status === 'pending'
                          ? 'You can join before the doctor confirms.'
                          : 'Ready to join.'}
                      </p>
                      <p className="text-xs text-slate-500 mt-0.5">
                        Video connects directly between you and{' '}
                        {viewerRole === 'patient' ? 'your doctor' : 'your patient'} — no one else
                        can access this room.
                      </p>
                    </div>
                    <Link
                      to={`/appointments/${appointment.id}/room`}
                      className={primaryButtonClass}
                    >
                      Join consultation
                    </Link>
                  </div>
                </Card>
              )}

              {/*
                Patient-shared documents (migration 022). Who may see or change
                what is decided by RLS/Storage policies, not by this render.
              */}
              <AppointmentDocumentsCard
                appointmentId={appointment.id}
                status={appointment.status}
                viewerRole={viewerRole}
                doctorName={viewerRole === 'patient' ? otherPartyName ?? 'your doctor' : 'the doctor'}
              />
              <AppointmentHealthReview appointmentId={appointment.id} status={appointment.status} viewerRole={viewerRole} />
            </div>

            <div className="space-y-6">
              <Card title="Actions">
                <div className="flex flex-col gap-3">
                  {viewerRole === 'doctor' && appointment.status === 'pending' && (
                    <button
                      onClick={() => void setStatus('confirmed')}
                      disabled={busy}
                      className={primaryButtonClass}
                    >
                      <CheckCircle2 className="w-4 h-4" />
                      Confirm appointment
                    </button>
                  )}

                  {viewerRole === 'doctor' && appointment.status === 'confirmed' && (
                    <>
                      <button
                        onClick={() => void setStatus('completed')}
                        disabled={busy}
                        className={primaryButtonClass}
                      >
                        <CheckCircle2 className="w-4 h-4" />
                        Mark completed
                      </button>
                      <button
                        onClick={() => void setStatus('no_show')}
                        disabled={busy}
                        className={secondaryButtonClass}
                      >
                        <ShieldAlert className="w-4 h-4" />
                        Mark no-show
                      </button>
                    </>
                  )}

                  {viewerRole === 'patient' && isLiveAppointment(appointment.status) && (
                    <button
                      onClick={() => setRescheduleOpen(true)}
                      disabled={busy}
                      className={secondaryButtonClass}
                    >
                      <RefreshCw className="w-4 h-4" />
                      Reschedule
                    </button>
                  )}

                  {isLiveAppointment(appointment.status) && (
                    <button
                      onClick={() => setCancelOpen(true)}
                      disabled={busy}
                      className={dangerButtonClass}
                    >
                      <XCircle className="w-4 h-4" />
                      Cancel appointment
                    </button>
                  )}

                  {isFinalAppointment(appointment.status) && (
                    <p className="text-xs text-slate-400 text-center py-2">
                      This appointment is {appointment.status.replace(/_/g, ' ')} and can no
                      longer be changed.
                    </p>
                  )}
                </div>
              </Card>

              <Card title="Status history" aside={<CalendarClock className="w-4 h-4 text-slate-400" />}>
                <dl>
                  <DataRow
                    label="Booked"
                    value={new Date(appointment.created_at).toLocaleString()}
                  />
                  <DataRow
                    label="Last updated"
                    value={new Date(appointment.updated_at).toLocaleString()}
                  />
                </dl>
              </Card>
            </div>
          </motion.div>
        </FadeUp>
      )}

      <CancelAppointmentModal
        open={cancelOpen}
        busy={busy}
        viewerRole={viewerRole ?? undefined}
        onClose={() => setCancelOpen(false)}
        onConfirm={(reason) => void handleCancel(reason)}
      />

      {viewerRole === 'patient' && (
        <RescheduleAppointmentModal
          appointment={rescheduleOpen ? appointment ?? null : null}
          onClose={() => setRescheduleOpen(false)}
          onRescheduled={() => {
            setRescheduleOpen(false);
            setNotice('Appointment rescheduled. It is now pending the doctor’s confirmation.');
            void load();
          }}
        />
      )}
    </DashboardLayout>
  );
}
