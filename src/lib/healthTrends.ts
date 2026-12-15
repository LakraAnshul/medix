import type {HealthObservationRow} from './database.types';
import {localDateTime} from './observationTime';

export type TrendReading = Pick<HealthObservationRow,
  'id' | 'metric_code' | 'measured_at' | 'value' | 'diastolic' | 'glucose_mg_dl' | 'measurement_context' | 'minutes_after_meal'>;
export type TrendWindow = 7 | 30;

export function localDayKey(date: Date) {
  return localDateTime(date).slice(0, 10);
}

export function recentLocalDays(now: Date, days: number): string[] {
  return Array.from({length: days}, (_, index) => localDayKey(
    new Date(now.getFullYear(), now.getMonth(), now.getDate() - days + index + 1, 12),
  ));
}

export function localDayStart(day: string): Date {
  const [year, month, date] = day.split('-').map(Number);
  return new Date(year, month - 1, date);
}

export function localDayEnd(day: string): Date {
  const [year, month, date] = day.split('-').map(Number);
  return new Date(year, month - 1, date + 1);
}

const GLUCOSE_CONTEXTS: Record<string, string> = {
  fasting: 'Fasting', pre_meal: 'Before a meal', post_meal: 'After a meal', random: 'Random', other: 'Other',
};

export function readingSeries(reading: Pick<TrendReading, 'metric_code' | 'measurement_context' | 'minutes_after_meal'>) {
  if (reading.metric_code === 'blood_pressure') return {key: 'pressure', label: 'Blood pressure', unit: 'mmHg'};
  const context = reading.measurement_context;
  const minutes = context === 'post_meal' ? reading.minutes_after_meal : null;
  return {
    key: minutes === null ? context : `${context}:${minutes}`,
    label: minutes === null ? GLUCOSE_CONTEXTS[context] : `${minutes} min after a meal`,
    unit: 'mg/dL',
  };
}

function average(values: number[]) {
  return values.reduce((total, value) => total + value, 0) / values.length;
}

function stats(values: number[]) {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const lower = Math.floor((sorted.length - 1) / 2);
  const upper = Math.floor(sorted.length / 2);
  return {
    min: sorted[0], max: sorted[sorted.length - 1], average: average(values),
    median: (sorted[lower] + sorted[upper]) / 2,
  };
}

export function summarizeReadings(readings: TrendReading[], days: string[], seriesKey: string, now: Date) {
  const byDay = new Map(days.map(day => [day, {primary: [] as number[], secondary: [] as number[]}]));
  for (const reading of readings) {
    if (readingSeries(reading).key !== seriesKey) continue;
    const instant = new Date(reading.measured_at);
    if (!Number.isFinite(instant.getTime()) || instant > now) continue;
    const day = byDay.get(localDayKey(instant));
    if (!day) continue;
    const pressure = reading.metric_code === 'blood_pressure';
    const value = pressure ? reading.value : reading.glucose_mg_dl;
    if (value === null || !Number.isFinite(value)) continue;
    if (pressure && (reading.diastolic === null || !Number.isFinite(reading.diastolic))) continue;
    day.primary.push(value);
    if (pressure) day.secondary.push(reading.diastolic);
  }
  const daily = Array.from(byDay, ([day, values]) => ({
    day, count: values.primary.length,
    primary: values.primary.length ? average(values.primary) : null,
    secondary: values.secondary.length ? average(values.secondary) : null,
  }));
  const values = Array.from(byDay.values());
  const primary = values.flatMap(day => day.primary);
  return {
    daily, count: primary.length, measuredDays: daily.filter(day => day.count > 0).length,
    primary: stats(primary), secondary: stats(values.flatMap(day => day.secondary)),
  };
}

export function readingsOnDay<T extends Pick<TrendReading, 'measured_at'>>(readings: T[], day: string, now: Date): T[] {
  const start = localDayStart(day).getTime();
  const end = Math.min(localDayEnd(day).getTime(), now.getTime() + 1);
  return readings.filter(reading => {
    const instant = Date.parse(reading.measured_at);
    return instant >= start && instant < end;
  });
}
