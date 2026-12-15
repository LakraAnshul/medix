/**
 * /patient/appointments — a patient's own booking history.
 *
 * SECURITY
 *   - The appointments query has no filter beyond RLS's own reach:
 *     appointments_select_party (migration 011) already restricts SELECT to
 *     `patient_id = auth.uid() OR doctor_id = auth.uid()`, so this page adds
 *     `.eq('patient_id', user.id)` for clarity and a tighter result set, not as
 *     the actual authorization boundary.
 *   - Doctor identity (name/avatar) is read through public.list_doctors_of_record()
 *     (migration 018), not public.verified_doctors — the latter excludes any
 *     doctor who is not currently verified, which would blank out the name on
 *     an otherwise perfectly legible past appointment with a doctor who was
 *     later suspended. The RPC proves the caller actually has an appointment
 *     with each doctor_id server-side; it is not told to trust the ids it is
 *     handed.
 *   - Cancel is a plain `.update({status:'cancelled', cancellation_reason})`.
 *     guard_appointments_write() independently re-checks that the appointment
 *     is not already in a final state and stamps cancelled_by = auth.uid() —
 *     this page cannot forge either.
 *   - Reschedule is a plain `.update({scheduled_at})`. The same trigger
 *     restricts this to the booking patient, revalidates the new time exactly
 *     like a fresh booking (future-only, inside a published availability
 *     window, no overlap via the pre-existing EXCLUDE constraints), and forces
 *     status back to 'pending'. A lost race there is a normal, handled outcome
 *     (SQLSTATE 23P01/42501), not a crash.
 */
import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {Link} from 'react-router-dom';
import {motion} from 'motion/react';
import {CalendarClock, CalendarX2, History, RefreshCw, XCircle} from 'lucide-react';
import {useAuth} from '../auth/AuthProvider';
import {supabase} from '../lib/supabase';
import {toSafeError, type SafeError} from '../lib/errors';
import {formatFee} from '../lib/format';
import {CancelAppointmentModal} from '../components/CancelAppointmentModal';
import {RescheduleAppointmentModal} from '../components/RescheduleAppointmentModal';
import {isFinalAppointment, isJoinableStatus, isLiveAppointment} from '../lib/appointments';
import type {AppointmentRow, DoctorOfRecordRow} from '../lib/database.types';
import {
  Banner,
  Card,
  CardSkeleton,
  DashboardLayout,
  EmptyState,
  EXPO_EASE,
  FadeUp,
  StatusPill,
  primaryButtonClass,
} from './DashboardLayout';

function DoctorAvatar({name}: {name: string}) {
  const initial = name.trim().charAt(0).toUpperCase() || '?';
  return (
    <div
      className="w-10 h-10 rounded-full bg-[#d8effa] text-[#0f233a] flex items-center justify-center text-sm font-semibold shrink-0"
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
 * One appointment row, shared between the Upcoming and Past sections.
 *
 * `key` is declared but intentionally unused: this project has no @types/react
 * installed (JSX elements typecheck through the bare `react-jsx` runtime, not
 * the usual React.JSX.LibraryManagedAttributes machinery that normally makes
 * `key` implicitly valid on every component's props), so a hand-authored
 * component rendered from `.map()` needs `key` declared explicitly or the
 * excess-property check on the JSX call site rejects it. React still strips
 * it before this function ever sees it.
 */
function AppointmentCard({
  appointment,
  doctorName,
  busy,
  onReschedule,
  onCancel,
}: {
  key?: string;
  appointment: AppointmentRow;
  doctorName: string;
  busy: boolean;
  onReschedule: (appointment: AppointmentRow) => void;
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
        <DoctorAvatar name={doctorName} />
        <div className="min-w-0">
          <Link
            to={`/appointments/${appointment.id}`}
            className="text-sm font-medium text-[#0f233a] hover:underline"
          >
            {doctorName}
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
        {live && (
          <>
            <button
              onClick={() => onReschedule(appointment)}
              disabled={busy}
              className="p-2 rounded-full hover:bg-slate-100 text-slate-500 hover:text-[#0f233a] disabled:opacity-50"
              aria-label="Reschedule"
              title="Reschedule"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
            <button
              onClick={() => onCancel(appointment)}
              disabled={busy}
              className="p-2 rounded-full hover:bg-slate-100 text-slate-500 hover:text-red-600 disabled:opacity-50"
              aria-label="Cancel"
              title="Cancel"
            >
              <XCircle className="w-4 h-4" />
            </button>
          </>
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

export default function PatientAppointmentsPage() {
  const {user} = useAuth();
  const [appointments, setAppointments] = useState<AppointmentRow[]>([]);
  const [doctors, setDoctors] = useState<Map<string, DoctorOfRecordRow>>(new Map());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<SafeError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [cancelTarget, setCancelTarget] = useState<AppointmentRow | null>(null);
  const [rescheduleTarget, setRescheduleTarget] = useState<AppointmentRow | null>(null);

  const load = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError(null);
    try {
      const {data: appointmentRows, error: apptError} = await supabase
        .from('appointments')
        .select('*')
        .eq('patient_id', user.id)
        .order('scheduled_at', {ascending: false});
      if (apptError) throw apptError;

      const rows = (appointmentRows as AppointmentRow[]) ?? [];
      setAppointments(rows);

      const doctorIds = [...new Set(rows.map((r) => r.doctor_id))];
      if (doctorIds.length > 0) {
        const {data: doctorRows, error: doctorsError} = await supabase.rpc(
          'list_doctors_of_record',
          {p_doctor_ids: doctorIds},
        );
        if (doctorsError) throw doctorsError;
        setDoctors(
          new Map(((doctorRows as DoctorOfRecordRow[]) ?? []).map((d) => [d.doctor_id, d])),
        );
      } else {
        setDoctors(new Map());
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
      title="Your appointments"
      description="Everything you've booked, past and upcoming, in one place."
    >
      {error && <Banner tone="error">{error.message}</Banner>}
      {notice && <Banner tone="success">{notice}</Banner>}

      <div className="grid gap-6">
        <FadeUp>
          <Card
            title="Upcoming"
            aside={
              <Link to="/doctors" className="text-xs font-medium text-[#0f233a] hover:underline">
                Book another
              </Link>
            }
          >
            {loading ? (
              <CardSkeleton rows={3} />
            ) : upcoming.length === 0 ? (
              <EmptyState
                icon={<CalendarClock className="w-5 h-5" />}
                title="No upcoming appointments"
                description="Once you book a consultation, it will show up here as pending until the doctor confirms it."
                action={
                  <Link to="/doctors" className={primaryButtonClass}>
                    Find a doctor
                  </Link>
                }
              />
            ) : (
              <ul className="divide-y divide-slate-100">
                {upcoming.map((appointment) => (
                  <AppointmentCard
                    key={appointment.id}
                    appointment={appointment}
                    doctorName={doctors.get(appointment.doctor_id)?.full_name ?? 'Doctor'}
                    busy={busyId === appointment.id}
                    onReschedule={setRescheduleTarget}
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
                    doctorName={doctors.get(appointment.doctor_id)?.full_name ?? 'Doctor'}
                    busy={busyId === appointment.id}
                    onReschedule={setRescheduleTarget}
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
        viewerRole="patient"
        onClose={() => setCancelTarget(null)}
        onConfirm={(reason) => void handleCancel(reason)}
      />

      <RescheduleAppointmentModal
        appointment={rescheduleTarget}
        onClose={() => setRescheduleTarget(null)}
        onRescheduled={() => {
          setRescheduleTarget(null);
          setNotice('Appointment rescheduled. It is now pending the doctor’s confirmation.');
          void load();
        }}
      />
    </DashboardLayout>
  );
}
