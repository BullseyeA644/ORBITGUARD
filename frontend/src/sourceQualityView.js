// Step 42. Read only explicit provenance and uncertainty metadata.
// Missing information is unknown, never zero risk or fresh observations.
export function sourceQualityView(data) {
  const quality = data?.source_quality;
  if (!quality || quality.schema_version !== 1) return null;
  const nominal = quality.solutions?.find((s) => s.comparison_source_id === 'nominal_synthetic');
  const alternate = quality.solutions?.find((s) => s.comparison_source_id === 'controlled_alternative');
  if (!nominal?.records || !alternate?.records) return null;
  const independence = quality.source_independence || {};
  const freshness = quality.data_freshness || {};
  const uncertainty = quality.uncertainty || {};
  const reconciliation = quality.reconciliation || {};
  return {
    nominal: nominal.records,
    alternate: alternate.records,
    referenceEpoch: quality.reference_epoch_utc ?? null,
    independent: independence.status === 'verified_independent',
    independenceText: independence.status === 'not_independent'
      ? 'Shared synthetic source basis' : 'Independence not verified',
    freshnessText: freshness.status === 'not_verifiable_synthetic'
      ? 'Not assessable from simulated states' : 'Observation freshness unknown',
    uncertaintyText: uncertainty.status === 'unquantified_missing_covariance'
      ? 'Unquantified, covariance missing' : 'Uncertainty not verified',
    canAverage: reconciliation.can_average_distances === true,
    canClear: reconciliation.can_issue_operational_clearance === true,
    caseAssessments: Array.isArray(reconciliation.case_assessments)
      ? reconciliation.case_assessments : [],
    sourceBasis: quality.evidence_type || 'unknown',
  };
}

export function sourceGateCase(view, label) {
  if (!view) return null;
  return view.caseAssessments.find((row) => row.case === label) ?? null;
}

export function utcTimeLabel(value) {
  if (!value) return 'Not provided';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? 'Not provided' : parsed.toLocaleString();
}
