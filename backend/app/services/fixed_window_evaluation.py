"""Fixed-window conjunction evaluation for synthetic OrbitGuard coordination events.

A single event's original orbit epoch anchors the encounter window. The
unmaneuvered baseline determines whether to extend the *right* boundary;
operator maneuver times never move that window. All scenarios are evaluated
on the same interval. Instantaneous burns divide each affected trajectory
into pre-burn and post-burn segments. No commands are sent to spacecraft.

This is geometric two-body screening only, not collision probability.
"""

from datetime import datetime, timedelta
from typing import Callable

from app.models.orbit_solution import OrbitSolution
from app.services.maneuver_engine import apply_impulsive_maneuver
from app.services.pair_scenario_comparison import _closest_approach


BASE_WINDOW_MINUTES = 15
WINDOW_EXTENSION_MINUTES = 5
MAX_WINDOW_MINUTES = 30
STEP_SECONDS = 60


def _same_instant(a: datetime, b: datetime, *, tolerance_seconds: float = 0.02) -> bool:
    return abs((a - b).total_seconds()) <= tolerance_seconds


def resolve_fixed_window(
    orbit_a: OrbitSolution,
    orbit_b: OrbitSolution,
    epoch: datetime,
    *,
    closest_fn: Callable = _closest_approach,
) -> dict:
    """Return a baseline-derived window, independent of submitted intents.

    The interval begins at the orbital state epoch, since a backward extension
    would require reliable prior orbital data. If the baseline minimum is at
    the right edge, extend in 5-minute increments to a hard 30-minute cap.
    Mark unresolved edge minima honestly, even at the cap.
    """
    if epoch.tzinfo is None or epoch.utcoffset() is None:
        raise ValueError("The analysis epoch must be timezone-aware")
    if orbit_a.epoch_utc > epoch or orbit_b.epoch_utc > epoch:
        raise ValueError("The fixed analysis start precedes an orbital state epoch")

    start = epoch
    duration_minutes = BASE_WINDOW_MINUTES
    while True:
        end = start + timedelta(minutes=duration_minutes)
        baseline = closest_fn(
            orbit_a, orbit_b, start, duration_minutes * 60, STEP_SECONDS
        )
        tca = datetime.fromisoformat(baseline["tca_utc"])
        at_start = _same_instant(tca, start)
        at_end = _same_instant(tca, end)

        if at_end and not at_start and duration_minutes < MAX_WINDOW_MINUTES:
            duration_minutes = min(
                duration_minutes + WINDOW_EXTENSION_MINUTES,
                MAX_WINDOW_MINUTES,
            )
            continue

        if at_start:
            status = "left_boundary_at_orbit_epoch"
        elif at_end:
            status = "right_boundary_at_horizon_limit"
        else:
            status = "baseline_tca_interior"

        return {
            "start": start,
            "end": end,
            "baseline": baseline,
            "duration_minutes": duration_minutes,
            "extensions_used": (duration_minutes - BASE_WINDOW_MINUTES)
                               // WINDOW_EXTENSION_MINUTES,
            "status": status,
            "baseline_tca_at_window_boundary": bool(at_start or at_end),
        }


def _plan_time(plan: dict) -> datetime:
    planned_at = plan["planned_at_utc"]
    if planned_at.tzinfo is None or planned_at.utcoffset() is None:
        raise ValueError("Maneuver time must be timezone-aware")
    return planned_at


def evaluate_piecewise_encounter(
    orbit_a: OrbitSolution,
    orbit_b: OrbitSolution,
    plan_a: dict | None,
    plan_b: dict | None,
    start: datetime,
    end: datetime,
    *,
    closest_fn: Callable = _closest_approach,
    maneuver_fn: Callable = apply_impulsive_maneuver,
) -> dict:
    """Compute closest approach across pre/post-burn segments of one window.

    Each spacecraft has at most one burn in the demo. A burn does not alter
    its earlier history. Segment boundaries are included when finding the
    global minimum. Internal burn-boundary minima are not mislabeled as
    encounter-window boundaries.
    """
    if end <= start:
        raise ValueError("Encounter window must have positive duration")
    plans = [plan_a, plan_b]
    for plan in plans:
        if plan is None:
            continue
        when = _plan_time(plan)
        if not start <= when < end:
            raise ValueError("Planned burn is outside the fixed encounter window")

    maneuvered_a = (
        maneuver_fn(
            orbit_a, _plan_time(plan_a),
            direction=plan_a["direction"], delta_v_m_s=plan_a["delta_v_m_s"],
        )
        if plan_a else None
    )
    maneuvered_b = (
        maneuver_fn(
            orbit_b, _plan_time(plan_b),
            direction=plan_b["direction"], delta_v_m_s=plan_b["delta_v_m_s"],
        )
        if plan_b else None
    )

    interior_burns = sorted({
        _plan_time(plan) for plan in plans
        if plan is not None and start < _plan_time(plan) < end
    })
    boundaries = [start, *interior_burns, end]
    results = []
    for left, right in zip(boundaries, boundaries[1:]):
        midpoint = left + (right - left) / 2
        selected_a = (
            maneuvered_a if plan_a and _plan_time(plan_a) <= midpoint
            else orbit_a
        )
        selected_b = (
            maneuvered_b if plan_b and _plan_time(plan_b) <= midpoint
            else orbit_b
        )
        result = closest_fn(
            selected_a, selected_b, left, (right - left).total_seconds(),
            STEP_SECONDS,
        )
        results.append(result)

    best = min(results, key=lambda value: value["miss_distance_km"])
    tca = datetime.fromisoformat(best["tca_utc"])
    # The existing closest-approach helper marks subinterval boundaries.
    # Redefine boundary status against the FULL, fixed encounter window.
    return {
        **best,
        "tca_at_window_boundary": _same_instant(tca, start)
                                  or _same_instant(tca, end),
        "tca_at_burn_boundary": any(
            _same_instant(tca, burn_time) for burn_time in interior_burns
        ),
        "piecewise_segments_evaluated": len(results),
    }
