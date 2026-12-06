"""Conservative, explainable geometric screening for OrbitGuard's synthetic demo.

This is a triage gate, NOT collision probability or permission to command spacecraft.
The demo threshold is configurable and has no operational safety meaning.

Use the unmaneuvered ('neither') encounter to decide whether the EVENT needs
further review. Other scenarios are existing operator intents / what-if results,
not recommendations. A boundary TCA means the search window is incomplete.
"""

from math import isfinite
from numbers import Real
from typing import Any, Mapping


DEMO_SCREENING_THRESHOLD_KM = 0.1  # 100 m, illustrative only


def _finite_distance(value: Any) -> float | None:
    """Return a valid nonnegative miss distance in km or None."""
    if isinstance(value, bool) or not isinstance(value, Real):
        return None
    distance = float(value)
    if not isfinite(distance) or distance < 0:
        return None
    return distance


def assess_conjunction_screening(
    analysis: Mapping[str, Any],
    *,
    threshold_km: float = DEMO_SCREENING_THRESHOLD_KM,
) -> dict[str, Any]:
    """Describe whether a conjunction warrants further assessment.

    Does NOT choose, recommend, approve or execute a maneuver.
    Threshold alone cannot establish collision probability.
    """
    if isinstance(threshold_km, bool) or not isinstance(threshold_km, Real):
        raise ValueError("threshold_km must be a positive finite number")
    threshold_km = float(threshold_km)
    if not isfinite(threshold_km) or threshold_km <= 0:
        raise ValueError("threshold_km must be a positive finite number")
    if not isinstance(analysis, Mapping):
        raise ValueError("analysis must be a mapping")

    cases = analysis.get("cases", [])
    if not isinstance(cases, list):
        raise ValueError("analysis.cases must be a list")
    baseline = next(
        (case for case in cases
         if isinstance(case, Mapping) and case.get("case") == "neither"),
        None,
    )
    baseline_encounter = (
        baseline.get("closest_approach")
        if isinstance(baseline, Mapping) and baseline.get("available") is True
        else None
    )
    if not isinstance(baseline_encounter, Mapping):
        baseline_encounter = None

    baseline_distance = _finite_distance(
        baseline_encounter.get("miss_distance_km") if baseline_encounter else None
    )
    baseline_boundary = (
        baseline_encounter.get("tca_at_window_boundary") is True
        if baseline_encounter else False
    )
    window_incomplete = baseline_boundary

    if baseline_distance is None:
        status = "insufficient_data"
        next_action = "obtain_valid_baseline"
        reason = "The unmaneuvered encounter has no valid miss distance."
        triggered = None
    else:
        triggered = baseline_distance <= threshold_km
        if triggered and window_incomplete:
            status = "review_required_window_incomplete"
            next_action = "review_and_extend_window"
            reason = (
                "The unmaneuvered encounter is within the example screening threshold, "
                "and its closest approach occurs at a window boundary."
            )
        elif triggered:
            status = "review_required"
            next_action = "review_orbit_quality_and_uncertainty"
            reason = "The unmaneuvered encounter is within the example screening threshold."
        elif window_incomplete:
            status = "window_incomplete"
            next_action = "extend_window_before_clearing"
            reason = (
                "The unmaneuvered encounter is outside the example threshold in this "
                "window, but its minimum is at a boundary."
            )
        else:
            status = "screening_not_flagged"
            next_action = "continue_monitoring"
            reason = (
                "No threshold crossing was detected for the unmaneuvered encounter "
                "inside the evaluated interval."
            )

    comparisons = []
    any_boundary = window_incomplete
    for case in cases:
        if not isinstance(case, Mapping):
            continue
        name = case.get("case")
        encounter = case.get("closest_approach")
        available = case.get("available") is True and isinstance(encounter, Mapping)
        distance = _finite_distance(encounter.get("miss_distance_km")) if available else None
        boundary = bool(encounter.get("tca_at_window_boundary") is True) if available else False
        any_boundary = any_boundary or boundary
        if distance is None:
            change_m = None
            effect = "not_evaluated"
        elif baseline_distance is None:
            change_m = None
            effect = "baseline_unavailable"
        else:
            change_m = round((distance - baseline_distance) * 1000, 3)
            if name == "neither" or abs(change_m) < 0.001:
                effect = "baseline_or_same_distance"
            elif change_m > 0:
                effect = "larger_separation_in_window"
            else:
                effect = "smaller_separation_in_window"
        comparisons.append({
            "case": name,
            "available": available,
            "miss_distance_m": round(distance * 1000, 3) if distance is not None else None,
            "difference_from_neither_m": change_m,
            "effect": effect,
            "tca_at_window_boundary": boundary,
            "comparison_preliminary": boundary or baseline_boundary,
        })

    return {
        "event_id": analysis.get("event_id"),
        "event_version": analysis.get("event_version"),
        "assessment_type": "geometric_screening_demo",
        "screening_threshold_km": threshold_km,
        "screening_threshold_is_operational": False,
        "unmaneuvered_miss_distance_km": baseline_distance,
        "screening_triggered": triggered,
        "status": status,
        "next_action": next_action,
        "reason": reason,
        "window_incomplete": window_incomplete,
        "any_scenario_tca_at_window_boundary": any_boundary,
        "automatic_maneuver_recommendation": False,
        "operator_submitted_intents_are_what_if_scenarios": True,
        "case_comparisons": comparisons,
        "limitations": [
            "Demo threshold is illustrative, not an operational collision threshold.",
            "No covariance or collision probability is available.",
            "Boundary TCA requires a wider encounter window before ranking conclusions.",
            "Existing operator intents are compared, not automatically recommended.",
            "Synthetic trajectories are not independent orbital observations.",
        ],
    }
