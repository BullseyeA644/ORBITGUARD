import test from 'node:test';
import assert from 'node:assert/strict';
import { distanceM, gainM, statusLabel, freshForEvent } from './mlRankView.js';

test('formats distances and gains without pretending missing data is zero', () => {
  assert.equal(distanceM(25.00125), '25.001 m');
  assert.equal(distanceM(null), '—');
  assert.equal(gainM(3.5), '+3.500 m');
  assert.equal(gainM(-6.25), '-6.250 m');
});
test('stale operator/event results are rejected', () => {
  const data = { event_id:'DEMO-X',event_version:2,owned_norad_id:10001 };
  assert.equal(freshForEvent(data,'DEMO-X',2,10001),true);
  assert.equal(freshForEvent(data,'DEMO-Y',2,10001),false);
  assert.equal(freshForEvent(data,'DEMO-X',3,10001),false);
  assert.equal(freshForEvent(data,'DEMO-X',2,10002),false);
});
test('no-action state uses clear language', () => {
  assert.match(statusLabel({status:'not_flagged'}),/No maneuver needed/);
  assert.match(statusLabel({status:'expired_event'}),/fresh/);
});
