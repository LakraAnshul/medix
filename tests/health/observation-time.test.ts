import assert from 'node:assert/strict';
import {test} from 'node:test';
import {localDateTime, localMeasurementTimes} from '../../src/lib/observationTime';

test('parses ordinary wall times and rejects malformed or skipped times', () => {
  process.env.TZ = 'America/New_York';
  assert.deepEqual(localMeasurementTimes('2026-03-08T01:30').map(date => date.toISOString()), [
    '2026-03-08T06:30:00.000Z',
  ]);
  assert.deepEqual(localMeasurementTimes('2026-03-08T02:30'), []);
  assert.deepEqual(localMeasurementTimes('2026-02-30T12:00'), []);
  assert.deepEqual(localMeasurementTimes('not a time'), []);
});

test('returns both instants when the local clock repeats an hour', () => {
  process.env.TZ = 'America/New_York';
  const times = localMeasurementTimes('2026-11-01T01:30');
  assert.deepEqual(times.map(date => date.toISOString()), [
    '2026-11-01T05:30:00.000Z',
    '2026-11-01T06:30:00.000Z',
  ]);
  assert.deepEqual(times.map(localDateTime), ['2026-11-01T01:30', '2026-11-01T01:30']);
});

test('preserves midnight and time zones with fractional-hour offsets', () => {
  process.env.TZ = 'Asia/Kolkata';
  const times = localMeasurementTimes('2026-12-10T00:05');
  assert.deepEqual(times.map(date => date.toISOString()), ['2026-12-09T18:35:00.000Z']);
  assert.equal(localDateTime(times[0]), '2026-12-10T00:05');
});
