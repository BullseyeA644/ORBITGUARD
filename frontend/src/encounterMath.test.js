import test from 'node:test';
import assert from 'node:assert/strict';
import { encounterFrame, relativeEncounterSamples, relativeToScene } from './encounterMath.js';

const samples = [
  { utc: '2026-11-08T12:00:00Z', baseline_a_km: [7000, -1, 0], a_km: [7000, -1, 0], b_km: [7000.01, -0.98, 0.03] },
  { utc: '2026-11-08T12:00:10Z', baseline_a_km: [7000, 0, 0], a_km: [7000, 0, 0], b_km: [7000.01, 0.02, 0.03] },
  { utc: '2026-11-08T12:00:20Z', baseline_a_km: [7000, 1, 0], a_km: [7000, 1, 0], b_km: [7000.01, 1.02, 0.03] },
];
const close = (a, b, tolerance = 1e-7) => assert.ok(Math.abs(a - b) < tolerance, `${a} differs from ${b}`);

test('local frame is orthonormal and uses GCRS baseline radial/along/cross directions', () => {
  const f = encounterFrame(samples, 1);
  const dot = (a,b) => a.reduce((acc,v,i)=>acc+v*b[i],0);
  for (const axis of [f.radial, f.alongTrack, f.crossTrack]) close(Math.hypot(...axis), 1);
  close(dot(f.radial, f.alongTrack), 0);
  close(dot(f.radial, f.crossTrack), 0);
  close(dot(f.alongTrack, f.crossTrack), 0);
  close(f.radial[0], 1);
  close(f.alongTrack[1], 1);
  close(f.crossTrack[2], 1);
});

test('relative offsets are true metres and preserve 3D separation', () => {
  const result = relativeEncounterSamples(samples, 1);
  const r = result.rows[1];
  close(r.radial, 10);
  close(r.alongTrack, 20);
  close(r.crossTrack, 30);
  close(r.separationM, Math.sqrt(1400));
  close(Math.hypot(r.radial, r.alongTrack, r.crossTrack), r.separationM);
});

test('uniform display scale preserves physical separation ratios', () => {
  const { rows, maximumM } = relativeEncounterSamples(samples, 1);
  const displayed = rows.map((r) => relativeToScene(r, maximumM));
  for (let i=0; i<rows.length; i++) {
    close(Math.hypot(...displayed[i]) * maximumM * 1.15, rows[i].separationM);
  }
});

test('empty/invalid sample positions are rejected', () => {
  assert.throws(() => encounterFrame([], 0));
  assert.throws(() => relativeEncounterSamples([{ ...samples[0], b_km:[1,2,NaN] }, samples[1]], 0));
  assert.throws(() => relativeToScene({radial:0,alongTrack:0,crossTrack:0}, 0));
});

test('fixed frame remains consistent across time even if A moves', () => {
  const {rows} = relativeEncounterSamples(samples,1);
  for (const row of rows) {
    close(row.radial,10);
    close(row.alongTrack,20);
    close(row.crossTrack,30);
  }
});
