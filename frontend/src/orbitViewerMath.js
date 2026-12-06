export const EARTH_RADIUS_KM = 6371;
export const GLOBE_RADIUS = 2.65;
export const VIEW_SCALE = GLOBE_RADIUS / EARTH_RADIUS_KM;

// Three.js uses Y-up. Rotate the axes without changing handedness or distance.
export function gcrsToScene(vectorKm) {
  if (!Array.isArray(vectorKm) || vectorKm.length !== 3 ||
      !vectorKm.every((n) => typeof n === 'number' && Number.isFinite(n))) {
    throw new Error('Expected a finite GCRS position [x,y,z] in km.');
  }
  return [vectorKm[0] * VIEW_SCALE, vectorKm[2] * VIEW_SCALE, -vectorKm[1] * VIEW_SCALE];
}

// Any magnification is deliberately limited to the scenario-vs-baseline difference.
export function displayPosition(scenario, baseline, exaggerate = false) {
  if (!exaggerate) return gcrsToScene(scenario);
  return gcrsToScene(baseline.map((val, i) => val + 20000 * (scenario[i] - val)));
}

export function positionDifferenceM(a, b) {
  if (!a || !b) return null;
  return 1000 * Math.hypot(...a.map((value, i) => value - b[i]));
}

export function nearestSampleIndex(rows, timeUtc) {
  if (!rows?.length || !timeUtc) return null;
  const target = new Date(timeUtc).getTime();
  if (!Number.isFinite(target)) return null;
  let bestIndex = 0;
  let bestDifference = Infinity;
  rows.forEach((row, i) => {
    const delta = Math.abs(new Date(row.utc).getTime() - target);
    if (delta < bestDifference) { bestDifference = delta; bestIndex = i; }
  });
  return bestIndex;
}
