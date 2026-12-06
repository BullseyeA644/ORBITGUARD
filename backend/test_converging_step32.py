r"""Step 32: converging synthetic demo, shared API, previous events preserved.

Run from ORBITGUARD/backend:
    .\venv\Scripts\python.exe test_converging_step32.py

This test uses temporary SQLite, not your orbitguard.db.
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
import app.api.demo_events as events
import app.api.orbit_viewer as viewer
import app.api.simulation_reruns as reruns
from app.services.synthetic_approach import (SCENARIO_APPROACH, SCENARIO_LEGACY,
                                             converging_pair)
from app.services.orbit_trajectory import sample_orbit_pair

os.environ['ORBITGUARD_OPERATOR_A_KEY'] = 'step32-test-operator-a-key'
os.environ['ORBITGUARD_OPERATOR_B_KEY'] = 'step32-test-operator-b-key'
HEAD_A = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_A_KEY']}
HEAD_B = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_B_KEY']}
BASE = '/api/v1/coordination'


def expect(resp, code):
    assert resp.status_code == code, (resp.status_code, resp.text[:900])
    return resp.json()


epoch_now = datetime.now(timezone.utc) + timedelta(minutes=40)
a, b = converging_pair(epoch_now)
trajectory = sample_orbit_pair(a, b, epoch_now, epoch_now + timedelta(minutes=15), samples=91)
rows = trajectory['samples']
separation_start = rows[0]['separation_m']
separation_min = min(row['separation_m'] for row in rows)
separation_end = rows[-1]['separation_m']
min_row = min(rows, key=lambda row: row['separation_m'])
min_second = (datetime.fromisoformat(min_row['utc']) - epoch_now).total_seconds()
assert 3500 < separation_start < 6000, separation_start
assert 30 < separation_min < 55, separation_min
assert 590 < min_second < 610, min_second
assert separation_end > 1500, separation_end
print('Converging geometry: kilometres apart, interior TCA, then separating: YES')
print('Approximate distances (m):', round(separation_start, 1),
      round(separation_min, 1), round(separation_end, 1))

with TemporaryDirectory(prefix='orbitguard_step32_') as folder:
    temp_engine = create_engine(
        f"sqlite:///{Path(folder) / 'temporary.db'}",
        connect_args={'check_same_thread': False},
    )
    coordination.engine = temp_engine
    coordination.SessionLocal = sessionmaker(bind=temp_engine, expire_on_commit=False)
    coordination._initialized = False
    app = FastAPI()
    for route in (coordination.router, analysis.router, viewer.router, events.router, reruns.router):
        app.include_router(route)
    client_a = TestClient(app)
    client_b = TestClient(app)

    old = expect(client_a.get(f'{BASE}/events/DEMO-001/analysis', headers=HEAD_A), 200)
    assert old['scenario']['scenario_type'] == SCENARIO_LEGACY
    assert 30 < old['cases'][0]['closest_approach']['miss_distance_km'] * 1000 < 50
    print('Existing legacy demo retains its original near-coincident geometry: YES')

    created = expect(client_a.post(f'{BASE}/events', headers=HEAD_A), 201)
    event_id = created['event_id']
    assert created['scenario']['scenario_type'] == SCENARIO_APPROACH
    base = f'{BASE}/events/{event_id}'
    fresh_a = expect(client_a.get(base+'/analysis', headers=HEAD_A), 200)
    fresh_b = expect(client_b.get(base+'/analysis', headers=HEAD_B), 200)
    assert fresh_a == fresh_b
    assert fresh_a['scenario']['scenario_type'] == SCENARIO_APPROACH
    assert fresh_a['event_version'] == 0
    initial = fresh_a['cases'][0]['closest_approach']
    assert 30 < initial['miss_distance_km'] * 1000 < 55, initial
    start = datetime.fromisoformat(fresh_a['evaluation_start_utc'])
    tca = datetime.fromisoformat(initial['tca_utc'])
    end = datetime.fromisoformat(fresh_a['evaluation_end_utc'])
    assert timedelta(minutes=9, seconds=55) < tca-start < timedelta(minutes=10, seconds=5)
    assert start < tca < end
    print('Both operators receive the same future encounter with interior TCA: YES')

    visual_a = expect(client_a.get(base+'/trajectory?case=neither&samples=91', headers=HEAD_A), 200)
    visual_b = expect(client_b.get(base+'/trajectory?case=neither&samples=91', headers=HEAD_B), 200)
    assert visual_a == visual_b
    assert visual_a['scenario']['scenario_type'] == SCENARIO_APPROACH
    assert visual_a['samples'][0]['separation_m'] > 3000
    assert min(row['separation_m'] for row in visual_a['samples']) < 55
    assert visual_a['samples'][-1]['separation_m'] > 1000
    print('3D viewer uses the same converging state vectors as analysis: YES')

    burn_a = start + timedelta(minutes=3)
    burn_b = start + timedelta(minutes=4)
    saved_a = expect(client_a.post(base+'/intents', headers=HEAD_A, json={
        'norad_id': 10001, 'direction': 'retrograde', 'delta_v_m_s': 0.1,
        'planned_at_utc': burn_a.isoformat(),
    }), 201)
    saved_b = expect(client_b.post(base+'/intents', headers=HEAD_B, json={
        'norad_id': 10002, 'direction': 'prograde', 'delta_v_m_s': 0.1,
        'planned_at_utc': burn_b.isoformat(),
    }), 201)
    assert saved_a['event_version'] == 1 and saved_b['event_version'] == 2
    changed_a = expect(client_a.get(base+'/analysis', headers=HEAD_A), 200)
    changed_b = expect(client_b.get(base+'/analysis', headers=HEAD_B), 200)
    assert changed_a == changed_b
    assert len(changed_a['active_intents']) == 2
    assert all(c['available'] for c in changed_a['cases'])
    print('A and B intents produce four shared simulation cases: YES')

    rerun = expect(client_a.post(base+'/rerun', headers={**HEAD_A, 'If-Match':'2'},
                                 json={'lead_minutes':60}), 200)
    assert rerun['scenario']['scenario_type'] == SCENARIO_APPROACH
    latest_a = expect(client_a.get(base+'/analysis', headers=HEAD_A), 200)
    latest_b = expect(client_b.get(base+'/analysis', headers=HEAD_B), 200)
    assert latest_a == latest_b
    assert latest_a['scenario']['scenario_type'] == SCENARIO_APPROACH
    assert latest_a['event_version'] == 3
    assert len(latest_a['active_intents']) == 0
    print('Rerun preserves the approach scenario, archives old intents and advances version: YES')
    temp_engine.dispose()

print('STEP 32 CONVERGING ENCOUNTER SUCCESSFUL!')
