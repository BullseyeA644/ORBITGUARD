"""Presentation mode tests. Runs against isolated temporary SQLite, never orbitguard.db.

Run inside backend:
    .\\venv\\Scripts\\python.exe test_presentation_presets_step40p5.py

Each preset uses the production FastAPI route and real two-body evaluator.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import os

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
import app.api.demo_events as demo_events
import app.api.orbit_viewer as orbit_viewer
import app.api.traffic_overview as traffic_overview
import app.api.secondary_screening as secondary_screening
import app.api.simulation_reruns as reruns
from app.services.synthetic_approach import PRESET_DEFINITIONS

os.environ['ORBITGUARD_OPERATOR_A_KEY'] = 'step40p5-safe-operator-A-key'
os.environ['ORBITGUARD_OPERATOR_B_KEY'] = 'step40p5-safe-operator-B-key'
HA = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_A_KEY']}
HB = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_B_KEY']}
BASE = '/api/v1/coordination'


def json_ok(resp, status=200):
    assert resp.status_code == status, (resp.status_code, resp.text[:1200])
    return resp.json()


with TemporaryDirectory(prefix='orbitguard_preset40p5_') as folder:
    engine = create_engine(
        f'sqlite:///{Path(folder) / "presets.db"}',
        connect_args={'check_same_thread': False},
    )
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False
    app = FastAPI()
    for router in (coordination.router, analysis.router,
                   demo_events.router, orbit_viewer.router, reruns.router,
                   traffic_overview.router, secondary_screening.router):
        app.include_router(router)

    try:
        with TestClient(app) as client:
            json_ok(client.get(BASE + '/presentation-presets'), 401)
            data = json_ok(client.get(BASE + '/presentation-presets', headers=HA))
            assert data['count'] == 3
            assert [p['id'] for p in data['presets']] == [
                'closing_track', 'crossing_orbits', 'maneuver_conflict',
            ]
            json_ok(client.post(BASE + '/events/presets/unknown', headers=HA,
                                json={'epoch_lead_minutes': 30}), 404)
            print('Three authenticated named presets available: YES')

            saved = {}
            for preset in PRESET_DEFINITIONS:
                result = json_ok(client.post(
                    BASE + f'/events/presets/{preset["id"]}',
                    headers=HA, json={'epoch_lead_minutes': 30},
                ), 201)
                event_id = result['event_id']
                endpoint = BASE + f'/events/{event_id}'
                assert result['event_version'] == 0
                assert result['scenario_type'] == preset['scenario_type']
                assert (result['object_a_norad_id'], result['object_b_norad_id']) == (10001, 10002)
                report_a = json_ok(client.get(endpoint + '/analysis', headers=HA))
                report_b = json_ok(client.get(endpoint + '/analysis', headers=HB))
                assert report_a == report_b
                assert report_a['scenario']['scenario_type'] == preset['scenario_type']
                distance = report_a['cases'][0]['closest_approach']['miss_distance_km'] * 1000
                assert abs(distance - preset['target_miss_distance_m']) < 0.1, (preset['id'], distance)
                assert not report_a['cases'][0]['closest_approach']['tca_at_window_boundary']
                assert len(report_a['cases']) == 4
                saved[preset['id']] = (event_id, report_a)
                print(f'{preset["title"]}: TCA minimum {distance:.3f} m, both operator views match')

            listing = json_ok(client.get(BASE + '/events', headers=HB))
            present = {row['event_id']: row for row in listing['events']}
            assert all(present[eid]['scenario_type'] == report['scenario']['scenario_type']
                       for eid, report in saved.values())
            print('Event list retains every named scenario: YES')

            event_id, primary = saved['maneuver_conflict']
            endpoint = BASE + f'/events/{event_id}'
            start = datetime.fromisoformat(primary['analysis_epoch_utc'])
            burn = start + timedelta(minutes=4)
            body = {
                'direction': 'radial_out', 'delta_v_m_s': 0.5,
                'planned_at_utc': burn.isoformat(),
            }
            json_ok(client.post(endpoint + '/intents', headers=HA,
                                json={**body, 'norad_id': 10002}), 403)
            a_intent = json_ok(client.post(endpoint + '/intents', headers=HA,
                                           json={**body, 'norad_id': 10001}), 201)
            assert a_intent['event_version'] == 1
            b_intent = json_ok(client.post(endpoint + '/intents', headers=HB,
                                           json={**body, 'norad_id': 10002}), 201)
            assert b_intent['event_version'] == 2
            report = json_ok(client.get(endpoint + '/analysis', headers=HA))
            cases = {case['case']: case['closest_approach']['miss_distance_km'] * 1000
                     for case in report['cases']}
            assert all(case['available'] for case in report['cases'])
            assert cases['neither'] > 100
            assert cases['operator_a_only'] < 100, cases
            assert cases['operator_b_only'] > cases['neither'], cases
            assert abs(cases['both'] - cases['neither']) < 5, cases
            print('Maneuver trade-off: A increases concern, B increases separation, both roughly cancel: YES')

            viewer = json_ok(client.get(endpoint + '/trajectory?case=both&samples=24', headers=HB))
            assert viewer['scenario']['scenario_type'] == 'coordination_tradeoff_v1'
            assert len(viewer['applied_intents']) == 2
            assert [item['norad_id'] for item in viewer['objects']] == [10001, 10002]
            print('3D trajectories use the stored synthetic preset, not hardcoded objects: YES')

            # All ten objects must use the same synthetic primary pair states.
            for preset_name, (eid, report) in saved.items():
                overview = json_ok(client.get(BASE + f'/traffic/events/{eid}/overview?samples=24', headers=HA))
                assert overview['tracked_objects'] == 10
                assert overview['screened_pairs'] == 45
                assert overview['selected_pair'] == [10001, 10002]
                assert any(x['screening_flagged'] and x['label'] == 'A1 / B1'
                           for x in overview['encounters']) == (preset_name != 'maneuver_conflict')
            print('Traffic overview uses each preset orbital state with 45 pairs: YES')

            secondary = json_ok(client.get(endpoint + '/secondary-screening', headers=HB))
            assert secondary['secondary_pairs_per_case'] == 16
            assert secondary['scenarios'][0]['screened_pairs'] == 16
            print('Existing secondary screening works for preset pair: YES')
            print('STEP 40.5 PRESENTATION PRESETS SUCCESSFUL!')
    finally:
        engine.dispose()
