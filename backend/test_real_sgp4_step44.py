"""Offline Step 44 screening tests: authentic cache provenance and geometric logic.

The local integration test uses an injected analytic moving-point fixture so it
runs even on machines without SGP4. Real OMM->SGP4 test is separate below.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.real_gp_catalog import get_station_catalog
from app.services.real_sgp4_screening import screen_real_station_catalog, RealSgp4ScreeningError

NOW = datetime(2026, 11, 12, 10, 0, tzinfo=timezone.utc)

def row(norad, name):
    return {'NORAD_CAT_ID': norad, 'OBJECT_NAME': name, 'EPOCH': '2026-11-12T09:30:00Z',
            'MEAN_MOTION': 15.5, 'ECCENTRICITY': .001, 'INCLINATION': 51,
            'RA_OF_ASC_NODE': 40, 'ARG_OF_PERICENTER': 50, 'MEAN_ANOMALY': 60}


def test_scan_with_verified_cache():
    with TemporaryDirectory(prefix='step44-cache-') as temp:
        folder = Path(temp)
        requests = []
        def fake_fetch():
            requests.append(True)
            return 200, json.dumps([row(1001, 'Fixture Alpha'), row(1002, 'Fixture Beta'),
                                    row(1003, 'Fixture Distant')]).encode()
        catalog = get_station_catalog(now=NOW, store_dir=folder, fetcher=fake_fetch)
        class FakeSat:
            def __init__(self, norad): self.norad = norad
        def fake_state(sat, when):
            t = (when-NOW).total_seconds()
            if sat.norad == 1001:
                return ((0., 0., 7000.), (0., 0., 0.))
            if sat.norad == 1002:
                # Minimum separation at 300 s: 20 m, well between 10 s samples.
                return ((3. + .01*(-t), .02, 7000.), (-.01, 0., 0.))
            return ((3000., 0., 7000.), (0., 0., 0.))
        out = screen_real_station_catalog(now=NOW, store_dir=folder, fetcher=fake_fetch,
                                          satellite_factory=lambda f: FakeSat(int(f['NORAD_CAT_ID'])),
                                          state_fn=fake_state)
        assert len(requests) == 1, 'Step 44 must reuse Step 43 cache'
        assert out['mode'] == 'real_gp_sgp4_screening'
        assert out['reference_frame'] == 'TEME'
        assert out['objects_propagated'] == 3
        assert out['pairs_screened'] == 3
        assert out['flagged_pair_count'] == 1
        closest = out['pair_results'][0]
        assert closest['object_a_norad_id'] == 1001
        assert closest['object_b_norad_id'] == 1002
        assert abs(closest['minimum_sampled_separation_m'] - 20) < .01, closest
        assert not closest['window_edge_minimum']
        assert abs((datetime.fromisoformat(closest['tca_within_window_utc'])-NOW).total_seconds()-300) < .02
        assert out['input_snapshot_sha256'] == catalog['response_sha256']
        assert len(out['position_states']) == 3
        assert out['illustrative_review_distance_m'] == 100.
        # Tampered cache must be rejected rather than silently propagated.
        path = folder/'celestrak_gp_stations_original_response.json'
        path.write_text('[{"NORAD_CAT_ID": 9}]', encoding='utf-8')
        try:
            screen_real_station_catalog(now=NOW, store_dir=folder, catalog=catalog,
                                        satellite_factory=lambda f: FakeSat(f['NORAD_CAT_ID']),
                                        state_fn=fake_state)
        except RealSgp4ScreeningError:
            pass
        else:
            raise AssertionError('Tampered cached data must be blocked')


def test_actual_omm_sgp4():
    # Package is required by the user's real backend, not vendored in update ZIP.
    try:
        from sgp4 import omm
        from sgp4.api import Satrec
    except ImportError:
        print('STEP 44 ACTUAL SGP4 CHECK SKIPPED HERE (package unavailable).')
        return False
    fields = {
        'CCSDS_OMM_VERS': '2.0', 'OBJECT_NAME': 'OFFLINE OMM FIXTURE',
        'OBJECT_ID': '1998-067A', 'CENTER_NAME': 'EARTH', 'REF_FRAME': 'TEME',
        'TIME_SYSTEM': 'UTC', 'MEAN_ELEMENT_THEORY': 'SGP4',
        'EPOCH': '2026-11-12T09:30:00.000000',
        'MEAN_MOTION': 15.5, 'ECCENTRICITY': .0001, 'INCLINATION': 51.6,
        'RA_OF_ASC_NODE': 30.0, 'ARG_OF_PERICENTER': 140.0,
        'MEAN_ANOMALY': 90.0, 'EPHEMERIS_TYPE': 0,
        'CLASSIFICATION_TYPE': 'U', 'NORAD_CAT_ID': 25544,
        'ELEMENT_SET_NO': 999, 'REV_AT_EPOCH': 5000,
        'BSTAR': .00005, 'MEAN_MOTION_DOT': .00002, 'MEAN_MOTION_DDOT': 0.0,
    }
    sat = Satrec()
    omm.initialize(sat, fields)
    from app.services.real_sgp4_screening import _state
    p, v = _state(sat, NOW)
    import math
    radius = math.sqrt(sum(x*x for x in p))
    speed = math.sqrt(sum(x*x for x in v))
    assert 6300 < radius < 9000, (radius, p)
    assert 5 < speed < 10, (speed, v)
    return True


if __name__ == '__main__':
    test_scan_with_verified_cache()
    actual = test_actual_omm_sgp4()
    print('STEP 44 REAL GP CACHE AND SCREENING LOGIC SUCCESSFUL!')
    if actual:
        print('STEP 44 REAL OMM TO SGP4 PROPAGATION SUCCESSFUL!')
    else:
        print('Install sgp4 and rerun for the actual OMM-to-SGP4 check.')
