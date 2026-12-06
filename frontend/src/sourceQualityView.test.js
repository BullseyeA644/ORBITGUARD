import test from 'node:test';
import assert from 'node:assert/strict';
import { sourceQualityView, sourceGateCase, utcTimeLabel } from './sourceQualityView.js';
const data = {
  source_quality: {
    schema_version: 1,
    evidence_type: 'controlled_correlated_synthetic_states',
    reference_epoch_utc: '2026-11-12T17:00:00+00:00',
    solutions: [
      { comparison_source_id: 'nominal_synthetic', records: [{ role: 'operator_a', source_id: 'nominal' }] },
      { comparison_source_id: 'controlled_alternative', records: [{ role: 'operator_b', source_id: 'alt' }] },
    ],
    source_independence: { status: 'not_independent' },
    data_freshness: { status: 'not_verifiable_synthetic' },
    uncertainty: { status: 'unquantified_missing_covariance', collision_probability: null },
    reconciliation: { can_average_distances: false, can_issue_operational_clearance: false,
      case_assessments: [{ case: 'neither', action: 'review_synthetic_disagreement', reason_codes: ['threshold_classification_disagreement'] }] },
  },
};
test('no synthetic data looks like two independent observations', () => {
  const view = sourceQualityView(data);
  assert.equal(view.independent, false);
  assert.equal(view.canAverage, false);
  assert.equal(view.canClear, false);
  assert.match(view.freshnessText, /Not assessable/);
  assert.match(view.uncertaintyText, /covariance missing/);
});
test('source metadata is from explicit response fields', () => {
  const view = sourceQualityView(data);
  assert.equal(view.nominal[0].source_id, 'nominal');
  assert.equal(view.alternate[0].source_id, 'alt');
  assert.equal(sourceGateCase(view, 'neither').action, 'review_synthetic_disagreement');
  assert.equal(sourceGateCase(view, 'both'), null);
});
test('legacy responses without provenance remain missing, never healthy', () => {
  assert.equal(sourceQualityView({ sources: [] }), null);
  assert.equal(sourceQualityView(null), null);
});
test('invalid timestamps never become fabricated dates', () => {
  assert.equal(utcTimeLabel(null), 'Not provided');
  assert.equal(utcTimeLabel('bad-date'), 'Not provided');
});
test('malformed metadata fails closed', () => {
  assert.equal(sourceQualityView({source_quality:{schema_version:1,solutions:[]}}),null);
});
