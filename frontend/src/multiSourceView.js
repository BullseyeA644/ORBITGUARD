// Step 41B: presentation helpers for Step 41A's correlated synthetic solutions.
// These helpers never infer real-world covariance or independent observations.
export const SOURCE_CASES = Object.freeze([
  { id: 'neither', label: 'No maneuvers' },
  { id: 'operator_a_only', label: 'Operator A only' },
  { id: 'operator_b_only', label: 'Operator B only' },
  { id: 'both', label: 'Both operators' },
]);

export function isMatchingAssessment(data, eventId, eventVersion) {
  return Boolean(data && data.event_id === eventId && data.event_version === eventVersion &&
    Array.isArray(data.cases) && Array.isArray(data.sources));
}

export function getSourceCase(data, id) {
  return data?.cases?.find((row) => row.case === id) ?? null;
}

export function finiteNumber(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export function formatMeters(value) {
  const v = finiteNumber(value);
  if (v === null) return '—';
  return Math.abs(v) >= 10000 ? `${(v / 1000).toLocaleString('en-US', { maximumFractionDigits: 3 })} km` : `${v.toLocaleString('en-US', { minimumFractionDigits: 3, maximumFractionDigits: 3 })} m`;
}

export function formatSignedMeters(value) {
  const v = finiteNumber(value);
  if (v === null) return '—';
  return `${v > 0 ? '+' : v < 0 ? '−' : ''}${formatMeters(Math.abs(v))}`;
}

export function formatSignedSeconds(value) {
  const v = finiteNumber(value);
  if (v === null) return '—';
  return `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(3)} s`;
}

export function classifyDistance(value, thresholdM) {
  const v = finiteNumber(value);
  const t = finiteNumber(thresholdM);
  if (v === null || t === null || t <= 0) return 'unknown';
  return v < t ? 'below' : 'above';
}

export function sourceCaseView(row, thresholdM = 100) {
  if (!row) return { available: false, reason: 'No scenario returned.', flags: [], status: 'unavailable' };
  const a = row.nominal_source;
  const b = row.alternative_source;
  const comparison = row.comparison;
  if (!a?.available || !b?.available || !comparison?.available) {
    return {
      available: false,
      reason: a?.reason || b?.reason || comparison?.reason || 'A required maneuver intent is missing.',
      flags: [], status: 'unavailable',
    };
  }
  const aM = finiteNumber(a.closest_approach?.miss_distance_m);
  const bM = finiteNumber(b.closest_approach?.miss_distance_m);
  if (aM === null || bM === null) {
    return { available: false, reason: 'One solution did not return a valid miss distance.', flags: [], status: 'unavailable' };
  }
  const flags = [];
  if (comparison.threshold_classification_disagreement) flags.push('Different threshold classification');
  if (comparison.miss_distance_disagreement) flags.push('Miss-distance disagreement');
  if (comparison.tca_disagreement) flags.push('TCA disagreement');
  if (comparison.window_limited) flags.push('Window or maneuver boundary');
  return {
    available: true,
    nominalM: aM,
    alternateM: bM,
    nominalTca: a.closest_approach?.tca_utc || null,
    alternateTca: b.closest_approach?.tca_utc || null,
    nominalClass: classifyDistance(aM, thresholdM),
    alternateClass: classifyDistance(bM, thresholdM),
    deltaM: finiteNumber(comparison.delta_miss_distance_m),
    tcaDeltaS: finiteNumber(comparison.delta_tca_seconds),
    flags,
    status: comparison.needs_review ? 'review' : 'comparable',
    boundaryLimited: Boolean(comparison.window_limited),
  };
}

export function multiSourceSummary(data) {
  const cases = Array.isArray(data?.cases) ? data.cases : [];
  const usable = cases.filter((c) => c.comparison?.available);
  return {
    available: usable.length,
    review: usable.filter((c) => c.comparison?.needs_review).length,
    classification: usable.filter((c) => c.comparison?.threshold_classification_disagreement).length,
    independent: data?.source_independence_verified === true &&
      Array.isArray(data?.sources) && data.sources.length >= 2 &&
      data.sources.every((s) => s.is_independent_observation === true),
    hasCovariance: data?.orbital_covariance_available === true,
  };
}

export function distanceBars(view) {
  if (!view?.available) return { nominal: 0, alternate: 0 };
  const max = Math.max(view.nominalM, view.alternateM, 0.001);
  return {
    nominal: Math.min(100, Math.max(0, (view.nominalM / max) * 100)),
    alternate: Math.min(100, Math.max(0, (view.alternateM / max) * 100)),
  };
}
