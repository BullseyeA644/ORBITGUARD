r"""Optional Step 39 API integration check. Uses isolated temporary SQLite only.

Run after the fast unit tests, from the ORBITGUARD backend directory:
    .\venv\Scripts\python.exe test_adaptive_endpoint_step39.py
This test does not read or replace the normal orbitguard.db.
"""
import os
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
import app.api.adaptive_secondary_screening as adaptive
import app.api.demo_events as demo_events

os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "step39-api-test-operator-a"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "step39-api-test-operator-b"
A = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
B = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}
PREFIX = "/api/v1/coordination"


def require(response, status=200):
    assert response.status_code == status, (response.status_code, response.text[:900])
    return response.json()


def verify():
    with TemporaryDirectory(prefix="orbitguard_step39_") as folder:
        engine = create_engine(f"sqlite:///{Path(folder) / 'temp.db'}",
                               connect_args={"check_same_thread": False})
        previous_engine = coordination.engine
        previous_session = coordination.SessionLocal
        previous_initialized = coordination._initialized
        coordination.engine = engine
        coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
        coordination._initialized = False
        api = FastAPI()
        api.include_router(coordination.router)
        api.include_router(analysis.router)
        api.include_router(demo_events.router)
        api.include_router(adaptive.router)
        try:
            with TestClient(api) as client:
                require(client.get(PREFIX + "/events/DEMO-001/secondary-screening/adaptive"), 401)
                print("Missing authentication rejected: YES")
                created = require(client.post(PREFIX + "/events/pairs", headers=A,
                    json={"object_a_norad_id": 10003, "object_b_norad_id": 10005,
                          "epoch_lead_minutes": 60}), 201)
                eid = created["event_id"]
                route = f"{PREFIX}/events/{eid}"
                primary = require(client.get(route + "/analysis", headers=A))
                result_a = require(client.get(route + "/secondary-screening/adaptive", headers=A))
                result_b = require(client.get(route + "/secondary-screening/adaptive", headers=B))
                assert result_a == result_b
                assert result_a["event_version"] == 0
                assert result_a["pair_norad_ids"] == [10003, 10005]
                assert result_a["adaptive"]["final_window_minutes"] <= 60
                assert result_a["adaptive"]["all_available_cases_use_same_window"]
                assert result_a["initial_evaluation_end_utc"] == primary["evaluation_end_utc"]
                assert result_a["scenarios"][0]["screened_pairs"] == 16
                assert not result_a["scenarios"][1]["available"]
                print("Both operators receive the same adaptive baseline: YES")

                burn = datetime.fromisoformat(primary["evaluation_start_utc"]) + timedelta(minutes=3)
                plan = require(client.post(route + "/intents", headers=A, json={
                    "norad_id": 10003, "direction": "prograde", "delta_v_m_s": 0.5,
                    "planned_at_utc": burn.isoformat(),
                }), 201)
                changed_a = require(client.get(route + "/secondary-screening/adaptive", headers=A))
                changed_b = require(client.get(route + "/secondary-screening/adaptive", headers=B))
                assert changed_a == changed_b
                assert changed_a["event_version"] == plan["event_version"] == 1
                assert changed_a["scenarios"][1]["available"]
                assert not changed_a["scenarios"][2]["available"]
                assert changed_a["initial_evaluation_end_utc"] == primary["evaluation_end_utc"]
                assert changed_a["scenarios"][0]["screened_pairs"] == 16
                no_burn = {(r["maneuvering_satellite_id"], r["other_object_id"]): r
                           for r in changed_a["scenarios"][0]["pairs"]}
                a_only = {(r["maneuvering_satellite_id"], r["other_object_id"]): r
                          for r in changed_a["scenarios"][1]["pairs"]}
                assert len(no_burn) == len(a_only) == 16
                assert all(no_burn[k]["miss_distance_m"] == a_only[k]["miss_distance_m"]
                           for k in no_burn if k[0] == 10005)
                assert any(no_burn[k]["miss_distance_m"] != a_only[k]["miss_distance_m"]
                           for k in no_burn if k[0] == 10003)
                current = require(client.get(route, headers=A))
                assert current.get("version", current.get("event_version")) == 1
                print("A2 maneuver changes A2 only and does not change event version on GET: YES")
        finally:
            coordination.engine = previous_engine
            coordination.SessionLocal = previous_session
            coordination._initialized = previous_initialized
            engine.dispose()  # Close SQLite handles before Windows removes temp directory.
    print("STEP 39 ADAPTIVE SCREENING API SUCCESSFUL!")


if __name__ == "__main__":
    verify()
