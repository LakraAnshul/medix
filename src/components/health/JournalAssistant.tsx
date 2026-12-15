import React, {useEffect, useRef, useState} from 'react';
import {Link, useLocation} from 'react-router-dom';
import {localDateTime} from '../../lib/observationTime';
import {supabase} from '../../lib/supabase';
import {Banner, Card, fieldInputClass, primaryButtonClass, secondaryButtonClass} from '../../pages/DashboardLayout';
import {JournalField} from './JournalFields';

type Comparison = {
  kind: 'glucose' | 'pressure'; label: string; unit: string; before_days: number; after_days: number;
  before_mean: number | null; after_mean: number | null; change: number | null;
  after_min: number | null; after_max: number | null;
};
type Result = {
  report: {from: string; through: string; recent_from: string; previous_from: string; minimum_days: number;
    summary: {from: string; through: string; days: number; takeaway: string; trend: string; target: string; follow_up: string; tests: string; next_steps: string};
    readings: number; glucose_readings: number; pressure_readings: number; symptoms: number;
    medication: {taken: number; missed: number; unsure: number}; weekly: Comparison[]; medicine: Comparison[] | null;
    source?: 'presentation'; suggested_change_date?: string; change_date: string | null; latest: {measured_at: string; kind: string; value: number; unit: string;
      diastolic: number | null; context: string; minutes_after_meal: number | null}[]};
  answer: {method: 'standard' | 'ai'; provider: string | null; highlight: Comparison | null; guidance: string};
};
type Focus = 'overview' | 'glucose' | 'pressure' | 'medication' | 'tests' | 'doctor' | 'logs';
type Source = 'journal' | 'presentation';
const prompts: [Focus, string][] = [
  ['glucose', 'Is my glucose rising?'], ['medication', 'What changed after my medicine change?'],
  ['doctor', 'Should I contact a doctor?'], ['tests', 'What tests could I discuss?'],
];

function questionFocus(question: string): Focus | null {
  if (/emergency|urgent|trouble breathing|fruity|keep fluids down/.test(question)) return 'doctor';
  if (/medic|medicine|dose|treatment|prescri|tablet|insulin/.test(question)) return 'medication';
  if (/test|check.?up|a1c|screen|lab/.test(question)) return 'tests';
  if (/glucose|sugar|spik/.test(question)) return 'glucose';
  if (/pressure|\bbp\b/.test(question)) return 'pressure';
  if (/doctor|consult|serious|concern|worr/.test(question)) return 'doctor';
  if (/symptom|journal|log/.test(question)) return 'logs';
  if (/health|overview|report|summary/.test(question)) return 'overview';
  return null;
}

function signedChange(value: number) {
  return new Intl.NumberFormat(undefined, {signDisplay: 'exceptZero', maximumFractionDigits: 1}).format(value);
}

function ComparisonTable({rows, medication = false}: {rows: Comparison[]; medication?: boolean}) {
  if (!rows.length) return <p className="text-sm text-slate-600">No recorded measurements in these comparison windows.</p>;
  return <div className="max-h-72 overflow-auto rounded-xl border border-slate-200">
    <table className="w-full min-w-[24rem] text-left text-sm tabular-nums">
      <thead className="sticky top-0 bg-slate-100"><tr>
        <th scope="col" className="p-2">Reading</th><th scope="col" className="p-2">{medication ? 'Before' : 'Prior week'}</th>
        <th scope="col" className="p-2">{medication ? 'After' : 'Recent week'}</th><th scope="col" className="p-2">Change</th>
      </tr></thead>
      <tbody>{rows.map(row => <tr key={row.label} className="border-t border-slate-200">
        <th scope="row" className="p-2 font-medium">{row.label}<span className="block text-xs text-slate-600">{row.unit}</span></th>
        <td className="p-2">{row.before_mean ?? '—'} <span className="block text-xs text-slate-600">{row.before_days}/7 days</span></td>
        <td className="p-2">{row.after_mean ?? '—'} <span className="block text-xs text-slate-600">{row.after_days}/7 days</span></td>
        <td className="p-2">{row.change === null ? 'Insufficient data' : signedChange(row.change)}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export default function JournalAssistant() {
  const {hash, search} = useLocation();
  const [open, setOpen] = useState(hash === '#journal-assistant');
  const [source, setSource] = useState<Source>(new URLSearchParams(search).get('mode') === 'presentation' ? 'presentation' : 'journal');
  const [useAi, setUseAi] = useState(false);
  const [allHistory, setAllHistory] = useState(false);
  const [reportDays, setReportDays] = useState(14);
  const [fastingLow, setFastingLow] = useState('');
  const [fastingHigh, setFastingHigh] = useState('');
  const [changeDate, setChangeDate] = useState('');
  const [question, setQuestion] = useState('');
  const [report, setReport] = useState<Result['report'] | null>(null);
  const [comparisonAnswer, setComparisonAnswer] = useState<Result['answer'] | null>(null);
  const [messages, setMessages] = useState<{question: string; answer: Result['answer']}[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  useEffect(() => {
    if (hash === '#journal-assistant') {
      setOpen(true);
      document.getElementById('journal-assistant')?.scrollIntoView();
    }
  }, [hash]);

  function switchSource(next: Source) {
    setSource(next);
    setReport(null);
    setComparisonAnswer(null);
    setFastingLow('');
    setFastingHigh('');
    setMessages([]);
    setChangeDate('');
    setQuestion('');
    setError('');
  }

  async function ask(focus: Focus, label: string, date = changeDate, dataSource = source) {
    if (pending.current) return;
    if (Boolean(fastingLow) !== Boolean(fastingHigh) || (fastingLow && fastingHigh && Number(fastingLow) >= Number(fastingHigh))) {
      setError('Enter both fasting target limits, with the lower value first.');
      return;
    }
    const request = new AbortController();
    pending.current = request;
    setBusy(true);
    setError('');
    try {
      const {data} = await supabase.auth.getSession();
      const token = data.session?.access_token;
      if (!token) throw new Error('Sign in again to read your journal.');
      const response = await fetch('/api/health/journal-report', {
        method: 'POST', signal: request.signal, headers: {'Content-Type': 'application/json', Authorization: `Bearer ${token}`},
        body: JSON.stringify({time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone, focus, use_ai: useAi && focus !== 'overview', all_history: allHistory, source: dataSource,
          change_date: date || null, report_days: reportDays,
          fasting_low: fastingLow ? Number(fastingLow) : null, fasting_high: fastingHigh ? Number(fastingHigh) : null}),
      });
      if (response.status === 422) throw new Error('Check the fasting target values and make sure any medication-change date is within the available history.');
      if (response.status === 429) throw new Error('Too many requests. Wait a moment and try again.');
      if (response.status === 404) throw new Error('Presentation readings are available on the seeded patient account.');
      if (!response.ok) throw new Error(allHistory ? 'Full history could not be loaded. Try the last 90 days.' : 'Your journal could not be analyzed. Try again shortly.');
      const result: Result = await response.json();
      if (request.signal.aborted) return;
      setReport(result.report);
      setComparisonAnswer(focus === 'medication' ? result.answer : null);
      if (focus !== 'overview' && (focus !== 'medication' || !result.report.medicine)) {
        setMessages(history => [...history.slice(-9).filter(entry => entry.question !== label), {question: label, answer: result.answer}]);
      }
    } catch (caught) {
      if (!request.signal.aborted) setError(caught instanceof Error ? caught.message : 'Your journal could not be analyzed.');
    } finally {
      pending.current = null;
      if (!request.signal.aborted) setBusy(false);
    }
  }

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = question.trim();
    const focus = questionFocus(text.toLowerCase());
    if (!focus) {
      setError('Ask about glucose, blood pressure, a medication change, symptoms, a doctor visit or tests.');
      return;
    }
    const date = focus === 'medication' ? text.match(/\b\d{4}-\d{2}-\d{2}\b/)?.[0] : undefined;
    if (date) setChangeDate(date);
    setQuestion('');
    void ask(focus, text, date ?? changeDate);
  }

  return <section id="journal-assistant" className="mb-5 scroll-mt-4">
    <Card title="Journal report and chat" aside={<button type="button" className={secondaryButtonClass}
      aria-expanded={open} aria-controls="journal-assistant-panel" onClick={() => setOpen(value => !value)}>
      {open ? 'Hide assistant' : 'Open assistant'}
    </button>}>
      <p className="text-sm text-slate-600">Review your recent or full journal, compare glucose before and after a medication change, and ask follow-up questions.</p>
      <div id="journal-assistant-panel" hidden={!open} className="mt-4 space-y-4">
        <JournalField label="Report source">
          <select className={fieldInputClass} value={source} disabled={busy} onChange={event => switchSource(event.target.value === 'presentation' ? 'presentation' : 'journal')}>
            <option value="journal">My real journal</option><option value="presentation">90-day presentation sample</option>
          </select>
        </JournalField>
        {source === 'presentation' && <p className="rounded-xl border border-[#cfe0e8] bg-[#ebf6fb] p-3 text-sm text-[#0f233a]">
          <strong>Synthetic presentation data.</strong> The report and chat use the sample readings in this mode.
        </p>}
        <p className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-slate-800">
          For current symptoms such as trouble breathing, fruity-smelling breath, or vomiting that prevents keeping fluids down, seek emergency care promptly.
          {' '}<a className="underline" href="https://www.cdc.gov/diabetes/about/diabetic-ketoacidosis.html" target="_blank" rel="noreferrer">CDC emergency guidance</a>
        </p>
        <div className="grid items-start gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <JournalField label="Summary date range">
            <select className={fieldInputClass} value={reportDays} onChange={event => setReportDays(Number(event.target.value))}>
              {[7, 14, 30, 90].map(days => <option key={days} value={days}>Last {days} completed days</option>)}
            </select>
          </JournalField>
          <JournalField label="Medication change date (optional)">
            <input className={fieldInputClass} type="date" value={changeDate} max={localDateTime(new Date()).slice(0, 10)}
              onChange={event => setChangeDate(event.target.value)} />
          </JournalField>
          <label className="flex items-start gap-2 pt-2 text-sm text-slate-700">
            <input type="checkbox" className="mt-1" checked={useAi} onChange={event => setUseAi(event.target.checked)} />
            <span><strong>Use AI to highlight evidence in follow-ups</strong><br />Shares selected numeric summaries with Groq or Gemini. Your chat text, dates, names and journal notes stay out of the provider request.</span>
          </label>
        </div>
        <details className="rounded-xl border border-slate-200 p-3">
          <summary className="cursor-pointer text-sm font-semibold">Fasting target and history options</summary>
          <p className="my-2 text-sm text-slate-600">Enter the fasting glucose range your care team gave you, in mg/dL.</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <JournalField label="Lower fasting target"><input className={fieldInputClass} type="number" min={1} max={999}
              value={fastingLow} onChange={event => setFastingLow(event.target.value)} /></JournalField>
            <JournalField label="Upper fasting target"><input className={fieldInputClass} type="number" min={1} max={999}
              value={fastingHigh} onChange={event => setFastingHigh(event.target.value)} /></JournalField>
          </div>
          {source === 'journal' && <label className="mt-3 flex items-center gap-2 text-sm">
            <input type="checkbox" checked={allHistory} onChange={event => setAllHistory(event.target.checked)} />
            Include older journal entries in supporting details
          </label>}
        </details>
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={() => void ask(changeDate ? 'medication' : 'overview', changeDate ? 'Compare before and after my medication change' : 'Review my recent health journal')} className={primaryButtonClass}>
            {busy ? 'Analyzing readings…' : changeDate ? 'Compare medication periods' : source === 'presentation' ? 'Generate presentation report' : 'Generate journal report'}
          </button>
          <Link to="/doctors" className={secondaryButtonClass}>Find a doctor</Link>
        </div>
        {error && <Banner tone="error">{error}</Banner>}
        {report && <section className="space-y-3" aria-label="Findings from your journal">
          <article className="space-y-4 rounded-3xl border border-[#cfe0e8] bg-[#f1f8fa] p-4 text-sm leading-relaxed text-slate-800 sm:p-6" aria-live="polite">
            <header>
              <h3 className="font-serif-display text-2xl text-[#0f233a]">Your health summary</h3>
              <p className="mt-1 text-slate-600">{report.summary.days} days · {report.summary.from} to {report.summary.through}{report.source === 'presentation' && ' · Synthetic presentation'}</p>
            </header>
            <p className="rounded-xl border border-[#cfe0e8] bg-white p-4 text-base leading-relaxed text-[#0f233a]">{report.summary.takeaway}</p>
            <div><h4 className="font-semibold">Is my glucose going up or down?</h4><p>{report.summary.trend}</p></div>
            <div><h4 className="font-semibold">Are my readings on target?</h4><p>{report.summary.target}</p></div>
            <div><h4 className="font-semibold">Should I contact a doctor?</h4><p>{report.summary.follow_up}</p></div>
            <div><h4 className="font-semibold">Should I get a test?</h4><p>{report.summary.tests}</p></div>
            <div><h4 className="font-semibold">What should I do next?</h4><p>{report.summary.next_steps}</p></div>
            {comparisonAnswer && report.medicine && <div><h4 className="font-semibold">What changed after the medication date?</h4>
              {comparisonAnswer.highlight && <p>{comparisonAnswer.highlight.label} averaged {comparisonAnswer.highlight.before_mean} {comparisonAnswer.highlight.unit} before the change and {comparisonAnswer.highlight.after_mean} {comparisonAnswer.highlight.unit} afterward.</p>}
              <p>{comparisonAnswer.guidance}</p>
            </div>}
          </article>
          {report.readings === 0 && <div className="rounded-xl bg-slate-100 p-3 text-sm">
            <p>Your real journal has no readings in this window. Add a reading below to start your report.</p>
            <button type="button" disabled={busy} className="mt-2 font-semibold text-[#305671] underline" onClick={() => {
              switchSource('presentation');
              void ask('overview', 'Review the 90-day presentation sample', '', 'presentation');
            }}>Show the 90-day presentation sample</button>
          </div>}
          {report.suggested_change_date && !report.change_date && <button type="button" disabled={busy} className={secondaryButtonClass} onClick={() => {
            const sampleDate = report.suggested_change_date;
            setChangeDate(sampleDate);
            void ask('medication', `Compare around the sample medication change on ${sampleDate}`, sampleDate);
          }}>Compare a sample medication change · {report.suggested_change_date}</button>}
          <details className="space-y-3 rounded-xl border border-slate-200 p-3">
            <summary className="cursor-pointer text-sm font-semibold">See readings and how we calculated this</summary>
            <p className="text-sm"><strong>{report.from} to {report.through}</strong> · {report.glucose_readings} glucose and {report.pressure_readings} blood-pressure readings · {report.symptoms} symptom entries · {report.medication.taken} doses logged taken, {report.medication.missed} missed, {report.medication.unsure} unsure.</p>
          {report.latest.length > 0 && <details className="rounded-xl border border-slate-200 p-3">
            <summary className="cursor-pointer text-sm font-semibold">Latest readings, including today</summary>
            <ul className="mt-2 divide-y divide-slate-200 text-sm">{report.latest.map((row, index) => <li key={index} className="flex flex-wrap justify-between gap-x-3 py-2">
              <span>{row.kind === 'blood_pressure' ? 'Blood pressure' : 'Glucose'} · {row.context.replaceAll('_', ' ')}
                {row.minutes_after_meal && ` · ${row.minutes_after_meal} min`}</span>
              <strong>{row.value}{row.diastolic !== null && ` / ${row.diastolic}`} {row.unit}</strong>
              <time className="w-full text-xs text-slate-600" dateTime={row.measured_at}>{new Date(row.measured_at).toLocaleString()}</time>
            </li>)}</ul>
          </details>}
          <div><h4 className="mb-1 font-semibold">Weekly readings</h4><p className="mb-2 text-xs text-slate-600">Weeks start {report.previous_from} and {report.recent_from}. The comparison uses completed days. Change is shown with at least {report.minimum_days} days in each period.</p>
            <ComparisonTable rows={report.weekly} />
          </div>
          {report.medicine && <div><h4 className="mb-1 font-semibold">Around the medication change on {report.change_date}</h4>
            <p className="mb-2 text-xs text-slate-600">Seven days on either side. The change date and today are excluded. Other factors can affect the results.</p>
            <ComparisonTable rows={report.medicine} medication />
          </div>}
          </details>
        </section>}
        <section className="space-y-3 border-t border-slate-200 pt-4" aria-labelledby="journal-chat-title">
          <h4 id="journal-chat-title" className="font-semibold">Ask about your report</h4>
          <div className="flex flex-wrap gap-2">{prompts.map(([focus, label]) => <button key={focus} type="button" disabled={busy}
            className="rounded-full border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-100" onClick={() => void ask(focus, label)}>{label}</button>)}</div>
          <div className="space-y-2" aria-live="polite">{messages.map(({question, answer}, index) => <article key={index} className="rounded-xl bg-slate-50 p-3 text-sm">
            <p className="font-semibold">{question}</p>
            {answer.highlight && <p className="mt-2">{answer.highlight.label} averaged <strong>{answer.highlight.after_mean} {answer.highlight.unit}</strong> vs {answer.highlight.before_mean} {answer.highlight.unit} earlier ({signedChange(answer.highlight.change)}). Recent daily averages ranged from {answer.highlight.after_min} to {answer.highlight.after_max} {answer.highlight.unit}.</p>}
            <p className="mt-2 text-slate-700">{answer.guidance}</p>
            {answer.method === 'ai' && <p className="mt-1 text-xs text-slate-600">Evidence highlighted with {answer.provider === 'groq' ? 'Groq' : 'Gemini'}</p>}
          </article>)}</div>
          <form onSubmit={submit} className="flex items-end gap-2">
            <div className="min-w-0 flex-1"><JournalField label="Your question">
              <input className={fieldInputClass} value={question} required maxLength={300} onChange={event => setQuestion(event.target.value)} placeholder="My medicine changed on YYYY-MM-DD" />
            </JournalField></div>
            <button type="submit" disabled={busy} className={secondaryButtonClass}>Ask</button>
          </form>
          <a className="text-xs font-medium underline" href="https://www.cdc.gov/diabetes/diabetes-testing/prediabetes-a1c-test.html" target="_blank" rel="noreferrer">CDC guidance on HbA1c testing</a>
        </section>
      </div>
    </Card>
  </section>;
}
