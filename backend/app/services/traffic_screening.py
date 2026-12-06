"""Small-catalog conjunction screening for ORBITGUARD V1.

This module performs pairwise screening only. It does not estimate collision
probability or declare an encounter safe or unsafe. Co-orbiting/docked spacecraft
must be identified using verified assembly metadata, not distance alone.
"""

from datetime import datetime, timezone
from itertools import combinations

from app.services.conjunction_detector import find_closest_approach


def screen_traffic(
    space_objects,
    *,
    duration_minutes: int = 30,
    screening_threshold_km: float = 10.0,
    step_seconds: int = 60,
    max_objects: int = 10,
    excluded_pairs=None,
) -> dict:
    """Screen each unique object pair during a common time window.

    `excluded_pairs` is an optional collection of frozensets of two NORAD IDs.
    Only verified same-assembly pairs should be included there.
    """
    if max_objects < 2 or max_objects > 50:
        raise ValueError("max_objects must be between 2 and 50")
    if duration_minutes < 1 or duration_minutes > 1440:
        raise ValueError("duration_minutes must be between 1 and 1440")
    if step_seconds <= 0 or screening_threshold_km <= 0:
        raise ValueError("step_seconds and threshold must be positive")

    excluded_pairs = set(excluded_pairs or ())
    selected = []
    seen_ids = set()
    for obj in space_objects:
        if obj.norad_id in seen_ids:
            continue  # Same physical object must not be compared to itself.
        selected.append(obj)
        seen_ids.add(obj.norad_id)
        if len(selected) >= max_objects:
            break

    start_time = datetime.now(timezone.utc)
    events = []
    errors = []
    pairs_checked = 0
    pairs_excluded = 0

    for obj_a, obj_b in combinations(selected, 2):
        pair = frozenset((obj_a.norad_id, obj_b.norad_id))
        if pair in excluded_pairs:
            pairs_excluded += 1
            continue

        pairs_checked += 1
        try:
            result = find_closest_approach(
                obj_a,
                obj_b,
                start_time,
                duration_minutes=duration_minutes,
                step_seconds=step_seconds,
                screening_threshold_km=screening_threshold_km,
            )
        except ValueError as exc:
            errors.append({"norad_ids": sorted(pair), "error": str(exc)})
            continue

        if result["screening_triggered"]:
            events.append(result)

    events.sort(key=lambda event: event["miss_distance_km"])
    return {
        "checked_objects": len(selected),
        "pairs_checked": pairs_checked,
        "pairs_excluded": pairs_excluded,
        "screening_window_minutes": duration_minutes,
        "screening_threshold_km": screening_threshold_km,
        "potential_conjunctions": len(events),
        "events": events,
        "errors": errors,
        "note": (
            "Screening results only, not collision probabilities. "
            "The current detector returns one closest approach per pair. "
            "Known docked assemblies need verified exclusion metadata."
        ),
    }
