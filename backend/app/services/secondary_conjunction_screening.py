"""OrbitGuard V1: screen a maneuver for additional close approaches.

Research-only geometry screening. This module does not compute collision
probability or send commands. It examines one finite time interval and finds
one minimum-separation event per object pair, not all local minima.

`primary_a` is the maneuvering object. `primary_b` is the original encounter
partner. `other_objects` are additional objects in the same orbit scenario.
All solutions must be state vectors compatible with the numerical propagator.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Sequence

from app.models.orbit_solution import OrbitSolution
from app.services.assembly_registry import same_assembly
from app.services.maneuver_engine import apply_impulsive_maneuver
from app.services.pair_scenario_comparison import _closest_approach


def _validate_state(solution: OrbitSolution, start: datetime, end: datetime) -> None:
    if solution.representation != "STATE_VECTOR":
        raise ValueError("Secondary screening requires STATE_VECTOR solutions")
    if solution.frame not in {"GCRS", "TEME"}:
        raise ValueError("Secondary screening supports GCRS or TEME states")
    epoch = solution.epoch_utc.astimezone(timezone.utc)
    if start < epoch:
        raise ValueError(f"Evaluation starts before orbit epoch for {solution.norad_id}")
    if (end - epoch).total_seconds() > 24 * 3600:
        raise ValueError(f"Evaluation exceeds the 24-hour model limit for {solution.norad_id}")


def _pair_result(
    original_a: OrbitSolution,
    maneuvered_a: OrbitSolution,
    other: OrbitSolution,
    start: datetime,
    duration_seconds: int,
    step_seconds: int,
    threshold_km: float,
) -> dict:
    before = _closest_approach(original_a, other, start, duration_seconds, step_seconds)
    after = _closest_approach(maneuvered_a, other, start, duration_seconds, step_seconds)
    flagged_before = before["miss_distance_km"] <= threshold_km
    flagged_after = after["miss_distance_km"] <= threshold_km

    if not flagged_before and flagged_after:
        change = "newly_flagged"
    elif flagged_before and not flagged_after:
        change = "cleared"
    elif flagged_before and flagged_after:
        change = "still_flagged"
    else:
        change = "not_flagged"

    return {
        "other_norad_id": other.norad_id,
        "before": before,
        "after": after,
        "miss_distance_change_km": round(
            after["miss_distance_km"] - before["miss_distance_km"], 6
        ),
        "flagged_before": flagged_before,
        "flagged_after": flagged_after,
        "classification": change,
    }


def screen_secondary_conjunctions(
    primary_a: OrbitSolution,
    primary_b: OrbitSolution,
    other_objects: Sequence[OrbitSolution],
    *,
    burn_time: datetime,
    direction: str = "prograde",
    delta_v_m_s: float = 0.1,
    evaluation_minutes: int = 10,
    step_seconds: int = 60,
    threshold_km: float = 10.0,
) -> dict:
    """Compare one A maneuver against primary B and every supplied third object.

    The SAME instant burn on A is used for the primary pair and all secondary
    pairs. Returns pairs with new/cleared/persistent screening flags. Assembly
    exclusions are based on a provisional registry and are reported explicitly.
    """
    if burn_time.tzinfo is None or burn_time.utcoffset() is None:
        raise ValueError("burn_time must be timezone-aware")
    if not isinstance(evaluation_minutes, int) or not 1 <= evaluation_minutes <= 120:
        raise ValueError("evaluation_minutes must be between 1 and 120")
    if not isinstance(step_seconds, int) or not 10 <= step_seconds <= 600:
        raise ValueError("step_seconds must be between 10 and 600")
    if isinstance(threshold_km, bool) or not isfinite(float(threshold_km)) or threshold_km <= 0:
        raise ValueError("threshold_km must be positive and finite")
    if primary_a.norad_id == primary_b.norad_id:
        raise ValueError("Primary objects must be different")
    if same_assembly(primary_a.norad_id, primary_b.norad_id):
        raise ValueError("Primary objects are listed as part of the same spacecraft assembly")

    start = burn_time.astimezone(timezone.utc)
    end = start + timedelta(minutes=evaluation_minutes)
    primary_ids = {primary_a.norad_id, primary_b.norad_id}
    _validate_state(primary_a, start, end)
    _validate_state(primary_b, start, end)

    seen_ids = set(primary_ids)
    eligible = []
    excluded = []
    for other in other_objects:
        # Duplicate/alternate orbit solutions must be handled as separate
        # SCENARIOS, not as separate physical objects within this scenario.
        if other.norad_id in seen_ids:
            raise ValueError(f"Repeated NORAD ID in one scenario: {other.norad_id}")
        seen_ids.add(other.norad_id)
        if same_assembly(primary_a.norad_id, other.norad_id):
            excluded.append({
                "norad_id": other.norad_id,
                "reason": "provisional_same_assembly_registry",
            })
            continue
        _validate_state(other, start, end)
        eligible.append(other)

    # This is an instantaneous, hypothetical maneuver. Original remains intact.
    maneuvered_a = apply_impulsive_maneuver(
        primary_a, start, direction=direction, delta_v_m_s=delta_v_m_s
    )
    seconds = evaluation_minutes * 60

    primary = _pair_result(
        primary_a, maneuvered_a, primary_b,
        start, seconds, step_seconds, float(threshold_km)
    )
    secondary = [
        _pair_result(
            primary_a, maneuvered_a, other,
            start, seconds, step_seconds, float(threshold_km)
        )
        for other in eligible
    ]
    counts = {
        status: sum(row["classification"] == status for row in secondary)
        for status in ("newly_flagged", "cleared", "still_flagged", "not_flagged")
    }
    # Show introduced flags first, then existing flags; all other results remain inspectable.
    order = {"newly_flagged": 0, "still_flagged": 1, "cleared": 2, "not_flagged": 3}
    secondary.sort(key=lambda row: (order[row["classification"]], row["after"]["miss_distance_km"]))

    return {
        "maneuvering_norad_id": primary_a.norad_id,
        "primary_target_norad_id": primary_b.norad_id,
        "burn_time_utc": start.isoformat(),
        "evaluation_minutes": evaluation_minutes,
        "threshold_km": float(threshold_km),
        "reference_frame": "GCRS",
        "propagator": "two_body_numerical",
        "candidate": {"direction": direction, "delta_v_m_s": float(delta_v_m_s)},
        "primary_pair": primary,
        "secondary_pairs_checked": len(secondary),
        "secondary_counts": counts,
        "secondary_pairs": secondary,
        "assembly_exclusions": excluded,
        "note": (
            "One closest approach per pair in a finite window. A screening flag "
            "is not a collision probability or operational safety decision. "
            "Assembly membership comes from a provisional static registry. "
            "Compare separate orbital-source scenarios in a higher-level coordinator."
        ),
    }
