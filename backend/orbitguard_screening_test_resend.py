"""Isolated regression check for OrbitGuard real SGP4 screening checkpoint 1.

Run from the project's backend directory after replacing app/services/real_sgp4_screening.py:
    .\\venv\\Scripts\\python.exe test_real_sgp4_screening_checkpoint1.py

No network calls, no production DB changes, uses temporary cache and mock states.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.real_sgp4_screening import screen_real_station_catalog

START = datetime(2026, 11, 13, 10, 0, tzinfo=timezone.utc)


def fake_state(object_id, instant):
    elapsed = (instant - START).total_seconds()
    if object_id == 1:
        return (7000., 0., 0.), (0., 0., 0.)
    if object_id == 2:  # persistently separated 50m and co-moving
        return (7000.05, 0., 0.), (0., 0., 0.)
    if object_id == 3:  # monotonically approaching, closest at window edge
        return (7001. - 0.0001 * elapsed, 0., 0.), (-0.0001, 0., 0.)
    if object_id == 4:  # actual interior minimum at t=312s
        return (7000. + .01 * (elapsed - 312.), 0., 0.), (.01, 0., 0.)
    raise AssertionError(object_id)


def run():
    with TemporaryDirectory(prefix='orbitguard_real_screen_test_') as temporary:
        folder = Path(temporary)
        rows = [{'NORAD_CAT_ID': n} for n in [1, 2, 3, 4, 1]]
        raw = json.dumps(rows).encode('utf-8')
        (folder / 'celestrak_gp_stations_original_response.json').write_bytes(raw)
        catalog = {
            'response_sha256': sha256(raw).hexdigest(),
            'records': [{
                'norad_id': n,
                'name': f'Test satellite {n}',
                'element_epoch_category': 'epoch_fresh',
                'element_epoch_utc': START.isoformat(),
                'element_epoch_age_hours': 0,
            } for n in (1, 2, 3, 4)],
            'source_id': 'mock_catalog',
            'cache_status': 'mock',
            'fetched_at_utc': START.isoformat(),
            'object_count': 5,
        }
        result = screen_real_station_catalog(
            now=START, store_dir=folder, catalog=catalog,
            satellite_factory=lambda row: int(row['NORAD_CAT_ID']),
            state_fn=fake_state,
        )
        assert result['objects_propagated'] == 4
        assert result['pairs_screened'] == 6
        assert any('Duplicate NORAD' in e['reason'] for e in result['skipped_objects'])
        pairs = {frozenset((v['object_a_norad_id'], v['object_b_norad_id'])): v
                 for v in result['pair_results']}
        association = pairs[frozenset((1, 2))]
        assert association['possible_common_orbit_unverified'] is True
        assert association['flagged_for_review'] is True  # never silently hide
        assert association['tca_status'] == 'window_boundary_unresolved'
        edge = pairs[frozenset((1, 3))]
        assert edge['window_edge_minimum'] is True
        assert edge['needs_window_extension'] is True
        assert edge['interior_tca_candidate_utc'] is None
        interior = pairs[frozenset((1, 4))]
        assert interior['tca_status'] == 'interior_refined', interior
        assert interior['possible_common_orbit_unverified'] is False
        assert abs((datetime.fromisoformat(interior['interior_tca_candidate_utc']) - START).total_seconds() - 312) < .05
        assert interior['minimum_sampled_separation_m'] <= 0.01
        print('PASS: unique object handling')
        print('PASS: possible co-orbit association remains under review')
        print('PASS: boundary minimum marked unresolved, not certified TCA')
        print('PASS: sub-sample interior TCA refinement preserved')
        print('All 4 checkpoint tests passed.')


if __name__ == '__main__':
    run()
