r"""Checkpoint 3a: exact duplicate provider GP inputs are data quality, not docking.

Run inside ORBITGUARD/backend:
    .\venv\Scripts\python.exe test_shared_gp_solution_checkpoint3.py
No network, saved database, or live provider calls.
"""

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.real_sgp4_screening import screen_real_station_catalog
from app.services.gp_solution_identity import gp_input_signature

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)
GROUP = (68837, 100057, 100712, 100882, 101031)
ISS = 25544


def omm(norad, mean_anomaly=339.869):
    return {
        'NORAD_CAT_ID': norad, 'OBJECT_NAME': f'Satellite {norad}',
        'EPOCH': '2026-11-13T04:57:32.119200',
        'MEAN_MOTION': 15.4934692,
        'ECCENTRICITY': 0.0003,
        'INCLINATION': 51.6325,
        'RA_OF_ASC_NODE': 123.0,
        'ARG_OF_PERICENTER': 15.0,
        'MEAN_ANOMALY': mean_anomaly,
        'BSTAR': 0.000012,
        'MEAN_MOTION_DOT': 0., 'MEAN_MOTION_DDOT': 0.,
        'REF_FRAME': 'TEME', 'TIME_SYSTEM': 'UTC',
        'MEAN_ELEMENT_THEORY': 'SGP4', 'EPHEMERIS_TYPE': 0,
        'CENTER_NAME': 'EARTH',
    }


def run_screen(rows):
    with TemporaryDirectory(prefix='orbitguard_gp_identity_') as temp:
        folder = Path(temp)
        raw = json.dumps(rows).encode('utf-8')
        (folder/'celestrak_gp_stations_original_response.json').write_bytes(raw)
        catalog = {
            'response_sha256': sha256(raw).hexdigest(),
            'records': [{
                'norad_id': int(row['NORAD_CAT_ID']),
                'name': row['OBJECT_NAME'],
                'element_epoch_category': 'epoch_within_48h',
                'element_epoch_utc': NOW.isoformat(),
                'element_epoch_age_hours': 0.0,
            } for row in rows],
            'source_id': 'test', 'cache_status': 'test',
            'fetched_at_utc': NOW.isoformat(), 'object_count': len(rows),
        }
        # A deterministic stub: five records propagate together, ISS stays distant.
        def state(norad, at):
            return ((7000. if norad in GROUP else 7050., 0., 0.), (0., 7.5, 0.))
        return screen_real_station_catalog(
            now=NOW, store_dir=folder, catalog=catalog,
            satellite_factory=lambda row: int(row['NORAD_CAT_ID']),
            state_fn=state, association_path=folder/'missing_associations.json',
        )


def run():
    rows = [omm(ISS, 340.001)] + [omm(n) for n in GROUP]
    result = run_screen(rows)
    assert result['pairs_screened'] == 15
    assert result['shared_gp_solution_group_count'] == 1
    assert result['shared_gp_solution_pair_count'] == 10
    assert result['unverified_shared_gp_solution_pair_count'] == 10
    assert result['flagged_pair_count'] == 10
    assert result['independent_pairs_screened'] == 15
    group = result['shared_gp_solution_groups'][0]
    assert group['norad_ids'] == list(GROUP)
    assert group['physical_association_verified'] is False
    flagged = [p for p in result['pair_results'] if p['flagged_for_review']]
    assert len(flagged) == 10
    assert all(p['shared_gp_solution'] and p['shared_gp_solution_group_id'] == group['group_id'] for p in flagged)
    assert all(p['excluded_from_independent_review'] is False for p in flagged)
    print('PASS: five identical GP records yield ten auditable pairs, no suppressed alerts')

    altered = [dict(r) for r in rows]
    altered[-1]['MEAN_ANOMALY'] = 339.870
    changed = run_screen(altered)
    assert changed['shared_gp_solution_pair_count'] == 6
    assert changed['flagged_pair_count'] == 10  # identical fake states do not prove same GP inputs
    print('PASS: one changed orbital input breaks matching group but retains review')

    incomplete = [dict(r) for r in rows]
    incomplete[-1].pop('BSTAR')
    assert gp_input_signature(incomplete[-1]) is None
    no_false_match = run_screen(incomplete)
    assert no_false_match['shared_gp_solution_pair_count'] == 6
    assert no_false_match['flagged_pair_count'] == 10
    print('PASS: incomplete GP input cannot be labeled an exact match')

    numeric_text = omm(GROUP[0])
    numeric_text['MEAN_MOTION'] = '15.493469200'
    assert gp_input_signature(numeric_text) == gp_input_signature(omm(GROUP[1]))
    print('PASS: equivalent numeric representations match without tolerance tricks')
    print('All 4 checkpoint 3a tests passed.')


if __name__ == '__main__':
    run()
