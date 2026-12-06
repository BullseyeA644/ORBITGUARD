import math

from collections import Counter

# Research configuration, not operational risk limits.

DISTANCE_SCALE_M = 1000.0
URGENCY_SCALE_SECONDS = 900.0
NEARBY_DISTANCE_M = 5000.0

DISTANCE_WEIGHT = 70.0
URGENCY_WEIGHT = 20.0
FREQUENCY_WEIGHT = 10.0

HIGH_PRIORITY = 70.0
MEDIUM_PRIORITY = 35.0


def calculate_encounter_priority(
    distance_m,
    seconds_to_tca
):

    distance_m = float(distance_m)
    seconds_to_tca = float(seconds_to_tca)

    if not math.isfinite(distance_m):
        raise ValueError("Invalid distance")

    if not math.isfinite(seconds_to_tca):
        raise ValueError("Invalid TCA")

    if distance_m < 0 or seconds_to_tca < 0:
        raise ValueError("Negative encounter input")

    proximity = 1.0 / (
        1.0 + distance_m / DISTANCE_SCALE_M
    )

    urgency = 1.0 / (
        1.0 + seconds_to_tca
        / URGENCY_SCALE_SECONDS
    )

    distance_points = (
        DISTANCE_WEIGHT * proximity
    )

    urgency_points = (
        URGENCY_WEIGHT * proximity * urgency
    )

    return {
        "distance_points": distance_points,
        "urgency_points": urgency_points,
        "encounter_points":
            distance_points + urgency_points
    }


def calculate_satellite_priorities(
    satellites,
    encounters
):

    results = {}

    for satellite in satellites:

        norad = int(satellite["norad_id"])

        results[norad] = {

            "norad_id": norad,

            "name": satellite.get(
                "name", str(norad)
            ),

            "data_quality": satellite.get(
                "data_quality", "unknown"
            ),

            "encounters": [],

            "review_indicators": Counter()
        }

    for encounter in encounters:

        a = int(encounter["object_a_norad_id"])
        b = int(encounter["object_b_norad_id"])

        if a == b:
            raise ValueError("Self encounter")

        status = encounter.get(
            "review_status", "unresolved"
        )

        if status != "scorable":

            for norad in (a, b):

                if norad in results:

                    results[norad][
                        "review_indicators"
                    ][status] += 1

            continue

        distance = float(
            encounter["minimum_separation_m"]
        )

        seconds = float(
            encounter["seconds_to_tca"]
        )

        score = calculate_encounter_priority(
            distance, seconds
        )

        for norad, counterpart in [
            (a, b), (b, a)
        ]:

            if norad not in results:
                continue

            results[norad]["encounters"].append({

                "counterpart_norad_id": counterpart,

                "minimum_separation_m": distance,

                "seconds_to_tca": seconds,

                **score
            })

    ranked = []

    for satellite in results.values():

        pairs = satellite.pop("encounters")

        indicators = dict(
            satellite["review_indicators"]
        )

        satellite["review_indicators"] = indicators

        satellite["evaluated_encounters"] = len(pairs)

        satellite["safety_assessment"] = (
            "NOT_DETERMINED"
        )

        if not pairs:

            satellite.update({

                "priority_score": None,

                "priority_level": "UNRESOLVED",

                "minimum_separation_m": None,

                "nearby_encounters": 0,

                "highest_priority_encounter": None
            })

            ranked.append(satellite)

            continue

        worst = max(
            pairs,
            key=lambda p: (
                p["encounter_points"],
                -p["minimum_separation_m"],
                -p["seconds_to_tca"]
            )
        )

        nearby = sum(
            p["minimum_separation_m"]
            <= NEARBY_DISTANCE_M
            for p in pairs
        )

        frequency_points = (
            FREQUENCY_WEIGHT
            * min(nearby / 3.0, 1.0)
        )

        score = min(
            100.0,
            worst["encounter_points"]
            + frequency_points
        )

        if score >= HIGH_PRIORITY:

            level = "HIGH"

        elif score >= MEDIUM_PRIORITY:

            level = "MEDIUM"

        else:

            level = "LOW"

        satellite.update({

            "priority_score": round(score, 2),

            "priority_level": level,

            "minimum_separation_m": min(
                p["minimum_separation_m"]
                for p in pairs
            ),

            "nearby_encounters": nearby,

            "highest_priority_encounter": worst,

            "score_breakdown": {

                "distance_points": round(
                    worst["distance_points"], 2
                ),

                "urgency_points": round(
                    worst["urgency_points"], 2
                ),

                "frequency_points": round(
                    frequency_points, 2
                )
            }
        })

        ranked.append(satellite)

    ranked.sort(
        key=lambda row: (

            row["priority_score"] is None,

            -(row["priority_score"] or 0),

            row["norad_id"]
        )
    )

    return ranked

