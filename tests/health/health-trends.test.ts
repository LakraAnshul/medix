import assert from 'node:assert/strict';
import {test} from 'node:test';
import {localDayEnd, localDayStart, readingsOnDay, recentLocalDays, summarizeReadings, type TrendReading} from '../../src/lib/healthTrends';

process.env.TZ = 'America/New_York';

const sample = (data: Partial<TrendReading>): TrendReading => ({
  id: 'fixture', metric_code: 'blood_pressure', measured_at: '2026-11-02T16:00:00Z',
  value: 120, diastolic: 80, glucose_mg_dl: null, measurement_context: 'rested', minutes_after_meal: null,
  ...data,
});
const now = new Date('2026-11-04T16:00:00Z');

test('calendar windows keep both times on the repeated local hour', () => {
  const date = '2026-11-01';
  assert.equal((localDayEnd(date).getTime() - localDayStart(date).getTime()) / 3_600_000, 25);
  assert.equal(readingsOnDay([
    sample({measured_at: '2026-11-01T05:30:00Z'}), sample({measured_at: '2026-11-01T06:30:00Z'}),
    sample({measured_at: '2026-11-02T05:00:00Z'}),
  ], date, now).length, 2);
  assert.equal(recentLocalDays(now, 7)[0], '2026-10-29');
});

test('the day after a midnight DST gap starts at its own midnight', () => {
  process.env.TZ = 'America/Santiago';
  try {
    const day = '2026-09-06';
    assert.equal(localDayStart(day).getHours(), 1);
    assert.equal(localDayEnd(day).getHours(), 0);
    assert.equal((localDayEnd(day).getTime() - localDayStart(day).getTime()) / 3_600_000, 23);
  } finally {
    process.env.TZ = 'America/New_York';
  }
});

test('pressure statistics pair readings and preserve missing days', () => {
  const report = summarizeReadings([
    sample({}), sample({value: 140, diastolic: 90}),
    sample({measured_at: '2026-11-04T17:00:00Z', value: 170}),
    sample({diastolic: null, value: 185}),
  ], recentLocalDays(now, 7), 'pressure', now);
  assert.equal(report.count, 2);
  assert.equal(report.measuredDays, 1);
  assert.deepEqual(report.primary, {min: 120, max: 140, average: 130, median: 130});
  assert.deepEqual(report.secondary, {min: 80, max: 90, average: 85, median: 85});
  assert.equal(report.daily.filter(day => day.primary === null).length, 6);
});

test('glucose uses normalized values and isolates contexts and meal timing', () => {
  const base = {metric_code: 'blood_glucose', diastolic: null} as const;
  const rows = [
    sample({...base, measurement_context: 'fasting', value: 5, glucose_mg_dl: 90.08}),
    sample({...base, measurement_context: 'post_meal', minutes_after_meal: 60, value: 150, glucose_mg_dl: 150}),
    sample({...base, measurement_context: 'post_meal', minutes_after_meal: 120, value: 130, glucose_mg_dl: 130}),
  ];
  const days = recentLocalDays(now, 30);
  assert.equal(summarizeReadings(rows, days, 'fasting', now).primary?.average, 90.08);
  assert.equal(summarizeReadings(rows, days, 'post_meal:120', now).primary?.average, 130);
  assert.equal(summarizeReadings(rows, days, 'random', now).primary, null);
});

test('daily report excludes future and previous-day readings', () => {
  const rows = [sample({id: 'yesterday', measured_at: '2026-11-04T04:59:59Z'}),
    sample({id: 'first', measured_at: '2026-11-04T05:00:00Z'}),
    sample({id: 'future', measured_at: '2026-11-04T17:00:00Z'})];
  assert.deepEqual(readingsOnDay(rows, '2026-11-04', now).map(reading => reading.id), ['first']);
});
