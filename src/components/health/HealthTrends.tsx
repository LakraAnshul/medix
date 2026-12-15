import React, {useEffect, useState} from 'react';
import type {HealthObservationRow, PatientDashboardDemoDay} from '../../lib/database.types';
import {localDayEnd, localDayKey, localDayStart, readingSeries, readingsOnDay, recentLocalDays, summarizeReadings, type TrendReading, type TrendWindow} from '../../lib/healthTrends';
import {supabase} from '../../lib/supabase';
import {Banner, Card, CardSkeleton, fieldInputClass, secondaryButtonClass} from '../../pages/DashboardLayout';
import {formatJournalTime, JournalField} from './JournalFields';

type ReportReading = TrendReading & Pick<HealthObservationRow, 'unit' | 'measured_timezone'>;
const PAGE_SIZE = 500;
const MAX_READINGS = 5000;
const formatNumber = new Intl.NumberFormat(undefined, {maximumFractionDigits: 2});

function formatDay(day: string) {
  return localDayStart(day).toLocaleDateString(undefined, {month: 'short', day: 'numeric'});
}

async function loadReadings(now: Date, signal: AbortSignal): Promise<ReportReading[]> {
  const readings: ReportReading[] = [];
  const oldest = localDayStart(recentLocalDays(now, 30)[0]).toISOString();
  for (let offset = 0; offset <= MAX_READINGS; offset += PAGE_SIZE) {
    const {data, error} = await supabase.from('current_health_observations')
      .select('id,metric_code,measured_at,measured_timezone,unit,value,diastolic,glucose_mg_dl,measurement_context,minutes_after_meal')
      .gte('measured_at', oldest).lte('measured_at', now.toISOString())
      .order('measured_at', {ascending: true}).order('id', {ascending: true})
      .range(offset, offset + PAGE_SIZE - 1).abortSignal(signal);
    if (error) throw error;
    readings.push(...data);
    if (readings.length > MAX_READINGS) throw new Error('Reading limit exceeded');
    if (data.length < PAGE_SIZE) return readings;
  }
  return readings;
}

function DailyReport({day, now, readings, refresh, demo}: {
  day: string; now: Date; readings: ReportReading[]; refresh: number; demo?: PatientDashboardDemoDay[];
}) {
  const [counts, setCounts] = useState<{symptoms: number; doses: number} | null>(null);
  const [failed, setFailed] = useState(false);
  const selected = readingsOnDay(readings, day, now);

  useEffect(() => {
    if (demo) return;
    const request = new AbortController();
    setCounts(null);
    setFailed(false);
    async function loadCounts() {
      const start = localDayStart(day).toISOString();
      const end = localDayEnd(day).toISOString();
      const count = (kind: 'symptom' | 'medication') => supabase.from('health_journal_events')
        .select('id', {count: 'exact', head: true}).eq('kind', kind).gte('occurred_at', start)
        .lt('occurred_at', end).lte('occurred_at', now.toISOString()).abortSignal(request.signal);
      try {
        const [symptoms, doses] = await Promise.all([count('symptom'), count('medication')]);
        if (request.signal.aborted) return;
        if (symptoms.error || doses.error || symptoms.count === null || doses.count === null) setFailed(true);
        else setCounts({symptoms: symptoms.count, doses: doses.count});
      } catch {
        if (!request.signal.aborted) setFailed(true);
      }
    }
    void loadCounts();
    return () => request.abort();
  }, [day, now, refresh, demo]);

  const sampleDay = demo?.find(row => row.demo_date === day);
  const displayedCounts = demo
    ? {symptoms: sampleDay?.symptom_entries ?? 0, doses: sampleDay?.medication_entries ?? 0}
    : counts;

  return (
    <div className="space-y-3" aria-live="polite">
      <p className="text-sm text-slate-600">
        {selected.length} {selected.length === 1 ? 'reading' : 'readings'} {demo ? 'simulated' : 'recorded'}. {displayedCounts
          ? `${displayedCounts.symptoms} symptom and ${displayedCounts.doses} medication log entries.`
          : failed ? 'Symptom and medication totals are unavailable.' : 'Loading symptom and medication totals…'}
      </p>
      {selected.length === 0 ? <p className="text-sm text-slate-700">No blood pressure or glucose readings were logged for this date.</p> : (
        <ul className="max-h-64 divide-y divide-slate-200 overflow-y-auto" aria-label="Readings for the selected date">
          {selected.map(reading => {
            const pressure = reading.metric_code === 'blood_pressure';
            return (
              <li key={reading.id} className="flex flex-wrap justify-between gap-x-3 py-2 text-sm">
                <span>{readingSeries(reading).label}</span>
                <strong>{reading.value}{pressure && ` / ${reading.diastolic}`} {reading.unit}</strong>
                <time className="w-full text-slate-600" dateTime={reading.measured_at}>{formatJournalTime(reading.measured_at, reading.measured_timezone)}</time>
              </li>
            );
          })}
        </ul>
      )}
      <p className="text-xs text-slate-600">{demo ? 'Times and values are part of the synthetic dashboard preview.'
        : `Based on journal entries through ${now.toLocaleString()} in your current time zone.`}</p>
    </div>
  );
}

function demoReadings(days: PatientDashboardDemoDay[]) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const readings = days.flatMap(day => {
    const at = (time: string) => new Date(`${day.demo_date}T${time}:00`).toISOString();
    const common = {measured_timezone: zone, minutes_after_meal: null};
    const glucose = (context: string, time: string, value: number, minutes: number | null = null): ReportReading => ({
      ...common, id: `${day.demo_date}:${context}`, metric_code: 'blood_glucose', measured_at: at(time),
      unit: 'mg/dL', value, diastolic: null, glucose_mg_dl: value, measurement_context: context, minutes_after_meal: minutes,
    });
    const pressure: ReportReading = {
      ...common, id: `${day.demo_date}:pressure`, metric_code: 'blood_pressure', measured_at: at('07:30'),
      unit: 'mmHg', value: day.systolic, diastolic: day.diastolic, glucose_mg_dl: null, measurement_context: 'rested',
    };
    return [pressure, glucose('fasting', '07:00', day.fasting_glucose), glucose('pre_meal', '12:00', day.pre_meal_glucose),
      glucose('post_meal', '14:00', day.post_meal_glucose, 120), glucose('random', '17:30', day.random_glucose)];
  });
  return {now: new Date(`${days[0].demo_date}T23:59:59`), readings};
}

export default function HealthTrends({refresh, demo}: {refresh: number; demo?: PatientDashboardDemoDay[]}) {
  const [liveResult, setResult] = useState<{now: Date; readings: ReportReading[]} | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [windowDays, setWindowDays] = useState<TrendWindow>(demo ? 30 : 7);
  const [series, setSeries] = useState('pressure');
  const [reportDay, setReportDay] = useState('');

  useEffect(() => {
    if (demo) return;
    const request = new AbortController();
    const now = new Date();
    setError(false);
    setResult(null);
    void loadReadings(now, request.signal).then(readings => {
      if (!request.signal.aborted) setResult({now, readings});
    }).catch(() => {
      if (!request.signal.aborted) setError(true);
    });
    return () => request.abort();
  }, [refresh, attempt, demo]);

  const result = demo?.length ? demoReadings(demo) : liveResult;

  if (!result) return (
    <Card title="Trends and daily summary">
      {error ? <>
        <Banner tone="error">The trends could not be loaded. Your individual readings are available in Reading history.</Banner>
        <button type="button" className={secondaryButtonClass} onClick={() => setAttempt(value => value + 1)}>Reload trends</button>
      </> : <CardSkeleton rows={2} />}
    </Card>
  );

  const {now, readings} = result;
  const options = new Map([['pressure', {label: 'Blood pressure', unit: 'mmHg'}]]);
  for (const reading of readings) {
    const option = readingSeries(reading);
    options.set(option.key, option);
  }
  const selectedSeries = options.has(series) ? series : 'pressure';
  const unit = options.get(selectedSeries).unit;
  const days = recentLocalDays(now, windowDays);
  const totals = summarizeReadings(readings, days, selectedSeries, now);
  const reportDays = recentLocalDays(now, 30).reverse();
  const day = reportDays.includes(reportDay) ? reportDay : localDayKey(now);
  const maximum = totals.primary?.max ?? 1;
  const pair = (primary: number, secondary?: number) =>
    `${formatNumber.format(primary)}${secondary === undefined ? '' : ` / ${formatNumber.format(secondary)}`} ${unit}`;

  return (
    <div className="grid items-start gap-5 lg:grid-cols-2">
      <Card title="Reading trends">
        <div className="mb-4 grid gap-3 sm:grid-cols-2">
          <JournalField label="Measurement series">
            <select className={fieldInputClass} value={selectedSeries} onChange={event => setSeries(event.target.value)}>
              {[...options].map(([key, option]) => <option key={key} value={key}>{key === 'pressure' ? option.label : `Glucose · ${option.label}`}</option>)}
            </select>
          </JournalField>
          <JournalField label="Date range">
            <select className={fieldInputClass} value={windowDays} onChange={event => setWindowDays(event.target.value === '7' ? 7 : 30)}>
              <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option>
            </select>
          </JournalField>
        </div>
        <p className="text-sm text-slate-700">{totals.count} {totals.count === 1 ? 'reading' : 'readings'} across {totals.measuredDays} of {windowDays} days.</p>
        {totals.primary ? (
          <dl className="my-3 grid gap-2 rounded-xl bg-slate-50 p-3 text-sm sm:grid-cols-2">
            <div><dt className="text-slate-600">Average</dt><dd className="font-medium">{pair(totals.primary.average, totals.secondary?.average)}</dd></div>
            <div><dt className="text-slate-600">Median</dt><dd className="font-medium">{pair(totals.primary.median, totals.secondary?.median)}</dd></div>
            <div><dt className="text-slate-600">Minimum{totals.secondary && ' by component'}</dt><dd className="font-medium">{pair(totals.primary.min, totals.secondary?.min)}</dd></div>
            <div><dt className="text-slate-600">Maximum{totals.secondary && ' by component'}</dt><dd className="font-medium">{pair(totals.primary.max, totals.secondary?.max)}</dd></div>
          </dl>
        ) : <p className="mt-3 text-sm text-slate-600">No readings for this series and date range.</p>}
        {totals.measuredDays < 2 && <p className="my-2 text-xs text-slate-600">Insufficient data to compare days.</p>}
        {totals.primary && <details open={Boolean(demo) || windowDays === 7} className="mt-3">
          <summary className="cursor-pointer text-sm font-medium">Daily averages ({unit})</summary>
          <ul className="mt-2 space-y-2">
            {totals.daily.map(entry => (
              <li key={entry.day} className="grid grid-cols-[4.5rem_1fr_auto] items-center gap-2 text-xs">
                <time dateTime={entry.day}>{formatDay(entry.day)}</time>
                <span className="grid gap-0.5" aria-hidden="true">
                  <span className="relative h-2 rounded bg-slate-100">
                    {entry.primary !== null && <span className="absolute h-2 rounded bg-[#305671]" style={{width: `${entry.primary / maximum * 100}%`}} />}
                  </span>
                  {entry.secondary !== null && <span className="relative h-1.5 rounded bg-slate-100">
                    <span className="absolute h-1.5 rounded bg-[#3d8c83]" style={{width: `${entry.secondary / maximum * 100}%`}} />
                  </span>}
                </span>
                <span className="tabular-nums">{entry.primary === null ? 'No reading' : pair(entry.primary, entry.secondary ?? undefined)}</span>
              </li>
            ))}
          </ul>
        </details>}
        {totals.primary && <p className="mt-3 text-xs text-slate-600">{selectedSeries === 'pressure'
          ? 'The upper bar shows systolic pressure and the lower bar shows diastolic pressure.'
          : 'Bars show daily glucose averages.'} The overall average uses every reading in the selected series.</p>}
      </Card>
      <Card title="Daily summary">
        <div className="mb-4">
          <JournalField label="Summary date">
            <select className={fieldInputClass} value={day} onChange={event => setReportDay(event.target.value)}>
              {reportDays.map(date => <option key={date} value={date}>{formatDay(date)}</option>)}
            </select>
          </JournalField>
        </div>
        <DailyReport day={day} now={now} readings={readings} refresh={refresh} demo={demo} />
      </Card>
    </div>
  );
}
