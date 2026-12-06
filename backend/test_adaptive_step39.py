r"""Step 39 deterministic tests for adaptive window policy and scenario comparability.

Run from ORBITGUARD/backend with: .\venv\Scripts\python.exe test_adaptive_step39.py
No production database reads or writes. Integration endpoint checks are in
`test_adaptive_endpoint_step39.py` (optional, slower numerical test).
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.services.adaptive_secondary_screening import build_adaptive_secondary_screening

START = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
MIN = timedelta(minutes=1)
EVENT_CASES = [
    {"case": "neither", "available": True},
    {"case": "operator_a_only", "available": True},
    {"case": "operator_b_only", "available": False, "reason": "No B intent"},
    {"case": "both", "available": False, "reason": "No B intent"},
]


def make_row(start, end, edge, name, miss):
    tca = start if edge == "start" else end if edge == "end" else (
        start + (end - start) / 2 if edge == "interior" else start + MIN * 3
    )
    return {
        "maneuvering_satellite_id": 10003,
        "other_object_id": 90001,
        "other_object_code": "D1",
        "miss_distance_m": miss,
        "tca_utc": tca.isoformat(),
        "at_window_boundary": edge in ("start", "end"),
        "at_burn_boundary": edge == "burn",
        "flagged_for_review": False,
        "newly_flagged": False,
        "baseline_miss_distance_m": miss,
        "change_from_baseline_m": 0,
    }


def run_fake(edge_policy, start=START, initial_minutes=15, first_only=False):
    ends_seen = []

    def calculate(**kw):
        upper = kw["end"]
        ends_seen.append(upper)
        minute = round((upper - start).total_seconds() / 60)
        scenarios = []
        for c in EVENT_CASES:
            if not c["available"]:
                scenarios.append({"case": c["case"], "available": False,
                                  "reason": c["reason"], "pairs": [],
                                  "flagged_pairs": [], "new_flags": []})
                continue
            edge = edge_policy(minute, c["case"])
            row = make_row(start, upper, edge, c["case"], 1300.0 - minute)
            scenarios.append({"case": c["case"], "available": True,
                              "reason": None, "pairs": [row],
                              "flagged_pairs": [], "new_flags": []})
        return {"event_id": "UNIT-TEST", "event_version": 3,
                "evaluation_start_utc": start.isoformat(),
                "evaluation_end_utc": upper.isoformat(),
                "scenarios": scenarios, "notes": []}

    with patch("app.services.adaptive_secondary_screening.build_secondary_screening", side_effect=calculate):
        result = build_adaptive_secondary_screening(
            event_id="UNIT-TEST", event_version=3,
            start=start, end=start + timedelta(minutes=initial_minutes),
            pair_ids=(10003, 10005), pair_states=(object(), object()),
            catalogue_anchor_pair=(object(), object()),
            primary_cases=EVENT_CASES, active_intents={},
        )
    return result, ends_seen


def verify():
    a, seen = run_fake(lambda minutes, _: "end" if minutes == 15 else "interior")
    assert len(seen) == 2 and a["adaptive"]["final_window_minutes"] == 30
    assert a["adaptive"]["assessment"] == "interior_minima_only"
    assert a["adaptive"]["stop_reason"] == "no_end_edge_minima_remain"
    assert a["scenarios"][0]["pairs"][0]["original_window_coverage_status"] == "unresolved_end"
    assert a["scenarios"][0]["pairs"][0]["change_from_original_window_m"] == -15.0
    assert a["scenarios"][0]["coverage"]["interior_minima"] == 1
    assert a["scenarios"][2]["coverage"] is None
    print("Forward extension resolves a right-edge minimum: YES")

    b, seen = run_fake(lambda minutes, _: "start")
    assert len(seen) == 1 and b["adaptive"]["additional_minutes"] == 0
    assert b["adaptive"]["assessment"] == "window_limited"
    assert b["scenarios"][0]["coverage"]["unresolved_start"] == 1
    print("Start-edge minimum stays unresolved, with no false clearance: YES")

    c, seen = run_fake(lambda minutes, _: "end")
    assert [round((e - START).total_seconds() / 60) for e in seen] == [15, 30, 45, 60]
    assert c["adaptive"]["stop_reason"] == "maximum_horizon_reached_with_end_edge_minima"
    assert c["adaptive"]["assessment"] == "window_limited"
    assert c["adaptive"]["iterations"] == 3
    print("60-minute hard horizon stops unresolved right-edge minima: YES")

    d, seen = run_fake(
        lambda minutes, case: "end" if case == "operator_a_only" and minutes <= 30 else "interior"
    )
    assert len(seen) == 3 and d["adaptive"]["final_window_minutes"] == 45
    assert d["adaptive"]["all_available_cases_use_same_window"] is True
    assert all(row["coverage_status"] == "interior_minimum"
               for s in d["scenarios"] if s["available"] for row in s["pairs"])
    print("A-only case triggers extension shared by all available cases: YES")

    e, seen = run_fake(lambda minutes, _: "burn")
    assert len(seen) == 1
    assert e["adaptive"]["assessment"] == "window_limited"
    assert e["scenarios"][0]["coverage"]["burn_instant_review"] == 1
    print("Burn-instant minima remain marked for review: YES")

    try:
        run_fake(lambda minutes, _: "end", initial_minutes=61)
        raise AssertionError("61-minute initial span should be rejected")
    except ValueError:
        pass
    print("Invalid horizon rejected: YES")
    print("STEP 39 ADAPTIVE SCREENING POLICY SUCCESSFUL!")


if __name__ == "__main__":
    verify()
