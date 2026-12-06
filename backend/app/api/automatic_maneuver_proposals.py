"""Read-only automatic maneuver proposals for authorized synthetic-event operators.

Research geometry only. No maneuver is submitted or commanded.
"""
from __future__ import annotations

from datetime import datetime
from math import isfinite

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
from app.services.automatic_maneuver_optimizer import optimize_maneuvers
from app.services.fixed_window_evaluation import evaluate_piecewise_encounter, resolve_fixed_window
from app.services.secondary_screening import build_secondary_screening
from app.services.synthetic_approach import scenario_for_event

router = APIRouter(prefix="/api/v1/coordination", tags=["Automatic maneuver research proposals"])


def _utc(value):
    if value.tzinfo is None:
        raise ValueError("Maneuver timestamp must have timezone information")
    return value


def _alternate_b(orbit_b):
    """Correlated hypothetical radial shift on original B, NOT independent tracking."""
    shifted = orbit_b.model_copy(deep=True)
    p = shifted.data["position_km"]
    vec = np.array([p[k] for k in ("x", "y", "z")], dtype=float)
    norm = float(np.linalg.norm(vec))
    if norm <= 0 or not isfinite(norm):
        raise ValueError("Cannot construct controlled alternate orbital state")
    delta = 0.2 * vec / norm
    for name, amount in zip(("x", "y", "z"), delta):
        p[name] += float(amount)
    return shifted


def _secondary_checks(a, b, active, owner_id, proposals, start, end, event_id, version):
    """Compare candidate flags with the same other-operator intent in the baseline."""
    counterpart = {k: v for k, v in active.items() if k != owner_id}
    base_case = "operator_b_only" if owner_id == a.norad_id else "operator_a_only"
    if not counterpart:
        base_case = "neither"
    candidate_case = "both" if counterpart else ("operator_a_only" if owner_id == a.norad_id else "operator_b_only")
    cases = [
        {"case": base_case, "available": True, "reason": None},
        {"case": candidate_case, "available": True, "reason": None},
    ]
    for proposal in proposals:
        burn = datetime.fromisoformat(proposal["burn_time_utc"])
        plan = {"planned_at_utc": burn, "direction": proposal["direction"],
                "delta_v_m_s": proposal["delta_v_m_s"], "norad_id": owner_id}
        intents = {**counterpart, owner_id: plan}
        try:
            assessment = build_secondary_screening(
                event_id=event_id, event_version=version, start=start, end=end,
                pair_ids=(a.norad_id, b.norad_id), pair_states=(a, b),
                catalogue_anchor_pair=(a, b), primary_cases=cases,
                active_intents=intents,
            )
            by_case = {r["case"]: r for r in assessment["scenarios"]}
            before = by_case[base_case]
            after = by_case[candidate_case]
            prior_flags = {(r["maneuvering_satellite_id"], r["other_object_id"])
                           for r in before["flagged_pairs"]}
            newly = [r for r in after["flagged_pairs"]
                     if (r["maneuvering_satellite_id"], r["other_object_id"]) not in prior_flags]
            proposal["secondary_screening"] = {
                "status": "CHECKED_SYNTHETIC_CATALOGUE",
                "pairs_checked": after["screened_pairs"],
                "new_flags_vs_counterpart_baseline": len(newly),
                "remaining_flags": len(after["flagged_pairs"]),
                "new_flagged_pairs": [
                    {"maneuvering_satellite_id": r["maneuvering_satellite_id"],
                     "other_object_id": r["other_object_id"],
                     "miss_distance_m": r["miss_distance_m"]} for r in newly
                ],
            }
        except (ValueError, TypeError) as exc:
            proposal["secondary_screening"] = {
                "status": "UNAVAILABLE", "reason": str(exc)
            }


def _calculate(event_id, version, epoch, active, scenario_type, pair_ids, operator_id,
               target_m, max_dv, maxiter, popsize):
    a, b = analysis._demo_pair(epoch, scenario_type, *pair_ids)
    window = resolve_fixed_window(a, b, epoch)
    start, end = window["start"], window["end"]
    owned = pair_ids[0] if operator_id == "operator_a" else pair_ids[1]
    other = pair_ids[1] if operator_id == "operator_a" else pair_ids[0]
    if owned in active:
        # Do not silently overwrite an already planned operator maneuver.
        raise ValueError("Your satellite already has an active intent. Revise or withdraw it before generating new proposals")
    other_plan = active.get(other)
    if other_plan is not None and not start <= _utc(other_plan["planned_at_utc"]) < end:
        raise ValueError("Counterpart maneuver is outside this event window. Re-run the event or revise the intent")

    owned_orbit, other_orbit = (a, b) if owned == a.norad_id else (b, a)
    result = optimize_maneuvers(
        owned_orbit, other_orbit, start=start, end=end,
        target_miss_distance_m=target_m, max_delta_v_m_s=max_dv,
        existing_plan_b=other_plan, maxiter=maxiter, popsize=popsize,
        max_proposals=3,
    )
    alternative = _alternate_b(b)
    baseline_alt = evaluate_piecewise_encounter(a, alternative,
        active.get(a.norad_id), active.get(b.norad_id), start, end)
    alt_before_m = 1000.0 * baseline_alt["miss_distance_km"]
    for proposal in result["proposals"]:
        burn = datetime.fromisoformat(proposal["burn_time_utc"])
        own_plan = {"planned_at_utc": burn, "direction": proposal["direction"],
                    "delta_v_m_s": proposal["delta_v_m_s"]}
        pa = own_plan if owned == a.norad_id else other_plan
        pb = own_plan if owned == b.norad_id else other_plan
        alt_result = evaluate_piecewise_encounter(a, alternative, pa, pb, start, end)
        alt_after_m = 1000.0 * alt_result["miss_distance_km"]
        boundary = bool(alt_result["tca_at_window_boundary"] or alt_result["tca_at_burn_boundary"])
        proposal["source_consistency"] = {
            "status": "BOUNDARY_LIMITED" if boundary else "CONTROLLED_SYNTHETIC_CHECK",
            "alternate_baseline_m": round(alt_before_m, 3),
            "alternate_post_miss_m": round(alt_after_m, 3),
            "alternate_change_m": round(alt_after_m - alt_before_m, 3),
            "alternate_target_met": alt_after_m >= target_m,
            "alternate_window_or_burn_boundary": boundary,
            "independent_source": False,
        }
    _secondary_checks(a, b, active, owned, result["proposals"], start, end, event_id, version)
    for proposal in result["proposals"]:
        secondary = proposal["secondary_screening"]
        source = proposal["source_consistency"]
        proposal["review_status"] = (
            "RESEARCH_CONSTRAINTS_MET" if
            proposal["post_miss_distance_m"] >= target_m and
            source["alternate_target_met"] and not source["alternate_window_or_burn_boundary"] and
            secondary["status"] == "CHECKED_SYNTHETIC_CATALOGUE" and
            secondary["new_flags_vs_counterpart_baseline"] == 0
            else "REVIEW_REQUIRED"
        )
    result.update({
        "event_id": event_id, "event_version": version, "operator_id": operator_id,
        "owned_norad_id": owned, "counterpart_norad_id": other,
        "synthetic_demo": True, "read_only": True,
        "window_status": window["status"],
        "secondary_catalogue_coverage": "selected ten-object synthetic catalogue only",
        "source_consistency_basis": "same synthetic event with controlled 200 m radial shift on original B",
        "operator_approval_required": True,
        "note": "No intent created or changed. No operational clearance. The alternate is correlated synthetic data, not an independent observation.",
    })
    return result


@router.get("/events/{event_id}/automatic-maneuver-proposals")
async def automatic_maneuver_proposals(
    event_id: str,
    target_m: float = Query(default=100.0, gt=0, le=100000, allow_inf_nan=False),
    max_dv: float = Query(default=0.5, gt=0, le=10, allow_inf_nan=False),
    maxiter: int = Query(default=4, ge=1, le=20),
    popsize: int = Query(default=4, ge=3, le=10),
    operator_id: str = Depends(coordination._authenticated_operator),
):
    coordination._initialize_demo_db()
    with coordination.SessionLocal() as db:
        event = coordination._accessible_event(db, event_id, operator_id)
        pair_ids = (event.object_a_norad_id, event.object_b_norad_id)
        owned_id = pair_ids[0] if operator_id == "operator_a" else pair_ids[1]
        ownership = db.get(coordination.DemoOwnership, owned_id)
        if ownership is None or ownership.operator_id != operator_id:
            raise HTTPException(status_code=403, detail="Operator does not own selected satellite")
        version = event.version
        active = analysis._active_intents(db, event_id)
        epoch = analysis._get_or_create_epoch(db, event_id, active)
        scenario_type = scenario_for_event(db, event_id)

    try:
        result = await run_in_threadpool(_calculate, event_id, version, epoch, active,
                         scenario_type, pair_ids, operator_id, target_m, max_dv, maxiter, popsize)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    with coordination.SessionLocal() as db:
        latest = coordination._accessible_event(db, event_id, operator_id)
        if latest.version != version:
            raise HTTPException(status_code=409, detail="Event changed during optimization; request proposals again")
    return result
