"""Step 31: shared rerun and immutable run history, using temporary SQLite.

Windows PowerShell from ORBITGUARD/backend:
    .\\venv\\Scripts\\python.exe test_rerun_step31.py

Your orbitguard.db is NOT modified by this test.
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
import app.api.simulation_reruns as reruns

os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "step31-test-operator-a-key"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "step31-test-operator-b-key"
HEADERS_A = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
HEADERS_B = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}
BASE = "/api/v1/coordination/events/DEMO-001"


def expect(response, code):
    assert response.status_code == code, (response.status_code, response.text[:700])
    return response.json()


with TemporaryDirectory(prefix="orbitguard_step31_") as folder:
    isolated_engine = create_engine(
        f"sqlite:///{Path(folder) / 'test.db'}",
        connect_args={"check_same_thread": False},
    )
    coordination.engine = isolated_engine
    coordination.SessionLocal = sessionmaker(bind=isolated_engine, expire_on_commit=False)
    coordination._initialized = False

    app = FastAPI()
    app.include_router(coordination.router)
    app.include_router(analysis.router)
    app.include_router(reruns.router)
    a, b = TestClient(app), TestClient(app)

    expect(a.post(f"{BASE}/rerun", json={"lead_minutes": 60}), 401)
    expect(a.post(f"{BASE}/rerun", headers={**HEADERS_A, "If-Match": "0"},
                  json={"lead_minutes": 1}), 422)
    initial = expect(a.get(f"{BASE}/analysis", headers=HEADERS_A), 200)
    epoch = datetime.fromisoformat(initial["analysis_epoch_utc"])
    start = datetime.fromisoformat(initial["evaluation_start_utc"])
    end = datetime.fromisoformat(initial["evaluation_end_utc"])
    assert start == epoch and end > epoch + timedelta(minutes=6)

    saved_a = expect(a.post(f"{BASE}/intents", headers=HEADERS_A, json={
        "norad_id": 10001, "direction": "prograde", "delta_v_m_s": 0.1,
        "planned_at_utc": (epoch + timedelta(minutes=3)).isoformat(),
    }), 201)
    saved_b = expect(b.post(f"{BASE}/intents", headers=HEADERS_B, json={
        "norad_id": 10002, "direction": "retrograde", "delta_v_m_s": 0.2,
        "planned_at_utc": (epoch + timedelta(minutes=4)).isoformat(),
    }), 201)
    assert saved_a["event_version"] == 1 and saved_b["event_version"] == 2
    before = expect(a.get(f"{BASE}/analysis", headers=HEADERS_A), 200)
    assert len(before["active_intents"]) == 2
    assert all(row["available"] for row in before["cases"])
    print("Old event has two authorized active maneuver intents: YES")

    now = datetime.now(timezone.utc)
    rerun = expect(a.post(f"{BASE}/rerun", headers={**HEADERS_A, "If-Match": "2"},
                          json={"lead_minutes": 60}), 200)
    new_epoch = datetime.fromisoformat(rerun["analysis_epoch_utc"])
    assert now + timedelta(minutes=59) < new_epoch < now + timedelta(minutes=61)
    assert rerun["event_id"] == "DEMO-001"
    assert rerun["event_version"] == 3 and rerun["run_number"] == 2
    print("Same event ID, fresh simulation epoch and new event version: YES")

    expect(a.post(f"{BASE}/rerun", headers={**HEADERS_A, "If-Match": "2"},
                  json={"lead_minutes": 60}), 409)
    print("Concurrent/stale rerun version rejected: YES")

    next_a = expect(a.get(f"{BASE}/analysis", headers=HEADERS_A), 200)
    next_b = expect(b.get(f"{BASE}/analysis", headers=HEADERS_B), 200)
    assert next_a == next_b
    assert next_a["event_version"] == 3
    assert datetime.fromisoformat(next_a["analysis_epoch_utc"]) == new_epoch
    assert len(next_a["active_intents"]) == 0
    assert next_a["cases"][0]["available"]
    assert not next_a["cases"][1]["available"]
    assert not next_a["cases"][2]["available"]
    print("Both operators see same fresh analysis; old burns no longer applied: YES")

    intents = expect(b.get(f"{BASE}/intents", headers=HEADERS_B), 200)["intents"]
    assert len(intents) == 2 and all(row["status"] == "archived" for row in intents)
    runs_a = expect(a.get(f"{BASE}/runs", headers=HEADERS_A), 200)
    runs_b = expect(b.get(f"{BASE}/runs", headers=HEADERS_B), 200)
    assert runs_a == runs_b
    assert [r["status"] for r in runs_a["runs"]] == ["current", "archived"]
    previous = expect(a.get(f"{BASE}/runs/{runs_a['runs'][1]['run_id']}", headers=HEADERS_A), 200)
    assert len(previous["archived_intents"]) == 2
    assert previous["archived_result"]["status"] == "computed"
    archived_analysis = previous["archived_result"]["analysis"]
    assert archived_analysis["event_version"] == 2
    assert archived_analysis["analysis_epoch_utc"] == before["analysis_epoch_utc"]
    assert archived_analysis["cases"] == before["cases"]
    print("Previous simulation and two original intents remain archived: YES")
    print("STEP 31 EVENT RERUN SUCCESSFUL!")
    isolated_engine.dispose()
