import test from 'node:test';
import assert from 'node:assert/strict';
import { screeningView, caseView, windowView } from './screening.js';

const analysis = {
  screening_assessment: {
    status: 'review_required_window_incomplete',
    reason: 'Boundary encountered',
    screening_threshold_km: 0.1,
    unmaneuvered_miss_distance_km: 0.03325,
    screening_triggered: true,
    any_scenario_tca_at_window_boundary: true,
    automatic_maneuver_recommendation: false,
    case_comparisons: [
      { case: 'operator_a_only', effect: 'smaller_separation_in_window', comparison_preliminary: true },
      { case: 'operator_b_only', effect: 'larger_separation_in_window', comparison_preliminary: false },
    ],
  },
  evaluation_window: {
    duration_minutes: 30,
    right_extensions_used: 3,
    window_complete_for_all_cases: false,
    any_available_case_tca_at_window_boundary: true,
    window_identical_across_intent_revisions: true,
  },
  cases: [
    { case: 'neither', available: true, closest_approach: { miss_distance_km: 0.03325 } },
    { case: 'operator_a_only', available: true, closest_approach: { miss_distance_km: 0.020972, tca_at_window_boundary: true } },
    { case: 'operator_b_only', available: true, closest_approach: { miss_distance_km: 0.048 } },
    { case: 'both', available: false, reason: 'Burn outside fixed window', closest_approach: null },
  ],
};

test('review gate never claims automatic maneuver approval', () => {
  const view = screeningView(analysis);
  assert.equal(view.present, true);
  assert.equal(view.label, 'Review + incomplete window');
  assert.equal(view.baselineM, 33.25);
  assert.equal(view.thresholdM, 100);
  assert.equal(view.automaticRecommendation, false);
});

test('old backend schema displays unavailable rather than fabricated result', () => {
  const view = screeningView({ cases: [] });
  assert.equal(view.present, false);
  assert.equal(view.label, 'Screening unavailable');
  assert.equal(windowView({}).present, false);
});

test('candidate effects and preliminary caveats come from API', () => {
  assert.equal(caseView(analysis, 'operator_a_only').label, 'Smaller separation');
  assert.equal(caseView(analysis, 'operator_a_only').preliminary, true);
  assert.equal(caseView(analysis, 'operator_b_only').label, 'Larger separation');
  assert.equal(caseView(analysis, 'both').label, 'Not simulated');
  assert.match(caseView(analysis, 'both').reason, /outside fixed window/);
  assert.equal(caseView(analysis, 'neither').label, 'No-burn baseline');
});

test('fixed window boundary is flagged', () => {
  const view = windowView(analysis);
  assert.equal(view.incomplete, true);
  assert.equal(view.fixed, true);
  assert.equal(view.minutes, 30);
  assert.equal(view.extensions, 3);
});

test('available scenario differences fall back safely for old backend', () => {
  const older = { cases: [{ case: 'operator_a_only', available: true, closest_approach: { tca_at_window_boundary: false }, miss_distance_change_from_neither_km: -0.02 }] };
  assert.equal(caseView(older, 'operator_a_only').label, 'Smaller separation');
});
