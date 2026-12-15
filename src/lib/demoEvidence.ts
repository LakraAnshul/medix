import type {PatientDashboardDemoDay} from './database.types';
import {localDayStart, recentLocalDays} from './healthTrends';

export const demoMetrics = [
  {key: 'systolic', label: 'Systolic pressure', unit: 'mmHg'},
  {key: 'diastolic', label: 'Diastolic pressure', unit: 'mmHg'},
  {key: 'fasting_glucose', label: 'Fasting glucose', unit: 'mg/dL'},
  {key: 'pre_meal_glucose', label: 'Glucose before meals', unit: 'mg/dL'},
  {key: 'post_meal_glucose', label: 'Glucose 2 hours after meals', unit: 'mg/dL'},
  {key: 'random_glucose', label: 'Random glucose', unit: 'mg/dL'},
] as const;

export const comparisonDays = 7;
export const minimumMeasuredDays = 4;

export function compareDemoWeeks(days: PatientDashboardDemoDay[], endDay: string, omitted: string[] = []) {
  const lookup = new Map(days.filter(row => !omitted.includes(row.demo_date)).map(row => [row.demo_date, row]));
  const calendar = recentLocalDays(localDayStart(endDay), comparisonDays * 2);
  const window = (dates: string[]) => {
    const entries = dates.map(day => ({day, reading: lookup.get(day)}));
    const readings = entries.flatMap(entry => entry.reading ? [entry.reading] : []);
    return {entries, readings, measured: readings.length, from: dates[0], to: dates[dates.length - 1]};
  };
  const earlier = window(calendar.slice(0, comparisonDays));
  const recent = window(calendar.slice(comparisonDays));
  const comparable = earlier.measured >= minimumMeasuredDays && recent.measured >= minimumMeasuredDays;
  const metrics = demoMetrics.map(metric => {
    const mean = (rows: PatientDashboardDemoDay[]) => rows.length
      ? rows.reduce((total, row) => total + row[metric.key], 0) / rows.length : null;
    const before = mean(earlier.readings);
    const after = mean(recent.readings);
    return {...metric, before, after, change: comparable && before !== null && after !== null ? after - before : null};
  });
  return {earlier, recent, comparable, metrics};
}

const decimal = new Intl.NumberFormat(undefined, {maximumFractionDigits: 1});
const difference = new Intl.NumberFormat(undefined, {maximumFractionDigits: 1, signDisplay: 'exceptZero'});

export function displayAverage(value: number | null) {
  return value === null ? '—' : decimal.format(value);
}

export function displayChange(value: number | null) {
  return value === null ? '—' : difference.format(value);
}

export function displayDemoDate(day: string) {
  return localDayStart(day).toLocaleDateString(undefined, {dateStyle: 'medium'});
}
