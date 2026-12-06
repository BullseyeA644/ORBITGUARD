r"""Step 33: local synthetic 10-object API integration test.

Run in ORBITGUARD/backend:
    .\venv\Scripts\python.exe test_traffic_step33.py

Uses an isolated temporary SQLite DB. Does not alter orbitguard.db.
"""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
import app.api.demo_events as demo_events
import app.api.orbit_viewer as orbit_viewer
import app.api.traffic_overview as traffic

KEY_A = 'step33-test-operator-A-secret'
KEY_B = 'step33-test-operator-B-secret'
os.environ['ORBITGUARD_OPERATOR_A_KEY'] = KEY_A
os.environ['ORBITGUARD_OPERATOR_B_KEY'] = KEY_B
HEAD_A = {'X-Operator-Key': KEY_A}
HEAD_B = {'X-Operator-Key': KEY_B}
BASE = '/api/v1/coordination'


def expect(response, status=200):
    assert response.status_code == status, (response.status_code, response.text[:800])
    return response.json()


with TemporaryDirectory(prefix='orbitguard_step33_') as temp:
    engine = create_engine(
        f'sqlite:///{Path(temp) / "step33.db"}',
        connect_args={'check_same_thread': False},
    )
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False

    app = FastAPI()
    for router in (coordination.router, analysis.router, demo_events.router,
                   orbit_viewer.router, traffic.router):
        app.include_router(router)
    client = TestClient(app)

    expect(client.get(f'{BASE}/traffic/events/DEMO-001/overview'), 401)
    expect(client.get(f'{BASE}/traffic/events/DEMO-001/overview', headers={'X-Operator-Key': 'wrong'}), 401)
    expect(client.get(f'{BASE}/traffic/events/DOES-NOT-EXIST/overview', headers=HEAD_A), 404)
    print('Shared operator key required, wrong key and missing event rejected: YES')

    created = expect(client.post(f'{BASE}/events', headers=HEAD_A), 201)
    event_id = created['event_id']
    path = f'{BASE}/traffic/events/{event_id}/overview'
    a = expect(client.get(path, headers=HEAD_A))
    b = expect(client.get(path, headers=HEAD_B))
    assert a == b, 'Both authorized operators must receive the same shared catalogue'
    assert len(a['objects']) == 10
    assert len(a['encounters']) == 45
    assert a['tracked_objects'] == 10 and a['screened_pairs'] == 45
    assert len(a['samples_utc']) == 91
    assert all(len(obj['positions_km']) == 91 for obj in a['objects'])
    assert sum(obj['operator_id'] == 'operator_a' for obj in a['objects']) == 3
    assert sum(obj['operator_id'] == 'operator_b' for obj in a['objects']) == 3
    assert sum(obj['kind'] == 'debris' for obj in a['objects']) == 4
    print('Both operators see ten objects, 45 screened pairs and shared samples: YES')

    flagged = [item for item in a['encounters'] if item['screening_flagged']]
    primary = next(item for item in a['encounters'] if {item['object_a'], item['object_b']} == {10001, 10002})
    assert primary['screening_flagged']
    assert 30 <= primary['miss_distance_m'] <= 55, primary
    assert abs(primary['seconds_from_start'] - 600) <= 2, primary
    assert primary in flagged
    print('The main A1/B1 pair starts apart and reaches about 40 m near TCA: YES')

    samples_by_id = {obj['norad_id']: obj['positions_km'] for obj in a['objects']}
    start_km = float(np.linalg.norm(np.array(samples_by_id[10001][0]) - np.array(samples_by_id[10002][0])))
    middle_km = float(np.linalg.norm(np.array(samples_by_id[10001][60]) - np.array(samples_by_id[10002][60])))
    end_km = float(np.linalg.norm(np.array(samples_by_id[10001][-1]) - np.array(samples_by_id[10002][-1])))
    assert start_km > 3.5 and middle_km < 0.06 and end_km > 1, (start_km, middle_km, end_km)
    print('A1/B1 visually approach and separate while other objects follow individual orbits: YES')

    pair_visual = expect(client.get(f'{BASE}/events/{event_id}/trajectory?case=neither&samples=91', headers=HEAD_A))
    assert len(pair_visual['samples']) == 91
    assert np.allclose(pair_visual['samples'][0]['a_km'], samples_by_id[10001][0], atol=2e-5)
    assert np.allclose(pair_visual['samples'][0]['b_km'], samples_by_id[10002][0], atol=2e-5)
    print('Traffic A1/B1 positions match the existing pair-specific 3D endpoint: YES')

    current_epoch = datetime.fromisoformat(a['start_utc'])
    intent = expect(client.post(f'{BASE}/events/{event_id}/intents', headers=HEAD_A, json={
        'norad_id': 10001, 'direction': 'retrograde', 'delta_v_m_s': 0.1,
        'planned_at_utc': (current_epoch + timedelta(minutes=3)).isoformat(),
    }), 201)
    changed = expect(client.get(path, headers=HEAD_B))
    assert changed['event_version'] == 1
    assert changed['objects'] == a['objects'], 'Traffic screen remains a no-burn baseline after intent changes'
    assert changed['encounters'] == a['encounters']
    print('A planned maneuver leaves the baseline traffic screen unchanged: YES')
    engine.dispose()

print('STEP 33 TEN-OBJECT TRAFFIC OVERVIEW SUCCESSFUL!')
