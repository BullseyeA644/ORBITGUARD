/** Present synthetic benchmark counts without inferring operational ML accuracy. */
function validCount(value) {
  return Number.isInteger(value) && value >= 0 ? value : null;
}

export function describeBenchmark(benchmark) {
  const rules = benchmark?.rules;
  const ml = benchmark?.isolation_forest;
  if (!rules || !ml || benchmark?.benchmark !== 'controlled_feature_perturbation_only') return null;
  const injectedTotal = validCount(rules.injected_total);
  const normalTotal = validCount(rules.normal_total);
  const rDetected = validCount(rules.injected_detected);
  const mDetected = validCount(ml.injected_detected);
  const rFalse = validCount(rules.normal_false_alerts);
  const mFalse = validCount(ml.normal_false_alerts);
  if (injectedTotal === null || injectedTotal < 1 || normalTotal === null || normalTotal < 1 ||
      ml.injected_total !== injectedTotal || ml.normal_total !== normalTotal ||
      [rDetected, mDetected, rFalse, mFalse].some(v => v === null) ||
      rDetected > injectedTotal || mDetected > injectedTotal ||
      rFalse > normalTotal || mFalse > normalTotal) return null;
  const detectedDifference = mDetected - rDetected;
  const falseDifference = mFalse - rFalse;
  const detectionText = detectedDifference === 0
    ? 'Both methods detected the same number of injected changes.'
    : `Isolation Forest detected ${Math.abs(detectedDifference)} ${detectedDifference > 0 ? 'more' : 'fewer'} injected changes than rules.`;
  const alertText = falseDifference === 0
    ? 'Both methods produced the same number of false alerts.'
    : `Isolation Forest generated ${Math.abs(falseDifference)} ${falseDifference > 0 ? 'more' : 'fewer'} false alerts.`;
  return {
    injectedTotal, normalTotal,
    rules: {detected: rDetected, missed: injectedTotal - rDetected, falseAlerts: rFalse},
    ml: {detected: mDetected, missed: injectedTotal - mDetected, falseAlerts: mFalse},
    explanation: `${detectionText} ${alertText} Synthetic feature experiment only, not evidence of superior performance on real orbital data.`,
  };
}
