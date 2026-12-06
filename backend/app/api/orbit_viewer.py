"""Read-only, operator-authorized 3-D trajectory samples for demo events.

Requires Steps 21-26B. Uses the same stored epoch, baseline-driven fixed
encounter window and latest authorized maneuver intents as analysis API.
"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
from app.services.fixed_window_evaluation import resolve_fixed_window
from app.services.orbit_trajectory import sample_orbit_pair
from app.services.synthetic_approach import scenario_for_event
from app.services.fleet_pair_orbits import pair_summary

router = APIRouter(prefix="/api/v1/coordination", tags=["3D orbital viewer"])
_CASES = {
    "neither": (False, False),
    "operator_a_only": (True, False),
    "operator_b_only": (False, True),
    "both": (True, True),
}


def _make_trajectory(
    event_id: str, version: int, epoch, active: dict,
    case: str, samples: int, scenario_type: str = "legacy_nearby_v1",
    pair_ids: tuple[int, int] = (10001, 10002),
) -> dict:
    a, b = analysis._demo_pair(epoch, scenario_type, *pair_ids)
    window = resolve_fixed_window(a, b, epoch)
    use_a, use_b = _CASES[case]
    a_id, b_id = pair_ids
    for enabled, norad in ((use_a, a_id), (use_b, b_id)):
        if enabled and norad not in active:
            raise ValueError(f"No active intent for satellite {norad}")
    selected_a = active.get(a_id) if use_a else None
    selected_b = active.get(b_id) if use_b else None
    for plan in (selected_a, selected_b):
        if plan and not window["start"] <= plan["planned_at_utc"] < window["end"]:
            raise ValueError("Selected maneuver occurs outside the fixed event window")
    # Use the same evaluator as the four-case analysis to find the exact TCA.
    # A 15-minute interval sampled into 72 positions has ~12.7 seconds between
    # frames, which is too coarse for a crossing encounter lasting milliseconds.
    evaluated = analysis._evaluate_case(
        case, use_a, use_b, a, b, active, window["start"], window["end"],
        baseline=window["baseline"] if case == "neither" else None,
    )
    if not evaluated["available"]:
        raise ValueError(evaluated["reason"])
    closest = evaluated["closest_approach"]
    exact_tca = datetime.fromisoformat(closest["tca_utc"].replace("Z", "+00:00"))
    result = sample_orbit_pair(
        a, b, window["start"], window["end"], selected_a, selected_b,
        samples=samples,
        exact_times=[exact_tca],
    )
    return {
        "event_id": event_id,
        "event_version": version,
        "analysis_epoch_utc": epoch.isoformat(),
        "case": case,
        "scenario": pair_summary(epoch, scenario_type, *pair_ids),
        "window_status": window["status"],
        "exact_tca_sample_utc": exact_tca.isoformat(),
        "objects": [
            {"norad_id": a_id, "operator_id": "operator_a", "label": f"A satellite {a_id}"},
            {"norad_id": b_id, "operator_id": "operator_b", "label": f"B satellite {b_id}"},
        ],
        "applied_intents": [
            {"intent_id": p["intent_id"], "norad_id": p["norad_id"],
             "planned_at_utc": p["planned_at_utc"].isoformat(),
             "direction": p["direction"], "delta_v_m_s": p["delta_v_m_s"]}
            for p in (selected_a, selected_b) if p is not None
        ],
        **result,
    }


@router.get(
    "/events/{event_id}/trajectory",
    summary="Sample the same synthetic event and hypothetical maneuvers in 3D",
)
async def event_trajectory(
    event_id: str,
    case: Literal["neither", "operator_a_only", "operator_b_only", "both"] = "neither",
    samples: int = Query(default=72, ge=24, le=120),
    operator_id: str = Depends(coordination._authenticated_operator),
):
    coordination._initialize_demo_db()
    with coordination.SessionLocal() as db:
        event = coordination._accessible_event(db, event_id, operator_id)
        version = event.version
        active = analysis._active_intents(db, event_id)
        epoch = analysis._get_or_create_epoch(db, event_id, active)
        scenario_type = scenario_for_event(db, event_id)
        pair_ids = (event.object_a_norad_id, event.object_b_norad_id)

    try:
        result = await run_in_threadpool(
            _make_trajectory, event_id, version, epoch, active, case, samples, scenario_type, pair_ids
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Same freshness/consistency contract as the four-case analysis endpoint.
    with coordination.SessionLocal() as db:
        latest = coordination._accessible_event(db, event_id, operator_id)
        if latest.version != version:
            raise HTTPException(
                status_code=409,
                detail="An operator changed the event during sampling. Refresh the viewer.",
            )
    return result
