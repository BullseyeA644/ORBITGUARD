r"""Run in ORBITGUARD/backend:

    .\venv\Scripts\python.exe test_coordination_step23.py

Four-case reanalysis with two independent TestClient operators.
Uses a TEMPORARY SQLite database and synthetic orbital state vectors.
Your backend/orbitguard.db is not modified by this test.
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

os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "step23-local-only-operator-a-key"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "step23-local-only-operator-b-key"
headers_a = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
headers_b = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}
url = "/api/v1/coordination/events/DEMO-001"


def require(response, expected):
    assert response.status_code == expected, (response.status_code, response.text)
    return response.json()


def by_case(data):
    return {entry["case"]: entry for entry in data["cases"]}


with TemporaryDirectory(prefix="orbitguard_step23_") as folder:
    engine = create_engine(
        f"sqlite:///{Path(folder) / 'isolated_step23.db'}",
        connect_args={"check_same_thread": False},
    )
    coordination.engine = engine
    coordination.SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    coordination._initialized = False

    app = FastAPI()
    app.include_router(coordination.router)
    app.include_router(analysis.router)
    client_a = TestClient(app)
    client_b = TestClient(app)

    # Before either operator submits a maneuver, only "neither" applies.
    first = require(client_a.get(f"{url}/analysis", headers=headers_a), 200)
    original = by_case(first)
    assert first["event_version"] == 0
    assert original["neither"]["available"]
    assert not original["operator_a_only"]["available"]
    assert not original["operator_b_only"]["available"]
    assert not original["both"]["available"]
    print("No intents: baseline available; other cases correctly unavailable")

    future = datetime.now(timezone.utc) + timedelta(minutes=3)
    a_intent = require(
        client_a.post(
            f"{url}/intents", headers=headers_a,
            json={
                "norad_id": 10001,
                "direction": "prograde",
                "delta_v_m_s": 0.1,
                "planned_at_utc": future.isoformat(),
            },
        ),
        201,
    )
    id_a = a_intent["intent"]["intent_id"]

    after_a = require(client_b.get(f"{url}/analysis", headers=headers_b), 200)
    cases = by_case(after_a)
    assert after_a["event_version"] == a_intent["event_version"]
    assert cases["operator_a_only"]["available"]
    assert not cases["operator_b_only"]["available"]
    assert not cases["both"]["available"]
    print("A submits: B sees updated analysis version", after_a["event_version"])

    a_revision = require(
        client_a.patch(
            f"{url}/intents/{id_a}",
            headers={**headers_a, "If-Match": str(after_a["event_version"])},
            json={"direction": "retrograde", "delta_v_m_s": 0.2},
        ),
        200,
    )
    after_update = require(client_b.get(f"{url}/analysis", headers=headers_b), 200)
    assert after_update["event_version"] == a_revision["event_version"]
    assert after_update["active_intents"][0]["direction"] == "retrograde"
    assert after_update["active_intents"][0]["delta_v_m_s"] == 0.2
    print("A revises: B receives new parameters and new analysis version")

    b_intent = require(
        client_b.post(
            f"{url}/intents", headers=headers_b,
            json={
                "norad_id": 10002,
                "direction": "prograde",
                "delta_v_m_s": 0.3,
                "planned_at_utc": (future + timedelta(seconds=30)).isoformat(),
            },
        ),
        201,
    )
    both_a = require(client_a.get(f"{url}/analysis", headers=headers_a), 200)
    both_b = require(client_b.get(f"{url}/analysis", headers=headers_b), 200)
    assert both_a == both_b  # Same version, epoch, window, four results.
    assert both_a["event_version"] == b_intent["event_version"]
    cases = by_case(both_a)
    assert len(cases) == 4
    assert all(case["available"] for case in cases.values())
    assert all(case["closest_approach"]["miss_distance_km"] >= 0
               for case in cases.values())
    assert all(case["closest_approach"]["relative_speed_km_s"] >= 0
               for case in cases.values())
    print("Both submit: four cases computed for the same UTC window")
    print("Both operators receive identical analysis: YES")
    for label in ("neither", "operator_a_only", "operator_b_only", "both"):
        case = cases[label]
        print("  ", label, "miss distance (km):",
              case["closest_approach"]["miss_distance_km"])

    withdraw = require(
        client_a.delete(
            f"{url}/intents/{id_a}",
            headers={**headers_a, "If-Match": str(both_a["event_version"])},
        ),
        200,
    )
    after_withdraw = require(client_b.get(f"{url}/analysis", headers=headers_b), 200)
    cases = by_case(after_withdraw)
    assert after_withdraw["event_version"] == withdraw["event_version"]
    assert cases["neither"]["available"]
    assert not cases["operator_a_only"]["available"]
    assert cases["operator_b_only"]["available"]
    assert not cases["both"]["available"]
    print("A withdraws: B sees B-only scenario with latest event version")

    unauth = client_a.get(f"{url}/analysis")
    assert unauth.status_code == 401, unauth.text
    print("Analysis without operator key: 401 (blocked)")
    print("STEP 23 FOUR-CASE COORDINATION ANALYSIS SUCCESSFUL!")
    engine.dispose()
