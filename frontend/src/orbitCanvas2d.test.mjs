import assert from 'node:assert/strict';
import test from 'node:test';
import {
  cameraPresetView,
  clampPitch,
  clampZoom,
  globeWireframeRings,
  isPointBehindGlobe,
  projectPoint3D,
  rotatePoint3D,
} from './orbitCanvas2d.mjs';

test('camera presets return finite yaw, pitch, zoom, and target across all modes', () => {
  for (const mode of ['orbit', 'top', 'side', 'focus', 'unknown']) {
    const view = cameraPresetView(mode, mode === 'focus' ? [3, 1, 2] : null);
    assert.equal(Number.isFinite(view.yaw), true);
    assert.equal(Number.isFinite(view.pitch), true);
    assert.equal(Number.isFinite(view.zoom), true);
    assert.equal(view.target.length, 3);
  }
  // Degenerate zero focus point falls back safely.
  const zeroFocus = cameraPresetView('focus', [0, 0, 0]);
  assert.deepEqual(zeroFocus.target, [0, 0, 0]);
  assert.equal(zeroFocus.zoom, 1);
});

test('clampPitch and clampZoom reject NaN, negative, and extreme inputs', () => {
  assert.equal(clampPitch(NaN), 0.45);
  assert.equal(clampPitch(99) < Math.PI / 2, true);
  assert.equal(clampPitch(-99) > -Math.PI / 2, true);
  assert.equal(clampZoom(NaN), 1);
  assert.equal(clampZoom(-5), 1);
  assert.equal(clampZoom(0.01), 0.45);
  assert.equal(clampZoom(999), 5);
});

test('projectPoint3D handles invalid canvases, NaN points, and points behind camera', () => {
  assert.equal(projectPoint3D([1, 2, 3], { yaw: 0, pitch: 0, zoom: 1 }, 0, 400), null);
  assert.equal(projectPoint3D([1, NaN, 3], { yaw: 0, pitch: 0, zoom: 1 }, 800, 400), null);
  const behindCam = projectPoint3D([0, 0, 100], { yaw: 0, pitch: 0, zoom: 1 }, 800, 400);
  assert.equal(behindCam.visible, false);

  const origin = projectPoint3D([0, 0, 0], { yaw: 0, pitch: 0, zoom: 1 }, 800, 400);
  assert.equal(origin.visible, true);
  assert.equal(Math.round(origin.x), 400);
  assert.equal(Math.round(origin.y), 200);
});

test('isPointBehindGlobe detects Earth occlusion accurately', () => {
  const view = { yaw: 0, pitch: 0, zoom: 1, target: [0, 0, 0] };
  const front = rotatePoint3D([0, 0, 3], view);
  const back = rotatePoint3D([0, 0, -3], view);
  const limb = rotatePoint3D([3.2, 0, -3], view);
  assert.equal(isPointBehindGlobe(front, 2.65, view), false);
  assert.equal(isPointBehindGlobe(back, 2.65, view), true);
  assert.equal(isPointBehindGlobe(limb, 2.65, view), false);
});

test('globeWireframeRings produces closed latitude and meridian loops', () => {
  const rings = globeWireframeRings(2.65, 24);
  assert.equal(rings.length, 7);
  assert.equal(rings.some((r) => r.equator), true);
  for (const ring of rings) {
    assert.equal(ring.pts.length, 25);
    assert.equal(ring.pts.every((p) => p.every(Number.isFinite)), true);
  }
});
