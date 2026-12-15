import React, {useState} from 'react';
import {compareDemoWeeks, comparisonDays, displayAverage, displayChange, displayDemoDate, minimumMeasuredDays} from '../../lib/demoEvidence';
import type {PatientDashboardDemoDay} from '../../lib/database.types';
import {fieldInputClass, secondaryButtonClass} from '../../pages/DashboardLayout';
import {JournalField} from './JournalFields';

export function DemoComparisonTable({comparison}: {comparison: ReturnType<typeof compareDemoWeeks>}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-sm tabular-nums">
        <thead className="border-y border-[#d8e4e9] bg-[#eff6f8] text-[#305671]">
          <tr><th scope="col" className="px-2 py-2">Reading</th><th scope="col" className="px-2 py-2">Prior week</th>
            <th scope="col" className="px-2 py-2">Recent week</th><th scope="col" className="px-2 py-2">Change</th></tr>
        </thead>
        <tbody>
          {comparison.metrics.map(metric => <tr key={metric.key} className="border-b border-[#d8e4e9]">
            <th scope="row" className="px-2 py-2 font-medium">{metric.label} <span className="block text-xs font-normal text-slate-600">{metric.unit}</span></th>
            <td className="px-2 py-2">{displayAverage(metric.before)}</td><td className="px-2 py-2 font-semibold">{displayAverage(metric.after)}</td>
            <td className="px-2 py-2">{displayChange(metric.change)}</td>
          </tr>)}
        </tbody>
      </table>
    </div>
  );
}

export function comparisonWindow(from: string, to: string) {
  return `${displayDemoDate(from)} – ${displayDemoDate(to)}`;
}

export default function DemoWeeklyEvidence({days, endDay, onEndDay}: {
  days: PatientDashboardDemoDay[]; endDay: string; onEndDay: (day: string) => void;
}) {
  const [simulateGaps, setSimulateGaps] = useState(false);
  const [pickedDay, setPickedDay] = useState('');
  const original = compareDemoWeeks(days, endDay);
  const hidden = original.recent.entries.slice(0, 4).map(entry => entry.day);
  const comparison = simulateGaps ? compareDemoWeeks(days, endDay, hidden) : original;
  const selectedDay = pickedDay || endDay;
  const selected = [...comparison.earlier.entries, ...comparison.recent.entries].find(entry => entry.day === selectedDay);

  return (
    <section className="space-y-4 rounded-3xl border border-[#cfe0e8] bg-white p-3 sm:p-5" aria-labelledby="weekly-evidence-title">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 id="weekly-evidence-title" className="font-serif-display text-xl">Week-by-week evidence</h3>
          <p className="mt-1 max-w-lg text-sm text-slate-700">Compare daily averages from two adjacent seven-day windows. Select any date below to see the sample behind it.</p>
        </div>
        <JournalField label="Recent week ends">
          <select value={endDay} onChange={event => {onEndDay(event.target.value); setPickedDay('');}} className={fieldInputClass}>
            {days.slice(0, Math.max(1, days.length - 13)).map(day => <option key={day.demo_date} value={day.demo_date}>{displayDemoDate(day.demo_date)}</option>)}
          </select>
        </JournalField>
      </header>
      <div className="grid gap-3 sm:grid-cols-2">
        {([['Prior week', comparison.earlier], ['Recent week', comparison.recent]] as const).map(([label, window]) => (
          <section key={label} aria-label={label} className="rounded-2xl bg-[#eff6f8] p-3">
            <h4 className="font-semibold">{label} · {window.measured}/{comparisonDays} measured days</h4>
            <p className="mt-1 text-xs text-slate-700">{comparisonWindow(window.from, window.to)}</p>
            <ol className="mt-3 grid grid-cols-7 gap-1.5">
              {window.entries.map(entry => <li key={entry.day}>
                <button type="button" aria-pressed={selected?.day === entry.day}
                  aria-label={`${displayDemoDate(entry.day)}, ${entry.reading ? 'sample available' : 'missing sample'}`}
                  onClick={() => setPickedDay(entry.day)} className={`w-full rounded-lg border px-0.5 py-2 text-xs font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0f233a] ${
                    selected?.day === entry.day ? 'border-[#0f233a] bg-[#0f233a] text-white'
                      : entry.reading ? 'border-[#d0e7e2] bg-[#def3ed] text-[#14473c]' : 'border-dashed border-slate-500 bg-white text-slate-700'}`}>
                  {Number(entry.day.slice(-2))}
                </button>
              </li>)}
            </ol>
          </section>
        ))}
      </div>
      {selected && <section className="rounded-xl border border-[#cfe0e8] p-3 text-sm" aria-live="polite">
        <h4 className="font-semibold">Source sample · {displayDemoDate(selected.day)}</h4>
        {selected.reading ? <p className="mt-1 text-slate-700">BP {selected.reading.systolic}/{selected.reading.diastolic} mmHg · Fasting {selected.reading.fasting_glucose} mg/dL · Before meals {selected.reading.pre_meal_glucose} mg/dL · 2 hours after meals {selected.reading.post_meal_glucose} mg/dL · Random {selected.reading.random_glucose} mg/dL</p>
          : <p className="mt-1 text-slate-700">No sample contributes to the comparison on this date.</p>}
      </section>}
      <DemoComparisonTable comparison={comparison} />
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" aria-pressed={simulateGaps} onClick={() => setSimulateGaps(value => !value)} className={secondaryButtonClass}>
          {simulateGaps ? 'Restore sample days' : 'Simulate missing days'}
        </button>
        <p className="max-w-xl text-xs text-slate-700" role="status">
          {simulateGaps ? 'Simulation only. Four recent days are hidden in this view.' : 'Each measured day contributes equally.'}{' '}
          {comparison.comparable ? 'Changes are descriptive. Discuss their meaning with a clinician.' : `Change is withheld until each week has at least ${minimumMeasuredDays} measured days.`}
        </p>
      </div>
    </section>
  );
}
