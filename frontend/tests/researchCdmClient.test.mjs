import assert from 'node:assert/strict';
import test from 'node:test';
import {
  buildResearchCdmPayload, requestResearchCdmPc, ResearchCdmError,
  formatProbabilityFraction,
} from '../src/researchCdmClient.mjs';

const args = {
  apiKey: 'test-operator-key',
  cdmKvn: 'CCSDS_CDM_VERS = 1.0\n',
  hardBodyRadiusM: '2',
  radiusProvenance: 'synthetic_test_radius_only',
  assumeIndependentPositionErrors: true,
};
const okResult = {
  analysis_type: 'research_short_encounter_2d_pc',
  computed_collision_probability: 0.014713241588258485,
};

test('constructs exact research endpoint payload', () => {
  assert.deepEqual(buildResearchCdmPayload(args), {
    cdm_kvn: args.cdmKvn,
    hard_body_radius_m: 2,
    radius_provenance: args.radiusProvenance,
    assume_independent_position_errors: true,
  });
});

test('posts with connected operator key and no credential in JSON body', async () => {
  let captured;
  const output = await requestResearchCdmPc({
    ...args,
    fetchFn: async (path, options) => {
      captured = { path, options };
      return { ok: true, status: 200, json: async () => okResult };
    },
  });
  assert.equal(captured.path, '/api/v1/cdm/research/pc');
  assert.equal(captured.options.headers['X-Operator-Key'], args.apiKey);
  assert.equal(captured.options.credentials, 'omit');
  assert.equal(captured.options.cache, 'no-store');
  assert.equal(captured.options.method, 'POST');
  assert.ok(!JSON.stringify(JSON.parse(captured.options.body)).includes(args.apiKey));
  assert.equal(output.computed_collision_probability, okResult.computed_collision_probability);
});

test('missing operator key blocks requests', async () => {
  await assert.rejects(requestResearchCdmPc({ ...args, apiKey: '', fetchFn: () => { throw Error('fetch should not run'); } }), ResearchCdmError);
});

test('HBR and independence confirmation are required', () => {
  assert.throws(() => buildResearchCdmPayload({ ...args, hardBodyRadiusM: '' }), /radius/i);
  assert.throws(() => buildResearchCdmPayload({ ...args, hardBodyRadiusM: -1 }), /radius/i);
  assert.throws(() => buildResearchCdmPayload({ ...args, assumeIndependentPositionErrors: false }), /independent/i);
});

test('rejects oversized messages before fetch', async () => {
  await assert.rejects(requestResearchCdmPc({ ...args, cdmKvn: 'a'.repeat(1_000_001), fetchFn: () => { throw Error('fetch should not run'); } }), /1 MB/);
});

test('422 returns validation stage and safe message', async () => {
  await assert.rejects(
    requestResearchCdmPc({ ...args, fetchFn: async () => ({ ok: false, status: 422, json: async () => ({ detail: { code: 'CDM_VALIDATION_FAILED', message: 'Invalid covariance' } }) }) }),
    (error) => error.stage === 'CDM_VALIDATION_FAILED' && error.message === 'Invalid covariance'
  );
});

test('401 reports operator authorization failure', async () => {
  await assert.rejects(
    requestResearchCdmPc({ ...args, fetchFn: async () => ({ ok: false, status: 401, json: async () => ({ detail: 'Not authenticated' }) }) }),
    (error) => error.status === 401
  );
});

test('Vite HTML 404 reports proxy problem', async () => {
  await assert.rejects(
    requestResearchCdmPc({ ...args, fetchFn: async () => ({ ok: false, status: 404, json: async () => { throw Error('not JSON'); } }) }),
    /proxy/i
  );
});

test('rejects external URLs to protect operator key', async () => {
  await assert.rejects(requestResearchCdmPc({ ...args, endpoint: 'https://example.net/receive', fetchFn: () => { throw Error('no fetch'); } }), /same-origin/);
  await assert.rejects(requestResearchCdmPc({ ...args, endpoint: '//example.net/receive', fetchFn: () => { throw Error('no fetch'); } }), /same-origin/);
});

test('probabilities display as percent without invented risk label', () => {
  assert.equal(formatProbabilityFraction(okResult.computed_collision_probability), '1.471324%');
  assert.match(formatProbabilityFraction(1e-12), /e-12/);
  assert.equal(formatProbabilityFraction(null), 'Unavailable');
});
