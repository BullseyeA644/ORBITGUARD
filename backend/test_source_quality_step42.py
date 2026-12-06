"""Isolated Step 42 unit tests, with no real database or server required."""
from datetime import datetime, timezone
from app.models.orbit_solution import OrbitSolution
from app.services.source_quality import build_source_quality

EPOCH = datetime(2026, 11, 12, 17, 0, tzinfo=timezone.utc)

def record(norad_id, source_id):
    return OrbitSolution(
        solution_id=f'{source_id}-{norad_id}', norad_id=norad_id,
        source_id=source_id, source_kind='simulation', dependency_group='shared_demo',
        epoch_utc=EPOCH, frame='GCRS', representation='STATE_VECTOR',
        data={'position_km': {'x': 7000, 'y': 0, 'z': 0},
              'velocity_km_s': {'vx': 0, 'vy': 7.5, 'vz': 0}},
        is_hypothetical=True,
    )

primary = {'scenario': {'scenario_type': 'crossing_orbits'}}
rows = [
    {'case': 'neither', 'comparison': {
        'available': True, 'needs_review': True,
        'threshold_classification_disagreement': True,
        'miss_distance_disagreement': True,
        'tca_disagreement': False, 'window_limited': False,
    }},
    {'case': 'operator_a_only', 'comparison': {'available': False, 'needs_review': False}},
    {'case': 'operator_b_only', 'comparison': {'available': False, 'needs_review': False}},
    {'case': 'both', 'comparison': {'available': False, 'needs_review': False}},
]
a = record(10001, 'nominal')
b = record(10002, 'nominal')
b_alt = record(10002, 'controlled_alt')
result = build_source_quality(primary=primary, orbit_a=a, orbit_b=b,
                              alternative_b=b_alt, comparison_rows=rows)
assert result['source_independence']['status'] == 'not_independent'
assert result['source_independence']['verified_independent_observation_count'] == 0
assert result['data_freshness']['status'] == 'not_verifiable_synthetic'
assert result['uncertainty']['status'] == 'unquantified_missing_covariance'
assert result['uncertainty']['collision_probability'] is None
assert result['reconciliation']['can_average_distances'] is False
assert result['reconciliation']['can_weight_by_confidence'] is False
assert result['reconciliation']['can_issue_operational_clearance'] is False
assert result['reconciliation']['case_assessments'][0]['reason_codes'] == [
    'threshold_classification_disagreement', 'miss_distance_disagreement']
assert result['reconciliation']['case_assessments'][1]['action'] == 'scenario_unavailable'
assert result['reference_epoch_utc'] == EPOCH.isoformat()
assert all(item['observation_timestamp_utc'] is None
           for src in result['solutions'] for item in src['records'])
assert all(item['position_uncertainty_1sigma_m'] is None
           for src in result['solutions'] for item in src['records'])
assert result == build_source_quality(primary=primary, orbit_a=a, orbit_b=b,
                                      alternative_b=b_alt, comparison_rows=rows)
print('STEP 42 SOURCE PROVENANCE AND UNCERTAINTY GATES SUCCESSFUL!')
