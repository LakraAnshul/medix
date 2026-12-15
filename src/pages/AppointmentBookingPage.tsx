/**
 * /doctors/:doctorId/book — patient books a consultation.
 *
 * Flow: doctor summary -> date picker -> time slots for that date -> review ->
 * confirm. The consultation fee shown here is informational only (Phase 4 does
 * not implement payments); it is copied server-side from doctor_profiles by
 * guard_appointments_write() regardless of anything this page sends.
 *
 * SECURITY
 *   - Reads verified_doctors (never doctor_profiles directly) and
 *     doctor_availability + the new list_doctor_busy_intervals() RPC (migration
 *     016) to build a slot grid. Both are read-only, narrow projections; the
 *     grid is a UX convenience — see src/lib/appointments.ts's own header
 *     comment for why the server, not this page, is the actual authority on
 *     what is bookable.
 *   - The insert always uses patient_id = user.id, taken from the
 *     authenticated session, never from a route param or any other
 *     client-controlled value. Even if this were tampered with,
 *     appointments_insert_patient's WITH CHECK and guard_appointments_write()
 *     independently re-verify patient_id = auth.uid().
 *   - Optional documents (migration 022) are uploaded only AFTER the booking
 *     succeeds, because storage paths and database rules are keyed on the new
 *     appointment id, and only if the patient ticked the sharing statement. A
 *     failed upload never undoes the booking: failures are reported on the
 *     success screen and can be retried from the appointment page. Who may
 *     read a document is decided by RLS/Storage policies, not by this page.
 *   - A booking that loses the double-booking race is a completely normal,
 *     handled outcome here (SQLSTATE 23P01 -> "That time slot has just been
 *     taken. Please choose another." via toSafeError), not a crash — the
 *     slot list is simply refreshed and the patient picks again.
 */
import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {Link, useNavigate, useParams} from 'react-router-dom';
import {motion} from 'motion/react';
import {ArrowLeft, BadgeCheck, Calendar, CheckCircle2, Clock, TriangleAlert} from 'lucide-react';
import {useAuth} from '../auth/AuthProvider';
import {supabase} from '../lib/supabase';
import {toSafeError, type SafeError} from '../lib/errors';
import {dateKeyLabel, formatFee} from '../lib/format';
import {
  MAX_DOCUMENTS_PER_APPOINTMENT,
  uploadAppointmentDocuments,
  type StagedDocument,
  type UploadFailure,
} from '../lib/appointmentDocuments';
import {AppointmentDocumentPicker} from '../components/AppointmentDocumentPicker';
import {
  DEFAULT_SLOT_DURATION_MINUTES,
  generateBookableSlots,
  groupSlotsByLocalDate,
  type BookableSlot,
} from '../lib/appointments';
import type {BusyIntervalRow, DoctorAvailabilityRow, VerifiedDoctorRow} from '../lib/database.types';
import {Navbar} from '../components/Navbar';
import {NavbarAuthButtons} from '../components/NavbarAuthButtons';
import {
  Banner,
  Card,
  CardSkeleton,
  EmptyState,
  EXPO_EASE,
  FadeUp,
  primaryButtonClass,
  secondaryButtonClass,
} from './DashboardLayout';

type Step = 'date' | 'time' | 'review' | 'success';

export default function AppointmentBookingPage() {
  const {doctorId} = useParams<{doctorId: string}>();
  const {user} = useAuth();
  const navigate = useNavigate();

  const [doctor, setDoctor] = useState<VerifiedDoctorRow | null | undefined>(undefined);
  const [slots, setSlots] = useState<BookableSlot[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<SafeError | null>(null);

  const [step, setStep] = useState<Step>('date');
  const [selectedDateKey, setSelectedDateKey] = useState<string | null>(null);
  const [selectedSlot, setSelectedSlot] = useState<BookableSlot | null>(null);
  const [booking, setBooking] = useState(false);
  const [createdAppointmentId, setCreatedAppointmentId] = useState<string | null>(null);

  // Optional documents the patient wants the doctor to see. They are only
  // uploaded AFTER the appointment exists (the storage path and the database
  // rules are keyed on the appointment id), and only if the patient ticked the
  // sharing statement.
  const [stagedDocuments, setStagedDocuments] = useState<StagedDocument[]>([]);
  const [shareConsent, setShareConsent] = useState(false);
  const [bookingStatus, setBookingStatus] = useState<string>('Booking…');
  const [documentResult, setDocumentResult] = useState<{
    uploaded: number;
    attempted: number;
    failures: UploadFailure[];
  } | null>(null);

  const load = useCallback(async () => {
    if (!doctorId || !user) return;
    setLoading(true);
    setError(null);
    try {
      const now = new Date();
      const until = new Date(now.getTime() + 30 * 24 * 3600_000); // 30-day booking horizon

      const [doctorResult, availabilityResult, busyResult] = await Promise.all([
        supabase.from('verified_doctors').select('*').eq('doctor_id', doctorId).maybeSingle(),
        supabase
          .from('doctor_availability')
          .select('*')
          .eq('doctor_id', doctorId)
          .eq('status', 'available')
          .gt('end_time', now.toISOString())
          .lt('start_time', until.toISOString())
          .order('start_time', {ascending: true}),
        supabase.rpc('list_doctor_busy_intervals', {
          p_doctor_id: doctorId,
          p_from: now.toISOString(),
          p_until: until.toISOString(),
        }),
      ]);

      if (doctorResult.error) throw doctorResult.error;
      if (availabilityResult.error) throw availabilityResult.error;
      if (busyResult.error) throw busyResult.error;

      const doctorRow = (doctorResult.data as VerifiedDoctorRow) ?? null;
      setDoctor(doctorRow);

      const availability = (availabilityResult.data as DoctorAvailabilityRow[]) ?? [];
      const busy = ((busyResult.data as BusyIntervalRow[]) ?? []).map((b) => ({
        startsAt: b.starts_at,
        endsAt: b.ends_at,
      }));

      setSlots(
        generateBookableSlots(availability, {
          busyIntervals: busy,
          durationMinutes: DEFAULT_SLOT_DURATION_MINUTES,
          now,
        }),
      );
    } catch (caught) {
      setError(toSafeError(caught));
      setDoctor(null);
    } finally {
      setLoading(false);
    }
  }, [doctorId, user]);

  useEffect(() => {
    void load();
  }, [load]);

  const byDate = useMemo(() => groupSlotsByLocalDate(slots), [slots]);
  const dateKeys = useMemo(() => [...byDate.keys()].sort(), [byDate]);
  const timesForSelectedDate = selectedDateKey ? byDate.get(selectedDateKey) ?? [] : [];

  const handleConfirm = async () => {
    if (!user || !doctorId || !selectedSlot) return;
    // Sharing is opt-in per booking: never upload medical files without the
    // explicit statement being ticked (the button is disabled too; this is the
    // belt to that pair of braces).
    if (stagedDocuments.length > 0 && !shareConsent) return;
    setBooking(true);
    setError(null);
    try {
      const {data, error: insertError} = await supabase
        .from('appointments')
        .insert({
          patient_id: user.id,
          doctor_id: doctorId,
          availability_id: selectedSlot.availabilityId,
          scheduled_at: selectedSlot.startIso,
          duration_minutes: DEFAULT_SLOT_DURATION_MINUTES,
        })
        .select()
        .maybeSingle();

      if (insertError) throw insertError;

      const appointmentId = data?.id ?? null;
      setCreatedAppointmentId(appointmentId);

      // The appointment is now booked. Document upload must never undo that:
      // failures are collected and reported, and the patient can retry them
      // from the appointment page.
      if (stagedDocuments.length > 0) {
        if (appointmentId && shareConsent) {
          setBookingStatus('Uploading documents…');
          const result = await uploadAppointmentDocuments(
            user.id,
            appointmentId,
            stagedDocuments,
            (e) => toSafeError(e).message,
            (done, total) => setBookingStatus(`Uploading documents (${done} of ${total})…`),
          );
          setDocumentResult({
            uploaded: result.uploaded,
            attempted: stagedDocuments.length,
            failures: result.failures,
          });
        } else {
          setDocumentResult({
            uploaded: 0,
            attempted: stagedDocuments.length,
            failures: stagedDocuments.map((s) => ({
              key: s.key,
              name: s.file.name,
              message: 'Could not be uploaded.',
            })),
          });
        }
      }

      setStep('success');
    } catch (caught) {
      const safe = toSafeError(caught);
      setError(safe);
      // A lost double-booking race (or any other slot conflict) means the grid
      // is stale — refresh it and send the patient back to picking a time
      // rather than leaving them stuck on a dead selection.
      if (safe.code === '23P01' || safe.code === '42501') {
        setSelectedSlot(null);
        setStep('time');
        await load();
      }
    } finally {
      setBooking(false);
      setBookingStatus('Booking…');
    }
  };

  const goToLandingSection = (sectionId: string) => navigate(`/#${sectionId}`);

  return (
    <div className="min-h-screen bg-[#fafafa] text-[#0f233a] font-sans flex flex-col selection:bg-[#fcd7d3] selection:text-[#0f233a]">
      <Navbar
        onOpenBooking={() => {}}
        onOpenHelpCenter={() => navigate('/')}
        onNavigate={goToLandingSection}
        authSlot={<NavbarAuthButtons />}
        mobileAuthSlot={<NavbarAuthButtons variant="mobile" />}
      />

      <main className="flex-1 max-w-3xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-10 sm:py-16">
        <Link
          to={`/doctors/${doctorId}`}
          className="text-sm text-slate-500 hover:text-[#0f233a] inline-flex items-center gap-1.5 mb-6"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back to doctor profile
        </Link>

        {error && <Banner tone="error">{error.message}</Banner>}

        {loading ? (
          <Card title="Loading">
            <CardSkeleton rows={6} />
          </Card>
        ) : !doctor ? (
          <Card title="Doctor not found">
            <EmptyState title="This doctor is not available for booking." />
          </Card>
        ) : (
          <FadeUp>
            {/* Doctor summary strip — shown on every step for context. */}
            <div className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 mb-6 flex items-center justify-between gap-4">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h1 className="font-serif-display text-xl sm:text-2xl text-[#0f233a] font-normal truncate">
                    {doctor.full_name}
                  </h1>
                  <BadgeCheck className="w-4.5 h-4.5 text-emerald-600 shrink-0" aria-label="Verified" />
                </div>
                <p className="text-sm text-slate-500">{doctor.specialization}</p>
              </div>
              <p className="text-lg font-semibold text-[#0f233a] shrink-0">
                {formatFee(doctor.consultation_fee)}
              </p>
            </div>

            {step === 'date' && (
              <Card title="Select a date">
                {dateKeys.length === 0 ? (
                  <EmptyState
                    icon={<Calendar className="w-5 h-5" />}
                    title="No open slots in the next 30 days"
                    description="This doctor has not published any bookable availability right now. Check back soon."
                  />
                ) : (
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                    {dateKeys.map((key) => (
                      <button
                        key={key}
                        onClick={() => {
                          setSelectedDateKey(key);
                          setStep('time');
                        }}
                        className="rounded-2xl border border-slate-200 bg-white px-4 py-3 text-sm font-medium text-[#0f233a] hover:border-[#0f233a]/40 hover:bg-slate-50 transition text-center"
                      >
                        {dateKeyLabel(key)}
                        <span className="block text-xs text-slate-400 mt-0.5">
                          {byDate.get(key)?.length} slot{byDate.get(key)?.length === 1 ? '' : 's'}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </Card>
            )}

            {step === 'time' && selectedDateKey && (
              <Card
                title={`Select a time — ${dateKeyLabel(selectedDateKey)}`}
                aside={
                  <button
                    onClick={() => setStep('date')}
                    className="text-xs font-medium text-[#0f233a] hover:underline"
                  >
                    Change date
                  </button>
                }
              >
                {timesForSelectedDate.length === 0 ? (
                  <EmptyState title="No times left on this date." />
                ) : (
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                    {timesForSelectedDate.map((slot) => (
                      <button
                        key={slot.startIso}
                        onClick={() => {
                          setSelectedSlot(slot);
                          setStep('review');
                        }}
                        className="rounded-2xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-[#0f233a] hover:border-[#0f233a]/40 hover:bg-slate-50 transition inline-flex items-center justify-center gap-1.5"
                      >
                        <Clock className="w-3.5 h-3.5 text-slate-400" />
                        {new Date(slot.startIso).toLocaleTimeString(undefined, {
                          hour: 'numeric',
                          minute: '2-digit',
                        })}
                      </button>
                    ))}
                  </div>
                )}
              </Card>
            )}

            {step === 'review' && selectedSlot && (
              <Card title="Review your booking">
                <dl className="space-y-3 text-sm mb-6">
                  <div className="flex justify-between">
                    <dt className="text-slate-500">Doctor</dt>
                    <dd className="font-medium">{doctor.full_name}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-slate-500">Specialization</dt>
                    <dd className="font-medium">{doctor.specialization}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-slate-500">Date</dt>
                    <dd className="font-medium">
                      {new Date(selectedSlot.startIso).toLocaleDateString(undefined, {
                        weekday: 'long',
                        month: 'long',
                        day: 'numeric',
                      })}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-slate-500">Time</dt>
                    <dd className="font-medium">
                      {new Date(selectedSlot.startIso).toLocaleTimeString(undefined, {
                        hour: 'numeric',
                        minute: '2-digit',
                        timeZoneName: 'short',
                      })}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-slate-500">Duration</dt>
                    <dd className="font-medium">{DEFAULT_SLOT_DURATION_MINUTES} minutes</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-slate-500">Consultation fee</dt>
                    <dd className="font-medium">{formatFee(doctor.consultation_fee)}</dd>
                  </div>
                </dl>

                <div className="mb-6 pt-5 border-t border-slate-100">
                  <h3 className="text-sm font-semibold text-[#0f233a]">
                    Share documents with {doctor.full_name}{' '}
                    <span className="font-normal text-slate-400">(optional)</span>
                  </h3>
                  <p className="text-xs text-slate-500 mt-1 mb-4 leading-relaxed">
                    Lab reports, scans or earlier prescriptions help the doctor prepare. You can
                    also add or remove documents later from the appointment page.
                  </p>
                  <AppointmentDocumentPicker
                    idPrefix="booking"
                    staged={stagedDocuments}
                    onChange={setStagedDocuments}
                    remainingSlots={MAX_DOCUMENTS_PER_APPOINTMENT}
                    consent={shareConsent}
                    onConsentChange={setShareConsent}
                    shareWith={doctor.full_name}
                    disabled={booking}
                  />
                </div>

                <p className="text-xs text-slate-400 mb-5 leading-relaxed">
                  This fee is informational only — Phase 4 does not process payments. Your
                  appointment starts as <strong>pending</strong> until the doctor confirms it.
                </p>

                <div className="flex items-center gap-3">
                  <button
                    onClick={() => void handleConfirm()}
                    disabled={booking || (stagedDocuments.length > 0 && !shareConsent)}
                    className={primaryButtonClass}
                  >
                    {booking ? bookingStatus : 'Confirm booking'}
                  </button>
                  <button
                    onClick={() => setStep('time')}
                    disabled={booking}
                    className={secondaryButtonClass}
                  >
                    Back
                  </button>
                </div>
                {stagedDocuments.length > 0 && !shareConsent && (
                  <p className="mt-3 text-xs text-slate-500">
                    Tick the sharing statement above to continue, or remove the documents.
                  </p>
                )}
              </Card>
            )}

            {step === 'success' && (
              <motion.div
                initial={{opacity: 0, y: 10}}
                animate={{opacity: 1, y: 0}}
                transition={{duration: 0.4, ease: EXPO_EASE}}
              >
                <Card title="Appointment booked">
                  <div className="text-center py-4">
                    <div className="w-12 h-12 mx-auto mb-4 rounded-full bg-emerald-50 flex items-center justify-center text-emerald-600">
                      <CheckCircle2 className="w-6 h-6" />
                    </div>
                    <p className="text-sm text-slate-600 leading-relaxed max-w-sm mx-auto">
                      Your appointment with {doctor.full_name} is booked and pending the doctor's
                      confirmation. You can track it from your appointments page.
                    </p>

                    {documentResult && documentResult.uploaded > 0 && (
                      <p className="mt-3 text-sm text-emerald-700 max-w-sm mx-auto">
                        {documentResult.uploaded} document
                        {documentResult.uploaded === 1 ? '' : 's'} shared with {doctor.full_name}.
                      </p>
                    )}

                    {documentResult && documentResult.failures.length > 0 && (
                      <div
                        role="alert"
                        className="mt-4 max-w-sm mx-auto rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-left text-xs text-amber-900"
                      >
                        <p className="font-semibold flex items-center gap-1.5">
                          <TriangleAlert className="w-3.5 h-3.5" aria-hidden="true" />
                          Your appointment is booked, but {documentResult.failures.length} of{' '}
                          {documentResult.attempted} document
                          {documentResult.attempted === 1 ? '' : 's'} could not be uploaded.
                        </p>
                        <ul className="mt-1.5 list-disc pl-5 space-y-0.5">
                          {documentResult.failures.map((f) => (
                            <li key={f.key}>
                              {f.name}: {f.message}
                            </li>
                          ))}
                        </ul>
                        <p className="mt-1.5">
                          You can add them again from the appointment details page.
                        </p>
                      </div>
                    )}
                    <div className="flex items-center justify-center gap-3 mt-6">
                      <Link to="/patient/appointments" className={primaryButtonClass}>
                        View my appointments
                      </Link>
                      {createdAppointmentId && (
                        <Link
                          to={`/appointments/${createdAppointmentId}`}
                          className={secondaryButtonClass}
                        >
                          View details
                        </Link>
                      )}
                    </div>
                  </div>
                </Card>
              </motion.div>
            )}
          </FadeUp>
        )}
      </main>
    </div>
  );
}
