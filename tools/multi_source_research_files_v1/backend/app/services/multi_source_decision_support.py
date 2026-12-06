"""Research-only interpretation of already calculated, correlated synthetic cases.

No new maneuver optimization, covariance estimation or safety authorization.
"""
from math import isfinite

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
            outputs.append({"case": case, "label": name, "available": True, "consistency": "baseline", "geometric_improvement_m": {"nominal": 0.0, "alternate": 0.0}, "still_below_demo_threshold": {"nominal": row["nominal_source"]["closest_approach"]["miss_distance_m"] < assessment["demo_screening_threshold_m"], "alternate": row["alternative_source"]["closest_approach"]["miss_distance_m"] < assessment["demo_screening_threshold_m"]}})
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
        outputs.append({"case": case, "label": name, "available": True, "consistency": consistency, "geometric_improvement_m": changes, "still_below_demo_threshold": below})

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
