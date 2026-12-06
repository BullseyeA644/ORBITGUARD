"""Compare the same hypothetical maneuver across several orbit scenarios.

For each scenario, both objects are propagated over an identical UTC window.
Only object A performs the hypothetical maneuver; object B is unchanged.

The output measures changes in geometric miss distance, NOT collision
probability or a determination of operational safety. No spacecraft commands.
"""

from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Mapping

from app.models.orbit_solution import OrbitSolution
from app.services.maneuver_engine import apply_impulsive_maneuver
from app.services.pair_scenario_comparison import _closest_approach


def compare_maneuver_scenarios(
    scenarios: Mapping[str, tuple[OrbitSolution, OrbitSolution]],
    *,
    burn_time: datetime,
    direction: str = "prograde",
    delta_v_m_s: float = 0.1,
    evaluation_minutes: int = 10,
    step_seconds: int = 60,
) -> dict:
    """Compare no burn vs. a burn on A for each supplied (A, B) pair.

    `scenarios` maps labels to (object_a_orbit, object_b_orbit).
    All scenarios use identical burn specifications and evaluation times.
    The burn direction is defined locally from A's pre-burn state in each
    scenario, not from a single fixed inertial vector.
    """
    if not scenarios:
        raise ValueError("Supply at least one orbital scenario")
    if burn_time.tzinfo is None or burn_time.utcoffset() is None:
        raise ValueError("burn_time must be timezone-aware")
    if not 1 <= evaluation_minutes <= 120:
        raise ValueError("evaluation_minutes must be between 1 and 120")
    if not 10 <= step_seconds <= 600:
        raise ValueError("step_seconds must be between 10 and 600")
    if not isfinite(delta_v_m_s) or not 0 < delta_v_m_s <= 10:
        raise ValueError("delta_v_m_s must be greater than zero and at most 10")

    burn_time = burn_time.astimezone(timezone.utc)
    end_time = burn_time + timedelta(minutes=evaluation_minutes)
    results = []
    expected_ids = None

    for scenario_name, pair in scenarios.items():
        if not scenario_name or not isinstance(pair, tuple) or len(pair) != 2:
            raise ValueError("Each scenario must have a name and an (A, B) pair")
        object_a, object_b = pair
        if object_a.representation != "STATE_VECTOR" or object_b.representation != "STATE_VECTOR":
            raise ValueError("V1 maneuver comparison requires STATE_VECTOR solutions")
        if object_a.norad_id == object_b.norad_id:
            raise ValueError("A and B must be different space objects")
        ids = (object_a.norad_id, object_b.norad_id)
        if expected_ids is None:
            expected_ids = ids
        elif ids != expected_ids:
            raise ValueError("Every scenario must describe the same ordered object pair")

        # Our current numerical propagator supports up to 24 hours per state.
        for solution in (object_a, object_b):
            age_start = (burn_time - solution.epoch_utc).total_seconds()
            age_end = (end_time - solution.epoch_utc).total_seconds()
            if age_start < 0:
                raise ValueError("Burn time precedes an orbital solution epoch")
            if age_end > 24 * 3600:
                raise ValueError("Requested evaluation extends past the 24-hour model limit")

        # Evaluate both choices from the SAME burn time to the SAME end time.
        before = _closest_approach(
            object_a, object_b, burn_time,
            evaluation_minutes * 60, step_seconds,
        )
        maneuvered_a = apply_impulsive_maneuver(
            object_a, burn_time,
            direction=direction, delta_v_m_s=delta_v_m_s,
        )
        after = _closest_approach(
            maneuvered_a, object_b, burn_time,
            evaluation_minutes * 60, step_seconds,
        )
        miss_change = round(after["miss_distance_km"] - before["miss_distance_km"], 6)
        results.append({
            "scenario": scenario_name,
            "source_a": object_a.source_id,
            "source_b": object_b.source_id,
            "dependency_groups": [object_a.dependency_group, object_b.dependency_group],
            "hypothetical_input": object_a.is_hypothetical or object_b.is_hypothetical,
            "before_maneuver": before,
            "after_maneuver": after,
            "miss_distance_change_km": miss_change,
            "maneuvered_solution_id": maneuvered_a.solution_id,
        })

    return {
        "object_a_id": expected_ids[0],
        "object_b_id": expected_ids[1],
        "burn_time_utc": burn_time.isoformat(),
        "evaluation_end_utc": end_time.isoformat(),
        "reference_frame": "GCRS",
        "propagator": "two_body_numerical",
        "candidate": {"direction": direction, "delta_v_m_s": delta_v_m_s},
        "scenario_count": len(results),
        "results": results,
        "note": (
            "Controlled geometric comparison only; no collision probability or safety claim. "
            "The same local-direction burn is applied separately within each scenario. "
            "Synthetic variants derived from a single catalogue are not independent sources. "
            "Only the selected A/B pair is screened, not secondary conjunctions. "
            "A boundary TCA or coarse sampling limits the interpretation."
        ),
    }
