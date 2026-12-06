import test from 'node:test';
import assert from 'node:assert/strict';
import {
  SECONDARY_CASES, formatChangeMeters, formatDistanceMeters, getSecondaryCase,
  secondaryImpact, secondarySummary, visibleSecondaryPairs,
} from './secondaryScreeningView.js';

const baseline = { case: 'neither', available: true, screened_pairs: 16, pairs: [
  { maneuvering_satellite_id: 10003, other_object_id: 90001, other_object_code: 'D1', miss_distance_m: 7336781.993, change_from_baseline_m: 0 },
  { maneuvering_satellite_id: 10005, other_object_id: 10006, other_object_code: 'B3', miss_distance_m: 694086.594, change_from_baseline_m: 0 },
] };
const aOnly = { case: 'operator_a_only', available: true, screened_pairs: 16, pairs: [
  { maneuvering_satellite_id: 10003, other_object_id: 90001, other_object_code: 'D1', miss_distance_m: 7336813.176, change_from_baseline_m: 31.183, flagged_for_review: false, newly_flagged: false },
  { maneuvering_satellite_id: 10003, other_object_id: 90002, other_object_code: 'D2', miss_distance_m: 8999678.295, change_from_baseline_m: 29.37, flagged_for_review: false, newly_flagged: false },
  { maneuvering_satellite_id: 10005, other_object_id: 10006, other_object_code: 'B3', miss_distance_m: 694086.594, change_from_baseline_m: 0, flagged_for_review: false, newly_flagged: false },
] };
const unavailable = { case: 'operator_b_only', available: false, reason: 'No active intent for satellite(s): 10005', pairs: [] };

test('all four case choices exist in the expected order', () => {
  assert.deepEqual(SECONDARY_CASES.map((c) => c.id), ['neither', 'operator_a_only', 'operator_b_only', 'both']);
});
test('human-friendly distance and signed delta formatting', () => {
  assert.equal(formatDistanceMeters(694086.594), '694.087 km');
  assert.equal(formatDistanceMeters(31.183), '31.183 m');
  assert.equal(formatChangeMeters(31.183), '+31.183 m');
  assert.equal(formatChangeMeters(-17.047), '−17.047 m');
  assert.equal(formatChangeMeters(0), '0 m');
  assert.equal(formatDistanceMeters(null), '—');
});
test('A2 maneuver reports changed pairs and unmodified B2 predictions', () => {
  assert.equal(secondarySummary(aOnly).changed, 2);
  assert.equal(secondarySummary(aOnly).newFlags, 0);
  assert.equal(secondarySummary(aOnly).nearest.other_object_code, 'B3');
  assert.deepEqual(visibleSecondaryPairs(aOnly, 'changes').map((p) => p.other_object_code), ['D1', 'D2']);
  assert.equal(secondaryImpact(aOnly.pairs[0]), 'farther');
  assert.equal(secondaryImpact(aOnly.pairs[2]), 'unchanged');
  assert.equal(visibleSecondaryPairs(aOnly, 'flags').length, 0);
});
test('no maneuver baseline and absent intent are distinct', () => {
  assert.equal(secondarySummary(baseline).available, true);
  assert.equal(secondarySummary(baseline).changed, 0);
  assert.equal(secondarySummary(unavailable).available, false);
  assert.deepEqual(visibleSecondaryPairs(unavailable), []);
  assert.equal(getSecondaryCase({scenarios: [baseline, aOnly, unavailable]}, 'operator_b_only')?.reason, unavailable.reason);
});
test('negative change and newly flagged encounter are prominent', () => {
  const sample = {case:'operator_a_only', available:true, pairs:[
    {miss_distance_m: 22, change_from_baseline_m: -78, newly_flagged:true, flagged_for_review:true},
    {miss_distance_m: 500, change_from_baseline_m: 20, newly_flagged:false, flagged_for_review:false},
  ]};
  assert.equal(secondaryImpact(sample.pairs[0]), 'new-flag');
  assert.equal(secondarySummary(sample).newFlags, 1);
  assert.equal(visibleSecondaryPairs(sample, 'flags').length, 1);
  assert.equal(visibleSecondaryPairs(sample, 'nearest')[0].newly_flagged, true);
});
test('invalid data does not crash list rendering helpers', () => {
  assert.deepEqual(visibleSecondaryPairs(null), []);
  assert.deepEqual(visibleSecondaryPairs({available:true,pairs:null}), []);
  assert.equal(secondarySummary(null).available, false);
  assert.equal(secondaryImpact({miss_distance_m:NaN}), 'unknown');
  assert.equal(getSecondaryCase(null, 'neither'), null);
});

// Step 38: a time-window edge is incomplete even with zero flagged encounters.
import { secondaryMinimumCoverage, secondaryAssessment } from './secondaryScreeningView.js';

test('Step 38 reflects 10 window-edge minima across 16 secondary comparisons', () => {
  const pairs = Array.from({length: 16}, (_, index) => ({
    maneuvering_satellite_id: index % 2 ? 10003 : 10005,
    other_object_id: 90001 + index,
    miss_distance_m: 694086.594 + index * 1000,
    change_from_baseline_m: index < 4 ? index + 1 : 0,
    flagged_for_review: false,
    newly_flagged: false,
    at_window_boundary: index < 10,
    at_burn_boundary: false,
  }));
  const result = secondarySummary({available:true,screened_pairs:16,pairs});
  assert.equal(result.interior, 6);
  assert.equal(result.windowEdges, 10);
  assert.equal(result.burnInstants, 0);
  assert.equal(result.changed, 4);
  assert.equal(result.flagged, 0);
  assert.equal(secondaryAssessment(result).status, 'limited');
  assert.match(secondaryAssessment(result).detail,/outside this window remain unresolved/i);
  assert.equal(visibleSecondaryPairs({available:true,pairs}, 'limited').length, 10);
});

test('Step 38 distinguishes burn-instant from time-window boundaries', () => {
  const burn = {
    miss_distance_m: 91,
    change_from_baseline_m: -2,
    at_window_boundary: false,
    at_burn_boundary: true,
  };
  const window = {...burn,at_window_boundary:true};
  assert.equal(secondaryMinimumCoverage(burn), 'burn-instant');
  assert.equal(secondaryMinimumCoverage(window), 'window-edge');
  const summary = secondarySummary({available:true,screened_pairs:1,pairs:[burn]});
  assert.equal(summary.windowEdges, 0);
  assert.equal(summary.burnInstants, 1);
  assert.equal(secondaryAssessment(summary).status,'burn');
});

test('Step 38 flags take priority over window limitations', () => {
  const s = secondarySummary({available:true,screened_pairs:1,pairs:[{
    miss_distance_m: 45,change_from_baseline_m:-30,
    flagged_for_review:true,newly_flagged:true,
    at_window_boundary:true,at_burn_boundary:false,
  }]});
  assert.equal(secondaryAssessment(s).status,'flagged');
  assert.equal(s.newFlags,1);
  assert.equal(s.windowEdges,1);
});

test('Step 38 never silently clears absent boundary metadata or pair rows', () => {
  const summary = secondarySummary({available:true,screened_pairs:2,pairs:[{
    miss_distance_m:500,change_from_baseline_m:0,
    at_window_boundary:false,
    // at_burn_boundary intentionally absent
  }]});
  assert.equal(summary.unknownCoverage,1);
  assert.equal(summary.missingPairs,1);
  assert.equal(secondaryAssessment(summary).status,'unknown');
  assert.equal(secondaryMinimumCoverage({miss_distance_m:500}),'unknown');
});

test('Step 38 complete interior result means complete within window only', () => {
  const summary = secondarySummary({available:true,screened_pairs:1,pairs:[{
    miss_distance_m:15000,change_from_baseline_m:0,
    at_window_boundary:false,at_burn_boundary:false,
  }]});
  assert.equal(secondaryAssessment(summary).status, 'interior');
  assert.match(secondaryAssessment(summary).detail,/does not assess times outside the window/i);
});

// Step 40: adaptively extended secondary windows and comparisons are separate
// from the within-one-window maneuver effect.
import {
  adaptiveWindowSummary, adaptiveStopDescription, secondaryCoverageStatus,
  secondaryCoverageLabel,
} from './secondaryScreeningView.js';

const adaptiveRows = [
  {maneuvering_satellite_id:10002,other_object_id:10006,miss_distance_m:817229.063,
    original_window_miss_distance_m:9219104.494,change_from_original_window_m:-8401875.431,
    baseline_miss_distance_m:817229.063,change_from_baseline_m:0,
    coverage_status:'interior_minimum',original_window_coverage_status:'unresolved_end',
    flagged_for_review:false,newly_flagged:false},
  {maneuvering_satellite_id:10001,other_object_id:90003,miss_distance_m:5961889.647,
    original_window_miss_distance_m:5961889.647,change_from_original_window_m:0,
    baseline_miss_distance_m:5961889.647,change_from_baseline_m:0,
    coverage_status:'unresolved_start',original_window_coverage_status:'unresolved_start',
    flagged_for_review:false,newly_flagged:false},
  {maneuvering_satellite_id:10001,other_object_id:10004,miss_distance_m:8030901,
    original_window_miss_distance_m:8030901,change_from_original_window_m:0,
    baseline_miss_distance_m:8030901,change_from_baseline_m:0,
    coverage_status:'interior_minimum',original_window_coverage_status:'interior_minimum',
    flagged_for_review:false,newly_flagged:false},
];
const extendedCase = {case:'neither',available:true,screened_pairs:3,pairs:adaptiveRows};
const extendedResponse = {adaptive:{
  initial_window_minutes:15,final_window_minutes:30,iterations:1,
  maximum_horizon_minutes:60,stop_reason:'no_end_edge_minima_remain',
}};

test('Step 40 reads real Step 39 response shapes and preserves separate changes', () => {
  const a = adaptiveWindowSummary(extendedResponse, extendedCase);
  assert.equal(a.initialMinutes, 15);
  assert.equal(a.finalMinutes, 30);
  assert.equal(a.addedMinutes, 15);
  assert.equal(a.initialEnd, 1);
  assert.equal(a.resolvedEnd, 1);
  assert.equal(a.unresolvedStart, 1);
  assert.equal(a.unresolvedEnd, 0);
  assert.equal(a.unresolvedTotal, 1);
  assert.equal(a.movedWindow, 1);
  assert.match(adaptiveStopDescription(a), /No end-edge minima remain/);
  assert.equal(secondarySummary(extendedCase).windowEdges, 1);
  assert.equal(secondarySummary(extendedCase).interior, 2);
  assert.equal(secondarySummary(extendedCase).changed, 0);
  assert.equal(visibleSecondaryPairs(extendedCase, 'window').length, 1);
  assert.equal(visibleSecondaryPairs(extendedCase, 'changes').length, 0);
  assert.equal(formatChangeMeters(adaptiveRows[0].change_from_original_window_m), '−8,401.875 km');
});

test('Step 40 preserves start and end edge identity on extended rows', () => {
  assert.equal(secondaryCoverageStatus(adaptiveRows[1]), 'window-edge');
  assert.equal(secondaryCoverageLabel(adaptiveRows[1]), 'Start edge: incomplete');
  assert.equal(secondaryCoverageLabel({...adaptiveRows[1],coverage_status:'unresolved_end'}), 'End edge: incomplete');
  assert.equal(secondaryCoverageLabel(adaptiveRows[0]), 'Interior minimum');
  assert.equal(visibleSecondaryPairs(extendedCase,'limited').length,1);
});

test('Step 40 flags remain visible after extension', () => {
  const pairs = [...adaptiveRows, {...adaptiveRows[0],other_object_id:90004,
    miss_distance_m:25,change_from_baseline_m:-100,newly_flagged:true,flagged_for_review:true}];
  const changed = {case:'operator_a_only',available:true,screened_pairs:4,pairs};
  assert.equal(secondarySummary(changed).newFlags,1);
  assert.equal(secondaryAssessment(secondarySummary(changed)).status,'flagged');
  assert.equal(visibleSecondaryPairs(changed,'flags').length,1);
  assert.equal(visibleSecondaryPairs(changed,'changes').length,1);
});

test('Step 40 never pretends absent adaptive data is complete', () => {
  assert.equal(adaptiveWindowSummary(null, extendedCase), null);
  assert.equal(adaptiveWindowSummary(extendedResponse, null), null);
  assert.equal(adaptiveWindowSummary({adaptive:{initial_window_minutes:30,final_window_minutes:15}},extendedCase),null);
  assert.equal(adaptiveWindowSummary(extendedResponse,{available:false,pairs:[]}),null);
});

test('Step 40 warns when the 60-minute cap leaves right-edge minima', () => {
  const capped = adaptiveWindowSummary({adaptive:{initial_window_minutes:15,
    final_window_minutes:60,iterations:3,maximum_horizon_minutes:60,
    stop_reason:'maximum_horizon_reached_with_end_edge_minima'}},
    {available:true,pairs:[{coverage_status:'unresolved_end',original_window_coverage_status:'unresolved_end'}]});
  assert.equal(capped.unresolvedEnd,1);
  assert.equal(capped.atCap,true);
  assert.match(adaptiveStopDescription(capped), /maximum 60-minute search ended/);
});
