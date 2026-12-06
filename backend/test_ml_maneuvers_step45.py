"""Step 45 API + ML regression. Uses a throwaway SQLite database only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta, timezone
import os

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
import app.api.demo_events as demo_events
import app.api.ml_maneuver_ranker as ml_api
from app.services.ml_maneuver_ranker import trained_model, _linear_teacher

os.environ['ORBITGUARD_OPERATOR_A_KEY'] = 'step45-safe-test-operator-A-key'
os.environ['ORBITGUARD_OPERATOR_B_KEY'] = 'step45-safe-test-operator-B-key'
HA = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_A_KEY']}
HB = {'X-Operator-Key': os.environ['ORBITGUARD_OPERATOR_B_KEY']}
PREFIX = '/api/v1/coordination'

model, metrics = trained_model()
assert metrics['training_examples'] > 4000
assert metrics['heldout_examples'] >= 1000
assert metrics['heldout_r2_log_distance'] > 0.80, metrics
assert metrics['heldout_mae_m'] < 50.0, metrics
print('Trained Extra Trees model and holdout evaluation:', metrics)

with TemporaryDirectory(prefix='orbitguard_ml45_') as folder:
    engine = create_engine(f'sqlite:///{Path(folder)/"mltest.db"}',
                           connect_args={'check_same_thread': False})
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False
    app = FastAPI()
    for r in (coordination.router, analysis.router, demo_events.router, ml_api.router):
        app.include_router(r)
    try:
        with TestClient(app) as client:
            def ok(resp, status=200):
                assert resp.status_code == status, (resp.status_code, resp.text[:1800])
                return resp.json()

            created = ok(client.post(PREFIX + '/events/presets/crossing_orbits',
                      headers=HA, json={'epoch_lead_minutes': 60}), 201)
            eid = created['event_id']
            endpoint = f'{PREFIX}/events/{eid}/ml/maneuver-rankings'
            ok(client.get(endpoint), 401)
            result_a = ok(client.get(endpoint, headers=HA))
            result_b = ok(client.get(endpoint, headers=HB))
            assert result_a['owned_norad_id'] == 10001
            assert result_b['owned_norad_id'] == 10002
            assert result_a['candidate_count'] == 72 and result_b['candidate_count'] == 72
            assert result_a['physics_verified_count'] == 12
            assert result_a['baseline_miss_distance_m'] < 100
            assert result_a['status'] in ('shortlist_ready', 'no_verified_improvement'),result_a
            assert result_b['status'] in ('shortlist_ready', 'no_verified_improvement'),result_b
            print('Crossing preset: A shortlist', len(result_a['candidates']),
                  'B shortlist', len(result_b['candidates']))
            print('A first candidate:', result_a['candidates'][0] if result_a['candidates'] else result_a['status'])
            for response in (result_a, result_b):
                for c in response['candidates']:
                    assert c['gain_vs_current_plans_m'] > 0
                    assert c['primary_physics_verified'] is True
                    assert c['secondary_checked'] is False
                    assert c['tca_at_window_boundary'] is False
            print('Authenticated event predictions, per-operator ownership, numerical verification: YES')

            after = ok(client.get(f'{PREFIX}/events/{eid}', headers=HA))
            assert after['version'] == 0
            intents = ok(client.get(f'{PREFIX}/events/{eid}/intents', headers=HA))
            assert not intents['intents']
            print('Ranking does not mutate event versions or submit intents: YES')
            report = ok(client.get(f'{PREFIX}/events/{eid}/analysis', headers=HA))
            burn_time = (datetime.fromisoformat(report['analysis_epoch_utc']) + timedelta(minutes=4)).isoformat()
            submitted = ok(client.post(f'{PREFIX}/events/{eid}/intents', headers=HB,
                json={'norad_id':10002,'direction':'radial_out','delta_v_m_s':0.5,
                      'planned_at_utc':burn_time}), 201)
            with_other_plan = ok(client.get(endpoint, headers=HA))
            assert with_other_plan['includes_counterpart_intent'] is True
            assert with_other_plan['event_version'] == 1
            assert with_other_plan['physics_verified_count'] == 12
            after_other = ok(client.get(f'{PREFIX}/events/{eid}', headers=HB))
            assert after_other['version'] == 1
            print('Counterpart saved maneuver preserved during ML verification: YES')
            normal = ok(client.post(PREFIX + '/events/presets/maneuver_conflict',
                        headers=HA,json={'epoch_lead_minutes': 60}), 201)
            nr = ok(client.get(f'{PREFIX}/events/{normal["event_id"]}/ml/maneuver-rankings',headers=HA))
            assert nr['status'] == 'not_flagged'
            assert nr['candidate_count'] == 0
            print('Unflagged encounter does not prompt unnecessary maneuver: YES')
            print('STEP 45 TRAINED ML MANEUVER RANKING SUCCESSFUL!')
    finally:
        engine.dispose()
