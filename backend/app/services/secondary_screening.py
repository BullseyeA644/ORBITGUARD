"""Step 36: read-only, synthetic secondary-conjunction screening.

Every coordinated satellite is compared with the OTHER eight catalogue objects,
not merely the primary event counterpart. A single planned impulsive maneuver
changes only its owner's trajectory. Identical GCRS two-body conditions and
one fixed interval are used for baseline and what-if cases. Geometric screening
only: no covariance, collision probability, safety approval or spacecraft command.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import ceil, isfinite

import numpy as np
from scipy.optimize import minimize_scalar

from app.models.orbit_solution import OrbitSolution
from app.services.maneuver_engine import apply_impulsive_maneuver
from app.services.traffic_overview import (
    CATALOGUE, DEMO_SCREENING_THRESHOLD_KM, _initial_state,
    _orbit_solutions, _propagators,
)

SAMPLE_STEP_SECONDS = 15.0
MAX_WINDOW_SECONDS = 3600.0


def _measure(arc_a, arc_b, ticks: np.ndarray, start: datetime, duration: float) -> dict:
    """Search sample brackets, refine interior minima, and include both edges."""
    a = np.asarray(arc_a(ticks))
    b = np.asarray(arc_b(ticks))
    dist2 = np.sum((a[:3] - b[:3]) ** 2, axis=0)
    candidates = [(float(dist2[0]), 0.0), (float(dist2[-1]), duration)]
    for i in range(1, len(ticks) - 1):
        if dist2[i] <= dist2[i - 1] and dist2[i] <= dist2[i + 1]:
            lo, hi = float(ticks[i - 1]), float(ticks[i + 1])
            refined = minimize_scalar(
                lambda t: float(np.sum((arc_a(float(t))[:3] - arc_b(float(t))[:3]) ** 2)),
                bounds=(lo, hi), method="bounded", options={"xatol": 0.01},
            )
            if refined.success:
                candidates.append((float(refined.fun), float(refined.x)))
    _, at = min(candidates, key=lambda x: x[0])
    state_a, state_b = arc_a(at), arc_b(at)
    distance_m = float(np.linalg.norm(state_a[:3] - state_b[:3]) * 1000.0)
    speed_m_s = float(np.linalg.norm(state_a[3:] - state_b[3:]) * 1000.0)
    if not isfinite(distance_m) or not isfinite(speed_m_s):
        raise ValueError("Nonfinite secondary encounter prediction")
    return {
        "tca_utc": (start + timedelta(seconds=at)).isoformat(),
        "miss_distance_m": round(distance_m, 3),
        "relative_speed_m_s": round(speed_m_s, 3),
        "at_window_boundary": at < 0.05 or duration - at < 0.05,
        "flagged_for_review": distance_m <= DEMO_SCREENING_THRESHOLD_KM * 1000.0,
    }


def _maneuver_arc(original: OrbitSolution, plan: dict | None,
                  original_arc, start: datetime, end: datetime):
    """One impulse at the prescribed time, never repeated each second."""
    if plan is None:
        return original_arc
    burn = plan["planned_at_utc"]
    if not start <= burn < end:
        raise ValueError("Maneuver time is outside the fixed evaluation window")
    moved = apply_impulsive_maneuver(
        original, burn, direction=plan["direction"], delta_v_m_s=plan["delta_v_m_s"],
    )
    burn_offset = (burn - start).total_seconds()
    elapsed = (end - burn).total_seconds()
    post = _propagators([({}, moved)], elapsed)[0]

    def at(t):
        # Scalar or vector, needed for sample search and interpolation.
        array = np.asarray(t, dtype=float)
        if array.ndim == 0:
            x = float(array)
            return original_arc(x) if x < burn_offset else post(x - burn_offset)
        before = array < burn_offset
        result = np.empty((6, array.size))
        if before.any():
            result[:, before] = original_arc(array[before])
        if (~before).any():
            result[:, ~before] = post(array[~before] - burn_offset)
        return result

    return at


def _with_burn_tca(arc, other_arc, ticks, start, end, burn: datetime | None):
    """Search pre-burn and post-burn arcs separately to avoid skipping a minimum."""
    duration = (end - start).total_seconds()
    if burn is None or burn <= start:
        result = _measure(arc, other_arc, ticks, start, duration)
        result["at_burn_boundary"] = bool(burn is not None and
                                         abs((datetime.fromisoformat(result["tca_utc"]) - start).total_seconds()) < 0.05)
        return result

    offset = (burn - start).total_seconds()
    left_times = ticks[ticks < offset]
    left_times = np.unique(np.r_[left_times, offset])
    right_times = ticks[ticks > offset]
    right_times = np.unique(np.r_[offset, right_times])

    def search_segment(times):
        left = float(times[0])
        local = times - left
        if len(times) < 2:
            return None
        evaluated = _measure(lambda t: arc(t + left), lambda t: other_arc(t + left),
                             local, start + timedelta(seconds=left), float(local[-1]))
        return evaluated

    pre = search_segment(left_times)
    post = search_segment(right_times)
    chosen = min((x for x in (pre, post) if x is not None),
                 key=lambda result: result["miss_distance_m"])
    tca = datetime.fromisoformat(chosen["tca_utc"])
    chosen["at_window_boundary"] = abs((tca - start).total_seconds()) < 0.05 or abs((end - tca).total_seconds()) < 0.05
    chosen["at_burn_boundary"] = abs((tca - burn).total_seconds()) < 0.05
    return chosen


def build_secondary_screening(*, event_id: str, event_version: int,
                              start: datetime, end: datetime,
                              pair_ids: tuple[int, int],
                              pair_states: tuple[OrbitSolution, OrbitSolution],
                              catalogue_anchor_pair: tuple[OrbitSolution, OrbitSolution],
                              primary_cases: list[dict],
                              active_intents: dict[int, dict]) -> dict:
    """Evaluate every selected satellite against each of eight OTHER objects.

    Uses one immutable analysis snapshot. Cases with no valid intent stay
    unavailable, as in primary analysis. The no-burn traffic catalogue is
    unchanged by planned burns. Results do not change the event version.
    """
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        raise ValueError("A valid timezone-aware analysis window is required")
    duration = (end - start).total_seconds()
    if duration > MAX_WINDOW_SECONDS:
        raise ValueError("Secondary analysis supports windows up to 60 minutes")
    if not (len(pair_ids) == 2 and len(set(pair_ids)) == 2):
        raise ValueError("Two distinct event satellites are required")
    if (pair_states[0].norad_id, pair_states[1].norad_id) != pair_ids:
        raise ValueError("Selected pair state does not match event IDs")

    items = _orbit_solutions(start, catalogue_anchor_pair, pair_ids)
    ids = [meta["norad_id"] for meta, _ in items]
    if any(pid not in ids for pid in pair_ids):
        raise ValueError("Event satellite missing from the ten-object catalogue")
    solutions = {meta["norad_id"]: solution for meta, solution in items}
    for pid, required in zip(pair_ids, pair_states):
        if not np.allclose(_initial_state(solutions[pid]), _initial_state(required), atol=1e-9, rtol=0):
            raise ValueError("Traffic catalogue and selected event use different baseline orbits")

    arcs = _propagators(items, duration)
    nominal_arcs = dict(zip(ids, arcs))
    ticks = np.linspace(0, duration, int(ceil(duration / SAMPLE_STEP_SECONDS)) + 1)
    other_ids = sorted(set(ids) - set(pair_ids))
    catalogue_meta = {meta["norad_id"]: meta for meta, _ in items}

    baseline = {}
    maneuvered = {}
    for primary_id in pair_ids:
        for secondary_id in other_ids:
            key = (primary_id, secondary_id)
            baseline[key] = _with_burn_tca(nominal_arcs[primary_id], nominal_arcs[secondary_id],
                                            ticks, start, end, None)
        plan = active_intents.get(primary_id)
        if plan and start <= plan["planned_at_utc"] < end:
            selected_arc = _maneuver_arc(solutions[primary_id], plan,
                                         nominal_arcs[primary_id], start, end)
            for secondary_id in other_ids:
                key = (primary_id, secondary_id)
                maneuvered[key] = _with_burn_tca(
                    selected_arc, nominal_arcs[secondary_id], ticks, start, end,
                    plan["planned_at_utc"],
                )

    scenarios = []
    for case in primary_cases:
        name = case["case"]
        if not case["available"]:
            scenarios.append({"case": name, "available": False, "reason": case["reason"],
                              "screened_pairs": 0, "flagged_pairs": [],
                              "new_flags": [], "pairs": []})
            continue
        moving = ({pair_ids[0]} if name in ("operator_a_only", "both") else set()) | (
            {pair_ids[1]} if name in ("operator_b_only", "both") else set()
        )
        rows = []
        for primary_id in pair_ids:
            for secondary_id in other_ids:
                key = (primary_id, secondary_id)
                result = (maneuvered[key] if primary_id in moving else baseline[key])
                original = baseline[key]
                rows.append({
                    "maneuvering_satellite_id": primary_id,
                    "other_object_id": secondary_id,
                    "other_object_code": catalogue_meta[secondary_id]["code"],
                    "other_object_kind": catalogue_meta[secondary_id]["kind"],
                    "other_object_owner": catalogue_meta[secondary_id]["operator_id"],
                    **result,
                    "baseline_miss_distance_m": original["miss_distance_m"],
                    "change_from_baseline_m": round(result["miss_distance_m"] - original["miss_distance_m"], 3),
                    "newly_flagged": result["flagged_for_review"] and not original["flagged_for_review"],
                })
        rows.sort(key=lambda row: row["miss_distance_m"])
        scenarios.append({
            "case": name, "available": True, "reason": None,
            "screened_pairs": len(rows),
            "flagged_pairs": [r for r in rows if r["flagged_for_review"]],
            "new_flags": [r for r in rows if r["newly_flagged"]],
            "pairs": rows,
        })
    return {
        "event_id": event_id, "event_version": event_version,
        "pair_norad_ids": list(pair_ids),
        "evaluation_start_utc": start.astimezone(timezone.utc).isoformat(),
        "evaluation_end_utc": end.astimezone(timezone.utc).isoformat(),
        "screening_threshold_m": round(DEMO_SCREENING_THRESHOLD_KM * 1000, 3),
        "catalogue_objects": len(ids), "other_objects": len(other_ids),
        "secondary_pairs_per_case": len(other_ids) * len(pair_ids),
        "scenarios": scenarios,
        "notes": [
            "Geometric secondary screening only, not collision probability or burn approval.",
            "Both selected satellites are compared with the other eight catalogue objects.",
            "Primary selected-pair encounter is excluded from secondary results.",
            "Only selected objects apply stored one-time hypothetical impulses.",
            "All scenarios use identical event start/end times and unaltered baseline catalogue orbits.",
            "Sampled candidate minima are refined locally; very brief encounters may still be missed.",
            "Synthetic states share a model/source; other-object maneuvers and covariance are not represented.",
        ],
    }
