"""Research-only automatic impulsive maneuver proposals for synthetic OrbitGuard events.

Uses the existing fixed-window piecewise evaluator. Never sends spacecraft commands.
No covariance, collision probability, or operational clearance is inferred.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from math import isfinite
from typing import Callable

from scipy.optimize import differential_evolution

DIRECTIONS = (
    "prograde", "retrograde", "radial_out", "radial_in",
    "normal_plus", "normal_minus",
)


def optimize_maneuvers(
    orbit_a,
    orbit_b,
    *,
    start: datetime,
    end: datetime,
    target_miss_distance_m: float = 100.0,
    max_delta_v_m_s: float = 0.5,
    existing_plan_b: dict | None = None,
    directions: tuple[str, ...] = DIRECTIONS,
    burn_margin_seconds: float = 10.0,
    seed: int = 23,
    maxiter: int = 8,
    popsize: int = 5,
    max_proposals: int = 3,
    evaluator: Callable | None = None,
) -> dict:
    """Find low-delta-v A-only proposals under a fixed encounter window.

    All candidate evaluations share the same [start, end] interval. If B has
    an authorized intent, it is incorporated into both baseline and proposals.
    Infeasible results are reported without pretending a safe maneuver exists.
    """
    if evaluator is None:
        from app.services.fixed_window_evaluation import evaluate_piecewise_encounter
        evaluator = evaluate_piecewise_encounter
    if start.tzinfo is None or end.tzinfo is None or not start < end:
        raise ValueError("start and end must be timezone-aware and ordered")
    if orbit_a.norad_id == orbit_b.norad_id:
        raise ValueError("Objects A and B must differ")
    if orbit_a.representation != "STATE_VECTOR" or orbit_b.representation != "STATE_VECTOR":
        raise ValueError("Only synthetic STATE_VECTOR solutions are supported")
    for orbit in (orbit_a, orbit_b):
        if orbit.epoch_utc > start:
            raise ValueError("Encounter start precedes an orbit epoch")
        if (end - orbit.epoch_utc).total_seconds() > 24 * 3600:
            raise ValueError("Evaluation exceeds the numerical propagator's 24-hour limit")
    if not isfinite(target_miss_distance_m) or target_miss_distance_m <= 0:
        raise ValueError("target_miss_distance_m must be positive and finite")
    if not isfinite(max_delta_v_m_s) or not 0 < max_delta_v_m_s <= 10:
        raise ValueError("max_delta_v_m_s must be within (0, 10]")
    if not isfinite(burn_margin_seconds) or burn_margin_seconds <= 0:
        raise ValueError("burn_margin_seconds must be positive and finite")
    if not directions or len(directions) != len(set(directions)) or any(d not in DIRECTIONS for d in directions):
        raise ValueError("directions must be unique supported directions")
    if not isinstance(maxiter, int) or not 1 <= maxiter <= 100:
        raise ValueError("maxiter must be between 1 and 100")
    if not isinstance(popsize, int) or not 3 <= popsize <= 30:
        raise ValueError("popsize must be between 3 and 30")
    if not isinstance(max_proposals, int) or not 1 <= max_proposals <= 12:
        raise ValueError("max_proposals must be between 1 and 12")
    duration = (end - start).total_seconds()
    if duration <= 2 * burn_margin_seconds:
        raise ValueError("Encounter window too short for the burn margins")
    if existing_plan_b is not None:
        when_b = existing_plan_b.get("planned_at_utc")
        if not isinstance(when_b, datetime) or when_b.tzinfo is None or not start <= when_b < end:
            raise ValueError("B plan must have a valid burn within the common window")

    def evaluate(plan_a):
        result = evaluator(orbit_a, orbit_b, plan_a, existing_plan_b, start, end)
        distance_m = float(result["miss_distance_km"]) * 1000.0
        if not isfinite(distance_m) or distance_m < 0:
            raise ValueError("Evaluator returned an invalid miss distance")
        return result, distance_m

    baseline, baseline_m = evaluate(None)
    response = {
        "model": "two_body_numerical_fixed_window",
        "optimizer": "scipy_differential_evolution_discrete_directions",
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "target_miss_distance_m": target_miss_distance_m,
        "max_delta_v_m_s": max_delta_v_m_s,
        "baseline_miss_distance_m": round(baseline_m, 3),
        "baseline_tca_utc": baseline.get("tca_utc"),
        "operator_b_intent_included": existing_plan_b is not None,
        "no_burn_meets_target": baseline_m >= target_miss_distance_m,
        "proposals": [],
        "limitations": [
            "Geometric demonstration constraint, not collision probability or clearance.",
            "Only the A/B pair evaluated; secondary conjunctions not yet checked.",
            "Only supplied orbit solution(s); source uncertainty not validated.",
            "Numerical two-body impulsive-burn model, not operational maneuver dynamics.",
        ],
    }
    if response["no_burn_meets_target"]:
        response["status"] = "NO_BURN_MEETS_GEOMETRIC_TARGET"
        return response

    proposals = []
    for direction_index, direction in enumerate(directions):
        cache = {}
        def simulate(x):
            sec, dv = float(x[0]), float(x[1])
            key = (round(sec, 4), round(dv, 7))
            if key not in cache:
                plan = {
                    "planned_at_utc": start + timedelta(seconds=sec),
                    "direction": direction,
                    "delta_v_m_s": dv,
                }
                observation, distance_m = evaluate(plan)
                cache[key] = (plan, observation, distance_m)
            return cache[key]

        def objective(x):
            _, _, separation_m = simulate(x)
            deficit = max(0.0, target_miss_distance_m - separation_m)
            # A 1 m geometric deficit outweighs up to 10 m/s of fuel cost.
            return float(x[1]) + 20.0 * deficit**2

        result = differential_evolution(
            objective,
            bounds=[(burn_margin_seconds, duration - burn_margin_seconds),
                    (1e-5, max_delta_v_m_s)],
            seed=seed + direction_index,
            popsize=popsize,
            maxiter=maxiter,
            polish=False,
            updating="immediate",
        )
        plan, observation, distance_m = simulate(result.x)
        if distance_m + 1e-6 < target_miss_distance_m:
            continue
        proposals.append({
            "direction": direction,
            "burn_time_utc": plan["planned_at_utc"].isoformat(),
            "delta_v_m_s": round(plan["delta_v_m_s"], 6),
            "post_miss_distance_m": round(distance_m, 3),
            "change_vs_no_a_burn_m": round(distance_m - baseline_m, 3),
            "post_tca_utc": observation.get("tca_utc"),
            "tca_at_window_boundary": observation.get("tca_at_window_boundary"),
            "tca_at_burn_boundary": observation.get("tca_at_burn_boundary"),
            "secondary_screening": "NOT_RUN",
            "source_consistency": "NOT_CHECKED",
            "operator_approval_required": True,
        })
    proposals.sort(key=lambda row: (row["delta_v_m_s"], -row["post_miss_distance_m"]))
    response["proposals"] = proposals[:max_proposals]
    response["status"] = "FEASIBLE_RESEARCH_PROPOSALS" if proposals else "NO_FEASIBLE_PROPOSAL_FOUND"
    return response
