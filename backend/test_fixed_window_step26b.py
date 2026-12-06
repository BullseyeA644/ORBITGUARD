"""Step 26B tests. Run from ORBITGUARD/backend:

    .\\venv\\Scripts\\python.exe test_fixed_window_step26b.py

Uses a temporary SQLite database. Your real orbitguard.db is unchanged.
The synthetic orbital calls use the project's existing numerical propagator.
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
from app.services.fixed_window_evaluation import (
    evaluate_piecewise_encounter,
    resolve_fixed_window,
)


def ensure(response, status_code):
    assert response.status_code == status_code, (
        response.status_code, response.text
    )
    return response.json()


def by_case(response):
    return {case["case"]: case for case in response["cases"]}


# First check window-extension logic with a deterministic fake distance solver.
# This isolates timing behaviour from orbital dynamics.
epoch = datetime(2026, 11, 8, tzinfo=timezone.utc)
windows_seen = []


def fake_closest(_a, _b, start, duration_seconds, _step):
    minutes = round(duration_seconds / 60)
    windows_seen.append(minutes)
    tca = start + timedelta(minutes=(minutes if minutes < 25 else 17))
    return {
        "tca_utc": tca.isoformat(),
        "miss_distance_km": 0.03,
        "relative_speed_km_s": 0.001,
        "tca_at_window_boundary": minutes < 25,
    }


class FakeOrbit:
    epoch_utc = epoch


window = resolve_fixed_window(FakeOrbit(), FakeOrbit(), epoch,
                              closest_fn=fake_closest)
assert windows_seen == [15, 20, 25], windows_seen
assert window["duration_minutes"] == 25
assert window["status"] == "baseline_tca_interior"
assert not window["baseline_tca_at_window_boundary"]
print("Right-boundary TCA extended to an interior encounter: YES")


def fake_left(_a, _b, start, duration_seconds, _step):
    return {
        "tca_utc": start.isoformat(),
        "miss_distance_km": 0.04,
        "relative_speed_km_s": 0.001,
        "tca_at_window_boundary": True,
    }


left_window = resolve_fixed_window(FakeOrbit(), FakeOrbit(), epoch,
                                   closest_fn=fake_left)
assert left_window["status"] == "left_boundary_at_orbit_epoch"
assert left_window["baseline_tca_at_window_boundary"]
print("Left-boundary TCA remains flagged instead of declaring safe: YES")

# The same physical pre-burn trajectory must remain in force before a burn.
segment_calls = []
burn = epoch + timedelta(minutes=4)


def fake_maneuver(orbit, _burn, **_kwargs):
    return f"maneuvered-{orbit}"


def fake_segment_closest(a, b, start, seconds, _step):
    segment_calls.append((a, b, start, seconds))
    if a == "original-A":
        tca = start + timedelta(seconds=seconds)
        distance = 0.04
    else:
        tca = start
        distance = 0.01
    return {
        "tca_utc": tca.isoformat(),
        "miss_distance_km": distance,
        "relative_speed_km_s": 0.001,
        "tca_at_window_boundary": True,
    }


piecewise = evaluate_piecewise_encounter(
    "original-A", "original-B",
    {"planned_at_utc": burn, "direction": "prograde", "delta_v_m_s": 0.1},
    None, epoch, epoch + timedelta(minutes=10),
    closest_fn=fake_segment_closest,
    maneuver_fn=fake_maneuver,
)
assert len(segment_calls) == 2
assert segment_calls[0][0] == "original-A"
assert segment_calls[1][0] == "maneuvered-original-A"
assert piecewise["miss_distance_km"] == 0.01
assert piecewise["tca_at_burn_boundary"] is True
assert piecewise["tca_at_window_boundary"] is False
print("Before-burn trajectory stays unchanged; burn boundary distinguished: YES")

# End-to-end API check, using the actual numerical propagator plus temporary DB.
os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "step26b-temp-operator-a-key"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "step26b-temp-operator-b-key"
headers_a = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
headers_b = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}
url = "/api/v1/coordination/events/DEMO-001"

with TemporaryDirectory(prefix="orbitguard_step26b_") as folder:
    engine = create_engine(
        f"sqlite:///{Path(folder) / 'isolated.db'}",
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

    initial = ensure(client_a.get(f"{url}/analysis", headers=headers_a), 200)
    initial_bounds = (initial["evaluation_start_utc"], initial["evaluation_end_utc"])
    assert initial["evaluation_window"]["window_identical_across_intent_revisions"]
    assert by_case(initial)["neither"]["available"]

    planned = datetime.now(timezone.utc) + timedelta(minutes=3)
    new_a = ensure(client_a.post(f"{url}/intents", headers=headers_a,
        json={"norad_id": 10001, "direction": "prograde",
              "delta_v_m_s": 0.1, "planned_at_utc": planned.isoformat()}), 201)
    id_a = new_a["intent"]["intent_id"]
    with_a = ensure(client_b.get(f"{url}/analysis", headers=headers_b), 200)
    assert (with_a["evaluation_start_utc"], with_a["evaluation_end_utc"]) == initial_bounds
    assert by_case(with_a)["operator_a_only"]["available"]
    assert by_case(with_a)["operator_a_only"]["closest_approach"]["piecewise_segments_evaluated"] == 2
    print("A's maneuver splits orbit history, without moving evaluation window: YES")

    revised = ensure(client_a.patch(f"{url}/intents/{id_a}",
        headers={**headers_a, "If-Match": str(with_a["event_version"])},
        json={"direction": "retrograde", "delta_v_m_s": 0.2,
              "planned_at_utc": (planned + timedelta(minutes=2)).isoformat()}), 200)
    after_edit = ensure(client_b.get(f"{url}/analysis", headers=headers_b), 200)
    assert (after_edit["evaluation_start_utc"], after_edit["evaluation_end_utc"]) == initial_bounds
    assert after_edit["event_version"] == revised["event_version"]
    print("Revising burn time and delta-v preserves the same comparison window: YES")

    new_b = ensure(client_b.post(f"{url}/intents", headers=headers_b,
        json={"norad_id": 10002, "direction": "normal_plus",
              "delta_v_m_s": 0.1,
              "planned_at_utc": (planned + timedelta(minutes=1)).isoformat()}), 201)
    both_a = ensure(client_a.get(f"{url}/analysis", headers=headers_a), 200)
    both_b = ensure(client_b.get(f"{url}/analysis", headers=headers_b), 200)
    assert both_a == both_b
    assert both_a["event_version"] == new_b["event_version"]
    assert (both_a["evaluation_start_utc"], both_a["evaluation_end_utc"]) == initial_bounds
    cases = by_case(both_a)
    assert all(case["available"] for case in cases.values())
    assert cases["both"]["closest_approach"]["piecewise_segments_evaluated"] == 3
    for case in cases.values():
        expected = round(
            case["closest_approach"]["miss_distance_km"]
            - cases["neither"]["closest_approach"]["miss_distance_km"], 6
        )
        assert case["miss_distance_change_from_neither_km"] == expected
    print("All four cases share one window and both operators see identical analysis: YES")

    far_future = datetime.now(timezone.utc) + timedelta(hours=2)
    out_of_window = ensure(client_a.patch(f"{url}/intents/{id_a}",
        headers={**headers_a, "If-Match": str(both_a["event_version"])},
        json={"planned_at_utc": far_future.isoformat()}), 200)
    after_outside = ensure(client_b.get(f"{url}/analysis", headers=headers_b), 200)
    assert after_outside["event_version"] == out_of_window["event_version"]
    assert (after_outside["evaluation_start_utc"], after_outside["evaluation_end_utc"]) == initial_bounds
    assert by_case(after_outside)["operator_a_only"]["available"] is False
    assert "outside" in by_case(after_outside)["operator_a_only"]["reason"]
    assert by_case(after_outside)["neither"]["available"]
    print("Outside-window maneuver clearly marked unavailable; baseline retained: YES")

    missing = client_a.get(f"{url}/analysis")
    assert missing.status_code == 401
    print("Unauthenticated analysis remains blocked: YES")
    engine.dispose()

print("STEP 26B FIXED-WINDOW ANALYSIS SUCCESSFUL!")
