import json
import math
import sys

from pathlib import Path
from hashlib import sha256
from collections import Counter
from datetime import timedelta

from app.services.research_maneuver_dataset import (
    _parse_omm_epoch
)

from app.services.satellite_priority import (
    calculate_satellite_priorities
)


def main():

    root = Path(sys.argv[1]).resolve()

    catalog_raw = (
        root / "eligible_leo_catalog.json"
    ).read_bytes()

    discovery_raw = (
        root / "dynamic_encounters.json"
    ).read_bytes()

    catalog = json.loads(catalog_raw)
    discovery = json.loads(discovery_raw)

    catalog_hash = sha256(
        catalog_raw
    ).hexdigest()

    encounter_hash = sha256(
        discovery_raw
    ).hexdigest()

    assert catalog_hash == (
        discovery["source_catalog_sha256"]
    )

    epoch = _parse_omm_epoch(
        catalog["analysis_epoch_utc"]
    )

    assert epoch == _parse_omm_epoch(
        discovery["analysis_epoch_utc"]
    )

    assert discovery["encounter_count"] == (
        len(discovery["encounters"])
    )

    # ======================================
    # 1. PREPARE SATELLITE RECORDS
    # ======================================

    records = {

        int(r["norad_id"]): r

        for r in catalog["records"]
    }

    assert len(records) == catalog["record_count"]

    active_ids = {

        n for n, r in records.items()

        if r["population"] == "active"
    }

    debris_ids = set(records) - active_ids

    satellites = [

        {
            "norad_id": n,

            "name": records[n]["object_name"],

            "data_quality": "within_48h"
        }

        for n in sorted(active_ids)
    ]

    # ======================================
    # 2. PREPARE ENCOUNTERS
    # ======================================

    encounters = []
    lookup = {}

    for e in discovery["encounters"]:

        a = int(e["object_a"])
        b = int(e["object_b"])

        assert a in active_ids
        assert a != b

        pair_type = e.get(
            "pair_type", "active_debris"
        )

        if pair_type == "active_active":

            assert b in active_ids
            assert a < b

        else:

            assert pair_type == "active_debris"
            assert b in debris_ids

        assert (a, b) not in lookup
        assert (b, a) not in lookup

        distance = float(e["miss_distance_km"])

        seconds = float(e["tca_seconds"])

        assert math.isfinite(distance)

        assert 0 <= distance <= 50

        assert math.isfinite(seconds)

        assert (
            discovery["search_start_seconds"]
            <= seconds
            <= discovery["search_end_seconds"]
        )

        status = e["review_status"]

        assert status in {

            "scorable",

            "window_edge",

            "local_refinement_edge",
            "low_relative_speed_review"
        }

        encounters.append({

            "object_a_norad_id": a,

            "object_b_norad_id": b,

            "minimum_separation_m":
                distance * 1000,

            "seconds_to_tca": seconds,

            "review_status": status
        })

        lookup[a, b] = e

        if pair_type == "active_active":

            lookup[b, a] = e

    # ======================================
    # 3. CALCULATE SATELLITE PRIORITIES
    # ======================================

    ranked = calculate_satellite_priorities(
        satellites,
        encounters
    )

    for row in ranked:

        row["planning_authorized"] = False

        row["association_verification"] = (
            "not_assessed"
        )

        row["requires_additional_review"] = bool(
            row["review_indicators"]
        )

        worst = row["highest_priority_encounter"]

        if worst is None:

            if not row["review_indicators"]:

                row["priority_level"] = (
                    "NO_DISCOVERED_PAIR"
                )

            continue

        b = worst["counterpart_norad_id"]

        worst["counterpart_name"] = (
            records[b]["object_name"]
        )

        worst["counterpart_population"] = (
            records[b]["population"]
        )

        worst["pair_type"] = (

            "active_active"

            if b in active_ids

            else "active_debris"
        )

        worst["association_verification"] = (
            "not_assessed"
        )

        worst["tca_utc"] = (

            epoch + timedelta(

                seconds=worst["seconds_to_tca"]

            )

        ).isoformat()

    def ranking_key(row):

        worst = row["highest_priority_encounter"]

        if worst is None:

            return (1, 0, 0, row["norad_id"])

        score = (

            worst["encounter_points"]

            + 10 * min(
                row["nearby_encounters"]/3, 1
            )
        )

        return (

            0,

            -min(score, 100),

            row["minimum_separation_m"],

            row["norad_id"]
        )

    ranked.sort(key=ranking_key)

    scored = [

        r for r in ranked

        if r["priority_score"] is not None
    ]

    distribution = Counter(

        row["priority_level"]

        for row in ranked
    )

    print("\nDYNAMIC PRIORITY DISTRIBUTION")

    for level in [

        "HIGH",

        "MEDIUM",

        "LOW",

        "UNRESOLVED",

        "NO_DISCOVERED_PAIR"
    ]:

        print(level, ":", distribution[level])

    print("\nTOP 15 SATELLITES")

    for i, row in enumerate(scored[:15], 1):

        worst = row[
            "highest_priority_encounter"
        ]

        print(

            i,

            "|", row["name"],

            "| NORAD:", row["norad_id"],

            "| Score:", row["priority_score"],

            "|", row["priority_level"],

            "| Miss (m):",
            round(worst["minimum_separation_m"], 2),

            "| Counterpart:", worst["counterpart_name"],

            "| TCA (min):",
            round(worst["seconds_to_tca"]/60, 2)
        )

    # ======================================
    # 4. GENERATE RESEARCH PLANNING QUEUE
    # ======================================

    queue = []

    queued_pairs = set()

    for row in scored:

        if len(queue) >= 5:

            break

        worst = row[
            "highest_priority_encounter"
        ]

        a = row["norad_id"]

        b = worst["counterpart_norad_id"]

        encounter = lookup[a, b]

        identity = tuple(sorted((a, b)))

        if identity in queued_pairs:

            continue

        queued_pairs.add(identity)

        i = len(queue) + 1

        pair_type = encounter.get(
            "pair_type", "active_debris"
        )

        queue.append({

            "queue_position": i,

            "satellite_norad_id": a,

            "satellite_name": row["name"],

            "counterpart_norad_id": b,

            "counterpart_name":
                worst["counterpart_name"],

            "counterpart_population":
                records[b]["population"],

            "pair_type": pair_type,

            "association_verification":
                "not_assessed",

            **({

                "debris_norad_id": b,

                "debris_name":
                    worst["counterpart_name"]

            } if pair_type == "active_debris" else {}),

            "priority_score":
                row["priority_score"],

            "priority_level":
                row["priority_level"],

            "baseline_sgp4_miss_km":
                encounter["miss_distance_km"],

            "tca_seconds":
                encounter["tca_seconds"],

            "tca_utc":
                worst["tca_utc"],

            "status":
                "PENDING_RESEARCH_SIMULATION",

            "selection_reason":
                "highest_ranked_research_encounter",

            "is_hypothetical": True,

            "planning_authorized": False,

            "safety_assessment":
                "NOT_DETERMINED"
        })

    print("\nDYNAMIC RESEARCH PLANNING QUEUE")

    for item in queue:

        print(

            item["queue_position"],

            "|", item["satellite_name"],

            "| Priority:", item["priority_score"],

            "|", item["priority_level"]
        )

    # ======================================
    # 5. SAVE ASSESSMENT
    # ======================================

    report = {

        "schema_version":
            "extended_satellite_priority_v1",

        "mode":
            "dynamic_real_gp_snapshot",

        "analysis_epoch_utc":
            epoch.isoformat(),

        "snapshot_name":
            catalog["snapshot_name"],

        "sources":
            catalog["sources"],

        "catalog_sha256":
            catalog_hash,

        "encounter_sha256":
            encounter_hash,

        "active_objects":
            len(active_ids),

        "debris_objects":
            len(debris_ids),

        "refined_encounters":
            len(encounters),

        "scorable_encounters":
            sum(
                e["review_status"] == "scorable"
                for e in encounters
            ),

        "search_start_seconds":
            discovery["search_start_seconds"],

        "search_end_seconds":
            discovery["search_end_seconds"],

        "priority_method":
            "geometric_priority_heuristic_v1",

        "trained_ml_model": False,

        "collision_probability_available": False,

        "priority_distribution":
            dict(distribution),

        "coverage":
            discovery["coverage"],

        "screening_seconds":
            discovery["screening_seconds"],

        "rejected_record_counts":
            discovery["rejected_record_counts"],

        "invalid_propagation_objects":
            discovery["invalid_propagation_objects"],

        "refinement_failures":
            discovery["refinement_failures"],

        "satellites": ranked,

        "research_planning_queue": queue
    }

    output = root / "extended_satellite_priorities.json"

    if output.exists():

        existing = json.loads(
            output.read_text(encoding="utf-8")
        )

        assert existing == report

        print("Existing identical report preserved.")

    else:

        with output.open(
            "x", encoding="utf-8"
        ) as file:

            json.dump(

                report,

                file,

                indent=2,

                allow_nan=False
            )

    print("\nSaved:", output)

    print("\nDYNAMIC PRIORITY SCORING COMPLETE")


if __name__ == "__main__":

    main()

