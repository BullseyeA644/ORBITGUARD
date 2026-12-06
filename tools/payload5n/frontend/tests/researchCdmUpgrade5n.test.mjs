import assert from 'node:assert/strict';
import test from 'node:test';
import {
  HYPOTHETICAL_RADII_M,
  HYPOTHETICAL_RADIUS_PROVENANCE,
  runResearchRadiusSensitivity,
} from '../src/researchCdmSensitivity.mjs';

const normalResult = {
  analysis_type: 'research_short_encounter_2d_pc',
  status: 'research_estimate_unverified_input',
  computed_collision_probability: 0.01,
  operational_clearance: false,
  automatic_maneuver_recommendation: false,
};

const base = {
  apiKey: 'test-operator-placeholder',
  cdmKvn: 'test-CDM-placeholder',
  assumeIndependentPositionErrors: true,
};

test('fixed hypothetical radii are 1, 2 and 5 m', () => {
  assert.deepEqual([...HYPOTHETICAL_RADII_M], [1, 2, 5]);
  assert.equal(Object.isFrozen(HYPOTHETICAL_RADII_M), true);
});

test('sensitivity sends three consecutive same-origin research calls', async () => {
  const seen = [];
  const rows = await runResearchRadiusSensitivity({
    ...base,
    requestFn: async (args) => {
      seen.push(args);
      return { ...normalResult, computed_collision_probability: args.hardBodyRadiusM / 100 };
    },
  });
  assert.deepEqual(rows.map((row) => row.radiusM), [1, 2, 5]);
  assert.deepEqual(rows.map((row) => row.result.computed_collision_probability), [.01, .02, .05]);
  assert.deepEqual(seen.map((call) => call.hardBodyRadiusM), [1, 2, 5]);
  assert.ok(seen.every((call) => call.radiusProvenance === HYPOTHETICAL_RADIUS_PROVENANCE));
  assert.ok(seen.every((call) => call.apiKey === base.apiKey));
});

test('missing independence opt-in blocks before any request', async () => {
  let calls = 0;
  await assert.rejects(
    runResearchRadiusSensitivity({ ...base, assumeIndependentPositionErrors: false, requestFn: async () => { calls++; } }),
    /Confirm the independent-position-error assumption/,
  );
  assert.equal(calls, 0);
});

test('abort signal prevents all requests', async () => {
  const ac = new AbortController();
  ac.abort();
  let calls = 0;
  await assert.rejects(
    runResearchRadiusSensitivity({ ...base, signal: ac.signal, requestFn: async () => { calls++; } }),
    { name: 'AbortError' },
  );
  assert.equal(calls, 0);
});

test('abort between radii stops remaining requests', async () => {
  const ac = new AbortController();
  const seen = [];
  await assert.rejects(runResearchRadiusSensitivity({
    ...base, signal: ac.signal,
    requestFn: async (args) => {
      seen.push(args.hardBodyRadiusM);
      ac.abort();
      return normalResult;
    },
  }), { name: 'AbortError' });
  assert.deepEqual(seen, [1]);
});

test('API or numerical failure stops sweep without treating error as zero', async () => {
  const seen = [];
  await assert.rejects(runResearchRadiusSensitivity({
    ...base,
    requestFn: async (args) => {
      seen.push(args.hardBodyRadiusM);
      if (args.hardBodyRadiusM === 2) throw new Error('Numerical integration failure');
      return normalResult;
    },
  }), /Numerical integration failure/);
  assert.deepEqual(seen, [1, 2]);
});

test('research-only decision flags are mandatory', async () => {
  await assert.rejects(runResearchRadiusSensitivity({
    ...base,
    requestFn: async () => ({ ...normalResult, operational_clearance: true }),
  }), /unsafe decision flags/);
});

test('numerically unresolvable bound remains a bound, not zero Pc', async () => {
  const rows = await runResearchRadiusSensitivity({
    ...base,
    requestFn: async () => ({
      ...normalResult, status: 'numerically_unresolvable',
      computed_collision_probability: null,
      log10_probability_upper_bound: -300,
      bound_is_probability_estimate: false,
    }),
  });
  assert.ok(rows.every((row) => row.result.computed_collision_probability === null));
  assert.ok(rows.every((row) => row.result.bound_is_probability_estimate === false));
});
