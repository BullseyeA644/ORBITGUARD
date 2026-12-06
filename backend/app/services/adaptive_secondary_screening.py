"""Step 39: bounded, forward-only adaptive secondary conjunction screening.

Read-only study over a COMMON interval for all four coordination scenarios.
An endpoint may extend the secondary evaluation beyond the immutable primary
15-minute event interval; primary analysis and stored maneuvers remain unchanged.

An initial-window start-edge minimum is not resolved by forward extension.
A sampled interior minimum is not an operational all-time safety guarantee.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import isfinite

from app.services.secondary_screening import build_secondary_screening

MAX_HORIZON_MINUTES = 60
EXTENSION_STEP_MINUTES = 15
BOUNDARY_TOLERANCE_SECONDS = 0.05


def _coverage(row: dict, start: datetime, end: datetime) -> str:
    """Classify which boundary limits a returned minimum, if any."""
    tca = datetime.fromisoformat(row["tca_utc"])
    if tca.tzinfo is None or tca.utcoffset() is None:
        raise ValueError("Secondary TCA must be timezone-aware")
    if row.get("at_burn_boundary", False):
        return "burn_instant_review"
    if abs((tca - start).total_seconds()) <= BOUNDARY_TOLERANCE_SECONDS:
        return "unresolved_start"
    if abs((end - tca).total_seconds()) <= BOUNDARY_TOLERANCE_SECONDS:
        return "unresolved_end"
    if row.get("at_window_boundary", False):
        return "unresolved_boundary"
    return "interior_minimum"


def _add_coverage(snapshot: dict, start: datetime, end: datetime) -> dict:
    """Annotate the 16 pair rows for each available case in-place."""
    for scenario in snapshot["scenarios"]:
        if not scenario["available"]:
            scenario["coverage"] = None
            continue
        counts = {
            "interior_minima": 0,
            "unresolved_start": 0,
            "unresolved_end": 0,
            "unresolved_boundary": 0,
            "burn_instant_review": 0,
        }
        for row in scenario["pairs"]:
            state = _coverage(row, start, end)
            row["coverage_status"] = state
            counts["interior_minima" if state == "interior_minimum" else state] += 1
        counts["unresolved_total"] = (
            counts["unresolved_start"] + counts["unresolved_end"]
            + counts["unresolved_boundary"] + counts["burn_instant_review"]
        )
        scenario["coverage"] = counts
    return snapshot


def _has_unresolved_right_edge(snapshot: dict) -> bool:
    return any(
        scenario["coverage"]["unresolved_end"] > 0
        for scenario in snapshot["scenarios"] if scenario["available"]
    )


def build_adaptive_secondary_screening(*, event_id: str, event_version: int,
                                       start: datetime, end: datetime,
                                       pair_ids: tuple[int, int], pair_states,
                                       catalogue_anchor_pair, primary_cases: list[dict],
                                       active_intents: dict[int, dict]) -> dict:
    """Repeat the same 16-pair four-case calculation for a bounded forward window.

    Stop once no AVAILABLE scenario has an end-edge minimum, or at the 60-min
    maximum. Never mutate event state. A burn's UTC instant never changes.
    """
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        raise ValueError("UTC-aware, ordered start/end required")
    initial_seconds = (end - start).total_seconds()
    max_seconds = MAX_HORIZON_MINUTES * 60
    if not isfinite(initial_seconds) or initial_seconds > max_seconds:
        raise ValueError("Initial secondary window must be at most 60 minutes")
    maximum_end = start + timedelta(minutes=MAX_HORIZON_MINUTES)
    initial_end = end
    def evaluate(upper: datetime) -> dict:
        prediction = build_secondary_screening(
            event_id=event_id, event_version=event_version,
            start=start, end=upper, pair_ids=pair_ids,
            pair_states=pair_states,
            catalogue_anchor_pair=catalogue_anchor_pair,
            primary_cases=primary_cases, active_intents=active_intents,
        )
        return _add_coverage(prediction, start, upper)

    initial = evaluate(initial_end)
    # Save the original-window distances for every scenario, not just neither.
    initial_by_case = {
        case["case"]: {
            (row["maneuvering_satellite_id"], row["other_object_id"]): row
            for row in case["pairs"]
        }
        for case in initial["scenarios"] if case["available"]
    }
    latest = initial
    history = [{
        "evaluation_end_utc": end.astimezone(timezone.utc).isoformat(),
        "right_edge_minima": sum(
            case["coverage"]["unresolved_end"] for case in latest["scenarios"]
            if case["available"]
        ),
    }]
    while _has_unresolved_right_edge(latest) and end < maximum_end:
        end = min(end + timedelta(minutes=EXTENSION_STEP_MINUTES), maximum_end)
        latest = evaluate(end)
        history.append({
            "evaluation_end_utc": end.astimezone(timezone.utc).isoformat(),
            "right_edge_minima": sum(
                case["coverage"]["unresolved_end"] for case in latest["scenarios"]
                if case["available"]
            ),
        })

    for scenario in latest["scenarios"]:
        if not scenario["available"]:
            continue
        initial_rows = initial_by_case[scenario["case"]]
        for row in scenario["pairs"]:
            key = (row["maneuvering_satellite_id"], row["other_object_id"])
            previous = initial_rows[key]
            row["original_window_miss_distance_m"] = previous["miss_distance_m"]
            row["change_from_original_window_m"] = round(
                row["miss_distance_m"] - previous["miss_distance_m"], 3
            )
            row["original_window_coverage_status"] = previous["coverage_status"]

    available = [case for case in latest["scenarios"] if case["available"]]
    any_flags = any(case["flagged_pairs"] for case in available)
    any_boundary = any(case["coverage"]["unresolved_total"] for case in available)
    at_limit = end >= maximum_end
    if any_flags:
        assessment = "flagged_for_review"
    elif any_boundary:
        assessment = "window_limited"
    else:
        assessment = "interior_minima_only"
    if at_limit and _has_unresolved_right_edge(latest):
        stop_reason = "maximum_horizon_reached_with_end_edge_minima"
    elif len(history) > 1 and not _has_unresolved_right_edge(latest):
        stop_reason = "no_end_edge_minima_remain"
    elif at_limit:
        stop_reason = "maximum_horizon_reached"
    else:
        stop_reason = "no_end_edge_minima_to_extend"

    latest["initial_evaluation_end_utc"] = initial_end.astimezone(timezone.utc).isoformat()
    latest["maximum_evaluation_end_utc"] = maximum_end.astimezone(timezone.utc).isoformat()
    latest["adaptive"] = {
        "extension_direction": "forward_only",
        "extension_step_minutes": EXTENSION_STEP_MINUTES,
        "maximum_horizon_minutes": MAX_HORIZON_MINUTES,
        "initial_window_minutes": round(initial_seconds / 60, 3),
        "final_window_minutes": round((end - start).total_seconds() / 60, 3),
        "additional_minutes": round((end - initial_end).total_seconds() / 60, 3),
        "iterations": len(history) - 1,
        "stop_reason": stop_reason,
        "assessment": assessment,
        "all_available_cases_use_same_window": True,
        "history": history,
        "coverage_by_case": [
            {"case": case["case"], "available": case["available"],
             "coverage": case["coverage"]} for case in latest["scenarios"]
        ],
    }
    latest["notes"].extend([
        "Forward extension cannot resolve minimum-distance times at the initial state epoch.",
        "The maximum 60-minute horizon is a demonstration limit, not a full orbital search.",
        "Primary encounter analysis and its immutable event window are unchanged.",
        "No manoeuvre is approved and no spacecraft command is sent.",
        "An interior minimum in this time span does not demonstrate all-time safety.",
    ])
    return latest
