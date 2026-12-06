"""Step 35B pair selection test. Uses an isolated, temporary SQLite database.

Run inside backend:
    .\\venv\\Scripts\\python.exe test_pair_selection_step35b.py

No changes to orbitguard.db. Designed to close DB handles on Windows.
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
import app.api.simulation_reruns as reruns
import app.api.traffic_overview as traffic

os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "step35b-test-operator-a-secret-key"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "step35b-test-operator-b-secret-key"
A = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
B = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}
ROOT = "/api/v1/coordination"


def ok(response, status=200):
    assert response.status_code == status, (response.status_code, response.text[:800])
    return response.json()


with TemporaryDirectory(prefix="orbitguard_step35b_") as folder:
    engine = create_engine(
        f"sqlite:///{Path(folder) / 'step35b.db'}",
        connect_args={"check_same_thread": False},
    )
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False

    app = FastAPI()
    for router in (
        coordination.router, analysis.router, demo_events.router,
        orbit_viewer.router, reruns.router, traffic.router,
    ):
        app.include_router(router)
    try:
        with TestClient(app) as client:
            ok(client.post(ROOT + "/events/pairs", json={
                "object_a_norad_id": 10003, "object_b_norad_id": 10005,
            }), 401)
            ok(client.post(ROOT + "/events/pairs", headers=A, json={
                "object_a_norad_id": 90001, "object_b_norad_id": 10005,
            }), 422)
            ok(client.post(ROOT + "/events/pairs", headers=A, json={
                "object_a_norad_id": 10005, "object_b_norad_id": 10003,
            }), 422)
            print("Invalid keys, debris and swapped operator ownership rejected: YES")

            item = ok(client.post(ROOT + "/events/pairs", headers=A, json={
                "object_a_norad_id": 10003, "object_b_norad_id": 10005,
                "epoch_lead_minutes": 30,
            }), 201)
            eid = item["event_id"]
            prefix = ROOT + f"/events/{eid}"
            assert item["event_version"] == 0
            assert (item["object_a_norad_id"], item["object_b_norad_id"]) == (10003, 10005)
            a_event = ok(client.get(prefix, headers=A))
            b_event = ok(client.get(prefix, headers=B))
            assert a_event == b_event
            print("New A2/B2 event shared between two authenticated operators: YES")

            initial_a = ok(client.get(prefix + "/analysis", headers=A))
            initial_b = ok(client.get(prefix + "/analysis", headers=B))
            assert initial_a == initial_b
            assert initial_a["pair_norad_ids"] == [10003, 10005]
            assert initial_a["cases"][0]["available"]
            assert not initial_a["cases"][1]["available"]
            assert initial_a["analysis_epoch_utc"] == item["analysis_epoch_utc"]
            start = datetime.fromisoformat(initial_a["evaluation_start_utc"])
            end = datetime.fromisoformat(initial_a["evaluation_end_utc"])
            burn_a = start + timedelta(minutes=2)
            burn_b = start + timedelta(minutes=3)
            assert burn_b < end
            print("Selected pair has baseline from correct synthetic catalogue states: YES")

            ok(client.post(prefix + "/intents", headers=A, json={
                "norad_id": 10005, "direction": "prograde", "delta_v_m_s": 0.2,
                "planned_at_utc": burn_a.isoformat(),
            }), 403)
            ok(client.post(prefix + "/intents", headers=A, json={
                "norad_id": 10001, "direction": "prograde", "delta_v_m_s": 0.2,
                "planned_at_utc": burn_a.isoformat(),
            }), 422)
            a_plan = ok(client.post(prefix + "/intents", headers=A, json={
                "norad_id": 10003, "direction": "prograde", "delta_v_m_s": 0.1,
                "planned_at_utc": burn_a.isoformat(),
            }), 201)
            b_plan = ok(client.post(prefix + "/intents", headers=B, json={
                "norad_id": 10005, "direction": "retrograde", "delta_v_m_s": 0.1,
                "planned_at_utc": burn_b.isoformat(),
            }), 201)
            assert a_plan["event_version"] == 1 and b_plan["event_version"] == 2
            print("A2 and B2 can each submit, but cannot submit for the other: YES")

            after_a = ok(client.get(prefix + "/analysis", headers=A))
            after_b = ok(client.get(prefix + "/analysis", headers=B))
            assert after_a == after_b
            assert all(case["available"] for case in after_a["cases"])
            assert {p["norad_id"] for p in after_a["active_intents"]} == {10003, 10005}
            assert after_a["evaluation_start_utc"] == initial_a["evaluation_start_utc"]
            assert after_a["evaluation_end_utc"] == initial_a["evaluation_end_utc"]
            print("Both operators receive identical four-case reanalysis in one window: YES")

            viewer_a = ok(client.get(prefix + "/trajectory?case=both&samples=24", headers=A))
            viewer_b = ok(client.get(prefix + "/trajectory?case=both&samples=24", headers=B))
            assert viewer_a == viewer_b
            assert [x["norad_id"] for x in viewer_a["objects"]] == [10003, 10005]
            assert len(viewer_a["applied_intents"]) == 2
            print("Pair-specific 3D trajectory endpoint uses A2 and B2: YES")

            traffic_data = ok(client.get(
                ROOT + f"/traffic/events/{eid}/overview?samples=24", headers=A,
            ))
            assert traffic_data["tracked_objects"] == 10
            assert traffic_data["screened_pairs"] == 45
            assert traffic_data["selected_pair"] == [10003, 10005]
            objects = {o["norad_id"]: o for o in traffic_data["objects"]}
            assert objects[10001]["norad_id"] == 10001
            assert objects[10001]["code"] == "A1"
            assert objects[10003]["maneuver_control_enabled"]
            assert not objects[10001]["maneuver_control_enabled"]
            print("Ten-object traffic view retains correct A1/B1 labels for other pairs: YES")

            updated = ok(client.patch(
                prefix + "/intents/" + a_plan["intent"]["intent_id"],
                headers={**A, "If-Match": "2"}, json={"delta_v_m_s": 0.2},
            ))
            assert updated["event_version"] == 3
            ok(client.patch(
                prefix + "/intents/" + a_plan["intent"]["intent_id"],
                headers={**A, "If-Match": "2"}, json={"delta_v_m_s": 0.3},
            ), 409)
            print("Operator revisions work and stale versions are blocked: YES")

            fresh_run = ok(client.post(prefix + "/rerun", json={"lead_minutes": 60},
                                       headers={**A, "If-Match": "3"}))
            assert fresh_run["event_version"] == 4
            reset = ok(client.get(prefix + "/analysis", headers=B))
            assert reset["pair_norad_ids"] == [10003, 10005]
            assert not reset["active_intents"]
            assert reset["cases"][0]["available"]
            print("Rerun archives previous A2/B2 plans without changing pair ownership: YES")

            old = ok(client.get(ROOT + "/events/DEMO-001", headers=A))
            assert (old["object_a_norad_id"], old["object_b_norad_id"]) == (10001, 10002)
            print("Existing A1/B1 event remains unchanged: YES")
            print("STEP 35B SELECTED PAIR API SUCCESSFUL!")
    finally:
        engine.dispose()
