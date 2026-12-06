import assert from 'node:assert/strict';
import test from 'node:test';
import { requestResearchCdmPc } from '../src/researchCdmClient.mjs';
import { presentResearchPc, SYNTHETIC_EXTREME_TAIL_CDM } from '../src/researchCdmPresentation.mjs';
import { SYNTHETIC_RESEARCH_CDM } from '../src/researchCdmSample.mjs';

const args = {
  apiKey: 'local-test-key',
  cdmKvn: SYNTHETIC_RESEARCH_CDM,
  hardBodyRadiusM: '2',
  radiusProvenance: 'synthetic_test_radius_only',
  assumeIndependentPositionErrors: true,
};
const normal = {
  analysis_type: 'research_short_encounter_2d_pc',
  status: 'research_estimate_unverified_input',
  computed_collision_probability: 0.014713241588258485,
};
const tail = {
  analysis_type: 'research_short_encounter_2d_pc',
  status: 'numerically_unresolvable',
  computed_collision_probability: null,
  log10_probability_upper_bound: -434124.3310005514,
  bound_method: 'gaussian_projection_halfspace_logcdf',
  bound_is_probability_estimate: false,
  operational_clearance: false,
  automatic_maneuver_recommendation: false,
};
const mock = (body) => async () => ({
  ok: true,
  status: 200,
  json: async () => body,
});

test('original numeric Pc response remains accepted by the client', async () => {
  const response = await requestResearchCdmPc({ ...args, fetchFn: mock(normal) });
  assert.equal(response.computed_collision_probability, normal.computed_collision_probability);
});

test('valid 5L extreme-tail response reaches the React client', async () => {
  const response = await requestResearchCdmPc({ ...args, fetchFn: mock(tail) });
  assert.strictEqual(response.computed_collision_probability, null);
  assert.equal(response.log10_probability_upper_bound, -434124.3310005514);
});

test('unmarked null computed Pc remains rejected', async () => {
  await assert.rejects(requestResearchCdmPc({ ...args, fetchFn: mock({ ...normal, computed_collision_probability: null }) }), /Unexpected research Pc response/);
});

test('missing logarithmic bound rejected', async () => {
  const response = { ...tail };
  delete response.log10_probability_upper_bound;
  await assert.rejects(requestResearchCdmPc({ ...args, fetchFn: mock(response) }), /Unexpected research Pc response/);
});

test('invalid bounds rejected, including positive and NaN', async () => {
  for (const log10_probability_upper_bound of [0, 1, NaN, Infinity, 'not-a-number']) {
    await assert.rejects(requestResearchCdmPc({ ...args, fetchFn: mock({ ...tail, log10_probability_upper_bound }) }), /Unexpected research Pc response/);
  }
});

test('bound cannot be mislabeled as computed probability', async () => {
  await assert.rejects(requestResearchCdmPc({ ...args, fetchFn: mock({ ...tail, bound_is_probability_estimate: true }) }), /Unexpected research Pc response/);
});

test('unknown bound method rejected', async () => {
  await assert.rejects(requestResearchCdmPc({ ...args, fetchFn: mock({ ...tail, bound_method: 'unknown' }) }), /Unexpected research Pc response/);
});

test('research-only flags must be disabled for tail response', async () => {
  await assert.rejects(requestResearchCdmPc({ ...args, fetchFn: mock({ ...tail, operational_clearance: true }) }), /Unexpected research Pc response/);
  await assert.rejects(requestResearchCdmPc({ ...args, fetchFn: mock({ ...tail, automatic_maneuver_recommendation: true }) }), /Unexpected research Pc response/);
});

test('out-of-range normal Pc rejected', async () => {
  for (const value of [-1, 0, 1.01, Infinity]) {
    await assert.rejects(requestResearchCdmPc({ ...args, fetchFn: mock({ ...normal, computed_collision_probability: value }) }), /Unexpected research Pc response/);
  }
});

test('normal presentation preserves the prior 1.471324% display', () => {
  const display = presentResearchPc(normal);
  assert.equal(display.isTail, false);
  assert.equal(display.displayedPc, '1.471324%');
  assert.equal(display.log10UpperBound, null);
});

test('tail presentation shows upper bound, never a zero percent', () => {
  const display = presentResearchPc(tail);
  assert.equal(display.isTail, true);
  assert.equal(display.displayedPc, 'Numerically unresolvable');
  assert.equal(display.log10UpperBound, '-434124.3310');
  assert.match(display.subtitle, /not zero risk/i);
  assert.doesNotMatch(display.displayedPc, /0%/);
});

test('unrecognized null response never becomes zero-risk label', () => {
  const display = presentResearchPc({ ...normal, computed_collision_probability: null });
  assert.equal(display.displayedPc, 'Not calculated');
  assert.equal(display.isTail, false);
});

test('synthetic extreme-tail fixture is different and retains both objects', () => {
  assert.match(SYNTHETIC_EXTREME_TAIL_CDM, /^MISS_DISTANCE = 10000\.0 \[m\]$/m);
  assert.match(SYNTHETIC_EXTREME_TAIL_CDM, /^X = 7010\.0 \[km\]$/m);
  assert.match(SYNTHETIC_EXTREME_TAIL_CDM, /^OBJECT = OBJECT1$/m);
  assert.match(SYNTHETIC_EXTREME_TAIL_CDM, /^OBJECT = OBJECT2$/m);
  assert.notEqual(SYNTHETIC_EXTREME_TAIL_CDM, SYNTHETIC_RESEARCH_CDM);
  assert.match(SYNTHETIC_RESEARCH_CDM, /^MISS_DISTANCE = 10\.0 \[m\]$/m);
});
