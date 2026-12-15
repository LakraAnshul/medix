import assert from 'node:assert/strict';
import {test} from 'node:test';
import type {PatientDashboardDemoDay} from '../../src/lib/database.types';
import {compareDemoWeeks} from '../../src/lib/demoEvidence';

const fixture: PatientDashboardDemoDay[] = Array.from({length: 14}, (_, index) => ({
  patient_id: 'synthetic', demo_date: `2026-12-${String(index + 1).padStart(2, '0')}`,
  systolic: index < 7 ? 130 : 126, diastolic: 80,
  fasting_glucose: index < 7 ? 104 : 101, pre_meal_glucose: 111,
  post_meal_glucose: 150, random_glucose: 137, symptom_entries: 0, medication_entries: 2,
}));

test('compares adjacent disjoint weeks and keeps measurement series distinct', () => {
  const result = compareDemoWeeks([...fixture].reverse(), '2026-12-14');
  assert.equal(result.earlier.to, '2026-12-07');
  assert.equal(result.recent.from, '2026-12-08');
  assert.equal(result.earlier.measured, 7);
  assert.equal(result.recent.measured, 7);
  assert.equal(result.metrics.find(metric => metric.key === 'systolic')?.change, -4);
  assert.equal(result.metrics.find(metric => metric.key === 'fasting_glucose')?.change, -3);
  assert.equal(result.metrics.find(metric => metric.key === 'post_meal_glucose')?.change, 0);
});

test('suppresses differences at three days and retains the recorded observations', () => {
  const hidden = fixture.slice(7, 11).map(day => day.demo_date);
  const simulated = compareDemoWeeks(fixture, '2026-12-14', hidden);
  assert.equal(simulated.recent.measured, 3);
  assert.equal(simulated.recent.entries[0].reading, undefined);
  assert.equal(simulated.comparable, false);
  assert(simulated.metrics.every(metric => metric.change === null && metric.after !== null));
  assert.equal(compareDemoWeeks(fixture, '2026-12-14', hidden.slice(0, 3)).comparable, true);
  assert.equal(compareDemoWeeks(fixture, '2026-12-14').recent.measured, 7);
});

test('handles an empty earlier period without treating missing samples as zero', () => {
  const result = compareDemoWeeks(fixture.slice(7), '2026-12-14');
  assert.equal(result.earlier.measured, 0);
  assert(result.metrics.every(metric => metric.before === null && metric.change === null));
});
