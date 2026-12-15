/**
 * /patient — patient dashboard.
 *
 * Every query here is scoped by RLS, not by the filters written below. The
 * `.eq('user_id', user.id)` / `.eq('patient_id', user.id)` calls are there for
 * efficiency and clarity; removing them would not expose another patient's
 * row, because the policy already restricts the result set to auth.uid().
 *
 * Upcoming consultations (Phase 4) reads appointments the same way
 * PatientAppointmentsPage does — filtered client-side to
 * pending/confirmed and capped to the soonest few for a dashboard preview,
 * with doctor identity resolved via public.list_doctors_of_record() rather
 * than verified_doctors so a doctor who has since been suspended still shows
 * a name on an appointment the patient already knows about.
 */
import React, {useCallback, useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {motion} from 'motion/react';
import {
  Activity,
  CalendarClock,
  FileText,
  FolderOpen,
  Stethoscope,
  UserRound,
  ArrowRight,
  ClipboardList,
} from 'lucide-react';
import {useAuth} from '../auth/AuthProvider';
import {supabase} from '../lib/supabase';
import {toSafeError, type SafeError} from '../lib/errors';
import {formatFee} from '../lib/format';
import {patientCompletion} from '../lib/profileCompletion';
import {isLiveAppointment} from '../lib/appointments';
import {formatBytes} from '../lib/appointmentDocuments';
import type {
  AppointmentRow,
  DoctorOfRecordRow,
  PatientProfileRow,
  RecordFileRow,
  VerifiedDoctorRow,
} from '../lib/database.types';
import {
  Banner,
  Card,
  CardSkeleton,
  DashboardLayout,
  EmptyState,
  EXPO_EASE,
  FadeUp,
  ProgressBar,
  StatusPill,
  secondaryButtonClass,
} from './DashboardLayout';
import MedicineQuickSearch from '../components/medicine/MedicineQuickSearch';
import PatientDashboardPreview from '../components/health/PatientDashboardPreview';

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return 'Good morning';
  if (hour < 17) return 'Good afternoon';
  return 'Good evening';
}

export default function PatientPage() {
  const {user, profile} = useAuth();
  const [clinical, setClinical] = useState<PatientProfileRow | null>(null);
  const [doctors, setDoctors] = useState<VerifiedDoctorRow[]>([]);
  const [upcoming, setUpcoming] = useState<AppointmentRow[]>([]);
  const [doctorsOfRecord, setDoctorsOfRecord] = useState<Map<string, DoctorOfRecordRow>>(
    new Map(),
  );
  // Medical records vault summary (migration 023): a total and the latest few.
  const [recordCount, setRecordCount] = useState(0);
  const [recentRecords, setRecentRecords] = useState<RecordFileRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<SafeError | null>(null);

  const load = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError(null);
    try {
      const [clinicalResult, doctorsResult, appointmentsResult, recordsResult] = await Promise.all([
        supabase.from('patient_profiles').select('*').eq('user_id', user.id).maybeSingle(),
        // Reads the narrow public view, never doctor_profiles directly.
        supabase
          .from('verified_doctors')
          .select('*')
          .order('experience_years', {ascending: false})
          .limit(3),
        supabase
          .from('appointments')
          .select('*')
          .eq('patient_id', user.id)
          .in('status', ['pending', 'confirmed'])
          .order('scheduled_at', {ascending: true})
          .limit(3),
        supabase
          .from('record_files')
          .select('*', {count: 'exact'})
          .is('removed_at', null)
          .order('created_at', {ascending: false})
          .limit(3),
      ]);

      if (clinicalResult.error) throw clinicalResult.error;
      if (doctorsResult.error) throw doctorsResult.error;
      if (appointmentsResult.error) throw appointmentsResult.error;
      if (recordsResult.error) throw recordsResult.error;

      setRecentRecords((recordsResult.data as RecordFileRow[]) ?? []);
      setRecordCount(recordsResult.count ?? 0);

      setClinical((clinicalResult.data as PatientProfileRow) ?? null);
      setDoctors((doctorsResult.data as VerifiedDoctorRow[]) ?? []);

      const appointmentRows = (appointmentsResult.data as AppointmentRow[]) ?? [];
      setUpcoming(appointmentRows);

      const doctorIds = [...new Set(appointmentRows.map((a) => a.doctor_id))];
      if (doctorIds.length > 0) {
        const {data: doctorRows, error: doctorsOfRecordError} = await supabase.rpc(
          'list_doctors_of_record',
          {p_doctor_ids: doctorIds},
        );
        if (doctorsOfRecordError) throw doctorsOfRecordError;
        setDoctorsOfRecord(
          new Map(((doctorRows as DoctorOfRecordRow[]) ?? []).map((d) => [d.doctor_id, d])),
        );
      } else {
        setDoctorsOfRecord(new Map());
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

  const completion = patientCompletion(profile, clinical);
  const firstName = profile?.full_name?.split(' ')[0] ?? 'there';

  return (
    <DashboardLayout
      title={`${greeting()}, ${firstName}`}
      description="Here's an overview of your account and health profile."
    >
      {error && <Banner tone="error">{error.message}</Banner>}

      <Link
        to="/patient/health"
        className="group mb-6 flex flex-wrap items-center gap-4 rounded-3xl bg-[#0f233a] p-5 text-white focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#0f233a] sm:px-7"
      >
        <Activity aria-hidden="true" className="h-6 w-6 shrink-0 text-[#a4dfef]" />
        <span className="min-w-0 flex-1">
          <span className="block font-serif-display text-xl">Log today’s health data</span>
          <span className="block text-sm text-slate-200">Record blood pressure or glucose and view your reading history.</span>
        </span>
        <ArrowRight aria-hidden="true" className="h-5 w-5 shrink-0 text-[#a4dfef]" />
      </Link>

      <Link to="/patient/health#journal-assistant" className="mb-6 inline-block text-sm font-semibold text-[#305671] underline underline-offset-4">
        Analyze my journal and ask a question
      </Link>

      {user && <React.Fragment key={user.id}><PatientDashboardPreview patientId={user.id} /></React.Fragment>}

      {/* Summary strip */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-6">
        <FadeUp delay={0}>
          <Link to="/patient/profile" className="block group">
            <div className="rounded-3xl bg-[#d8effa] border border-transparent p-5 hover:shadow-md transition-all duration-300">
              <div className="flex items-center justify-between mb-3">
                <div className="w-9 h-9 rounded-full bg-white/80 flex items-center justify-center text-[#0f233a]">
                  <UserRound className="w-4.5 h-4.5" />
                </div>
                <ArrowRight className="w-4 h-4 text-[#0f233a]/40 group-hover:translate-x-0.5 transition-transform" />
              </div>
              <p className="text-2xl font-serif-display text-[#0f233a] font-normal">
                {loading ? '—' : `${completion.percent}%`}
              </p>
              <p className="text-xs text-slate-600 mt-1">Profile completion</p>
            </div>
          </Link>
        </FadeUp>

        <FadeUp delay={0.05}>
          <Link to="/patient/appointments" className="block">
            <div className="rounded-3xl bg-[#fee9d7] border border-transparent p-5 h-full hover:shadow-md transition-all duration-300">
              <div className="w-9 h-9 rounded-full bg-white/80 flex items-center justify-center text-[#0f233a] mb-3">
                <CalendarClock className="w-4.5 h-4.5" />
              </div>
              <p className="text-2xl font-serif-display text-[#0f233a] font-normal">
                {loading ? '—' : upcoming.length}
              </p>
              <p className="text-xs text-slate-600 mt-1">Upcoming consultations</p>
            </div>
          </Link>
        </FadeUp>

        <FadeUp delay={0.1}>
          <Link to="/patient/records" className="block">
            <div className="rounded-3xl bg-[#fddcdb] border border-transparent p-5 h-full hover:shadow-md transition-all duration-300">
              <div className="w-9 h-9 rounded-full bg-white/80 flex items-center justify-center text-[#0f233a] mb-3">
                <FileText className="w-4.5 h-4.5" />
              </div>
              <p className="text-2xl font-serif-display text-[#0f233a] font-normal">
                {loading ? '—' : recordCount}
              </p>
              <p className="text-xs text-slate-600 mt-1">Medical records</p>
            </div>
          </Link>
        </FadeUp>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2 space-y-6">
          <FadeUp delay={0.03}>
            <MedicineQuickSearch />
          </FadeUp>

          <FadeUp delay={0.05}>
            <Card
              title="Upcoming consultations"
              aside={
                <Link
                  to="/patient/appointments"
                  className="text-xs font-medium text-[#0f233a] hover:underline"
                >
                  View all
                </Link>
              }
            >
              {loading ? (
                <CardSkeleton rows={3} />
              ) : upcoming.length === 0 ? (
                <EmptyState
                  icon={<CalendarClock className="w-5 h-5" />}
                  title="No upcoming consultations"
                  description="Once you book a consultation with a doctor, it will show up here as pending until they confirm it."
                  action={
                    <Link to="/doctors" className={secondaryButtonClass}>
                      Find a doctor
                    </Link>
                  }
                />
              ) : (
                <ul className="divide-y divide-slate-100">
                  {upcoming.map((appointment) => (
                    <motion.li
                      key={appointment.id}
                      initial={{opacity: 0}}
                      animate={{opacity: 1}}
                      transition={{duration: 0.4, ease: EXPO_EASE}}
                      className="py-3"
                    >
                      <Link
                        to={`/appointments/${appointment.id}`}
                        className="flex items-center justify-between gap-4 group"
                      >
                        <div className="min-w-0">
                          <p className="text-sm font-medium text-[#0f233a] group-hover:underline truncate">
                            {doctorsOfRecord.get(appointment.doctor_id)?.full_name ?? 'Doctor'}
                          </p>
                          <p className="text-xs text-slate-500 truncate">
                            {new Date(appointment.scheduled_at).toLocaleString(undefined, {
                              weekday: 'short',
                              month: 'short',
                              day: 'numeric',
                              hour: 'numeric',
                              minute: '2-digit',
                            })}
                          </p>
                        </div>
                        <StatusPill status={appointment.status} />
                      </Link>
                    </motion.li>
                  ))}
                </ul>
              )}
            </Card>
          </FadeUp>

          <FadeUp delay={0.1}>
            <Card
              title="Available doctors"
              aside={
                <Link to="/doctors" className="text-xs font-medium text-[#0f233a] hover:underline">
                  Browse all
                </Link>
              }
            >
              {loading ? (
                <CardSkeleton rows={3} />
              ) : doctors.length === 0 ? (
                <EmptyState
                  icon={<Stethoscope className="w-5 h-5" />}
                  title="No verified doctors yet"
                  description="A doctor is listed here only after an administrator approves their credentials — role = doctor on its own is never enough."
                />
              ) : (
                <ul className="divide-y divide-slate-100">
                  {doctors.map((doc) => (
                    <motion.li
                      key={doc.doctor_id}
                      initial={{opacity: 0}}
                      animate={{opacity: 1}}
                      transition={{duration: 0.4, ease: EXPO_EASE}}
                      className="py-3"
                    >
                      <Link
                        to={`/doctors/${doc.doctor_id}`}
                        className="flex items-center justify-between gap-4 group"
                      >
                        <div className="min-w-0">
                          <p className="text-sm font-medium text-[#0f233a] group-hover:underline truncate">
                            {doc.full_name}
                          </p>
                          <p className="text-xs text-slate-500 truncate">
                            {doc.specialization} · {doc.experience_years} yrs experience
                          </p>
                        </div>
                        <span className="text-sm font-medium shrink-0">
                          {formatFee(doc.consultation_fee)}
                        </span>
                      </Link>
                    </motion.li>
                  ))}
                </ul>
              )}
            </Card>
          </FadeUp>

          <FadeUp delay={0.15}>
            <Card title="Recent activity">
              <EmptyState
                icon={<ClipboardList className="w-5 h-5" />}
                title="No recent activity"
                description="Actions like booking a consultation or updating your records will show up here."
              />
            </Card>
          </FadeUp>
        </div>

        <div className="space-y-6">
          <FadeUp delay={0.03}>
            <Card
              title="Medical records"
              aside={
                <Link
                  to="/patient/records"
                  className="text-xs font-medium text-[#0f233a] hover:underline"
                >
                  Open
                </Link>
              }
            >
              {loading ? (
                <CardSkeleton rows={3} />
              ) : recentRecords.length === 0 ? (
                <EmptyState
                  icon={<FolderOpen className="w-5 h-5" />}
                  title="No records yet"
                  description="Upload reports, scans and prescriptions, and organise them into folders, for example one per treatment."
                  action={
                    <Link to="/patient/records" className={secondaryButtonClass}>
                      Upload records
                    </Link>
                  }
                />
              ) : (
                <>
                  <ul className="divide-y divide-slate-100">
                    {recentRecords.map((record) => (
                      <li key={record.id} className="py-2.5">
                        <p className="text-sm font-medium text-[#0f233a] truncate">
                          {record.display_name}
                        </p>
                        <p className="text-xs text-slate-500">
                          {formatBytes(record.size_bytes)} ·{' '}
                          {new Date(record.created_at).toLocaleDateString()}
                        </p>
                      </li>
                    ))}
                  </ul>
                  <Link to="/patient/records" className={`${secondaryButtonClass} w-full mt-4`}>
                    Manage records
                  </Link>
                </>
              )}
            </Card>
          </FadeUp>

          <FadeUp delay={0.05}>
            <Card title="Profile completion">
              <ProgressBar
                percent={completion.percent}
                label={`${completion.filled} of ${completion.total} fields`}
              />
              {completion.missing.length > 0 && (
                <p className="text-xs text-slate-500 mt-3">
                  Missing: {completion.missing.join(', ')}.
                </p>
              )}
              <Link
                to="/patient/profile"
                className={`${secondaryButtonClass} w-full mt-4`}
              >
                Complete your profile
              </Link>
            </Card>
          </FadeUp>

          <FadeUp delay={0.1}>
            <Card title="Health summary">
              {loading ? (
                <CardSkeleton rows={3} />
              ) : clinical?.blood_group || clinical?.height_cm || clinical?.weight_kg ? (
                <dl className="space-y-2 text-sm">
                  {clinical.blood_group && (
                    <div className="flex justify-between">
                      <dt className="text-slate-500">Blood group</dt>
                      <dd className="font-medium">{clinical.blood_group}</dd>
                    </div>
                  )}
                  {clinical.height_cm && (
                    <div className="flex justify-between">
                      <dt className="text-slate-500">Height</dt>
                      <dd className="font-medium">{clinical.height_cm} cm</dd>
                    </div>
                  )}
                  {clinical.weight_kg && (
                    <div className="flex justify-between">
                      <dt className="text-slate-500">Weight</dt>
                      <dd className="font-medium">{clinical.weight_kg} kg</dd>
                    </div>
                  )}
                </dl>
              ) : (
                <EmptyState
                  title="No health information yet"
                  description="Add your height, weight and blood group from your profile."
                />
              )}
            </Card>
          </FadeUp>
        </div>
      </div>
    </DashboardLayout>
  );
}
