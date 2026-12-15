/**
 * /doctor/appointments — a doctor's own booking queue.
 *
 * SECURITY
 *   - The appointments query has no filter beyond RLS's own reach:
 *     appointments_select_party (migration 011) already restricts SELECT to
 *     `patient_id = auth.uid() OR doctor_id = auth.uid()`, so
 *     `.eq('doctor_id', user.id)` here is a tighter result set for clarity,
 *     not the authorization boundary.
 *   - Patient identity (name/avatar) is read through
 *     public.list_patients_of_record() (migration 019), not any policy gated
 *     by shares_live_appointment() — that helper deliberately excludes
 *     cancelled/no_show appointments (migration 010), which would blank out
 *     the patient's name on exactly the rows a "past" list needs to render.
 *     The RPC proves the caller (auth.uid()) actually has an appointment with
 *     each patient_id server-side.
 *   - Confirm / complete / mark no-show are plain
 *     `.update({status: ...})` calls. guard_appointments_write() independently
 *     restricts every one of these transitions to `v_uid = old.doctor_id`
 *     (or an admin) and refuses them once the appointment is already in a
 *     final state — this page cannot forge either check, it only decides
 *     which button to show.
 *   - Cancel is available to the treating doctor too (either party may
 *     cancel); cancelled_by is stamped server-side from auth.uid().
 *   - There is no reschedule control here: guard_appointments_write()
 *     restricts a scheduled_at/duration_minutes change to
 *     `v_uid = old.patient_id` specifically (the treating doctor's authority
 *     is over clinical status, not scheduling), so a reschedule button here
 *     would only ever produce a 42501 — it is correctly omitted rather than
 *     shown and disabled.
 */
import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {Link} from 'react-router-dom';
import {motion} from 'motion/react';
import {
  CalendarClock,
  CalendarX2,
  CheckCircle2,
  History,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import {useAuth} from '../auth/AuthProvider';
import {supabase} from '../lib/supabase';
import {toSafeError, type SafeError} from '../lib/errors';
import {formatFee} from '../lib/format';
import {isFinalAppointment, isJoinableStatus, isLiveAppointment} from '../lib/appointments';
import {CancelAppointmentModal} from '../components/CancelAppointmentModal';
import type {AppointmentRow, AppointmentStatus, PatientOfRecordRow} from '../lib/database.types';
import {
  Banner,
  Card,
  CardSkeleton,
  DashboardLayout,
  EmptyState,
  EXPO_EASE,
  FadeUp,
  StatusPill,
} from './DashboardLayout';

function PatientAvatar({name}: {name: string}) {
  const initial = name.trim().charAt(0).toUpperCase() || '?';
  return (
    <div
      className="w-10 h-10 rounded-full bg-[#fee9d7] text-[#0f233a] flex items-center justify-center text-sm font-semibold shrink-0"
      aria-hidden="true"
    >
      {initial}
    </div>
  );
}

function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

/**
 * One appointment row. `key` is declared but unused for the same reason as
 * PatientAppointmentsPage's AppointmentCard — see that file's comment.
 */
function AppointmentCard({
  appointment,
  patientName,
  busy,
  onSetStatus,
  onCancel,
}: {
  key?: string;
  appointment: AppointmentRow;
  patientName: string;
  busy: boolean;
  onSetStatus: (appointment: AppointmentRow, status: AppointmentStatus) => void;
  onCancel: (appointment: AppointmentRow) => void;
}) {
  const live = isLiveAppointment(appointment.status);

  return (
    <motion.li
      initial={{opacity: 0, y: 6}}
      animate={{opacity: 1, y: 0}}
      transition={{duration: 0.3, ease: EXPO_EASE}}
      className="py-4 flex flex-wrap items-start justify-between gap-4"
    >
      <div className="flex items-start gap-3 min-w-0">
        <PatientAvatar name={patientName} />
        <div className="min-w-0">
          <Link
            to={`/appointments/${appointment.id}`}
            className="text-sm font-medium text-[#0f233a] hover:underline"
          >
            {patientName}
          </Link>
          <p className="text-xs text-slate-500 mt-0.5">{formatWhen(appointment.scheduled_at)}</p>
          <p className="text-xs text-slate-400 mt-0.5">
            {appointment.duration_minutes} min · {formatFee(appointment.fee)}
          </p>
          {appointment.status === 'cancelled' && appointment.cancellation_reason && (
            <p className="text-xs text-slate-500 mt-1 italic">
              “{appointment.cancellation_reason}”
            </p>
          )}
        </div>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <StatusPill status={appointment.status} />

        {appointment.status === 'pending' && (
          <button
            onClick={() => onSetStatus(appointment, 'confirmed')}
            disabled={busy}
            className="px-3 py-1.5 rounded-full bg-[#0f233a] text-white text-xs font-semibold hover:opacity-90 disabled:opacity-50"
          >
            Confirm
          </button>
        )}

        {appointment.status === 'confirmed' && (
          <>
            <button
              onClick={() => onSetStatus(appointment, 'completed')}
              disabled={busy}
              className="p-2 rounded-full hover:bg-slate-100 text-slate-500 hover:text-emerald-600 disabled:opacity-50"
              aria-label="Mark completed"
              title="Mark completed"
            >
              <CheckCircle2 className="w-4 h-4" />
            </button>
            <button
              onClick={() => onSetStatus(appointment, 'no_show')}
              disabled={busy}
              className="p-2 rounded-full hover:bg-slate-100 text-slate-500 hover:text-amber-600 disabled:opacity-50"
              aria-label="Mark no-show"
              title="Mark no-show"
            >
              <ShieldAlert className="w-4 h-4" />
            </button>
          </>
        )}

        {live && (
          <button
            onClick={() => onCancel(appointment)}
            disabled={busy}
            className="p-2 rounded-full hover:bg-slate-100 text-slate-500 hover:text-red-600 disabled:opacity-50"
            aria-label="Cancel"
            title="Cancel"
          >
            <XCircle className="w-4 h-4" />
          </button>
        )}

        {isJoinableStatus(appointment.status) && (
          <Link
            to={`/appointments/${appointment.id}`}
            className="text-xs font-medium text-[#0f233a] hover:underline whitespace-nowrap"
          >
            View / join
          </Link>
        )}
      </div>
    </motion.li>
  );
}

export default function DoctorAppointmentsPage() {
  const {user} = useAuth();
  const [appointments, setAppointments] = useState<AppointmentRow[]>([]);
  const [patients, setPatients] = useState<Map<string, PatientOfRecordRow>>(new Map());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<SafeError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [cancelTarget, setCancelTarget] = useState<AppointmentRow | null>(null);

  const load = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError(null);
    try {
      const {data: appointmentRows, error: apptError} = await supabase
        .from('appointments')
        .select('*')
        .eq('doctor_id', user.id)
        .order('scheduled_at', {ascending: false});
      if (apptError) throw apptError;

      const rows = (appointmentRows as AppointmentRow[]) ?? [];
      setAppointments(rows);

      const patientIds = [...new Set(rows.map((r) => r.patient_id))];
      if (patientIds.length > 0) {
        const {data: patientRows, error: patientsError} = await supabase.rpc(
          'list_patients_of_record',
          {p_patient_ids: patientIds},
        );
        if (patientsError) throw patientsError;
        setPatients(
          new Map(((patientRows as PatientOfRecordRow[]) ?? []).map((p) => [p.patient_id, p])),
        );
      } else {
        setPatients(new Map());
      }
    } catch (caught) {
      setError(toSafeError(caught));
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    void load();
  }, [load]);

  const upcoming = useMemo(
    () => appointments.filter((a) => isLiveAppointment(a.status)),
    [appointments],
  );
  const past = useMemo(
    () => appointments.filter((a) => isFinalAppointment(a.status)),
    [appointments],
  );

  const setStatus = async (appointment: AppointmentRow, status: AppointmentStatus) => {
    setBusyId(appointment.id);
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
      setBusyId(null);
    }
  };

  const handleCancel = async (reason: string) => {
    if (!cancelTarget) return;
    setBusyId(cancelTarget.id);
    setError(null);
    setNotice(null);
    try {
      const {error: updateError} = await supabase
        .from('appointments')
        .update({status: 'cancelled', cancellation_reason: reason || null})
        .eq('id', cancelTarget.id);
      if (updateError) throw updateError;
      setNotice('Appointment cancelled.');
      setCancelTarget(null);
      await load();
    } catch (caught) {
      setError(toSafeError(caught));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <DashboardLayout
      title="Appointment queue"
      description="Confirm, complete and manage the consultations patients have booked with you."
    >
      {error && <Banner tone="error">{error.message}</Banner>}
      {notice && <Banner tone="success">{notice}</Banner>}

      <div className="grid gap-6">
        <FadeUp>
          <Card title="Upcoming">
            {loading ? (
              <CardSkeleton rows={3} />
            ) : upcoming.length === 0 ? (
              <EmptyState
                icon={<CalendarClock className="w-5 h-5" />}
                title="No upcoming appointments"
                description="Once a patient books a consultation with you, it will show up here as pending until you confirm it."
              />
            ) : (
              <ul className="divide-y divide-slate-100">
                {upcoming.map((appointment) => (
                  <AppointmentCard
                    key={appointment.id}
                    appointment={appointment}
                    patientName={patients.get(appointment.patient_id)?.full_name ?? 'Patient'}
                    busy={busyId === appointment.id}
                    onSetStatus={(a, status) => void setStatus(a, status)}
                    onCancel={setCancelTarget}
                  />
                ))}
              </ul>
            )}
          </Card>
        </FadeUp>

        <FadeUp delay={0.05}>
          <Card title="Past" aside={<History className="w-4 h-4 text-slate-400" />}>
            {loading ? (
              <CardSkeleton rows={3} />
            ) : past.length === 0 ? (
              <EmptyState
                icon={<CalendarX2 className="w-5 h-5" />}
                title="No past appointments yet"
              />
            ) : (
              <ul className="divide-y divide-slate-100">
                {past.map((appointment) => (
                  <AppointmentCard
                    key={appointment.id}
                    appointment={appointment}
                    patientName={patients.get(appointment.patient_id)?.full_name ?? 'Patient'}
                    busy={busyId === appointment.id}
                    onSetStatus={(a, status) => void setStatus(a, status)}
                    onCancel={setCancelTarget}
                  />
                ))}
              </ul>
            )}
          </Card>
        </FadeUp>
      </div>

      <CancelAppointmentModal
        open={cancelTarget !== null}
        busy={Boolean(cancelTarget && busyId === cancelTarget.id)}
        viewerRole="doctor"
        onClose={() => setCancelTarget(null)}
        onConfirm={(reason) => void handleCancel(reason)}
      />
    </DashboardLayout>
  );
}
