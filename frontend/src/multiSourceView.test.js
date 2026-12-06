import test from 'node:test';
import assert from 'node:assert/strict';
import {
  isMatchingAssessment, getSourceCase, classifyDistance, sourceCaseView,
  multiSourceSummary, distanceBars, formatMeters, formatSignedMeters,
  formatSignedSeconds,
} from './multiSourceView.js';

function sample({ thresholdMismatch = true, boundary = false, needsReview = true } = {}) {
  const primary = { available: true, reason: null, closest_approach: {
    miss_distance_m: 25.0, tca_utc: '2026-11-12T10:10:00+00:00',
    at_window_boundary: false, at_burn_boundary: false,
  } };
  const alt = { available: true, reason: null, closest_approach: {
    miss_distance_m: 295.944, tca_utc: '2026-11-12T10:10:12+00:00',
    at_window_boundary: boundary, at_burn_boundary: false,
  } };
  return {
    event_id: 'DEMO-T', event_version: 2,
    demo_screening_threshold_m: 100,
    source_independence_verified: false, orbital_covariance_available: false,
    sources: [
      {label:'Nominal simulated solution', is_independent_observation: false},
      {label:'Controlled alternate simulated solution', is_independent_observation: false},
    ],
    cases: [
      {case:'neither', nominal_source: primary, alternative_source: alt, comparison: {
        available:true, delta_miss_distance_m:270.944, delta_tca_seconds:12,
        threshold_classification_disagreement:thresholdMismatch,
        miss_distance_disagreement:true, tca_disagreement:false, window_limited:boundary,
        needs_review:needsReview,
      }},
      {case:'operator_a_only', nominal_source:{available:false,reason:'No active intent for satellite(s): 10001'},
       alternative_source:{available:false,reason:'No active intent for satellite(s): 10001'},
       comparison:{available:false,needs_review:false}},
    ],
  };
}

test('rejects stale event and stale version', () => {
  const x = sample();
  assert.equal(isMatchingAssessment(x,'DEMO-T',2),true);
  assert.equal(isMatchingAssessment(x,'DEMO-X',2),false);
  assert.equal(isMatchingAssessment(x,'DEMO-T',3),false);
  assert.equal(isMatchingAssessment({...x,cases:null},'DEMO-T',2),false);
});
test('selects matching source scenario', () => {
  assert.equal(getSourceCase(sample(),'neither').case,'neither');
  assert.equal(getSourceCase(sample(),'both'),null);
});
test('correctly shows 25 m versus 295.944 m and review flag', () => {
  const x=sourceCaseView(getSourceCase(sample(),'neither'),100);
  assert.equal(x.available,true);
  assert.equal(x.nominalM,25);
  assert.equal(x.alternateM,295.944);
  assert.equal(x.deltaM,270.944);
  assert.equal(x.nominalClass,'below');
  assert.equal(x.alternateClass,'above');
  assert.equal(x.status,'review');
  assert.deepEqual(x.flags,['Different threshold classification','Miss-distance disagreement']);
});
test('availability is explicit if no maneuver intent exists', () => {
  const x=sourceCaseView(getSourceCase(sample(),'operator_a_only'),100);
  assert.equal(x.available,false);
  assert.match(x.reason,/10001/);
});
test('boundary warning appears without treating a result as cleared', () => {
  const x=sourceCaseView(getSourceCase(sample({boundary:true}),'neither'),100);
  assert.equal(x.boundaryLimited,true);
  assert.ok(x.flags.includes('Window or maneuver boundary'));
});
test('source independence is not inferred from having two source labels', () => {
  const x=multiSourceSummary(sample());
  assert.deepEqual(x,{available:1,review:1,classification:1,independent:false,hasCovariance:false});
});
test('both independent flags must be verified to label independent', () => {
  const d=sample(); d.source_independence_verified=true;
  assert.equal(multiSourceSummary(d).independent,false);
  d.sources.forEach(s=>{s.is_independent_observation=true;});
  assert.equal(multiSourceSummary(d).independent,true);
});
test('threshold classification treats equality as above boundary', () => {
  assert.equal(classifyDistance(99.999,100),'below');
  assert.equal(classifyDistance(100,100),'above');
  assert.equal(classifyDistance(null,100),'unknown');
});
test('distance scale respects two nonzero values and max 100 percent', () => {
  const bars=distanceBars(sourceCaseView(getSourceCase(sample(),'neither'),100));
  assert.equal(bars.alternate,100);
  assert.ok(bars.nominal > 8 && bars.nominal < 9);
});
test('positive/negative distance signs are accurate',()=>{
  assert.equal(formatSignedMeters(12.3),'+12.300 m');
  assert.equal(formatSignedMeters(-12.3),'−12.300 m');
  assert.equal(formatSignedMeters(0),'0.000 m');
});
test('large distances are displayed in kilometres',()=>{
  assert.equal(formatMeters(3245361.565),'3,245.362 km');
});
test('TCA delta shows sign and seconds',()=>{
  assert.equal(formatSignedSeconds(12),'+12.000 s');
  assert.equal(formatSignedSeconds(-3.05),'−3.050 s');
});
test('no-data never looks like 0 metres',()=>{
  assert.equal(formatMeters(undefined),'—');
  assert.equal(formatSignedMeters(undefined),'—');
  assert.equal(distanceBars(null).nominal,0);
});
test('all cases can be available without changing summary source dependency',()=>{
  const d=sample(); const base=d.cases[0];
  d.cases=Array.from({length:4}, (_,i)=>({...base,case:['neither','operator_a_only','operator_b_only','both'][i]}));
  assert.deepEqual(multiSourceSummary(d),{available:4,review:4,classification:4,independent:false,hasCovariance:false});
});
