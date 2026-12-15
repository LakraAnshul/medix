import React, {useEffect, useRef, useState} from 'react';
import type {
  AdherenceStatus, HealthJournalEventInsert, HealthJournalEventRow, HealthJournalKind, SymptomSeverity,
} from '../../lib/database.types';
import {supabase} from '../../lib/supabase';
import {Banner, Card, CardSkeleton, fieldInputClass, primaryButtonClass, secondaryButtonClass} from '../../pages/DashboardLayout';
import {formatJournalTime, JournalField, JournalTimeField, useJournalTime} from './JournalFields';

const SEVERITY: Record<SymptomSeverity, string> = {mild: 'Mild', moderate: 'Moderate', severe: 'Severe'};
const ADHERENCE: Record<AdherenceStatus, string> = {taken: 'Taken', missed: 'Missed', unsure: 'Not sure'};
const PAGE_SIZE = 10;

export default function HealthEventJournal({kind, onSaved}: {kind: HealthJournalKind; onSaved: () => void}) {
  const symptom = kind === 'symptom';
  const [rows, setRows] = useState<HealthJournalEventRow[]>([]);
  const [page, setPage] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [notice, setNotice] = useState('');
  const saveLock = useRef(false);
  const pending = useRef<{payload: string; id: string} | null>(null);
  const time = useJournalTime();

  useEffect(() => {
    const request = new AbortController();
    setLoading(true);
    setLoadError('');
    const from = page * PAGE_SIZE;
    async function load() {
      try {
        const {data, error} = await supabase.from('health_journal_events').select('*').eq('kind', kind)
          .order('occurred_at', {ascending: false}).order('id', {ascending: false})
          .range(from, from + PAGE_SIZE).abortSignal(request.signal);
        if (request.signal.aborted) return;
        if (error) {
          setLoadError(error.code === 'PGRST205' || error.code === '42P01'
            ? 'This log is not available in this environment yet.'
            : 'The entries could not be loaded.');
        } else {
          setRows(data);
        }
      } catch {
        if (!request.signal.aborted) setLoadError('The entries could not be loaded.');
      } finally {
        if (!request.signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => request.abort();
  }, [kind, page, revision]);

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saveLock.current) return;
    setSaveError('');
    setNotice('');
    if (!time.timestamp || Date.parse(time.timestamp) > Date.now()) {
      setSaveError('Choose a valid time in the past or present.');
      return;
    }

    const form = event.currentTarget;
    const fields = new FormData(form);
    const name = String(fields.get('name') ?? '').trim();
    if (!name) {
      setSaveError(symptom ? 'Enter a symptom.' : 'Enter a medication name.');
      return;
    }

    const common = {
      name, occurred_at: time.timestamp, time_zone: time.timeZone,
      notes: String(fields.get('notes') ?? '').trim() || null,
    };
    const entry: HealthJournalEventInsert = symptom
      ? {...common, kind, severity: (fields.get('severity') || null) as SymptomSeverity | null}
      : {...common, kind, adherence_status: fields.get('adherence_status') as AdherenceStatus,
        reported_dose: String(fields.get('reported_dose') ?? '').trim() || null};

    saveLock.current = true;
    setSaving(true);
    try {
      // A retry of the same submission reuses its ID after an uncertain response.
      const payload = JSON.stringify(entry);
      if (pending.current?.payload !== payload && crypto.randomUUID) {
        pending.current = {payload, id: crypto.randomUUID()};
      }
      const events = supabase.from('health_journal_events');
      const {error} = await (pending.current?.payload === payload
        ? events.upsert({...entry, id: pending.current.id}, {onConflict: 'patient_id,id', ignoreDuplicates: true})
        : events.insert(entry));
      if (error) {
        setSaveError(error.code === '23514' || error.code === '22023'
          ? 'Check the entry details and time, then try again.'
          : 'The entry could not be saved. Try again.');
        return;
      }
      pending.current = null;
      form.reset();
      setNotice(symptom ? 'Symptom logged.' : 'Medication dose logged.');
      setPage(0);
      setRevision(value => value + 1);
      onSaved();
    } catch {
      setSaveError('The entry could not be saved. Try again.');
    } finally {
      saveLock.current = false;
      setSaving(false);
    }
  }

  return (
    <Card title={symptom ? 'Symptoms' : 'Medication adherence'}>
      {notice && <Banner tone="success">{notice}</Banner>}
      {saveError && <Banner tone="error">{saveError}</Banner>}
      <form onSubmit={save}>
        <fieldset disabled={saving} className="space-y-4">
          <JournalField label={symptom ? 'Symptom' : 'Medication name'}>
            <input name="name" required maxLength={160} className={fieldInputClass} />
          </JournalField>
          {symptom ? (
            <JournalField label="Severity (optional)">
              <select name="severity" defaultValue="" className={fieldInputClass}>
                <option value="">Choose severity</option>
                {Object.entries(SEVERITY).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </JournalField>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <JournalField label="Dose status">
                <select name="adherence_status" required defaultValue="" className={fieldInputClass}>
                  <option value="" disabled>Choose status</option>
                  {Object.entries(ADHERENCE).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </JournalField>
              <JournalField label="Dose amount (optional)">
                <input name="reported_dose" maxLength={120} className={fieldInputClass} />
              </JournalField>
            </div>
          )}
          <JournalTimeField label={symptom ? 'When you felt it' : 'Dose time'} time={time} />
          <JournalField label="Notes (optional)">
            <textarea name="notes" rows={2} maxLength={1000} className={fieldInputClass} />
          </JournalField>
          <button type="submit" className={primaryButtonClass}>
            {saving ? 'Saving…' : symptom ? 'Log symptom' : 'Log medication dose'}
          </button>
        </fieldset>
      </form>
      <div className="mt-6 border-t border-slate-200 pt-4">
        <h3 className="mb-2 text-sm font-semibold text-[#0f233a]">{symptom ? 'Symptom history' : 'Medication history'}</h3>
        {loading ? <CardSkeleton rows={2} /> : loadError ? (
          <>
            <Banner tone="error">{loadError}</Banner>
            <button type="button" className={secondaryButtonClass} onClick={() => setRevision(value => value + 1)}>Reload entries</button>
          </>
        ) : (
          <>
            {rows.length === 0 && <p className="text-sm text-slate-600">{page === 0 ? 'No entries yet.' : 'There are no more entries.'}</p>}
            <ol className="divide-y divide-slate-200">
              {rows.slice(0, PAGE_SIZE).map(row => (
                <li key={row.id} className="py-3 text-sm">
                  <p className="break-words font-medium text-[#0f233a]">{row.name}</p>
                  <p className="text-slate-600">
                    <time dateTime={row.occurred_at}>{formatJournalTime(row.occurred_at, row.time_zone)}</time> · {row.time_zone}
                  </p>
                  {row.severity && <p className="text-slate-600">{SEVERITY[row.severity]}</p>}
                  {row.adherence_status && (
                    <p className="break-words text-slate-600">{ADHERENCE[row.adherence_status]}{row.reported_dose && ` · ${row.reported_dose}`}</p>
                  )}
                  {row.notes && <p className="mt-1 whitespace-pre-wrap break-words text-slate-700">{row.notes}</p>}
                </li>
              ))}
            </ol>
            {(page > 0 || rows.length > PAGE_SIZE) && (
              <nav aria-label={symptom ? 'Symptom history pages' : 'Medication history pages'} className="mt-3 flex flex-wrap gap-2">
                {page > 0 && <button type="button" className={secondaryButtonClass} onClick={() => setPage(page - 1)}>Newer entries</button>}
                {rows.length > PAGE_SIZE && <button type="button" className={secondaryButtonClass} onClick={() => setPage(page + 1)}>Older entries</button>}
              </nav>
            )}
          </>
        )}
      </div>
    </Card>
  );
}
