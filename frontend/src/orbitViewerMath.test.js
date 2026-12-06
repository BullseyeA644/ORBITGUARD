import test from 'node:test';
import assert from 'node:assert/strict';
import { gcrsToScene, displayPosition, positionDifferenceM, nearestSampleIndex, VIEW_SCALE } from './orbitViewerMath.js';

test('GCRS to Three axes preserve 3D distance', () => {
  const a = gcrsToScene([7000, 0, 0]);
  const b = gcrsToScene([7000, 0.04, 0]);
  assert.ok(Math.abs(Math.hypot(...a.map((v,i)=>v-b[i])) - 0.04*VIEW_SCALE)<1e-12);
});
test('default viewer uses true physical model coordinates', () => {
  assert.deepEqual(displayPosition([7000,2,1], [7000,0,1], false), gcrsToScene([7000,2,1]));
});
test('visual magnification affects deviations only', () => {
  const baseline=[7000,0,0];
  const moved=[7000,0.001,0];
  assert.deepEqual(displayPosition(baseline,baseline,true),gcrsToScene(baseline));
  const exaggerated=displayPosition(moved,baseline,true);
  assert.ok(Math.abs(exaggerated[2] + 20*VIEW_SCALE)<1e-12);
});
test('three-dimensional separation is calculated in meters',()=>{
  assert.ok(Math.abs(positionDifferenceM([7000,0,0],[7000,.04,0])-40)<1e-7);
});
test('closest displayed sample to TCA can be selected',()=>{
  const rows=[{utc:'2026-11-08T12:00:00Z'}, {utc:'2026-11-08T12:00:10Z'},{utc:'2026-11-08T12:00:20Z'}];
  assert.equal(nearestSampleIndex(rows,'2026-11-08T12:00:16Z'),2);
  assert.equal(nearestSampleIndex(rows,null),null);
});
