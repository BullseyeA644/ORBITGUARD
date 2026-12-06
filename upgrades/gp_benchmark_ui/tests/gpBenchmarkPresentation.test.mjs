import test from 'node:test';
import assert from 'node:assert/strict';
import {describeBenchmark} from '../src/gpBenchmarkPresentation.mjs';

const data = {
  benchmark: 'controlled_feature_perturbation_only',
  rules: {injected_total: 100, injected_detected: 20, normal_total: 100, normal_false_alerts: 3},
  isolation_forest: {injected_total: 100, injected_detected: 30, normal_total: 100, normal_false_alerts: 4},
};

test('counts detected, missed, and false alerts', () => {
  const x = describeBenchmark(data);
  assert.deepEqual(x.rules, {detected: 20, missed: 80, falseAlerts: 3});
  assert.deepEqual(x.ml, {detected: 30, missed: 70, falseAlerts: 4});
  assert.equal(x.injectedTotal, 100);
  assert.equal(x.normalTotal, 100);
});
test('interpretation is balanced and synthetic-only', () => {
  const x = describeBenchmark(data);
  assert.match(x.explanation, /10 more injected/);
  assert.match(x.explanation, /1 more false/);
  assert.match(x.explanation, /not evidence/);
});
test('handles reversed performance fairly', () => {
  const x = describeBenchmark({...data, isolation_forest: {...data.isolation_forest, injected_detected: 15, normal_false_alerts: 2}});
  assert.match(x.explanation, /5 fewer injected/);
  assert.match(x.explanation, /1 fewer false/);
});
test('rejects inconsistent benchmark totals and invalid counts', () => {
  assert.equal(describeBenchmark({...data, isolation_forest: {...data.isolation_forest, injected_total: 200}}), null);
  assert.equal(describeBenchmark({...data, rules: {...data.rules, injected_detected: -2}}), null);
  assert.equal(describeBenchmark({...data, rules: {...data.rules, normal_false_alerts: 102}}), null);
  assert.equal(describeBenchmark({}), null);
});
test('does not invent unseen cases when data are absent', () => {
  assert.equal(describeBenchmark({benchmark: data.benchmark, rules: {recall: .2}, isolation_forest: {recall: .3}}), null);
});
