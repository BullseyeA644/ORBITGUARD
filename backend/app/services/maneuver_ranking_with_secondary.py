"""OrbitGuard V1: rank maneuver candidates after secondary-conjunction screening.

Adds an optional second layer above the existing geometric maneuver ranker.
No orbital data is modified, and no spacecraft commands are issued.

Screening uses one minimum separation per pair in the evaluation window.
A distance threshold is NOT a collision probability or proof of safety.
"""

from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Mapping, Sequence

from app.models.orbit_solution import OrbitSolution
from app.services.assembly_registry import same_assembly
from app.services.maneuver_candidate_ranker import rank_maneuver_candidates
from app.services.pair_scenario_comparison import _closest_approach
from app.services.secondary_conjunction_screening import screen_secondary_conjunctions


def rank_maneuvers_with_secondary(
    scenarios: Mapping[str, tuple[OrbitSolution, OrbitSolution]],
    neighbors_by_scenario: Mapping[str, Sequence[OrbitSolution]],
    *,
    burn_time: datetime,
    candidates: Sequence[dict] | None = None,
    evaluation_minutes: int = 2,
    step_seconds: int = 60,
    threshold_km: float = 0.02,
    fuel_penalty_km_per_m_s: float = 1.0,
    disagreement_penalty: float = 0.25,
) -> dict:
    """Rank maneuvers for A versus B and selected additional objects.

    Every scenario must contain the same NORAD IDs for A, B and neighbors.
    'no_burn' is assessed separately without applying a fictitious burn.
    Ranking order: fewer NEW secondary flags, fewer primary flags after the
    maneuver, fewer remaining secondary flags, then geometric score.
    """
    if not scenarios or set(scenarios) != set(neighbors_by_scenario):
        raise ValueError("Provide matching scenario names and neighbors for every scenario")
    if burn_time.tzinfo is None or burn_time.utcoffset() is None:
        raise ValueError("burn_time must have timezone information")
    if isinstance(threshold_km, bool) or not isfinite(float(threshold_km)) or float(threshold_km) <= 0:
        raise ValueError("threshold_km must be positive and finite")

    reference_ids = None
    for name, pair in scenarios.items():
        if len(pair) != 2:
            raise ValueError(f"Scenario {name!r} requires (A, B)")
        a, b = pair
        if a.norad_id == b.norad_id or same_assembly(a.norad_id, b.norad_id):
            raise ValueError("Primary pair must be two distinct, separate objects")
        others = list(neighbors_by_scenario[name])
        if not 1 <= len(others) <= 8:
            raise ValueError("Supply 1 to 8 nearby objects per scenario for this V1 test")
        ids = [obj.norad_id for obj in others]
        if len(ids) != len(set(ids)) or a.norad_id in ids or b.norad_id in ids:
            raise ValueError("Duplicate object in a single scenario")
        scenario_ids = (a.norad_id, b.norad_id, tuple(sorted(ids)))
        if reference_ids is None:
            reference_ids = scenario_ids
        elif scenario_ids != reference_ids:
            raise ValueError("Every scenario must compare the same physical objects")

    result = rank_maneuver_candidates(
        scenarios,
        burn_time=burn_time,
        candidates=candidates,
        evaluation_minutes=evaluation_minutes,
        step_seconds=step_seconds,
        fuel_penalty_km_per_m_s=fuel_penalty_km_per_m_s,
        disagreement_penalty=disagreement_penalty,
    )

    start = burn_time.astimezone(timezone.utc)
    duration_seconds = evaluation_minutes * 60

    for candidate in result["ranked_candidates"]:
        candidate["geometric_rank"] = candidate["rank"]
        candidate["secondary_conjunctions_checked"] = True
        candidate["safety_assessment"] = "NOT_DETERMINED"
        new_count = 0
        remaining_count = 0
        primary_after_count = 0
        details = []

        for scenario_name, (a, b) in scenarios.items():
            neighbors = list(neighbors_by_scenario[scenario_name])
            if candidate["direction"] == "none":
                # Doing nothing needs screening too, but not an impulsive burn.
                secondary_rows = []
                excluded = []
                for other in neighbors:
                    if same_assembly(a.norad_id, other.norad_id):
                        excluded.append(other.norad_id)
                        continue
                    event = _closest_approach(
                        a, other, start, duration_seconds, step_seconds
                    )
                    flagged = event["miss_distance_km"] <= threshold_km
                    secondary_rows.append({
                        "other_norad_id": other.norad_id,
                        "classification": "still_flagged" if flagged else "not_flagged",
                        "before": event,
                        "after": event,
                        "flagged_before": flagged,
                        "flagged_after": flagged,
                    })
                primary_row = next(
                    row for row in candidate["scenario_results"]
                    if row["scenario"] == scenario_name
                )
                primary_flagged = (
                    primary_row["after_maneuver"]["miss_distance_km"] <= threshold_km
                )
            else:
                check = screen_secondary_conjunctions(
                    primary_a=a,
                    primary_b=b,
                    other_objects=neighbors,
                    burn_time=start,
                    direction=candidate["direction"],
                    delta_v_m_s=candidate["delta_v_m_s"],
                    evaluation_minutes=evaluation_minutes,
                    step_seconds=step_seconds,
                    threshold_km=threshold_km,
                )
                secondary_rows = check["secondary_pairs"]
                excluded = [row["norad_id"] for row in check["assembly_exclusions"]]
                primary_flagged = check["primary_pair"]["flagged_after"]

            introduced = sum(row["classification"] == "newly_flagged" for row in secondary_rows)
            flagged_after = sum(row["flagged_after"] for row in secondary_rows)
            new_count += introduced
            remaining_count += flagged_after
            primary_after_count += int(primary_flagged)
            details.append({
                "scenario": scenario_name,
                "new_secondary_flags": introduced,
                "secondary_flags_after": flagged_after,
                "primary_flagged_after": bool(primary_flagged),
                "assembly_excluded_ids": excluded,
                "secondary_pairs": secondary_rows,
            })

        candidate["new_secondary_flags"] = new_count
        candidate["secondary_flags_after"] = remaining_count
        candidate["primary_flags_after"] = primary_after_count
        candidate["secondary_results_by_scenario"] = details
        candidate["explanation"] = (
            f"{new_count} newly flagged secondary approaches, "
            f"{primary_after_count} primary flags, "
            f"{remaining_count} remaining secondary flags "
            f"across {len(scenarios)} scenario(s)."
        )

    # Each criterion is deliberately visible. This is a screening order only.
    result["ranked_candidates"].sort(key=lambda row: (
        row["new_secondary_flags"],
        row["primary_flags_after"],
        row["secondary_flags_after"],
        -row["score"],
        row["delta_v_m_s"],
        row["name"],
    ))
    for index, row in enumerate(result["ranked_candidates"], start=1):
        row["rank"] = index

    result["secondary_threshold_km"] = float(threshold_km)
    result["secondary_screening_coverage"] = "selected_neighbors_only"
    result["ranking_priority"] = [
        "fewest newly flagged secondary approaches",
        "fewest primary flags after maneuver",
        "fewest remaining secondary flags",
        "highest existing geometric score",
    ]
    result["note"] = (
        "Research-only ranking. Only supplied neighbors are screened in a finite "
        "time window, with a simplified two-body propagator and one nearest "
        "approach per pair. Flags are NOT collision probabilities or safety decisions. "
        "Hypothetical variants derived from CelesTrak are NOT independent sources."
    )
    return result
