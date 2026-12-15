import React, {useEffect, useRef, useState} from 'react';
import type {PatientConditionCode, PatientConditionDetails, PatientConditionRow} from '../../lib/database.types';
import {localDateTime} from '../../lib/observationTime';
import {supabase} from '../../lib/supabase';
import {Banner, Card, CardSkeleton, fieldInputClass, primaryButtonClass, secondaryButtonClass} from '../../pages/DashboardLayout';
import {JournalField} from './JournalFields';

const CONDITIONS: Record<PatientConditionCode, {label: string; measurement: string}> = {
  hypertension: {label: 'Hypertension', measurement: 'Blood pressure'},
  diabetes: {label: 'Diabetes', measurement: 'Blood glucose'},
};

function ConditionForm({code, condition, onSaved}: {
  code: PatientConditionCode;
  condition: PatientConditionRow | undefined;
  onSaved: (row: PatientConditionRow) => void;
}) {
  const {label, measurement} = CONDITIONS[code];
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{tone: 'success' | 'error'; message: string} | null>(null);
  const saveLock = useRef(false);

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saveLock.current) return;
    const data = new FormData(event.currentTarget);
    const details: PatientConditionDetails = {
      tracking_active: !condition || data.has('tracking_active'),
      onset_date: String(data.get('onset_date') ?? '') || null,
      notes: String(data.get('notes') ?? '').trim() || null,
    };
    if (condition && details.tracking_active === condition.tracking_active
      && details.onset_date === condition.onset_date && details.notes === condition.notes) {
      setFeedback({tone: 'success', message: 'Tracking details are already saved.'});
      return;
    }

    saveLock.current = true;
    setSaving(true);
    setFeedback(null);
    try {
      const table = supabase.from('patient_conditions');
      const result = condition
        ? await table.update(details).eq('id', condition.id).eq('updated_at', condition.updated_at).select('*').maybeSingle()
        : await table.insert({...details, condition_code: code}).select('*').maybeSingle();
      if (!result.error && result.data) {
        onSaved(result.data);
        setFeedback({tone: 'success', message: 'Tracking details saved.'});
      } else if (result.error?.code === '23505' || !result.error) {
        setFeedback({tone: 'error', message: 'Tracking details changed. Reload the page before editing them again.'});
      } else if (result.error.code === '22023' || result.error.code === '23514') {
        setFeedback({tone: 'error', message: 'Check the onset date and notes, then try again.'});
      } else {
        setFeedback({tone: 'error', message: 'Tracking details could not be saved. Try again.'});
      }
    } catch {
      setFeedback({tone: 'error', message: 'Tracking details could not be saved. Try again.'});
    } finally {
      saveLock.current = false;
      setSaving(false);
    }
  }

  return (
    <form onSubmit={save} aria-label={`${label} tracking`} className="rounded-2xl border border-slate-200 p-4">
      <fieldset disabled={saving} className="space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
          <div>
            <h3 className="font-medium text-[#0f233a]">{label}</h3>
            <p className="text-sm text-slate-600">{measurement}</p>
          </div>
          <span className="text-sm text-slate-600">{!condition ? 'Not tracked' : condition.tracking_active ? 'Tracking' : 'Paused'}</span>
        </div>
        {feedback && <Banner tone={feedback.tone}>{feedback.message}</Banner>}
        {condition && (
          <label className="flex items-center gap-2 text-sm text-[#0f233a]">
            <input type="checkbox" name="tracking_active" defaultChecked={condition.tracking_active} />
            Track {label.toLowerCase()}
          </label>
        )}
        <JournalField label="Onset date (optional)">
          <input name="onset_date" type="date" max={localDateTime(new Date()).slice(0, 10)}
            defaultValue={condition?.onset_date ?? ''} className={fieldInputClass} />
        </JournalField>
        <JournalField label="Notes (optional)">
          <textarea name="notes" rows={2} maxLength={1000} defaultValue={condition?.notes ?? ''} className={fieldInputClass} />
        </JournalField>
        <button type="submit" className={primaryButtonClass}>
          {saving ? 'Saving…' : condition ? 'Save tracking details' : 'Start tracking'}
        </button>
      </fieldset>
    </form>
  );
}

export default function PatientConditions() {
  const [conditions, setConditions] = useState<PatientConditionRow[] | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const request = new AbortController();
    setError('');
    async function load() {
      try {
        const {data, error} = await supabase.from('patient_conditions').select('*').abortSignal(request.signal);
        if (request.signal.aborted) return;
        if (!error) setConditions(data);
        else setError(error.code === 'PGRST205' || error.code === '42P01'
          ? 'Condition tracking is not available in this environment yet.' : 'Tracking details could not be loaded.');
      } catch {
        if (!request.signal.aborted) setError('Tracking details could not be loaded.');
      }
    }
    void load();
    return () => request.abort();
  }, [attempt]);

  return (
    <Card title="Conditions you track">
      <p className="mb-4 text-sm text-slate-600">Start or pause tracking in your journal. Your past entries stay in your history.</p>
      {error ? (
        <>
          <Banner tone="error">{error}</Banner>
          <button type="button" className={secondaryButtonClass} onClick={() => setAttempt(value => value + 1)}>Reload conditions</button>
        </>
      ) : conditions ? (
        <div className="grid gap-4 md:grid-cols-2">
          {(Object.keys(CONDITIONS) as PatientConditionCode[]).map(code => (
            <React.Fragment key={code}>
              <ConditionForm code={code} condition={conditions.find(row => row.condition_code === code)} onSaved={row => {
                setConditions(previous => [...(previous ?? []).filter(existing => existing.condition_code !== code), row]);
              }} />
            </React.Fragment>
          ))}
        </div>
      ) : <CardSkeleton rows={2} />}
    </Card>
  );
}
