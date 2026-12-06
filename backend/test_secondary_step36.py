"""Step 36 backend integration checks using isolated SQLite. No production DB writes."""
from datetime import datetime, timedelta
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
import app.api.secondary_screening as secondary

os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "step36-test-operator-a-secret"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "step36-test-operator-b-secret"
A = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
B = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}
ROOT = "/api/v1/coordination"


def response_json(response, expected=200):
    assert response.status_code == expected, (response.status_code, response.text[:900])
    return response.json()


def verify():
    with TemporaryDirectory(prefix="orbitguard_step36_") as folder:
        engine = create_engine(
            f"sqlite:///{Path(folder) / 'temp.db'}",
            connect_args={"check_same_thread": False},
        )
        old_engine = coordination.engine
        old_session = coordination.SessionLocal
        old_init = coordination._initialized
        coordination.engine = engine
        coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
        coordination._initialized = False
        app = FastAPI()
        app.include_router(coordination.router)
        app.include_router(analysis.router)
        app.include_router(demo_events.router)
        app.include_router(secondary.router)
        try:
            with TestClient(app) as client:
                response_json(client.get(ROOT + "/events/DEMO-001/secondary-screening"), 401)
                print("Missing API key rejected: YES")
                old_screen = response_json(client.get(
                    ROOT + "/events/DEMO-001/secondary-screening", headers=A,
                ))
                assert old_screen["pair_norad_ids"] == [10001, 10002]
                assert old_screen["scenarios"][0]["screened_pairs"] == 16
                print("Existing A1/B1 demonstration remains supported: YES")
                created = response_json(client.post(ROOT + "/events/pairs", headers=A, json={
                    "object_a_norad_id": 10003,
                    "object_b_norad_id": 10005,
                    "epoch_lead_minutes": 30,
                }), 201)
                eid = created["event_id"]
                prefix = ROOT + f"/events/{eid}"
                primary = response_json(client.get(prefix + "/analysis", headers=A))
                baseline = response_json(client.get(prefix + "/secondary-screening", headers=A))
                assert baseline == response_json(client.get(prefix + "/secondary-screening", headers=B))
                assert baseline["pair_norad_ids"] == [10003, 10005]
                assert baseline["catalogue_objects"] == 10
                assert baseline["other_objects"] == 8
                assert baseline["secondary_pairs_per_case"] == 16
                assert baseline["scenarios"][0]["screened_pairs"] == 16
                assert not baseline["scenarios"][1]["available"]
                assert not baseline["scenarios"][2]["available"]
                assert not baseline["scenarios"][3]["available"]
                assert baseline["evaluation_start_utc"] == primary["evaluation_start_utc"]
                assert baseline["evaluation_end_utc"] == primary["evaluation_end_utc"]
                assert all(x["other_object_id"] not in (10003, 10005)
                           for x in baseline["scenarios"][0]["pairs"])
                print("A2/B2 no-burn screening covers exactly 16 secondary pairs: YES")

                start = datetime.fromisoformat(primary["evaluation_start_utc"])
                planned = start + timedelta(minutes=3)
                a_plan = response_json(client.post(prefix + "/intents", headers=A, json={
                    "norad_id": 10003, "direction": "prograde",
                    "delta_v_m_s": 0.5, "planned_at_utc": planned.isoformat(),
                }), 201)
                one = response_json(client.get(prefix + "/secondary-screening", headers=A))
                assert one == response_json(client.get(prefix + "/secondary-screening", headers=B))
                assert one["event_version"] == a_plan["event_version"] == 1
                assert one["scenarios"][1]["available"]
                assert not one["scenarios"][2]["available"]
                assert not one["scenarios"][3]["available"]
                base = {(r["maneuvering_satellite_id"], r["other_object_id"]): r
                        for r in one["scenarios"][0]["pairs"]}
                moved = {(r["maneuvering_satellite_id"], r["other_object_id"]): r
                         for r in one["scenarios"][1]["pairs"]}
                assert len(base) == len(moved) == 16
                assert all(base[key]["miss_distance_m"] == moved[key]["miss_distance_m"]
                           for key in base if key[0] == 10005)
                assert any(base[key]["miss_distance_m"] != moved[key]["miss_distance_m"]
                           for key in base if key[0] == 10003)
                print("A2 maneuver changes A2 secondary predictions, not B2's: YES")

                b_plan = response_json(client.post(prefix + "/intents", headers=B, json={
                    "norad_id": 10005, "direction": "retrograde",
                    "delta_v_m_s": 0.4,
                    "planned_at_utc": (planned + timedelta(minutes=1)).isoformat(),
                }), 201)
                both = response_json(client.get(prefix + "/secondary-screening", headers=B))
                assert both == response_json(client.get(prefix + "/secondary-screening", headers=A))
                assert all(x["available"] for x in both["scenarios"])
                assert all(x["screened_pairs"] == 16 for x in both["scenarios"])
                assert both["event_version"] == b_plan["event_version"] == 2
                assert (both["scenarios"][1]["pairs"] == one["scenarios"][1]["pairs"])
                print("Both operators share all four reproducible secondary comparisons: YES")

                # The endpoint is read-only. Its GET calls cannot increment the version.
                event = response_json(client.get(prefix, headers=A))
                assert event["version"] == 2 or event.get("event_version") == 2
                print("Read-only endpoint leaves event version unchanged: YES")
        finally:
            coordination.SessionLocal = old_session
            coordination.engine = old_engine
            coordination._initialized = old_init
            engine.dispose()
    print("STEP 36 SECONDARY SCREENING SUCCESSFUL!")


if __name__ == "__main__":
    verify()
