"""Step 41A: read-only *synthetic* solution-disagreement assessment.

The controlled alternative state is derived from the same simulation as the
nominal state. This intentionally exercises reconciliation logic, and is NOT
evidence from a second independent tracking source. No covariance, Pc, or
operational maneuver authorization is calculated.
"""
from datetime import datetime
from math import isfinite, sqrt

from app.models.orbit_solution import OrbitSolution
from app.services.fixed_window_evaluation import evaluate_piecewise_encounter
from app.services.source_quality import build_source_quality

SCREENING_THRESHOLD_M = 100.0
MISS_DISTANCE_DISAGREEMENT_M = 50.0
TCA_DISAGREEMENT_S = 60.0
ALTERNATIVE_RADIAL_BIAS_M = 200.0
CASE_FLAGS = {
    "neither": (False, False),
    "operator_a_only": (True, False),
    "operator_b_only": (False, True),
    "both": (True, True),
}


def alternative_solution_b(orbit_b: OrbitSolution, *, radial_bias_m: float = ALTERNATIVE_RADIAL_BIAS_M) -> OrbitSolution:
    """Controlled alternate epoch state. Modifies only B's radial position.

    The input and result retain the SAME dependency group. A state bias is not
    statistical uncertainty and the two solutions are not independent.
    """
    if orbit_b.frame != "GCRS" or orbit_b.representation != "STATE_VECTOR":
        raise ValueError("Step 41A accepts GCRS state vectors only")
    if not isfinite(radial_bias_m) or radial_bias_m <= 0 or radial_bias_m > 1000:
        raise ValueError("Alternative bias must be finite, positive, and <= 1000 m")
    xyz = orbit_b.data["position_km"]
    values = [float(xyz[k]) for k in ("x", "y", "z")]
    radius = sqrt(sum(v * v for v in values))
    if not isfinite(radius) or radius <= 6371.0:
        raise ValueError("Invalid synthetic satellite state")
    km_bias = radial_bias_m / 1000.0
    modified = orbit_b.model_copy(deep=True)
    modified.solution_id = orbit_b.solution_id + "-controlled-radial-alternative"
    modified.source_id = "controlled_alternative_simulated_state"
    modified.quality_status = "unverified"
    modified.is_hypothetical = True
    for name, value in zip(("x", "y", "z"), values):
        modified.data["position_km"][name] = value + (value / radius) * km_bias
    return modified


def _case_summary(primary_case: dict) -> dict:
    if not primary_case["available"]:
        return {"available": False, "reason": primary_case.get("reason"), "closest_approach": None}
    result = primary_case["closest_approach"]
    return {
        "available": True,
        "reason": None,
        "closest_approach": {
            "miss_distance_m": round(float(result["miss_distance_km"]) * 1000.0, 3),
            "tca_utc": result["tca_utc"],
            "relative_speed_m_s": round(float(result["relative_speed_km_s"]) * 1000.0, 3),
            "at_window_boundary": bool(result["tca_at_window_boundary"]),
            "at_burn_boundary": bool(result["tca_at_burn_boundary"]),
        },
    }


def _alternate_case(label: str, orbit_a: OrbitSolution, orbit_b: OrbitSolution,
                    active: dict, start: datetime, end: datetime) -> dict:
    use_a, use_b = CASE_FLAGS[label]
    needed = [norad for use, norad in ((use_a, orbit_a.norad_id), (use_b, orbit_b.norad_id))
              if use and norad not in active]
    if needed:
        return {"available": False, "reason": "No active intent for satellite(s): " + ", ".join(map(str, needed)), "closest_approach": None}
    plan_a = active[orbit_a.norad_id] if use_a else None
    plan_b = active[orbit_b.norad_id] if use_b else None
    for plan in (plan_a, plan_b):
        if plan and not start <= plan["planned_at_utc"] < end:
            return {"available": False, "reason": "Maneuver outside unchanged event evaluation window", "closest_approach": None}
    calc = evaluate_piecewise_encounter(orbit_a, orbit_b, plan_a, plan_b, start, end)
    return _case_summary({"available": True, "closest_approach": calc})


def _compare_sources(nominal: dict, alternative: dict) -> dict:
    if not nominal["available"] or not alternative["available"]:
        return {
            "available": False,
            "reason": nominal.get("reason") or alternative.get("reason"),
            "delta_miss_distance_m": None, "delta_tca_seconds": None,
            "threshold_classification_disagreement": False,
            "miss_distance_disagreement": False, "tca_disagreement": False,
            "window_limited": None, "needs_review": False,
        }
    a, b = nominal["closest_approach"], alternative["closest_approach"]
    delta = b["miss_distance_m"] - a["miss_distance_m"]
    tca_delta = (datetime.fromisoformat(b["tca_utc"]) - datetime.fromisoformat(a["tca_utc"])).total_seconds()
    t_mismatch = (a["miss_distance_m"] < SCREENING_THRESHOLD_M) != (b["miss_distance_m"] < SCREENING_THRESHOLD_M)
    d_mismatch = abs(delta) >= MISS_DISTANCE_DISAGREEMENT_M
    tca_mismatch = abs(tca_delta) >= TCA_DISAGREEMENT_S
    limited = a["at_window_boundary"] or b["at_window_boundary"] or a["at_burn_boundary"] or b["at_burn_boundary"]
    return {
        "available": True, "reason": None,
        "delta_miss_distance_m": round(delta, 3),
        "delta_tca_seconds": round(tca_delta, 3),
        "threshold_classification_disagreement": t_mismatch,
        "miss_distance_disagreement": d_mismatch,
        "tca_disagreement": tca_mismatch,
        "window_limited": limited,
        "needs_review": bool(t_mismatch or d_mismatch or tca_mismatch or limited),
    }


def build_multi_source_assessment(*, primary: dict,
                                  orbit_a: OrbitSolution, orbit_b: OrbitSolution,
                                  active: dict[int, dict], alternative_bias_m: float = ALTERNATIVE_RADIAL_BIAS_M) -> dict:
    """Compare the same four plans with two explicitly correlated input solutions.

    Primary window is reused unchanged, including all intent times and event
    version. No source is modified, persisted, averaged, or trusted as ground truth.
    """
    start = datetime.fromisoformat(primary["evaluation_start_utc"])
    end = datetime.fromisoformat(primary["evaluation_end_utc"])
    if orbit_a.epoch_utc != orbit_b.epoch_utc:
        raise ValueError("Sources must share an initial epoch")
    if (orbit_a.norad_id, orbit_b.norad_id) != tuple(primary["pair_norad_ids"]):
        raise ValueError("Source identity does not match selected event pair")
    alternative_b = alternative_solution_b(orbit_b, radial_bias_m=alternative_bias_m)
    comparison = []
    for row in primary["cases"]:
        label = row["case"]
        if label not in CASE_FLAGS:
            raise ValueError(f"Unknown maneuver scenario: {label}")
        nominal = _case_summary(row)
        alternate = _alternate_case(label, orbit_a, alternative_b, active, start, end)
        compare = _compare_sources(nominal, alternate)
        comparison.append({
            "case": label,
            "nominal_source": nominal,
            "alternative_source": alternate,
            "comparison": compare,
        })
    available = [row for row in comparison if row["comparison"]["available"]]
    review = sum(row["comparison"]["needs_review"] for row in available)
    threshold_mismatch = sum(row["comparison"]["threshold_classification_disagreement"] for row in available)
    quality = build_source_quality(
        primary=primary, orbit_a=orbit_a, orbit_b=orbit_b,
        alternative_b=alternative_b, comparison_rows=comparison,
    )
    return {
        "source_quality": quality,
        "event_id": primary["event_id"],
        "event_version": primary["event_version"],
        "pair_norad_ids": primary["pair_norad_ids"],
        "scenario_type": primary["scenario"]["scenario_type"],
        "evaluation_start_utc": primary["evaluation_start_utc"],
        "evaluation_end_utc": primary["evaluation_end_utc"],
        "reference_frame": "GCRS",
        "propagation_model": "two_body_numerical",
        "comparison_type": "correlated_synthetic_orbit_solution_sensitivity",
        "sources": [
            {"source_id": "nominal_synthetic", "label": "Nominal simulated solution",
             "solution_ids": [orbit_a.solution_id, orbit_b.solution_id],
             "source_kind": "simulation", "dependency_group": "same_synthetic_event_basis",
             "is_independent_observation": False},
            {"source_id": "controlled_alternative", "label": "Controlled alternate simulated solution",
             "solution_ids": [orbit_a.solution_id, alternative_b.solution_id],
             "source_kind": "simulation", "dependency_group": "same_synthetic_event_basis",
             "altered_satellite_norad_id": orbit_b.norad_id,
             "alternative_epoch_radial_position_shift_m": alternative_bias_m,
             "is_independent_observation": False},
        ],
        "source_independence_verified": False,
        "orbital_covariance_available": False,
        "uncertainty_comparison_available": False,
        "demo_screening_threshold_m": SCREENING_THRESHOLD_M,
        "disagreement_rules": {
            "absolute_miss_distance_difference_m": MISS_DISTANCE_DISAGREEMENT_M,
            "absolute_tca_difference_s": TCA_DISAGREEMENT_S,
            "screening_class_difference_triggers_review": True,
            "boundary_minimum_triggers_review": True,
        },
        "cases": comparison,
        "summary": {
            "available_cases": len(available),
            "cases_requiring_review": review,
            "threshold_classification_disagreements": threshold_mismatch,
            "status": "synthetic_disagreement_review" if review else "synthetic_sensitivity_only",
            "operational_clearance": False,
            "automatic_maneuver_recommendation": False,
        },
        "notes": [
            "The alternative is a controlled radial position shift applied at the same epoch to Operator B's synthetic state.",
            "Both solutions are derived from the SAME original synthetic event. They are NOT independent orbital observations.",
            "200 m input state shift is a demonstration sensitivity parameter, NOT measured error or 1-sigma uncertainty.",
            "All cases share the original event evaluation window and existing operator intent snapshot.",
            "Disagreement flags identify model sensitivity and screening-rule differences; do not average correlated results.",
            "No measured covariance, probability of collision, or operational safety decision is supplied.",
        ],
    }
