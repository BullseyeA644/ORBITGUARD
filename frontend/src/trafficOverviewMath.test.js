import test from 'node:test';
import assert from 'node:assert/strict';
import { visibleTraffic, samplePosition, trafficSummary, trafficGroup, trafficLocalTime } from './trafficOverviewMath.js';

const objects = [
  { norad_id: 10001, operator_id: 'operator_a', kind: 'satellite', positions_km: [[7000,0,0],[7000,1,0]] },
  { norad_id: 10002, operator_id: 'operator_b', kind: 'satellite', positions_km: [[7000,0.01,0],[7000,1,0]] },
  { norad_id: 90001, operator_id: null, kind: 'debris', positions_km: [[7500,0,0],[7500,1,0]] },
];
test('Filters do not change orbit records', () => {
  assert.equal(visibleTraffic(objects, 'all').length, 3);
  assert.deepEqual(visibleTraffic(objects, 'operator_a').map((x) => x.norad_id), [10001]);
  assert.deepEqual(visibleTraffic(objects, 'operator_b').map((x) => x.norad_id), [10002]);
  assert.deepEqual(visibleTraffic(objects, 'debris').map((x) => x.norad_id), [90001]);
  assert.equal(objects.length, 3);
});
test('Sample selection bounds and rejects bad positions', () => {
  assert.deepEqual(samplePosition(objects[0], 1), [7000,1,0]);
  assert.deepEqual(samplePosition(objects[0], 100), [7000,1,0]);
  assert.deepEqual(samplePosition(objects[0], -20), [7000,0,0]);
  assert.equal(samplePosition({ positions_km:[[NaN,2,3]] }, 0), null);
});
test('Labels and flagged counts match server fields', () => {
  assert.equal(trafficGroup(objects[2]), 'debris');
  assert.deepEqual(trafficSummary({ objects, encounters: [
    { screening_flagged: true }, {screening_flagged: false},
  ]}), {objects:3,pairs:2,flagged:1});
  assert.equal(trafficSummary(null), null);
});
test('Local time formats safely', () => {
  assert.equal(trafficLocalTime('invalid'), '—');
  assert.ok(trafficLocalTime('2026-11-09T16:00:00Z').length > 5);
});
