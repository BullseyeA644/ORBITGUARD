"""OrbitGuard V1: compare and rank hypothetical maneuver candidates.

Uses the existing maneuver_comparison.compare_maneuver_scenarios engine.
Scores are transparent GEOMETRIC HEURISTICS, not collision probabilities,
certification of safety, or authorization to command a spacecraft.
"""

from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Any, Mapping, Sequence


VALID_DIRECTIONS = frozenset({
    "prograde", "retrograde", "radial_out", "radial_in",
    "normal_plus", "normal_minus",
})

# V1 defaults only. Custom candidates can be supplied by the caller.
DEFAULT_CANDIDATES = (
    {"name": "Small prograde", "direction": "prograde", "delta_v_m_s": 0.1},
    {"name": "Small retrograde", "direction": "retrograde", "delta_v_m_s": 0.1},
    {"name": "Radial outward", "direction": "radial_out", "delta_v_m_s": 0.1},
    {"name": "Normal positive", "direction": "normal_plus", "delta_v_m_s": 0.1},
)


def _nonnegative_finite(value: float, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        value = float(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return value


def _validate_candidates(candidates: Sequence[Mapping[str, Any]]) -> list[dict]:
    seen = {"no_burn"}
    validated = []
    if len(candidates) > 12:
        raise ValueError("V1 supports at most 12 maneuver candidates")
    for candidate in candidates:
        if not isinstance(candidate, Mapping):
            raise ValueError("Each candidate must be a mapping")
        name = candidate.get("name")
        direction = candidate.get("direction")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Every maneuver candidate needs a nonempty name")
        name = name.strip()
        if name in seen:
            raise ValueError(f"Duplicate candidate name: {name}")
        seen.add(name)
        if direction not in VALID_DIRECTIONS:
            raise ValueError(f"Unknown direction: {direction}")
        dv = _nonnegative_finite(candidate.get("delta_v_m_s"), "delta_v_m_s")
        if not (0 < dv <= 10):
            raise ValueError("delta_v_m_s must be greater than zero and at most 10")
        validated.append({"name": name, "direction": direction, "delta_v_m_s": dv})
    return validated


def rank_evaluated_candidates(
    evaluations: Sequence[Mapping[str, Any]],
    *,
    fuel_penalty_km_per_m_s: float = 1.0,
    disagreement_penalty: float = 0.25,
) -> list[dict]:
    """Rank evaluated candidates, including no-burn, on a documented heuristic.

    Score = worst post-maneuver miss distance (km)
          - fuel_penalty * magnitude(delta-v in m/s)
          - disagreement_penalty * spread of post-maneuver miss distances (km).
    Larger score is preferred, NOT necessarily safer. No collision Pc is computed.
    """
    fuel_penalty = _nonnegative_finite(fuel_penalty_km_per_m_s, "fuel_penalty_km_per_m_s")
    spread_penalty = _nonnegative_finite(disagreement_penalty, "disagreement_penalty")
    ranked = []
    for evaluation in evaluations:
        rows = evaluation.get("results", [])
        if not rows:
            raise ValueError("Candidate evaluation has no scenario results")
        misses = []
        gains = []
        for row in rows:
            before = _nonnegative_finite(
                row["before_maneuver"]["miss_distance_km"], "before miss distance"
            )
            after = _nonnegative_finite(
                row["after_maneuver"]["miss_distance_km"], "after miss distance"
            )
            misses.append(after)
            gains.append(after - before)
        dv = _nonnegative_finite(evaluation["delta_v_m_s"], "candidate delta-v")
        worst_miss = min(misses)
        spread = max(misses) - worst_miss
        score = worst_miss - fuel_penalty * dv - spread_penalty * spread
        ranked.append({
            "name": evaluation["name"],
            "direction": evaluation["direction"],
            "delta_v_m_s": dv,
            "scenario_count": len(rows),
            "worst_post_miss_km": round(worst_miss, 6),
            "post_miss_spread_km": round(spread, 6),
            "smallest_miss_change_km": round(min(gains), 6),
            "score": round(score, 6),
            "scenario_results": list(rows),
            "secondary_conjunctions_checked": False,
            "safety_assessment": "NOT_EVALUATED",
        })
    ranked.sort(key=lambda item: (-item["score"], item["delta_v_m_s"], item["name"]))
    for index, entry in enumerate(ranked, start=1):
        entry["rank"] = index
    return ranked


def rank_maneuver_candidates(
    scenarios: Mapping[str, tuple],
    *,
    burn_time: datetime,
    candidates: Sequence[Mapping[str, Any]] | None = None,
    evaluation_minutes: int = 5,
    step_seconds: int = 60,
    fuel_penalty_km_per_m_s: float = 1.0,
    disagreement_penalty: float = 0.25,
) -> dict:
    """Evaluate the same candidate specification under every supplied scenario.

    Each scenario contains (orbit_for_A, orbit_for_B). The same local-direction
    burn is applied at the same UTC time in every scenario. This function does
    not perform secondary conjunction screening or calculate collision risk.
    """
    if not scenarios:
        raise ValueError("Supply at least one scenario")
    if burn_time.tzinfo is None or burn_time.utcoffset() is None:
        raise ValueError("burn_time must have a timezone")
    if not 1 <= evaluation_minutes <= 120:
        raise ValueError("evaluation_minutes must be between 1 and 120")
    if not 10 <= step_seconds <= 600:
        raise ValueError("step_seconds must be between 10 and 600")
    fuel_penalty = _nonnegative_finite(fuel_penalty_km_per_m_s, "fuel_penalty_km_per_m_s")
    spread_penalty = _nonnegative_finite(disagreement_penalty, "disagreement_penalty")

    chosen = _validate_candidates(DEFAULT_CANDIDATES if candidates is None else candidates)
    if not chosen:
        raise ValueError("Supply at least one actual maneuver candidate")

    # Deferred import keeps the pure ranking function independently testable.
    from app.services.maneuver_comparison import compare_maneuver_scenarios

    evaluations = []
    for candidate in chosen:
        comparison = compare_maneuver_scenarios(
            scenarios,
            burn_time=burn_time,
            direction=candidate["direction"],
            delta_v_m_s=candidate["delta_v_m_s"],
            evaluation_minutes=evaluation_minutes,
            step_seconds=step_seconds,
        )
        evaluations.append({**candidate, "results": comparison["results"]})

    # No-burn is a genuine baseline, NOT a pretend zero-delta-v maneuver.
    baseline = []
    for row in evaluations[0]["results"]:
        baseline.append({
            "scenario": row["scenario"],
            "before_maneuver": row["before_maneuver"],
            "after_maneuver": row["before_maneuver"],
            "miss_distance_change_km": 0.0,
        })
    evaluations.append({
        "name": "no_burn",
        "direction": "none",
        "delta_v_m_s": 0.0,
        "results": baseline,
    })

    ranking = rank_evaluated_candidates(
        evaluations,
        fuel_penalty_km_per_m_s=fuel_penalty,
        disagreement_penalty=spread_penalty,
    )
    dependencies = {
        label: sorted({orbit.dependency_group for orbit in pair})
        for label, pair in scenarios.items()
    }
    return {
        "object_a_id": next(iter(scenarios.values()))[0].norad_id,
        "object_b_id": next(iter(scenarios.values()))[1].norad_id,
        "burn_time_utc": burn_time.isoformat(),
        "evaluation_minutes": evaluation_minutes,
        "reference_frame": "GCRS",
        "model": "two_body_numerical",
        "ranking_criteria": {
            "formula": "min(post_miss_km) - fuel_weight*delta_v_m_s - disagreement_weight*(max(post_miss_km)-min(post_miss_km))",
            "fuel_penalty_km_per_m_s": fuel_penalty,
            "disagreement_penalty": spread_penalty,
            "higher_score_preferred": True,
        },
        "scenario_dependency_groups": dependencies,
        "ranked_candidates": ranking,
        "note": (
            "Research geometry-only ranking, not a safety or collision-probability assessment. "
            "The simulated scenario derived from CelesTrak is NOT an independent source. "
            "Only the selected A/B pair is screened. Secondary conjunctions are NOT checked. "
            "For a meaningful avoidance case, choose a near-conjunction scenario and longer evaluation windows."
        ),
    }
