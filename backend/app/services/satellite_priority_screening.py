import math

from datetime import datetime
from itertools import combinations

from app.services.satellite_priority import (
    calculate_satellite_priorities
)


def parse_time(value):

    result = datetime.fromisoformat(
        str(value).replace("Z", "+00:00")
    )

    if result.tzinfo is None:
        raise ValueError("Timezone required")

    return result


def priorities_from_screening(
    positions,
    pair_results,
    analysis_start,
    analysis_end
):

    start = parse_time(analysis_start)
    end = parse_time(analysis_end)

    satellites = []
    encounters = []
    quality = {}

    for state in positions:

        norad = int(state["norad_id"])

        age = state.get("element_epoch_age_hours")

        if age is None:
            status = "unknown"

        elif not math.isfinite(float(age)):
            status = "unknown"

        elif abs(float(age)) > 48:
            status = "older_than_48h"

        else:
            status = "within_48h"

        quality[norad] = status

        satellites.append({

            "norad_id": norad,

            "name": state["name"],

            "data_quality": status
        })

    ids = list(quality)

    if len(ids) != len(positions):
        raise ValueError("Duplicate satellite IDs")

    expected_pairs = {
        tuple(sorted(pair))
        for pair in combinations(ids, 2)
    }

    actual_pairs = [
        tuple(sorted((
            int(p["object_a_norad_id"]),
            int(p["object_b_norad_id"])
        )))
        for p in pair_results
    ]

    if (
        len(actual_pairs) != len(expected_pairs)
        or set(actual_pairs) != expected_pairs
    ):
        raise ValueError(
            "Complete unique screening pairs required"
        )

    for pair in pair_results:

        a = int(pair["object_a_norad_id"])
        b = int(pair["object_b_norad_id"])

        association = pair.get(
            "association_status"
        )

        distance = float(
            pair["minimum_sampled_separation_m"]
        )

        status = "scorable"

        if pair.get(
            "excluded_from_independent_review"
        ):

            status = "provider_associated"

        elif association == "association_state_mismatch":

            status = "association_conflict"

        elif (
            pair.get("possible_common_orbit_unverified")
            or pair.get("shared_gp_solution")
            or pair.get("shared_trajectory_no_unique_tca")
        ):

            status = "possible_association"

        elif association != "independent_or_unknown":

            status = "association_unresolved"

        elif (
            quality[a] != "within_48h"
            or quality[b] != "within_48h"
        ):

            status = "element_quality_review"

        elif (
            pair.get("window_edge_minimum")
            or pair.get("needs_window_extension")
        ):

            status = (
                "close_window_edge"
                if distance <= 5000
                else "window_edge"
            )

        elif pair.get("tca_status") != "interior_refined":

            status = "tca_unresolved"

        encounter = {

            "object_a_norad_id": a,
            "object_b_norad_id": b,
            "review_status": status
        }

        if status == "scorable":

            when = parse_time(
                pair["tca_within_window_utc"]
            )

            if not start <= when <= end:

                encounter["review_status"] = (
                    "tca_outside_window"
                )

            elif not math.isfinite(distance) or distance < 0:

                encounter["review_status"] = (
                    "invalid_separation"
                )

            else:

                encounter.update({

                    "minimum_separation_m":
                        distance,

                    "seconds_to_tca":
                        (when-start).total_seconds()
                })

        encounters.append(encounter)

    ranked = calculate_satellite_priorities(
        satellites,
        encounters
    )

    for row in ranked:

        row["planning_authorized"] = False

        row["requires_additional_review"] = any(

            count > 0

            for status, count
            in row["review_indicators"].items()

            if status != "provider_associated"
        )

    return {

        "method": "geometric_priority_heuristic_v1",

        "trained_ml_model": False,

        "pairs_considered": len(encounters),

        "complete_for_propagated_objects": True,

        "analysis_start_utc": start.isoformat(),

        "analysis_end_utc": end.isoformat(),

        "collision_probability_available": False,

        "satellites": ranked
    }

