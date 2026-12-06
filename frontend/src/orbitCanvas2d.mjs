// Pure 3D-to-2D projection helpers for non-WebGL Canvas fallbacks.
// Keeps OrbitViewer, TrafficOverview, and EncounterCloseup interactive and
// legible when WebGL2 is disabled or unavailable.

export const MIN_PITCH = -Math.PI / 2 + 0.05;
export const MAX_PITCH = Math.PI / 2 - 0.05;

export function clampPitch(pitch) {
  if (!Number.isFinite(pitch)) return 0.45;
  return Math.max(MIN_PITCH, Math.min(MAX_PITCH, pitch));
}

export function clampZoom(zoom, min = 0.45, max = 5) {
  if (!Number.isFinite(zoom) || zoom <= 0) return 1;
  return Math.max(min, Math.min(max, zoom));
}

export function cameraPresetView(mode, focusPoint = null) {
  if (mode === 'top') return { yaw: 0, pitch: MAX_PITCH, zoom: 1, target: [0, 0, 0] };
  if (mode === 'side') return { yaw: Math.PI / 2, pitch: 0.08, zoom: 1, target: [0, 0, 0] };
  if (mode === 'focus' && Array.isArray(focusPoint) && focusPoint.length === 3 && focusPoint.every(Number.isFinite)) {
    const r = Math.hypot(focusPoint[0], focusPoint[1], focusPoint[2]);
    if (r > 1e-6) {
      const yaw = Math.atan2(-focusPoint[0], focusPoint[2]);
      const pitch = clampPitch(Math.asin(Math.max(-1, Math.min(1, focusPoint[1] / r))) + 0.12);
      return { yaw, pitch, zoom: 1.55, target: focusPoint };
    }
  }
  return { yaw: 0.72, pitch: 0.45, zoom: 1, target: [0, 0, 0] };
}

export function rotatePoint3D(point, view) {
  if (!Array.isArray(point) || point.length !== 3 || !point.every(Number.isFinite)) {
    return null;
  }
  const target = Array.isArray(view?.target) && view.target.length === 3 && view.target.every(Number.isFinite)
    ? view.target
    : [0, 0, 0];
  const dx = point[0] - target[0];
  const dy = point[1] - target[1];
  const dz = point[2] - target[2];

  const yaw = Number.isFinite(view?.yaw) ? view.yaw : 0.72;
  const pitch = clampPitch(view?.pitch);
  const cy = Math.cos(yaw);
  const sy = Math.sin(yaw);
  const cp = Math.cos(pitch);
  const sp = Math.sin(pitch);

  // Rotate around Y (yaw), then around X (pitch).
  const x1 = dx * cy + dz * sy;
  const z1 = -dx * sy + dz * cy;
  const y2 = dy * cp - z1 * sp;
  const z2 = dy * sp + z1 * cp;
  return [x1, y2, z2];
}

export function projectPoint3D(point, view, width, height, baseScale = 1) {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    return null;
  }
  const rotated = rotatePoint3D(point, view);
  if (!rotated) return null;
  const zoom = clampZoom(view?.zoom);
  const cameraDist = 11.5 / zoom;
  const [rx, ry, rz] = rotated;
  // Camera looks from +Z toward origin; points with rz < cameraDist are in front.
  const depthFromCam = cameraDist - rz;
  if (depthFromCam <= 0.15) {
    return { x: width / 2, y: height / 2, rx, ry, rz, scale: 0, visible: false };
  }
  const perspective = (cameraDist / depthFromCam) * Math.min(width, height) * 0.105 * baseScale * zoom;
  return {
    x: width / 2 + rx * perspective,
    y: height / 2 - ry * perspective,
    rx,
    ry,
    rz,
    scale: perspective,
    visible: true,
  };
}

export function isPointBehindGlobe(rotatedPoint, globeRadius, view) {
  if (!rotatedPoint || !Number.isFinite(globeRadius) || globeRadius <= 0) return false;
  const target = Array.isArray(view?.target) && view.target.length === 3 && view.target.every(Number.isFinite)
    ? view.target
    : [0, 0, 0];
  // Rotate globe center [0,0,0] relative to target using the same view transform.
  const centerRot = rotatePoint3D([0, 0, 0], { ...view, target });
  if (!centerRot) return false;
  const dx = rotatedPoint[0] - centerRot[0];
  const dy = rotatedPoint[1] - centerRot[1];
  const radial2D = Math.hypot(dx, dy);
  return rotatedPoint[2] < centerRot[2] && radial2D < globeRadius * 0.96;
}

export function globeWireframeRings(globeRadius, segments = 48) {
  const rings = [];
  for (const latDeg of [-45, 0, 45]) {
    const phi = (latDeg * Math.PI) / 180;
    const r = globeRadius * Math.cos(phi);
    const y = globeRadius * Math.sin(phi);
    const pts = [];
    for (let i = 0; i <= segments; i += 1) {
      const t = (i / segments) * Math.PI * 2;
      pts.push([r * Math.cos(t), y, r * Math.sin(t)]);
    }
    rings.push({ pts, equator: latDeg === 0 });
  }
  for (let m = 0; m < 4; m += 1) {
    const theta = (m / 4) * Math.PI;
    const pts = [];
    for (let i = 0; i <= segments; i += 1) {
      const phi = (i / segments) * Math.PI * 2;
      pts.push([
        globeRadius * Math.cos(phi) * Math.cos(theta),
        globeRadius * Math.sin(phi),
        globeRadius * Math.cos(phi) * Math.sin(theta),
      ]);
    }
    rings.push({ pts, equator: false });
  }
  return rings;
}
