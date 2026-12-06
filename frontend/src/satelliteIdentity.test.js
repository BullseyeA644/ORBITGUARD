import test from 'node:test';
import assert from 'node:assert/strict';
import { SATELLITES, objectCode, isCoordinatedPair, objectPermission } from './satelliteIdentity.js';

test('all ten catalogue objects have unique visible names', () => {
  assert.equal(Object.keys(SATELLITES).length, 10);
  assert.equal(new Set(Object.values(SATELLITES).map(x=>x.code)).size,10);
});
test('A/B maneuver identifiers are A1/B1, not A2/A3', () => {
  assert.equal(objectCode(10001),'A1'); assert.equal(objectCode(10002),'B1');
  assert.equal(objectCode(10003),'A2'); assert.equal(objectCode(10006),'B3');
  assert.match(objectPermission(10001),/available/);
  assert.match(objectPermission(10003),/not enabled/);
});
test('coordinated pair accepts either order only',()=>{
  assert.ok(isCoordinatedPair(10001,10002)); assert.ok(isCoordinatedPair(10002,10001));
  assert.ok(!isCoordinatedPair(10003,10002));
});
