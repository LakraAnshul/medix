import React, {useEffect, useRef, useState} from 'react';
import {Link} from 'react-router-dom';
import {Activity, ArrowLeft, Droplet} from 'lucide-react';
import {useAuth} from '../auth/AuthProvider';
import type {HealthMetric, HealthObservationInsert, HealthObservationRow} from '../lib/database.types';
import {formatJournalTime, JournalField, JournalTimeField, useJournalTime} from '../components/health/JournalFields';
import HealthEventJournal from '../components/health/HealthEventJournal';
import PatientConditions from '../components/health/PatientConditions';
import HealthTrends from '../components/health/HealthTrends';
import JournalAssistant from '../components/health/JournalAssistant';
import {supabase} from '../lib/supabase';
import {
  Banner, Card, CardSkeleton, DashboardLayout, fieldInputClass,
  primaryButtonClass, secondaryButtonClass,
} from './DashboardLayout';

const METRICS = {blood_pressure: 'Blood pressure', blood_glucose: 'Blood glucose'};
const CONTEXTS = {
  blood_pressure: {rested: 'Rested', after_activity: 'After activity', other: 'Other', unspecified: 'Unspecified'},
  blood_glucose: {fasting: 'Fasting', pre_meal: 'Before a meal', post_meal: 'After a meal', random: 'Random', other: 'Other'},
};
const PAGE_SIZE = 25;

function ReadingForm({reading, saved, cancel}: {
  reading: HealthObservationRow | null;
  saved: () => void;
  cancel: () => void;
}) {
  const [metric, setMetric] = useState<HealthMetric>(reading?.metric_code ?? 'blood_pressure');
  const [context, setContext] = useState(reading?.measurement_context ?? '');
  const time = useJournalTime(reading ? {timestamp: reading.measured_at, timeZone: reading.measured_timezone} : undefined);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const saveLock = useRef(false);
  const isPressure = metric === 'blood_pressure';

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saveLock.current) return;
    setError('');

    const instant = time.timestamp;
    if (!instant) {
      setError('Choose a valid measurement time. Your clock may have skipped or repeated this time.');
      return;
    }
    if (Date.parse(instant) > Date.now()) {
      setError('Enter a measurement time in the past or present.');
      return;
    }

    const form = new FormData(event.currentTarget);
    const value = Number(form.get('value'));
    const diastolic = isPressure ? Number(form.get('diastolic')) : null;
    if (diastolic !== null && diastolic >= value) {
      setError('Systolic pressure must be higher than diastolic pressure. Check both values.');
      return;
    }

    const entry: HealthObservationInsert = {
      metric_code: metric,
      measured_at: instant,
      measured_timezone: time.timeZone,
      unit: isPressure ? 'mmHg' : form.get('unit') === 'mmol/L' ? 'mmol/L' : 'mg/dL',
      value,
      diastolic,
      pulse: isPressure && form.get('pulse') ? Number(form.get('pulse')) : null,
      measurement_context: isPressure && !context ? 'unspecified' : context,
      minutes_after_meal: context === 'post_meal' ? Number(form.get('minutes_after_meal')) : null,
      notes: String(form.get('notes') ?? '').trim() || null,
      replaces_id: reading?.id ?? null,
    };

    saveLock.current = true;
    setSaving(true);
    try {
      const result = await supabase.from('health_observations').insert(entry);
      if (!result.error) {
        saved();
        return;
      }
      if (result.error.code === '23505') {
        setError(reading
          ? 'This reading has already been corrected or voided. Reload the page to see your history.'
          : 'This reading is already in your history. Reload the page to check it.');
      } else if (result.error.code === '23514' || result.error.code === '22023') {
        setError('Check the reading, measurement time and context, then try again.');
      } else {
        setError('The reading could not be saved. Check your connection and try again.');
      }
    } catch {
      setError('The reading could not be saved. Check your connection and try again.');
    } finally {
      saveLock.current = false;
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <fieldset disabled={saving} className="space-y-4">
        {error && <Banner tone="error">{error}</Banner>}
        <JournalField label="Measurement">
          <select className={fieldInputClass} value={metric} disabled={Boolean(reading)} onChange={event => {
            setMetric(event.target.value as HealthMetric);
            setContext('');
            setError('');
          }}>
            <option value="blood_pressure">Blood pressure</option>
            <option value="blood_glucose">Blood glucose</option>
          </select>
        </JournalField>
        <div key={metric} className="grid grid-cols-2 gap-3">
          <JournalField label={isPressure ? 'Systolic (mmHg)' : 'Glucose value'}>
            <input name="value" type="number" required min={isPressure ? 1 : 0.001} max={isPressure ? 999 : 9999}
              step={isPressure ? 1 : 0.001} defaultValue={reading?.value} className={fieldInputClass} />
          </JournalField>
          {isPressure ? (
            <JournalField label="Diastolic (mmHg)">
              <input name="diastolic" type="number" required min="1" max="998" step="1"
                defaultValue={reading?.diastolic ?? ''} className={fieldInputClass} />
            </JournalField>
          ) : (
            <JournalField label="Unit">
              <select name="unit" className={fieldInputClass} required defaultValue={reading?.unit ?? ''}>
                <option value="" disabled>Select a unit</option>
                <option value="mg/dL">mg/dL</option>
                <option value="mmol/L">mmol/L</option>
              </select>
            </JournalField>
          )}
          {isPressure && (
            <JournalField label="Pulse (bpm, optional)">
              <input name="pulse" type="number" min="1" max="999" step="1"
                defaultValue={reading?.pulse ?? ''} className={fieldInputClass} />
            </JournalField>
          )}
          <JournalField label={isPressure ? 'Context (optional)' : 'Glucose context'}>
            <select value={context} required={!isPressure} className={fieldInputClass}
              onChange={event => setContext(event.target.value)}>
              <option value="">Select context</option>
              {Object.entries(CONTEXTS[metric]).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </JournalField>
          {context === 'post_meal' && (
            <JournalField label="Minutes after meal">
              <input name="minutes_after_meal" type="number" min="1" max="1440" step="1" required
                defaultValue={reading?.minutes_after_meal ?? ''} className={fieldInputClass} />
            </JournalField>
          )}
        </div>
        <JournalTimeField label="Measured at" time={time} />
        <JournalField label="Notes (optional)">
          <textarea name="notes" rows={2} maxLength={1000} defaultValue={reading?.notes ?? ''} className={fieldInputClass} />
        </JournalField>
        <p className="text-sm text-slate-600">Check the values, unit and time against your reading before saving.</p>
        <div className="flex flex-wrap gap-2">
          <button type="submit" className={primaryButtonClass}>
            {saving ? 'Saving…' : reading ? 'Save correction' : 'Save reading'}
          </button>
          {reading && <button type="button" className={secondaryButtonClass} onClick={cancel}>Cancel correction</button>}
        </div>
      </fieldset>
    </form>
  );
}

function ReadingItem({reading, correct, voided}: {
  reading: HealthObservationRow;
  correct: () => void;
  voided: (notice: string) => void;
}) {
  const isPressure = reading.metric_code === 'blood_pressure';
  const date = formatJournalTime(reading.measured_at, reading.measured_timezone);
  const context = Object.entries(CONTEXTS[reading.metric_code])
    .find(([key]) => key === reading.measurement_context)?.[1];
  const Icon = isPressure ? Activity : Droplet;
  const [confirming, setConfirming] = useState(false);
  const [voidError, setVoidError] = useState('');
  const [saving, setSaving] = useState(false);
  const saveLock = useRef(false);

  async function voidReading(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saveLock.current) return;
    const reason = String(new FormData(event.currentTarget).get('reason') ?? '').trim();
    if (!reason) {
      setVoidError('Enter a reason for voiding this reading.');
      return;
    }
    saveLock.current = true;
    setSaving(true);
    setVoidError('');
    try {
      const {error} = await supabase.from('health_observation_transitions').insert({
        observation_id: reading.id, void_reason: reason,
      });
      if (!error) voided('Reading voided. The original is kept in your record.');
      else if (error.code === '23505') voided('This reading has already been corrected or voided. Your history was refreshed.');
      else setVoidError('The reading could not be voided. Try again.');
    } catch {
      setVoidError('The reading could not be voided. Try again.');
    } finally {
      saveLock.current = false;
      setSaving(false);
    }
  }

  return (
    <li className="flex items-start gap-3 border-b border-slate-200 py-4 last:border-0">
      <Icon aria-hidden="true" className={`mt-1 h-5 w-5 shrink-0 ${isPressure ? 'text-[#305671]' : 'text-[#246a65]'}`} />
      <div className="min-w-0 flex-1">
        <p className="text-xs font-medium text-slate-600">{METRICS[reading.metric_code]}</p>
        <p className="mt-0.5 text-xl leading-tight font-semibold text-[#0f233a] tabular-nums">
          {reading.value}{isPressure && ` / ${reading.diastolic}`} <span className="text-sm font-medium">{reading.unit}</span>
        </p>
        <p className="mt-1 text-sm text-slate-600"><time dateTime={reading.measured_at}>{date}</time> · {reading.measured_timezone}</p>
        <p className="text-sm text-slate-600">
          {context}{reading.minutes_after_meal && ` · ${reading.minutes_after_meal} min`}
          {reading.pulse && ` · Pulse ${reading.pulse} bpm`}{reading.replaces_id && ' · Corrected'}
        </p>
        {reading.notes && <p className="mt-1 text-sm break-words whitespace-pre-wrap text-slate-700">{reading.notes}</p>}
        {confirming ? (
          <form onSubmit={voidReading} className="mt-3 rounded-xl border border-slate-200 p-3">
            <fieldset disabled={saving} className="space-y-3">
              <p className="text-sm text-slate-600">Voiding removes this reading from your current history and keeps the original in your record.</p>
              {voidError && <Banner tone="error">{voidError}</Banner>}
              <JournalField label="Reason for voiding">
                <textarea name="reason" autoFocus required maxLength={500} rows={2} className={fieldInputClass} />
              </JournalField>
              <div className="flex flex-wrap gap-2">
                <button type="submit" className={primaryButtonClass}>{saving ? 'Voiding…' : 'Confirm void'}</button>
                <button type="button" className={secondaryButtonClass} onClick={() => { setConfirming(false); setVoidError(''); }}>Cancel</button>
              </div>
            </fieldset>
          </form>
        ) : (
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-2 text-sm font-medium text-[#305671]">
            <button type="button" className="underline underline-offset-4" onClick={correct}
              aria-label={`Correct ${METRICS[reading.metric_code].toLowerCase()} reading from ${date}`}>Correct reading</button>
            <button type="button" className="underline underline-offset-4" onClick={() => setConfirming(true)}
              aria-label={`Void ${METRICS[reading.metric_code].toLowerCase()} reading from ${date}`}>Void reading</button>
          </div>
        )}
      </div>
    </li>
  );
}

function PatientHealthJournal() {
  const [rows, setRows] = useState<HealthObservationRow[]>([]);
  const [page, setPage] = useState(0);
  const [revision, setRevision] = useState(0);
  const [formVersion, setFormVersion] = useState(0);
  const [loading, setLoading] = useState(true);
  const [historyError, setHistoryError] = useState('');
  const [notice, setNotice] = useState('');
  const [editing, setEditing] = useState<HealthObservationRow | null>(null);
  const formPanel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const request = new AbortController();
    setLoading(true);
    setHistoryError('');
    const from = page * PAGE_SIZE;
    async function loadHistory() {
      try {
        const {data, error} = await supabase.from('current_health_observations').select('*')
          .order('measured_at', {ascending: false}).order('id', {ascending: false})
          .range(from, from + PAGE_SIZE).abortSignal(request.signal);
        if (request.signal.aborted) return;
        if (error) {
          setHistoryError(error.code === 'PGRST205' || error.code === '42P01'
            ? 'Health logging is not available in this environment yet.'
            : 'Reading history could not be loaded.');
        } else {
          setRows(data);
        }
      } catch {
        if (!request.signal.aborted) setHistoryError('Reading history could not be loaded.');
      } finally {
        if (!request.signal.aborted) setLoading(false);
      }
    }
    void loadHistory();
    return () => request.abort();
  }, [page, revision]);

  return (
    <DashboardLayout title="Health journal" description="Track your readings, symptoms and medication doses over time.">
      <Link to="/patient" className="mb-5 inline-flex items-center gap-2 text-sm font-medium text-[#305671] hover:underline">
        <ArrowLeft aria-hidden="true" className="h-4 w-4" /> Back to dashboard
      </Link>
      {notice && <Banner tone="success">{notice}</Banner>}
      <JournalAssistant />
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <div ref={formPanel} tabIndex={-1}>
          <Card title={editing ? 'Correct a reading' : 'Log a reading'}>
            <React.Fragment key={editing?.id ?? formVersion}>
              <ReadingForm reading={editing} cancel={() => setEditing(null)} saved={() => {
                setNotice(editing ? 'Correction saved. The original reading is kept in your record.' : 'Reading saved.');
                setEditing(null);
                setPage(0);
                setFormVersion(value => value + 1);
                setRevision(value => value + 1);
              }} />
            </React.Fragment>
          </Card>
        </div>
        <Card title="Reading history">
          {loading ? <CardSkeleton /> : historyError ? (
            <>
              <Banner tone="error">{historyError}</Banner>
              <button type="button" className={secondaryButtonClass} onClick={() => setRevision(value => value + 1)}>Reload history</button>
            </>
          ) : (
            <>
              {rows.length === 0 && <p className="text-sm text-slate-600">{page === 0 ? 'Save a reading to start your history.' : 'There are no more readings.'}</p>}
              <ol>{rows.slice(0, PAGE_SIZE).map(reading => (
                <React.Fragment key={reading.id}>
                  <ReadingItem reading={reading} correct={() => {
                    setNotice('');
                    setEditing(reading);
                    formPanel.current?.focus();
                  }} voided={message => {
                    setNotice(message);
                    setRows(previous => previous.filter(row => row.id !== reading.id));
                    if (editing?.id === reading.id) setEditing(null);
                    setRevision(value => value + 1);
                  }} />
                </React.Fragment>
              ))}</ol>
              {(page > 0 || rows.length > PAGE_SIZE) && (
                <nav aria-label="Reading history pages" className="flex flex-wrap gap-2 pt-3">
                  {page > 0 && <button type="button" className={secondaryButtonClass} onClick={() => setPage(page - 1)}>Newer readings</button>}
                  {rows.length > PAGE_SIZE && <button type="button" className={secondaryButtonClass} onClick={() => setPage(page + 1)}>Older readings</button>}
                </nav>
              )}
            </>
          )}
        </Card>
      </div>
      <div className="mt-5"><HealthTrends refresh={revision} /></div>
      <div className="mt-5"><PatientConditions /></div>
      <div className="mt-5 grid items-start gap-5 lg:grid-cols-2">
        <HealthEventJournal kind="symptom" onSaved={() => setRevision(value => value + 1)} />
        <HealthEventJournal kind="medication" onSaved={() => setRevision(value => value + 1)} />
      </div>
    </DashboardLayout>
  );
}

export default function PatientHealthPage() {
  const {user} = useAuth();
  return <React.Fragment key={user?.id}><PatientHealthJournal /></React.Fragment>;
}
