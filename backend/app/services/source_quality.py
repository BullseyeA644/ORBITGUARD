"""Step 42: provenance and uncertainty guardrails for existing Step 41A comparisons.

This module does not infer an observation time, 1-sigma error, covariance,
source independence, or collision probability from synthetic orbit states.
No data is fetched and no event is modified.
"""
from datetime import datetime, timezone


def _utc(value):
    if value is None:
        return None
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("Orbit solution timestamps must include a UTC offset")
    return value.astimezone(timezone.utc).isoformat()


def _source_record(source, *, role: str, scenario_id: str) -> dict:
    """State reference epoch is NOT an observation timestamp or data receipt time."""
    if source.frame != "GCRS" or source.representation != "STATE_VECTOR":
        raise ValueError("Step 42 synthetic assessment requires GCRS state vectors")
    if not source.is_hypothetical or source.source_kind != "simulation":
        raise ValueError("Step 42 synthetic evidence cannot be assigned to external sources")
    return {
        "role": role,
        "norad_id": source.norad_id,
        "solution_id": source.solution_id,
        "source_id": source.source_id,
        "source_kind": source.source_kind,
        "dependency_group": source.dependency_group,
        "scenario_type": scenario_id,
        "frame": source.frame,
        "representation": source.representation,
        "reference_epoch_utc": _utc(source.epoch_utc),
        "received_at_utc": _utc(getattr(source, "received_at_utc", None)),
        "observation_timestamp_utc": None,
        "observation_age_minutes": None,
        "observation_freshness_status": "not_verifiable_synthetic",
        "quality_status": getattr(source, "quality_status", None),
        "is_hypothetical": source.is_hypothetical,
        "is_independent_observation": False,
        "covariance_available": False,
        "position_uncertainty_1sigma_m": None,
        "uncertainty_status": "not_reported",
    }


def build_source_quality(*, primary: dict, orbit_a, orbit_b, alternative_b,
                         comparison_rows: list[dict]) -> dict:
    """Build a deterministic review gate from actual solution metadata.

    Multiple independent source *claims* are not sufficient to verify
    independence. For Step 42 all state vectors are deliberately correlated.
    """
    scenario_type = primary["scenario"]["scenario_type"]
    nominal_records = [
        _source_record(orbit_a, role="operator_a", scenario_id=scenario_type),
        _source_record(orbit_b, role="operator_b", scenario_id=scenario_type),
    ]
    alternative_records = [
        _source_record(orbit_a, role="operator_a", scenario_id=scenario_type),
        _source_record(alternative_b, role="operator_b", scenario_id=scenario_type),
    ]
    # Check metadata consistency instead of treating distinct labels as evidence.
    records = nominal_records + alternative_records
    groups = {row["dependency_group"] for row in records}
    epoch_values = {row["reference_epoch_utc"] for row in records}
    if len(epoch_values) != 1:
        raise ValueError("Synthetic source epoch mismatch")
    correlated = len(groups) == 1
    if not correlated:
        raise ValueError("Step 42 synthetic solutions must retain their shared dependency group")
    assessments = []
    for row in comparison_rows:
        case = row["case"]
        rule = row["comparison"]
        if not rule["available"]:
            action = "scenario_unavailable"
            codes = ["required_operator_intent_missing_or_invalid"]
        elif rule["needs_review"]:
            action = "review_synthetic_disagreement"
            codes = []
            if rule["threshold_classification_disagreement"]:
                codes.append("threshold_classification_disagreement")
            if rule["miss_distance_disagreement"]:
                codes.append("miss_distance_disagreement")
            if rule["tca_disagreement"]:
                codes.append("tca_disagreement")
            if rule["window_limited"]:
                codes.append("incomplete_window_or_burn_minimum")
        else:
            action = "synthetic_sensitivity_only"
            codes = []
        assessments.append({
            "case": case,
            "action": action,
            "reason_codes": codes,
            "uncertainty_qualified": False,
            "collision_probability_available": False,
            "operational_clearance": False,
        })
    return {
        "schema_version": 1,
        "evidence_type": "controlled_correlated_synthetic_states",
        "reference_epoch_utc": nominal_records[0]["reference_epoch_utc"],
        "solutions": [
            {"comparison_source_id": "nominal_synthetic", "records": nominal_records},
            {"comparison_source_id": "controlled_alternative", "records": alternative_records},
        ],
        "source_independence": {
            "status": "not_independent",
            "shared_dependency_group": nominal_records[0]["dependency_group"],
            "verified_independent_observation_count": 0,
            "reason": "Both predictions reuse the same nominal state basis. Only B's simulated epoch position is shifted.",
        },
        "data_freshness": {
            "status": "not_verifiable_synthetic",
            "observation_timestamps_available": False,
            "reason": "State reference epoch is a simulation epoch, not an observation or receipt timestamp.",
        },
        "uncertainty": {
            "status": "unquantified_missing_covariance",
            "orbital_covariance_available": False,
            "miss_distance_confidence_interval_m": None,
            "collision_probability": None,
            "reason": "No observed state covariance or validated uncertainty model was supplied. The controlled 200 m shift is not 1 sigma.",
        },
        "reconciliation": {
            "policy": "review_without_fusing_correlated_solutions",
            "can_average_distances": False,
            "can_weight_by_confidence": False,
            "can_issue_operational_clearance": False,
            "case_assessments": assessments,
            "overall_action": (
                "review_synthetic_disagreement"
                if any(row["action"] == "review_synthetic_disagreement" for row in assessments)
                else "synthetic_sensitivity_only"
            ),
        },
        "limitations": [
            "This assessment establishes provenance and missing-data status, not independent source truth.",
            "Neither input supplies real measurement timestamps or source covariance.",
            "No probability of collision, confidence bound, precision weighting, or maneuver authorization is inferred.",
        ],
    }
