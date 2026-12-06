// Step 38. Data-only helpers for the Step 36 secondary screening response.
// "Window-limited" concerns assessment completeness, not collision probability.
export const SECONDARY_CASES = Object.freeze([
  { id: 'neither', label: 'No maneuvers' },
  { id: 'operator_a_only', label: 'Operator A only' },
  { id: 'operator_b_only', label: 'Operator B only' },
  { id: 'both', label: 'Both operators' },
]);

export function finiteNumber(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export function formatDistanceMeters(value) {
  const n = finiteNumber(value);
  if (n === null) return '—';
  if (Math.abs(n) >= 1000) return `${(n / 1000).toLocaleString(undefined, { maximumFractionDigits: 3 })} km`;
  return `${n.toLocaleString(undefined, { maximumFractionDigits: 3 })} m`;
}

export function formatChangeMeters(value) {
  const n = finiteNumber(value);
  if (n === null) return '—';
  if (Math.abs(n) < 0.0005) return '0 m';
  return `${n > 0 ? '+' : '−'}${formatDistanceMeters(Math.abs(n))}`;
}

// Risk/relative-separation signal, separate from completeness of the TCA search.
export function secondaryImpact(pair) {
  if (!pair || finiteNumber(pair.miss_distance_m) === null) return 'unknown';
  if (pair.newly_flagged === true) return 'new-flag';
  if (pair.flagged_for_review === true) return 'flagged';
  const d = finiteNumber(pair.change_from_baseline_m);
  if (d === null) return 'unknown';
  if (d < -0.0005) return 'closer';
  if (d > 0.0005) return 'farther';
  return 'unchanged';
}

// An interior minimum is located within the sampled/refined window. This does
// NOT mean the orbit is safe or that the search covers times outside the window.
// A burn-instant minimum deserves its own label: a velocity impulse can produce
// a real piecewise minimum at the burn and is not identical to a time-window edge.
export function secondaryMinimumCoverage(pair) {
  if (!pair || finiteNumber(pair.miss_distance_m) === null) return 'unknown';
  if (pair.at_window_boundary === true) return 'window-edge';
  if (pair.at_burn_boundary === true) return 'burn-instant';
  if (pair.at_window_boundary === false && pair.at_burn_boundary === false) return 'interior';
  return 'unknown';
}


// Step 40 uses the Step 39 per-row coverage status when available.
// The old Step 38 flags remain the fallback for the fixed-window endpoint.
export function secondaryCoverageStatus(pair) {
  if (!pair || finiteNumber(pair.miss_distance_m) === null) return 'unknown';
  const state = pair.coverage_status;
  if (state === 'interior_minimum') return 'interior';
  if (state === 'burn_instant_review') return 'burn-instant';
  if (['unresolved_start', 'unresolved_end', 'unresolved_boundary'].includes(state)) return 'window-edge';
  if (state !== undefined && state !== null) return 'unknown';
  return secondaryMinimumCoverage(pair);
}

export function secondaryCoverageLabel(pair) {
  if (pair?.coverage_status === 'unresolved_start') return 'Start edge: incomplete';
  if (pair?.coverage_status === 'unresolved_end') return 'End edge: incomplete';
  if (pair?.coverage_status === 'unresolved_boundary') return 'Window edge: incomplete';
  if (pair?.coverage_status === 'burn_instant_review') return 'Burn instant: review';
  if (pair?.coverage_status === 'interior_minimum') return 'Interior minimum';
  return {
    'window-edge': 'Window edge: incomplete',
    'burn-instant': 'Burn instant: review',
    interior: 'Interior minimum',
    unknown: 'Coverage unknown',
  }[secondaryMinimumCoverage(pair)];
}

export function adaptiveWindowSummary(response, scenario) {
  if (!response?.adaptive || scenario?.available !== true || !Array.isArray(scenario.pairs)) return null;
  const adaptive = response.adaptive;
  const initial = finiteNumber(adaptive.initial_window_minutes);
  const final = finiteNumber(adaptive.final_window_minutes);
  if (initial === null || final === null || final < initial) return null;
  const pairs = scenario.pairs;
  const start = pairs.filter((p) => p.coverage_status === 'unresolved_start').length;
  const end = pairs.filter((p) => p.coverage_status === 'unresolved_end').length;
  const boundaries = pairs.filter((p) => p.coverage_status === 'unresolved_boundary').length;
  const burns = pairs.filter((p) => p.coverage_status === 'burn_instant_review').length;
  const initialEnd = pairs.filter((p) => p.original_window_coverage_status === 'unresolved_end').length;
  const resolvedEnd = pairs.filter((p) =>
    p.original_window_coverage_status === 'unresolved_end' && p.coverage_status === 'interior_minimum'
  ).length;
  const movedWindow = pairs.filter((p) => {
    const delta = finiteNumber(p?.change_from_original_window_m);
    return delta !== null && Math.abs(delta) >= 0.0005;
  }).length;
  return {
    initialMinutes: initial,
    finalMinutes: final,
    addedMinutes: final - initial,
    iterations: finiteNumber(adaptive.iterations) ?? 0,
    initialEnd,
    resolvedEnd,
    unresolvedStart: start,
    unresolvedEnd: end,
    unresolvedOther: boundaries + burns,
    unresolvedTotal: start + end + boundaries + burns,
    movedWindow,
    atCap: final >= (finiteNumber(adaptive.maximum_horizon_minutes) ?? 60),
    stopReason: adaptive.stop_reason ?? 'not_reported',
  };
}

export function adaptiveStopDescription(window) {
  if (!window) return '';
  if (window.stopReason === 'no_end_edge_minima_remain') return 'No end-edge minima remain. Start-edge results may still be unresolved.';
  if (window.stopReason === 'maximum_horizon_reached_with_end_edge_minima') return 'The maximum 60-minute search ended with unresolved end-edge minima.';
  if (window.stopReason === 'maximum_horizon_reached') return 'The maximum search horizon was reached.';
  if (window.stopReason === 'no_end_edge_minima_to_extend') return 'No right-edge extension was needed.';
  return 'Review unresolved minima before drawing a conclusion.';
}

export function getSecondaryCase(response, caseId) {
  return Array.isArray(response?.scenarios)
    ? response.scenarios.find((item) => item?.case === caseId) || null
    : null;
}

const emptySummary = () => ({
  available: false, screened: 0, changed: 0, flagged: 0, newFlags: 0,
  boundaries: 0, windowEdges: 0, burnInstants: 0, interior: 0,
  unknownCoverage: 0, missingPairs: 0, nearest: null,
});

// Keep an absent/malformed scenario separate from a valid zero-flag scenario.
export function secondarySummary(scenario) {
  if (!scenario || scenario.available !== true) return emptySummary();
  const pairs = Array.isArray(scenario.pairs) ? scenario.pairs : [];
  const validPairs = pairs.filter((p) => finiteNumber(p?.miss_distance_m) !== null);
  const sorted = [...validPairs].sort((a, b) => a.miss_distance_m - b.miss_distance_m);
  const screened = finiteNumber(scenario.screened_pairs) ?? pairs.length;
  const coverage = validPairs.map(secondaryCoverageStatus);
  const windowEdges = coverage.filter((value) => value === 'window-edge').length;
  const burnInstants = coverage.filter((value) => value === 'burn-instant').length;
  return {
    available: true,
    screened,
    changed: validPairs.filter((p) => {
      const d = finiteNumber(p.change_from_baseline_m);
      return d !== null && Math.abs(d) >= 0.0005;
    }).length,
    flagged: validPairs.filter((p) => p.flagged_for_review === true).length,
    newFlags: validPairs.filter((p) => p.newly_flagged === true).length,
    boundaries: windowEdges + burnInstants,
    windowEdges,
    burnInstants,
    interior: coverage.filter((value) => value === 'interior').length,
    unknownCoverage: coverage.filter((value) => value === 'unknown').length,
    // An available response with missing pair rows should never look complete.
    missingPairs: Math.max(0, screened - validPairs.length),
    nearest: sorted[0] || null,
  };
}

// The banner is a statement about a FIXED window and the returned samples.
// It is never a spacecraft-safety decision or an uncertainty confidence score.
export function secondaryAssessment(summary) {
  if (!summary.available) return { status: 'unavailable', headline: 'Scenario unavailable', detail: '' };
  if (summary.flagged > 0 || summary.newFlags > 0) {
    return {
      status: 'flagged',
      headline: `${Math.max(summary.flagged, summary.newFlags)} secondary pair(s) flagged by the demonstration screening.`,
      detail: summary.windowEdges > 0
        ? `${summary.windowEdges} additional or overlapping closest approaches are at evaluation-window edges. Review their incomplete windows separately.`
        : 'Review flagged encounters. This geometric result is not a collision probability.',
    };
  }
  if (summary.missingPairs > 0 || summary.unknownCoverage > 0) {
    return {
      status: 'unknown',
      headline: 'Screening information is incomplete.',
      detail: `${summary.missingPairs} missing pair result(s) and ${summary.unknownCoverage} result(s) without boundary metadata. Refresh and inspect the API response.`,
    };
  }
  if (summary.windowEdges > 0) {
    return {
      status: 'limited',
      headline: 'Window-limited assessment. No returned pair crossed the demo threshold.',
      detail: `${summary.windowEdges} of ${summary.screened} closest approaches fall at the start or end of the analysis window. Their minima outside this window remain unresolved.`,
    };
  }
  if (summary.burnInstants > 0) {
    return {
      status: 'burn',
      headline: 'Burn-instant results need separate review.',
      detail: `${summary.burnInstants} closest approaches occur at a simulated impulse instant. These are piecewise-model transitions, not automatically incomplete time windows.`,
    };
  }
  return {
    status: 'interior',
    headline: 'No returned secondary pair crossed the demo threshold in this window.',
    detail: `All ${summary.interior} returned minima are interior to the evaluation window. This does not assess times outside the window, uncertainty, or collision probability.`,
  };
}

export function visibleSecondaryPairs(scenario, filter = 'nearest') {
  if (!scenario?.available || !Array.isArray(scenario.pairs)) return [];
  const items = scenario.pairs.filter((item) => item && finiteNumber(item.miss_distance_m) !== null);
  const subset = filter === 'changes'
    ? items.filter((p) => ['closer', 'farther', 'new-flag'].includes(secondaryImpact(p)))
    : filter === 'flags'
      ? items.filter((p) => p.flagged_for_review === true || p.newly_flagged === true)
      : filter === 'limited'
        ? items.filter((p) => ['window-edge', 'burn-instant', 'unknown'].includes(secondaryCoverageStatus(p)))
        : filter === 'window'
          ? items.filter((p) => {
              const delta = finiteNumber(p.change_from_original_window_m);
              return delta !== null && Math.abs(delta) >= 0.0005;
            })
          : items;
  return [...subset].sort((a, b) => {
    if (a.newly_flagged !== b.newly_flagged) return a.newly_flagged ? -1 : 1;
    return a.miss_distance_m - b.miss_distance_m;
  });
}
