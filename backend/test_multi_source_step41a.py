"""Step 41A integration tests using isolated temporary SQLite, never orbitguard.db."""
from datetime import datetime, timedelta
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
import app.api.demo_events as demo_events
import app.api.multi_source_assessment as multi_source
from app.services.multi_source_assessment import alternative_solution_b, _compare_sources

os.environ['ORBITGUARD_OPERATOR_A_KEY'] = 'step41a-test-owner-a-long-key'
os.environ['ORBITGUARD_OPERATOR_B_KEY'] = 'step41a-test-owner-b-long-key'
HA = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_A_KEY']}
HB = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_B_KEY']}
BASE = '/api/v1/coordination'


def ok(response, expected=200):
    assert response.status_code == expected, (response.status_code, response.text[:1400])
    return response.json()


with TemporaryDirectory(prefix='orbitguard_step41a_') as tmp:
    engine = create_engine(f'sqlite:///{Path(tmp) / "isolated.db"}', connect_args={'check_same_thread': False})
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False
    app = FastAPI()
    for router in (coordination.router, analysis.router, demo_events.router, multi_source.router):
        app.include_router(router)

    try:
        with TestClient(app) as client:
            ok(client.get(BASE + '/events/DEMO-001/multi-source/assessment'), 401)
            ok(client.get(BASE + '/events/DEMO-001/multi-source/assessment',
                          headers={'X-Operator-Key': 'invalid-invalid-invalid'}), 401)
            ok(client.get(BASE + '/events/DOES-NOT-EXIST/multi-source/assessment', headers=HA), 404)
            print('Missing/invalid operator keys and unknown event rejected: YES')

            created = ok(client.post(BASE + '/events/presets/crossing_orbits',
                                     headers=HA, json={'epoch_lead_minutes': 30}), 201)
            event_id = created['event_id']
            url = BASE + f'/events/{event_id}'
            primary = ok(client.get(url + '/analysis', headers=HA))
            original = ok(client.get(url + '/multi-source/assessment', headers=HA))
            assert original == ok(client.get(url + '/multi-source/assessment', headers=HB))
            assert original['event_version'] == 0
            assert original['source_independence_verified'] is False
            assert original['orbital_covariance_available'] is False
            assert all(not x['is_independent_observation'] for x in original['sources'])
            assert original['sources'][1]['alternative_epoch_radial_position_shift_m'] == 200
            assert [c['case'] for c in original['cases']] == ['neither', 'operator_a_only', 'operator_b_only', 'both']
            assert original['summary']['available_cases'] == 1
            assert original['cases'][1]['nominal_source']['available'] is False
            assert original['cases'][1]['alternative_source']['available'] is False
            assert abs(original['cases'][0]['nominal_source']['closest_approach']['miss_distance_m']
                       - primary['cases'][0]['closest_approach']['miss_distance_km'] * 1000) < 0.01
            assert abs(original['cases'][0]['comparison']['delta_miss_distance_m']) >= 1
            print('Two correlated synthetic solutions evaluated at the same event epoch and window: YES')
            print('Crossing scenario source comparison:', original['cases'][0]['nominal_source']['closest_approach']['miss_distance_m'],
                  original['cases'][0]['alternative_source']['closest_approach']['miss_distance_m'],
                  original['cases'][0]['comparison'])

            epoch = datetime.fromisoformat(primary['analysis_epoch_utc'])
            burn_time = (epoch + timedelta(minutes=4)).isoformat()
            ok(client.post(url + '/intents', headers=HB,
                           json={'norad_id':10001,'direction':'radial_out',
                                 'delta_v_m_s':0.5,'planned_at_utc':burn_time}), 403)
            intent = ok(client.post(url + '/intents', headers=HA,
                                    json={'norad_id':10001,'direction':'radial_out',
                                          'delta_v_m_s':0.5,'planned_at_utc':burn_time}), 201)
            assert intent['event_version'] == 1
            updated = ok(client.get(url + '/multi-source/assessment', headers=HB))
            assert updated == ok(client.get(url + '/multi-source/assessment', headers=HA))
            assert updated['event_version'] == 1
            assert updated['summary']['available_cases'] == 2
            assert updated['cases'][1]['nominal_source']['available']
            assert updated['cases'][1]['alternative_source']['available']
            assert updated['cases'][2]['nominal_source']['available'] is False
            assert updated['cases'][3]['alternative_source']['available'] is False
            assert updated['evaluation_start_utc'] == original['evaluation_start_utc']
            assert updated['evaluation_end_utc'] == original['evaluation_end_utc']
            event = ok(client.get(url, headers=HA))
            assert event['version'] == 1
            print('Operator ownership, four cases, shared views, and unchanged event version: YES')

            # Second operator's valid intent unlocks the both-intent scenario.
            intent_b = ok(client.post(url + '/intents', headers=HB,
                                      json={'norad_id': 10002, 'direction': 'radial_out',
                                            'delta_v_m_s': 0.5, 'planned_at_utc': burn_time}), 201)
            assert intent_b['event_version'] == 2
            all_cases = ok(client.get(url + '/multi-source/assessment', headers=HA))
            assert all_cases == ok(client.get(url + '/multi-source/assessment', headers=HB))
            assert all_cases['event_version'] == 2
            assert all_cases['summary']['available_cases'] == 4
            assert all(row['nominal_source']['available'] and row['alternative_source']['available']
                       for row in all_cases['cases'])
            assert ok(client.get(url, headers=HA))['version'] == 2
            print('Both operators submit: four scenarios recomputed per synthetic source, no GET version changes: YES')

            # Event pair selection (A2/B2) must also work without modifying fixed catalogue states.
            pair_created = ok(client.post(BASE + '/events/pairs', headers=HA,
                                          json={'object_a_norad_id': 10003,
                                                'object_b_norad_id': 10005,
                                                'epoch_lead_minutes': 30}), 201)
            pair_url = BASE + '/events/' + pair_created['event_id']
            alt_pair = ok(client.get(pair_url + '/multi-source/assessment', headers=HB))
            assert alt_pair['pair_norad_ids'] == [10003, 10005]
            assert alt_pair['summary']['available_cases'] == 1
            assert alt_pair['comparison_type'] == 'correlated_synthetic_orbit_solution_sensitivity'
            print('A2/B2 selected-fleet pair compatible with solution comparison: YES')

            # Pure comparison disagreement and boundary checks without database dependency.
            nominal = {'available': True, 'closest_approach': {'miss_distance_m': 25.0,
                        'tca_utc': '2026-11-12T10:10:00+00:00', 'relative_speed_m_s': 500.0,
                        'at_window_boundary': False, 'at_burn_boundary': False}}
            alternative = {'available': True, 'closest_approach': {'miss_distance_m': 220.0, 'tca_utc':'2026-11-12T10:12:00+00:00',
                         'at_window_boundary': True, 'at_burn_boundary':False}}
            rule = _compare_sources(nominal, alternative)
            assert rule['threshold_classification_disagreement']
            assert rule['miss_distance_disagreement']
            assert rule['tca_disagreement']
            assert rule['window_limited']
            assert rule['needs_review']
            print('Threshold, distance, time, and boundary disagreement rules: YES')
            print('STEP 41A MULTI-SOURCE SYNTHETIC ASSESSMENT SUCCESSFUL!')
    finally:
        engine.dispose()
