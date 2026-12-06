import test from 'node:test';
import assert from 'node:assert/strict';
import { OPERATOR_A_FLEET, OPERATOR_B_FLEET, validFleetPair, selectedPair, pairName, operatorSatellite, caseTitles } from './selectedPair.js';
import { objectPermission } from './satelliteIdentity.js';

test('all nine A/B pair combinations are eligible and debris is not', () => {
  assert.equal(OPERATOR_A_FLEET.length, 3);
  assert.equal(OPERATOR_B_FLEET.length, 3);
  for (const a of OPERATOR_A_FLEET) for (const b of OPERATOR_B_FLEET) assert.equal(validFleetPair(a,b), true);
  assert.equal(validFleetPair(90001, 10005), false);
  assert.equal(validFleetPair(10005, 10003), false);
  assert.equal(validFleetPair(10003, 10004), false);
});

test('selected pair comes from event, never from the selected operator button', () => {
  const event = {event_id:'DEMO-X',object_a_norad_id:10003,object_b_norad_id:10005};
  assert.deepEqual(selectedPair(event), {aId:10003,bId:10005,aCode:'A2',bCode:'B2'});
  assert.equal(pairName(event), 'A2 / B2');
  assert.equal(operatorSatellite(event,'operator_a'),10003);
  assert.equal(operatorSatellite(event,'operator_b'),10005);
  assert.equal(operatorSatellite(event,'guest'),null);
});

test('legacy default event remains A1/B1', () => {
  assert.equal(pairName(null),'A1 / B1');
  assert.equal(pairName({object_a_norad_id:10001,object_b_norad_id:10002}),'A1 / B1');
});

test('unrecognized or wrong-owner pair rejected by client display helper', () => {
  assert.equal(selectedPair({object_a_norad_id:10005,object_b_norad_id:10003}),null);
  assert.equal(selectedPair({object_a_norad_id:90001,object_b_norad_id:10005}),null);
});

test('four-case labels follow selected A3/B2 event', () => {
  const pair = selectedPair({object_a_norad_id:10004,object_b_norad_id:10005});
  const labels = caseTitles(pair);
  assert.deepEqual(labels.map(l=>l.key),['neither','operator_a_only','operator_b_only','both']);
  assert.match(labels[1].title,/A3/);
  assert.match(labels[2].title,/B2/);
  assert.match(labels[3].title,/A3 and B2/);
});

test('permissions and notes are event-scoped and debris is never maneuverable', () => {
  const pair = selectedPair({object_a_norad_id:10003,object_b_norad_id:10006});
  assert.match(objectPermission(10003,pair),/available/);
  assert.match(objectPermission(10006,pair),/available/);
  assert.match(objectPermission(10001,pair),/not enabled/);
  assert.match(objectPermission(90001,pair),/monitoring-only/);
});
