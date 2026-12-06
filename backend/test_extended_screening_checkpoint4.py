"""No-network tests for checkpoint 4 extended real-GP screening.
Run from ORBITGUARD/backend: .\\venv\\Scripts\\python.exe test_extended_screening_checkpoint4.py
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.real_adaptive_screening import screen_real_station_catalog_adaptive
from app.services.real_sgp4_screening import screen_real_station_catalog

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)


def gp(n, anomaly=123):
    return {
        'NORAD_CAT_ID': n, 'OBJECT_NAME': f'Object {n}',
        'EPOCH': '2026-11-13T11:00:00', 'MEAN_MOTION': 15.0,
        'ECCENTRICITY': 0.001, 'INCLINATION': 50.0,
        'RA_OF_ASC_NODE': 123.0, 'ARG_OF_PERICENTER': 25.,
        'MEAN_ANOMALY': anomaly, 'BSTAR': 0.00001,
        'MEAN_MOTION_DOT': 0., 'MEAN_MOTION_DDOT': 0.,
    }


def run(rows, state):
    with TemporaryDirectory(prefix='orbitguard_extended_check4_') as tmp:
        folder = Path(tmp)
        raw = json.dumps(rows).encode('utf8')
        (folder / 'celestrak_gp_stations_original_response.json').write_bytes(raw)
        catalog = {
            'response_sha256': sha256(raw).hexdigest(),
            'records': [{'norad_id': row['NORAD_CAT_ID'], 'name': row['OBJECT_NAME'],
                         'element_epoch_category': 'epoch_within_48h',
                         'element_epoch_utc': NOW.isoformat(), 'element_epoch_age_hours': 0}
                        for row in rows],
            'source_id': 'test', 'cache_status': 'test',
            'fetched_at_utc': NOW.isoformat(), 'object_count': len(rows)
        }
        args = dict(now=NOW, store_dir=folder, catalog=catalog,
                    satellite_factory=lambda row: int(row['NORAD_CAT_ID']),
                    state_fn=state,
                    association_path=folder/'missing_associations.json')
        base = screen_real_station_catalog(**args)
        extended = screen_real_station_catalog_adaptive(**args)
        return base, extended


def test_future_narrow_encounter():
    # Event 30m+4.2s after start is not seen in the unchanged 15m baseline.
    def state(n, t):
        elapsed = (t-NOW).total_seconds()
        if n == 1:
            return ((7000., 0., 0.), (0., 0., 0.))
        return ((7000. + (1804.2-elapsed)*0.02, 0., 0.), (-0.02, 0., 0.))
    base, ext = run([gp(1), gp(2,124)], state)
    assert base['flagged_pair_count'] == 0
    assert ext['independent_flagged_pair_count'] == 1
    item = ext['pair_results'][0]
    assert item['minimum_separation_m'] < 0.1, item
    assert item['tca_status'] == 'interior_refined_candidate', item
    assert item['needs_further_window_extension'] is False
    assert ext['duration_minutes'] == 60
    assert ext['baseline_duration_minutes'] == 15
    print('PASS: previously unseen narrow future conjunction found and refined')


def test_unresolved_end_boundary():
    def state(n, t):
        elapsed = (t-NOW).total_seconds()
        if n == 1:
            return ((7000., 0., 0.), (0., 0., 0.))
        return ((7001. - elapsed * 0.0001, 0., 0.), (-0.0001, 0., 0.))
    _, ext = run([gp(1), gp(2,124)], state)
    item = ext['pair_results'][0]
    assert item['tca_status'] == 'window_end_unresolved', item
    assert item['needs_further_window_extension'] is True
    assert ext['independent_window_edge_pair_count'] == 1
    print('PASS: horizon-end minimum remains unresolved, not certified TCA')


def test_identical_unverified_orbits():
    def state(n, t):
        return ((7000., 0., 0.), (0., 7.5, 0.))
    _, ext = run([gp(1), gp(2)], state)
    item = ext['pair_results'][0]
    assert item['exact_shared_gp_solution'] is True
    assert item['no_unique_tca'] is True
    assert item['excluded_from_independent_review'] is False
    assert item['flagged_for_review'] is True
    print('PASS: identical GP inputs remain under review without fabricated TCA')


def test_far_receding_pair():
    def state(n, t):
        elapsed = (t-NOW).total_seconds()
        if n == 1:
            return ((7000., 0., 0.), (0., 0., 0.))
        return ((8000. + elapsed * 0.001, 0., 0.), (0.001, 0., 0.))
    _, ext = run([gp(1), gp(2,124)], state)
    assert ext['independent_flagged_pair_count'] == 0
    assert ext['potential_close_pairs_refined'] == 0
    assert ext['pair_results'][0]['tca_status'] == 'window_start_unresolved'
    print('PASS: distant pair not refined unnecessarily, start boundary identified')


if __name__ == '__main__':
    test_future_narrow_encounter()
    test_unresolved_end_boundary()
    test_identical_unverified_orbits()
    test_far_receding_pair()
    print('All 4 checkpoint 4 tests passed.')
