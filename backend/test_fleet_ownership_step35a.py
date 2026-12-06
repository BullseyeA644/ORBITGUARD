"""Step 35A backend ownership test. No changes to your orbitguard.db.

Run from backend: python test_fleet_ownership_step35a.py
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import os

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.coordination as coordination

os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "step35a-temp-demo-key-for-operator-a"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "step35a-temp-demo-key-for-operator-b"
HA = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
HB = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}
BASE = "/api/v1/coordination"

with TemporaryDirectory(prefix="orbitguard_step35a_") as temp:
    engine = create_engine(f"sqlite:///{Path(temp) / 'temp.db'}", connect_args={"check_same_thread": False})
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False

    app = FastAPI()
    app.include_router(coordination.router)
    client = TestClient(app)
    try:
        assert client.get(BASE + "/fleet").status_code == 401
        assert client.get(BASE + "/fleet", headers={"X-Operator-Key": "wrong"}).status_code == 401

        a = client.get(BASE + "/me", headers=HA)
        b = client.get(BASE + "/me", headers=HB)
        assert a.status_code == b.status_code == 200
        assert a.json()["owned_norad_ids"] == [10001, 10003, 10004], a.text
        assert b.json()["owned_norad_ids"] == [10002, 10005, 10006], b.text
        print("Three satellites registered per operator: YES")

        fleet_a = client.get(BASE + "/fleet", headers=HA)
        fleet_b = client.get(BASE + "/fleet", headers=HB)
        assert fleet_a.status_code == fleet_b.status_code == 200
        fa, fb = fleet_a.json(), fleet_b.json()
        assert fa["tracked_objects"] == fb["tracked_objects"] == 10
        assert fa["registered_operator_satellites"] == 6
        lookup_a = {x["code"]: x for x in fa["objects"]}
        lookup_b = {x["code"]: x for x in fb["objects"]}
        assert lookup_a["A3"]["owned_by_current_operator"] is True
        assert lookup_b["A3"]["owned_by_current_operator"] is False
        assert lookup_b["B3"]["owned_by_current_operator"] is True
        assert all(lookup_a[f"D{i}"]["operator_id"] is None for i in range(1, 5))
        print("Ten objects and owner-only permissions shown correctly: YES")

        assert lookup_a["A1"]["maneuver_enabled_for_current_demo_pair"]
        assert not lookup_a["A2"]["maneuver_enabled_for_current_demo_pair"]
        print("A1/B1 controls preserved; other objects remain read-only: YES")

        # Older event should still reject maneuvers on satellites outside its pair.
        resp = client.post(BASE + "/events/DEMO-001/intents", headers=HA, json={
            "norad_id": 10003, "direction": "prograde", "delta_v_m_s": 0.1,
            "planned_at_utc": "2030-01-01T12:00:00+00:00",
        })
        assert resp.status_code == 422, (resp.status_code, resp.text)
        print("Out-of-pair maneuver correctly rejected: YES")

        # Confirm the original A1/B1 intent workflow still accepts legitimate
        # owners and blocks an operator trying to maneuver another's satellite.
        a1_plan = {
            "norad_id": 10001, "direction": "prograde", "delta_v_m_s": 0.1,
            "planned_at_utc": "2030-01-01T12:00:00+00:00",
        }
        assert client.post(BASE + "/events/DEMO-001/intents", headers=HA, json=a1_plan).status_code == 201
        assert client.post(BASE + "/events/DEMO-001/intents", headers=HB, json=a1_plan).status_code == 403
        print("A1/B1 ownership authorization still enforced: YES")

        # Repeating initialization should never create duplicate ownership rows.
        coordination._initialized = False
        a_again = client.get(BASE + "/me", headers=HA)
        assert a_again.status_code == 200 and len(a_again.json()["owned_norad_ids"]) == 3
        print("Existing database seeding remains idempotent: YES")
        print("STEP 35A FLEET OWNERSHIP SUCCESSFUL!")

    finally:
        # Close the HTTP client, then release SQLite connections held by SQLAlchemy.
        # On Windows, leaving pooled connections open prevents temporary DB deletion.
        client.close()
        engine.dispose()
