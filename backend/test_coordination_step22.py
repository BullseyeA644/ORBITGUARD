r"""Run from the ORBITGUARD backend directory:

    .\venv\Scripts\python.exe test_coordination_step22.py

Uses a temporary SQLite database. It does NOT modify backend/orbitguard.db.
This test calls two independent simulated operator clients using TestClient.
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


os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "local-only-test-key-operator-a-step22"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "local-only-test-key-operator-b-step22"

headers_a = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
headers_b = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}
base = "/api/v1/coordination/events/DEMO-001"


with TemporaryDirectory(prefix="orbitguard_step22_") as folder:
    engine = create_engine(
        f"sqlite:///{Path(folder) / 'isolated_coordination.db'}",
        connect_args={"check_same_thread": False},
    )
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False

    app = FastAPI()
    app.include_router(coordination.router)
    client_a = TestClient(app)
    client_b = TestClient(app)

    a = client_a.get("/api/v1/coordination/me", headers=headers_a)
    b = client_b.get("/api/v1/coordination/me", headers=headers_b)
    assert a.status_code == 200, a.text
    assert b.status_code == 200, b.text
    assert a.json()["owned_norad_ids"] == [10001]
    assert b.json()["owned_norad_ids"] == [10002]

    planned_at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    created = client_a.post(
        f"{base}/intents",
        headers=headers_a,
        json={
            "norad_id": 10001,
            "direction": "prograde",
            "delta_v_m_s": 0.1,
            "planned_at_utc": planned_at,
        },
    )
    assert created.status_code == 201, created.text
    intent_id = created.json()["intent"]["intent_id"]
    v1 = created.json()["event_version"]
    assert v1 == 1
    print("Operator A submitted an intent: YES")

    # Participants read the same event. Ownership controls edits, not viewing.
    visible_b = client_b.get(f"{base}/intents", headers=headers_b)
    assert visible_b.status_code == 200, visible_b.text
    assert any(item["intent_id"] == intent_id for item in visible_b.json()["intents"])
    print("Operator B sees A's intent: YES")

    forbidden_update = client_b.patch(
        f"{base}/intents/{intent_id}",
        headers={**headers_b, "If-Match": str(v1)},
        json={"delta_v_m_s": 0.3},
    )
    assert forbidden_update.status_code == 403, forbidden_update.text
    print("Operator B editing A's intent: 403 (blocked)")

    forbidden_withdraw = client_b.delete(
        f"{base}/intents/{intent_id}",
        headers={**headers_b, "If-Match": str(v1)},
    )
    assert forbidden_withdraw.status_code == 403, forbidden_withdraw.text
    print("Operator B withdrawing A's intent: 403 (blocked)")

    update = client_a.patch(
        f"{base}/intents/{intent_id}",
        headers={**headers_a, "If-Match": str(v1)},
        json={"direction": "retrograde", "delta_v_m_s": 0.2},
    )
    assert update.status_code == 200, update.text
    assert update.json()["intent"]["direction"] == "retrograde"
    assert update.json()["intent"]["delta_v_m_s"] == 0.2
    v2 = update.json()["event_version"]
    assert v2 == v1 + 1
    print("Operator A updated own intent: YES")

    visible_b = client_b.get(f"{base}/intents", headers=headers_b)
    assert visible_b.status_code == 200, visible_b.text
    assert visible_b.json()["event_version"] == v2
    shared = next(i for i in visible_b.json()["intents"] if i["intent_id"] == intent_id)
    assert shared["direction"] == "retrograde" and shared["delta_v_m_s"] == 0.2
    assert shared["status"] == "planned"
    print("Operator B sees updated parameters and new version: YES")

    stale = client_a.patch(
        f"{base}/intents/{intent_id}",
        headers={**headers_a, "If-Match": str(v1)},
        json={"delta_v_m_s": 0.4},
    )
    assert stale.status_code == 409, stale.text
    print("Old event version: 409 (blocked)")

    malformed = client_a.patch(
        f"{base}/intents/{intent_id}",
        headers={**headers_a, "If-Match": str(v2)},
        json={"delta_v_m_s": -3},
    )
    assert malformed.status_code == 422, malformed.text
    print("Invalid maneuver update: 422 (blocked)")

    withdraw = client_a.delete(
        f"{base}/intents/{intent_id}",
        headers={**headers_a, "If-Match": str(v2)},
    )
    assert withdraw.status_code == 200, withdraw.text
    assert withdraw.json()["intent"]["status"] == "withdrawn"
    v3 = withdraw.json()["event_version"]
    assert v3 == v2 + 1
    print("Operator A withdrew own intent: YES")

    after = client_b.get(f"{base}/intents", headers=headers_b)
    assert after.status_code == 200, after.text
    assert after.json()["event_version"] == v3
    shared = next(i for i in after.json()["intents"] if i["intent_id"] == intent_id)
    assert shared["status"] == "withdrawn"
    print("Operator B sees withdrawal and new version: YES")

    attempt_revise = client_a.patch(
        f"{base}/intents/{intent_id}",
        headers={**headers_a, "If-Match": str(v3)},
        json={"delta_v_m_s": 0.3},
    )
    assert attempt_revise.status_code == 409, attempt_revise.text

    # Verify status survives a new database session and route re-initialization.
    coordination._initialized = False
    persisted = client_b.get(f"{base}/intents", headers=headers_b)
    assert persisted.status_code == 200, persisted.text
    shared = next(i for i in persisted.json()["intents"] if i["intent_id"] == intent_id)
    assert shared["status"] == "withdrawn"
    assert persisted.json()["event_version"] == v3
    print("Withdrawal survives database reload: YES")
    print("MULTI-OPERATOR INTENT REVISION SUCCESSFUL!")

    engine.dispose()
