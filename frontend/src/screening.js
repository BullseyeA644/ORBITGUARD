/**
 * Presentation helpers for Step 26A/26B screening outputs.
 * No collision probability is inferred. No maneuver is recommended here.
 * Every field is optional to support an older backend without crashing.
 */
const STATUS = {
  review_required: { label: 'Review required', tone: 'warning', guidance: 'Review orbit quality and uncertainty before maneuver planning.' },
  review_required_window_incomplete: { label: 'Review + incomplete window', tone: 'warning', guidance: 'Review the encounter and extend the analysis window.' },
  window_incomplete: { label: 'Window incomplete', tone: 'warning', guidance: 'A boundary closest approach prevents clearing this encounter.' },
  screening_not_flagged: { label: 'Not flagged in window', tone: 'teal', guidance: 'Continue monitoring. This is not an operational safety clearance.' },
  insufficient_data: { label: 'Insufficient data', tone: 'warning', guidance: 'Obtain a valid baseline before assessing the event.' },
};

export function screeningView(analysis) {
  const raw = analysis?.screening_assessment;
  const window = analysis?.evaluation_window;
  if (!raw || typeof raw !== 'object') {
    return {
      present: false,
      label: 'Screening unavailable',
      tone: 'neutral',
      guidance: 'The API has not returned screening_assessment. Confirm the Step 26A/26B backend is installed, then reconnect or refresh.',
      thresholdM: null,
      baselineM: null,
      explanation: null,
      window,
    };
  }
  const item = STATUS[raw.status] || { label: String(raw.status || 'Unknown assessment').replaceAll('_', ' '), tone: 'neutral', guidance: 'Review the assessment returned by the API.' };
  return {
    present: true,
    status: raw.status,
    label: item.label,
    tone: item.tone,
    guidance: item.guidance,
    explanation: raw.reason || null,
    thresholdM: Number.isFinite(raw.screening_threshold_km) ? raw.screening_threshold_km * 1000 : null,
    baselineM: Number.isFinite(raw.unmaneuvered_miss_distance_km) ? raw.unmaneuvered_miss_distance_km * 1000 : null,
    triggered: raw.screening_triggered,
    anyBoundary: raw.any_scenario_tca_at_window_boundary === true,
    automaticRecommendation: raw.automatic_maneuver_recommendation === true,
    window,
  };
}

export function caseView(analysis, caseKey) {
  const entry = analysis?.screening_assessment?.case_comparisons?.find((item) => item.case === caseKey);
  const scenario = analysis?.cases?.find((item) => item.case === caseKey);
  if (!scenario?.available || !scenario?.closest_approach) {
    return { label: 'Not simulated', tone: 'neutral', preliminary: false, reason: scenario?.reason || 'Active maneuver intent required' };
  }
  const boundary = scenario.closest_approach.tca_at_window_boundary === true || scenario.closest_approach.tca_at_burn_boundary === true;
  const preliminary = boundary || entry?.comparison_preliminary === true;
  if (caseKey === 'neither') return { label: 'No-burn baseline', tone: 'neutral', preliminary, reason: null };
  const effect = entry?.effect;
  if (effect === 'smaller_separation_in_window') return { label: 'Smaller separation', tone: 'warning', preliminary, reason: null };
  if (effect === 'larger_separation_in_window') return { label: 'Larger separation', tone: 'teal', preliminary, reason: null };
  if (effect === 'baseline_or_same_distance') return { label: 'Same separation', tone: 'neutral', preliminary, reason: null };
  // Graceful fallback while older API versions are still deployed.
  const change = scenario.miss_distance_change_from_neither_km;
  if (Number.isFinite(change)) {
    if (change < -0.000001) return { label: 'Smaller separation', tone: 'warning', preliminary, reason: null };
    if (change > 0.000001) return { label: 'Larger separation', tone: 'teal', preliminary, reason: null };
    return { label: 'Same separation', tone: 'neutral', preliminary, reason: null };
  }
  return { label: 'Comparison unavailable', tone: 'neutral', preliminary, reason: null };
}

export function windowView(analysis) {
  const window = analysis?.evaluation_window;
  if (!window) return { present: false, label: 'Window details unavailable', incomplete: null };
  const complete = window.window_complete_for_all_cases === true;
  const incomplete = window.window_complete_for_all_cases === false || window.any_available_case_tca_at_window_boundary === true;
  return {
    present: true,
    label: incomplete ? 'Boundary review required' : complete ? 'All TCAs inside window' : 'Window status unknown',
    incomplete,
    minutes: Number.isFinite(window.duration_minutes) ? window.duration_minutes : null,
    extensions: Number.isFinite(window.right_extensions_used) ? window.right_extensions_used : null,
    fixed: window.window_identical_across_intent_revisions === true,
    rawStatus: window.status || null,
  };
}
