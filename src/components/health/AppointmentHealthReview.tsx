import React, {useEffect, useRef, useState} from 'react';
import type {AppointmentHealthShareRow, AppointmentStatus, SharedAppointmentReading} from '../../lib/database.types';
import {readingSeries} from '../../lib/healthTrends';
import {supabase} from '../../lib/supabase';
import {Banner, Card, CardSkeleton, primaryButtonClass, secondaryButtonClass} from '../../pages/DashboardLayout';
import {formatJournalTime} from './JournalFields';

function PatientSharing({id, canShare}: {id: string; canShare: boolean}) {
  const [share, setShare] = useState<AppointmentHealthShareRow | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const saveLock = useRef(false);

  useEffect(() => {
    const request = new AbortController();
    setLoading(true);
    async function load() {
      try {
        const {data, error} = await supabase.from('appointment_health_shares').select('*')
          .eq('appointment_id', id).is('revoked_at', null).abortSignal(request.signal).maybeSingle();
        if (request.signal.aborted) return;
        if (error) throw error;
        setShare(data);
      } catch {
        if (!request.signal.aborted) setError('Health sharing status could not be loaded.');
      } finally {
        if (!request.signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => request.abort();
  }, [id, revision]);

  async function save(enabled: boolean) {
    if (saveLock.current) return;
    saveLock.current = true;
    setSaving(true);
    setError('');
    try {
      const {error} = await supabase.rpc('set_appointment_health_sharing', {p_appointment_id: id, p_share: enabled});
      if (error) throw error;
      setLoading(true);
      setRevision(value => value + 1);
    } catch {
      setError('Sharing could not be updated. Refresh the status before trying again.');
    } finally {
      saveLock.current = false;
      setSaving(false);
    }
  }

  if (loading) return <CardSkeleton rows={2} />;
  const active = share && Date.parse(share.expires_at) > Date.now();
  if (error) return <>
    <Banner tone="error">{error}</Banner>
    <button type="button" className={secondaryButtonClass} onClick={() => { setError(''); setRevision(value => value + 1); }}>Refresh sharing status</button>
  </>;

  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">Share up to 200 current blood pressure and glucose readings from the last 30 days with this appointment’s verified doctor for 7 days. Notes and other journal entries stay private.</p>
      <p className="text-sm" role="status">{active && canShare ? `Sharing until ${new Date(share.expires_at).toLocaleString()}.`
        : canShare ? 'Readings are currently private.' : 'Sharing is available for confirmed or completed appointments.'}</p>
      {active ? <button type="button" disabled={saving} className={secondaryButtonClass} onClick={() => void save(false)}>Revoke sharing</button>
        : canShare && <button type="button" disabled={saving} className={primaryButtonClass} onClick={() => void save(true)}>Share readings for 7 days</button>}
    </div>
  );
}

function DoctorReview({id}: {id: string}) {
  const [readings, setReadings] = useState<SharedAppointmentReading[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);

  async function load() {
    if (request.current) return;
    const pending = new AbortController();
    request.current = pending;
    setLoading(true);
    setReadings(null);
    setError('');
    try {
      const {data, error} = await supabase.rpc('read_appointment_health_readings', {p_appointment_id: id}).abortSignal(pending.signal);
      if (pending.signal.aborted) return;
      if (error) setError(error.code === '42501' ? 'The patient has no active reading share for this appointment.' : 'Shared readings could not be loaded.');
      else setReadings(data ?? []);
    } catch {
      if (!pending.signal.aborted) setError('Shared readings could not be loaded.');
    } finally {
      if (!pending.signal.aborted) setLoading(false);
      request.current = null;
    }
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">View the patient’s latest shared readings, up to 200 from the last 30 days.</p>
      {error && <Banner tone="error">{error}</Banner>}
      <button type="button" className={secondaryButtonClass} disabled={loading} onClick={() => void load()}>
        {loading ? 'Loading…' : readings ? 'Refresh shared readings' : 'Load shared readings'}
      </button>
      {readings && (readings.length === 0 ? <p className="text-sm text-slate-600">No current readings in the shared window.</p> : (
        <ul className="max-h-80 divide-y divide-slate-200 overflow-y-auto" aria-label="Shared health readings">
          {readings.map(reading => (
            <li key={reading.id} className="py-2 text-sm">
              <div className="flex flex-wrap justify-between gap-x-3">
                <span>{readingSeries(reading).label}</span>
                <strong>{reading.value}{reading.metric_code === 'blood_pressure' && ` / ${reading.diastolic}`} {reading.unit}</strong>
              </div>
              <time className="text-slate-600" dateTime={reading.measured_at}>{formatJournalTime(reading.measured_at, reading.measured_timezone)}</time>
            </li>
          ))}
        </ul>
      ))}
    </div>
  );
}

export default function AppointmentHealthReview({appointmentId, status, viewerRole}: {
  appointmentId: string; status: AppointmentStatus; viewerRole: 'patient' | 'doctor';
}) {
  const canShare = status === 'confirmed' || status === 'completed';
  return (
    <Card title="Health journal sharing">
      <React.Fragment key={`${appointmentId}:${viewerRole}:${status}`}>
        {viewerRole === 'patient' ? <PatientSharing id={appointmentId} canShare={canShare} />
          : canShare ? <DoctorReview id={appointmentId} />
            : <p className="text-sm text-slate-600">Review is available for confirmed or completed appointments.</p>}
      </React.Fragment>
    </Card>
  );
}
