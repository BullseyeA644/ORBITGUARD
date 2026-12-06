"""Research-only interpretation of already calculated, correlated synthetic cases.

No new maneuver optimization, covariance estimation or safety authorization.
"""
from math import isfinite

def _boundary_details(row, baseline=None):
    """Explain boundary-limited minima without claiming zero maneuver effect."""
    result = {}
    for source_key, label in (("nominal_source", "nominal"), ("alternative_source", "alternate")):
        item = (row.get(source_key) or {}).get("closest_approach") or {}
        previous = ((baseline or {}).get(source_key) or {}).get("closest_approach") or {}
        value = item.get("miss_distance_m")
        if value is None:
            result[label] = {"available": False}
            continue
        boundary = bool(item.get("at_window_boundary"))
        start = (item.get("tca_utc") == (baseline or {}).get("evaluation_start_utc"))
        # We only know the minimum is boundary-limited. Without an explicit
        # burn time we must not assert that it precedes the maneuver.
        result[label] = {
            "available": True,
            "absolute_miss_distance_m": float(value),
            "tca_utc": item.get("tca_utc"),
            "at_window_boundary": boundary,
            "at_burn_boundary": bool(item.get("at_burn_boundary")),
            "interpretation": ("window_boundary_minimum_not_full_encounter_tca" if boundary
                               else "interior_minimum_in_selected_window"),
        }
        if previous.get("miss_distance_m") is not None:
            result[label]["baseline_absolute_miss_distance_m"] = float(previous["miss_distance_m"])
            result[label]["change_from_baseline_m"] = round(float(value) - float(previous["miss_distance_m"]), 3)
            if boundary and result[label]["change_from_baseline_m"] == 0:
                result[label]["zero_change_is_inconclusive"] = True
    return result

CASE_LABELS = {"neither": "No maneuver", "operator_a_only": "Operator A only", "operator_b_only": "Operator B only", "both": "Both operators"}


def build_decision_support(assessment: dict) -> dict:
    rows = {row["case"]: row for row in assessment["cases"]}
    baseline = rows.get("neither")
    evidence = assessment.get("source_quality", {})
    outputs = []
    for case, name in CASE_LABELS.items():
        row = rows.get(case)
        if row is None or not row["comparison"]["available"]:
            outputs.append({"case": case, "label": name, "available": False, "reason": (row or {}).get("comparison", {}).get("reason", "Case absent"), "consistency": "not_evaluable", "geometric_improvement_m": None})
            continue
        if case == "neither":
            nominal_distance = float(row["nominal_source"]["closest_approach"]["miss_distance_m"])
            alternate_distance = float(row["alternative_source"]["closest_approach"]["miss_distance_m"])
            if not (isfinite(nominal_distance) and isfinite(alternate_distance)):
                raise ValueError("Nonfinite baseline separation")
            outputs.append({"case": case, "label": name, "available": True, "consistency": "baseline", "geometric_improvement_m": None, "source_minima": _boundary_details(row), "absolute_miss_distance_m": {"nominal": nominal_distance, "alternate": alternate_distance}, "still_below_demo_threshold": {"nominal": nominal_distance < assessment["demo_screening_threshold_m"], "alternate": alternate_distance < assessment["demo_screening_threshold_m"]}})
            continue
        if not baseline or not baseline["comparison"]["available"]:
            outputs.append({"case": case, "label": name, "available": True, "consistency": "baseline_missing", "geometric_improvement_m": None})
            continue
        changes = {}
        below = {}
        for source_key, display in (("nominal_source", "nominal"), ("alternative_source", "alternate")):
            d0 = float(baseline[source_key]["closest_approach"]["miss_distance_m"])
            d1 = float(row[source_key]["closest_approach"]["miss_distance_m"])
            if not (isfinite(d0) and isfinite(d1)):
                raise ValueError("Nonfinite separation")
            changes[display] = round(d1 - d0, 3)
            below[display] = d1 < assessment["demo_screening_threshold_m"]
        if all(x > 0 for x in changes.values()):
            consistency = "increases_separation_in_both"
        elif all(x < 0 for x in changes.values()):
            consistency = "reduces_separation_in_both"
        elif all(x == 0 for x in changes.values()):
            consistency = "unchanged_in_both"
        else:
            consistency = "mixed_effect_or_no_improvement"
        outputs.append({"case": case, "label": name, "available": True, "consistency": consistency, "geometric_improvement_m": changes, "source_minima": _boundary_details(row, baseline), "still_below_demo_threshold": below})

    evidence_gaps = []
    if not assessment.get("source_independence_verified", False):
        evidence_gaps.append("Independent source provenance not verified")
    if not assessment.get("orbital_covariance_available", False):
        evidence_gaps.append("Measured covariance not available")
    if any(not item["available"] for item in outputs):
        evidence_gaps.append("Some maneuver scenarios lack active operator intents")
    return {
        "schema_version": "synthetic_multi_source_decision_support_v1",
        "event_id": assessment["event_id"], "event_version": assessment["event_version"],
        "assessment_type": "correlated_synthetic_geometric_sensitivity_only",
        "source_independence_verified": False, "measured_covariance_available": False,
        "case_assessments": outputs,
        "source_classification_conflicts": assessment["summary"]["threshold_classification_disagreements"],
        "evidence_gaps": evidence_gaps,
        "next_action": "Request independent, epoch/frame-compatible source estimates with validated covariance and review secondary encounters before any operational decision",
        "no_source_ranking": True, "no_fusion_performed": True,
        "operational_clearance": False, "automatic_maneuver_recommendation": False,
        "notes": ["Geometric improvements are conditional on two correlated synthetic solutions, not evidence of safety.", "The demonstration threshold is illustrative, not a collision-probability criterion."]
    }
