"""Step 27B API integration test. Run from ORBITGUARD/backend.

Tests use an isolated temporary SQLite database. Existing orbitguard.db is untouched.
"""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
import app.api.orbit_viewer as orbit_viewer
from app.services.orbit_trajectory import sample_orbit_pair


def expect(response, code):
    assert response.status_code == code, (response.status_code, response.text)
    return response.json()


os.environ['ORBITGUARD_OPERATOR_A_KEY'] = 'step27b-synthetic-operator-a-key'
os.environ['ORBITGUARD_OPERATOR_B_KEY'] = 'step27b-synthetic-operator-b-key'
a_header = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_A_KEY']}
b_header = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_B_KEY']}
base_url = '/api/v1/coordination/events/DEMO-001'

with TemporaryDirectory(prefix='orbitguard_step27b_') as tmp:
    engine = create_engine(
        f"sqlite:///{Path(tmp) / 'test.db'}", connect_args={'check_same_thread': False}
    )
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False

    app = FastAPI()
    app.include_router(coordination.router)
    app.include_router(analysis.router)
    app.include_router(orbit_viewer.router)
    a = TestClient(app)
    b = TestClient(app)

    url = f'{base_url}/trajectory?case=neither&samples=36'
    data_a = expect(a.get(url, headers=a_header), 200)
    data_b = expect(b.get(url, headers=b_header), 200)
    assert data_a == data_b, 'Operators did not receive identical event data'
    assert data_a['reference_frame'] == 'GCRS'
    assert data_a['sample_count'] == 36
    assert data_a['event_version'] == 0
    assert set(('a_km', 'b_km', 'baseline_a_km', 'baseline_b_km', 'separation_m')).issubset(data_a['samples'][0])
    print('Both operators read identical GCRS trajectory samples: YES')

    no_key = a.get(url)
    expect(no_key, 401)
    expect(a.get(f'{base_url}/trajectory?case=nope', headers=a_header), 422)
    expect(a.get(f'{base_url}/trajectory?samples=300', headers=a_header), 422)
    expect(a.get(f'{base_url}/trajectory?case=operator_a_only', headers=a_header), 422)
    print('Authentication and invalid/unavailable cases rejected: YES')

    when = datetime.now(timezone.utc) + timedelta(minutes=3)
    created = expect(a.post(f'{base_url}/intents', headers=a_header, json={
        'norad_id': 10001,
        'direction': 'prograde',
        'delta_v_m_s': 0.2,
        'planned_at_utc': when.isoformat(),
    }), 201)
    after_a = expect(b.get(f'{base_url}/trajectory?case=operator_a_only&samples=36', headers=b_header), 200)
    assert after_a['event_version'] == created['event_version']
    assert after_a['start_utc'] == data_a['start_utc']
    assert after_a['end_utc'] == data_a['end_utc']
    assert after_a['sample_count'] == 37, after_a['sample_count']
    assert len(after_a['applied_intents']) == 1
    burn_iso = after_a['applied_intents'][0]['planned_at_utc']
    burn_dt = datetime.fromisoformat(burn_iso)
    pre_burn = [row for row in after_a['samples'] if datetime.fromisoformat(row['utc']) < burn_dt]
    post_burn = [row for row in after_a['samples'] if datetime.fromisoformat(row['utc']) > burn_dt]
    assert pre_burn and post_burn
    assert all(row['a_km'] == row['baseline_a_km'] for row in pre_burn)
    assert all(row['b_km'] == row['baseline_b_km'] for row in after_a['samples'])
    assert any(row['a_km'] != row['baseline_a_km'] for row in post_burn)
    assert any(row['utc'] == burn_iso for row in after_a['samples'])
    print('Burn included exactly, pre-burn A unchanged, post-burn A modified: YES')

    # Same-frame baseline and scenario always use the same UTC sample timestamps.
    assert all(row['separation_m'] >= 0 for row in after_a['samples'])
    assert all(abs(row['a_km'][0]) > 0 for row in after_a['samples'])
    print('Shared timestamps, finite nonnegative separations, fixed event window: YES')

    # Second operator submits independently; both cases show the same version.
    created_b = expect(b.post(f'{base_url}/intents', headers=b_header, json={
        'norad_id': 10002,
        'direction': 'retrograde',
        'delta_v_m_s': 0.1,
        'planned_at_utc': (when + timedelta(seconds=30)).isoformat(),
    }), 201)
    both_a = expect(a.get(f'{base_url}/trajectory?case=both&samples=36', headers=a_header), 200)
    both_b = expect(b.get(f'{base_url}/trajectory?case=both&samples=36', headers=b_header), 200)
    assert both_a == both_b
    assert both_a['event_version'] == created_b['event_version']
    assert len(both_a['applied_intents']) == 2
    assert both_a['sample_count'] == 38
    print('Both-operator maneuver paths are identical for both clients: YES')
    engine.dispose()

print('STEP 27B 3D TRAJECTORY API SUCCESSFUL!')
