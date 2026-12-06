import test from 'node:test';
import assert from 'node:assert/strict';
import { buildPresentationTrack, displaySeparation, isPresentationScenario } from './presentationApproach.js';

const exampleSamples = [
  { utc: '2026-11-12T09:00:00Z', baseline_a_km:[7000,0,0],a_km:[7000,0,0],b_km:[7000,6.9,0],separation_m:6900 },
  { utc: '2026-11-12T09:05:00Z', baseline_a_km:[6999,60,0],a_km:[6999,60,0],b_km:[6999,63,0],separation_m:3000 },
  { utc: '2026-11-12T09:10:00Z', baseline_a_km:[6996,120,0],a_km:[6996,120,0],b_km:[6996.006,120,0],separation_m:6 },
  { utc: '2026-11-12T09:15:00Z', baseline_a_km:[6991,180,0],a_km:[6991,180,0],b_km:[6991,174,0],separation_m:6000 },
];

test('presentation presets are explicitly recognized', () => {
  for(const type of ['same_track_closing_v1','crossing_orbit_planes_v1','coordination_tradeoff_v1']) assert.equal(isPresentationScenario(type), true);
  assert.equal(isPresentationScenario('fleet_catalog_pair_v1'), false);
  assert.equal(isPresentationScenario('legacy_nearby_v1'), false);
});

test('metre and km formatting keeps actual numeric distance', () => {
  assert.equal(displaySeparation(6), '6.00 m');
  assert.equal(displaySeparation(180), '180.0 m');
  assert.equal(displaySeparation(6900), '6.90 km');
  assert.equal(displaySeparation(1400000), '1,400 km');
  assert.equal(displaySeparation(null), '—');
});

test('fixed local frame draws distinct opening and close approach positions', () => {
  const track=buildPresentationTrack(exampleSamples,2);
  assert.equal(track.plot.length,4);
  assert.equal(track.nearestSampleIndex,2);
  assert.ok(track.plot.every(p=>Number.isFinite(p.x) && Number.isFinite(p.y)));
  assert.ok(track.plot[0].x !== track.plot[2].x || track.plot[0].y !== track.plot[2].y);
  assert.ok(track.maxSeparationM > 6800);
  assert.ok(track.minSeparationM < 7);
  assert.ok(track.path.startsWith('M'));
  assert.equal((track.path.match(/L/g)||[]).length,3);
});

test('stage uses same consistent orbit coordinates at all sample positions', () => {
  const track=buildPresentationTrack(exampleSamples,2);
  const initial=Math.hypot(track.plot[0].x-300,track.plot[0].y-130);
  const closest=Math.hypot(track.plot[2].x-300,track.plot[2].y-130);
  assert.ok(initial > closest * 10);
});

test('handles no sample rows without throwing', () => {
  assert.equal(buildPresentationTrack([],0),null);
});
