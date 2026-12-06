r"""Step 29: verify fresh synthetic events, cross-operator updates and 3D routes.

Run inside ORBITGUARD/backend:
    .\venv\Scripts\python.exe test_fresh_event_step29.py

Uses a temporary SQLite database. Your existing orbitguard.db is untouched.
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
import app.api.demo_events as demo_events
import app.api.orbit_viewer as orbit_viewer


os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "test-step29-operator-a-key"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "test-step29-operator-b-key"
HEADERS_A = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
HEADERS_B = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}
BASE = "/api/v1/coordination"


def expect(response, code):
    assert response.status_code == code, (response.status_code, response.text[:600])
    return response.json()


with TemporaryDirectory(prefix="orbitguard_step29_") as folder:
    engine = create_engine(
        f"sqlite:///{Path(folder) / 'test.db'}",
        connect_args={"check_same_thread": False},
    )
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False

    app = FastAPI()
    for api_router in (
        coordination.router, analysis.router, orbit_viewer.router, demo_events.router
    ):
        app.include_router(api_router)
    a = TestClient(app)
    b = TestClient(app)

    expect(a.get(f"{BASE}/events"), 401)
    expect(a.post(f"{BASE}/events"), 401)
    before = expect(a.get(f"{BASE}/events", headers=HEADERS_A), 200)
    assert any(e["event_id"] == "DEMO-001" for e in before["events"])
    print("Operator authentication and original DEMO-001 event preserved: YES")

    now = datetime.now(timezone.utc)
    created = expect(a.post(f"{BASE}/events", headers=HEADERS_A), 201)
    event_id = created["event_id"]
    epoch = datetime.fromisoformat(created["analysis_epoch_utc"])
    assert event_id != "DEMO-001"
    assert created["event_version"] == 0
    assert now + timedelta(minutes=14) < epoch < now + timedelta(minutes=16)
    assert created["object_a_norad_id"] == 10001
    assert created["object_b_norad_id"] == 10002
    assert created["created_by_operator_id"] == "operator_a"
    print("Fresh shared event created with future, persisted UTC orbit epoch: YES")

    listed_a = expect(a.get(f"{BASE}/events", headers=HEADERS_A), 200)
    listed_b = expect(b.get(f"{BASE}/events", headers=HEADERS_B), 200)
    assert listed_a["events"] == listed_b["events"]
    assert event_id in [e["event_id"] for e in listed_b["events"]]
    a_event = expect(a.get(f"{BASE}/events/{event_id}", headers=HEADERS_A), 200)
    b_event = expect(b.get(f"{BASE}/events/{event_id}", headers=HEADERS_B), 200)
    assert a_event == b_event
    print("Both operator API clients select and read the same new event: YES")

    url = f"{BASE}/events/{event_id}"
    initial = expect(a.get(f"{url}/analysis", headers=HEADERS_A), 200)
    assert initial["event_version"] == 0
    assert initial["analysis_epoch_utc"] == created["analysis_epoch_utc"]
    assert initial["cases"][0]["available"]
    assert sum(bool(case["available"]) for case in initial["cases"]) == 1
    win_start = datetime.fromisoformat(initial["evaluation_start_utc"])
    win_end = datetime.fromisoformat(initial["evaluation_end_utc"])
    assert win_start == epoch and win_end > now
    # 2 or more minutes after the orbit epoch, with plenty of room before end.
    burn_a = epoch + timedelta(minutes=3)
    burn_b = epoch + timedelta(minutes=4)
    assert burn_b < win_end
    print("Fixed evaluation window is in the future; baseline analysis available: YES")

    saved_a = expect(a.post(f"{url}/intents", headers=HEADERS_A, json={
        "norad_id": 10001,
        "direction": "prograde",
        "delta_v_m_s": 0.1,
        "planned_at_utc": burn_a.isoformat(),
    }), 201)
    saved_b = expect(b.post(f"{url}/intents", headers=HEADERS_B, json={
        "norad_id": 10002,
        "direction": "retrograde",
        "delta_v_m_s": 0.1,
        "planned_at_utc": burn_b.isoformat(),
    }), 201)
    assert saved_a["event_version"] == 1
    assert saved_b["event_version"] == 2
    snapshot_a = expect(a.get(f"{url}/analysis", headers=HEADERS_A), 200)
    snapshot_b = expect(b.get(f"{url}/analysis", headers=HEADERS_B), 200)
    assert snapshot_a == snapshot_b
    assert snapshot_a["event_version"] == 2
    assert all(case["available"] for case in snapshot_a["cases"])
    assert snapshot_a["evaluation_start_utc"] == initial["evaluation_start_utc"]
    assert snapshot_a["evaluation_end_utc"] == initial["evaluation_end_utc"]
    assert len(snapshot_a["active_intents"]) == 2
    print("A and B submit independent intents; all four cases use same window: YES")

    traj_a = expect(a.get(f"{url}/trajectory?case=both&samples=24", headers=HEADERS_A), 200)
    traj_b = expect(b.get(f"{url}/trajectory?case=both&samples=24", headers=HEADERS_B), 200)
    assert traj_a == traj_b
    assert traj_a["event_id"] == event_id and traj_a["event_version"] == 2
    assert len(traj_a["applied_intents"]) == 2
    assert all(row["separation_m"] >= 0 for row in traj_a["samples"])
    print("3D trajectory endpoint supports the new event for both operators: YES")

    revised_a = expect(a.patch(
        f"{url}/intents/{saved_a['intent']['intent_id']}",
        headers={**HEADERS_A, "If-Match": "2"},
        json={"delta_v_m_s": 0.2},
    ), 200)
    assert revised_a["event_version"] == 3
    expect(a.patch(
        f"{url}/intents/{saved_a['intent']['intent_id']}",
        headers={**HEADERS_A, "If-Match": "2"},
        json={"delta_v_m_s": 0.3},
    ), 409)
    new_snapshot = expect(b.get(f"{url}/analysis", headers=HEADERS_B), 200)
    assert new_snapshot["event_version"] == 3
    assert new_snapshot["evaluation_start_utc"] == initial["evaluation_start_utc"]
    assert new_snapshot["evaluation_end_utc"] == initial["evaluation_end_utc"]
    print("Intent revisions update both clients without moving the window: YES")

    assert expect(a.get(f"{BASE}/events/DEMO-001", headers=HEADERS_A), 200)["version"] == 0
    print("Historical DEMO-001 database record remains unchanged: YES")
    engine.dispose()

print("STEP 29 FRESH EVENT INTEGRATION SUCCESSFUL!")
