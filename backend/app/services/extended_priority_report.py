import json

from pathlib import Path
from hashlib import sha256


ROOT = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "research_gp_snapshots"
    / "pilot_001"
)




EXTENDED_CACHE = (
    ROOT.parents[1]
    / "extended_gp_cache"
)

ANALYSES = EXTENDED_CACHE / "analyses"

LATEST_ANALYSIS_POINTER = (
    EXTENDED_CACHE / "latest_analysis.json"
)


def resolve_report_root():

    if not LATEST_ANALYSIS_POINTER.exists():

        return ROOT

    pointer = json.loads(
        LATEST_ANALYSIS_POINTER.read_text(
            encoding="utf-8"
        )
    )

    name = pointer["analysis_name"]

    if (
        Path(name).name != name
        or not name.startswith("analysis_")
    ):

        raise ValueError(
            "Invalid analysis pointer"
        )

    folder = (ANALYSES / name).resolve()

    if folder.parent != ANALYSES.resolve():

        raise ValueError(
            "Invalid analysis directory"
        )

    return folder


def get_extended_priority_report(analysis_dir=None):

    root = (

        Path(analysis_dir).resolve()

        if analysis_dir is not None

        else resolve_report_root()
    )


    priority = json.loads(
        (root / "extended_satellite_priorities.json")
        .read_text(encoding="utf-8")
    )

    planning = json.loads(
        (root / "extended_priority_plans.json")
        .read_text(encoding="utf-8")
    )

    if (
        priority["schema_version"]
        != "extended_satellite_priority_v1"

        or planning["schema_version"]
        != "extended_priority_plans_v1"
    ):
        raise ValueError("Unsupported report schema")

    catalog_hash = sha256(
        (root / "eligible_leo_catalog.json")
        .read_bytes()
    ).hexdigest()

    mode = priority["mode"]

    if mode not in (
        "historical_real_gp_replay",
        "dynamic_real_gp_snapshot"
    ):
        raise ValueError("Unsupported report mode")

    encounter_file = (
        "dynamic_encounters.json"
        if mode == "dynamic_real_gp_snapshot"
        else "v4_long_window_encounters.json"
    )

    encounter_hash = sha256(
        (root / encounter_file)
        .read_bytes()
    ).hexdigest()

    if not (
        catalog_hash
        == priority["catalog_sha256"]
        == planning["catalog_sha256"]
    ):
        raise ValueError("Catalogue snapshot mismatch")

    if encounter_hash != priority["encounter_sha256"]:

        raise ValueError("Encounter snapshot mismatch")

    if (
        priority["analysis_epoch_utc"]
        != planning["analysis_epoch_utc"]
    ):
        raise ValueError("Analysis epoch mismatch")

    queue = priority["research_planning_queue"]

    plans = planning["plans"]

    def identity(row):

        return (
            row["queue_position"],
            row["satellite_norad_id"],
            row.get(
                "counterpart_norad_id",
                row.get("debris_norad_id")
            ),

            row.get("pair_type", "active_debris"),
            row["priority_score"],
            row["tca_seconds"]
        )

    if [identity(p) for p in plans] != [
        identity(q) for q in queue
    ]:
        raise ValueError("Planning queue mismatch")

    if any(
        p.get("planning_authorized") is not False
        for p in plans
    ):
        raise ValueError("Unexpected planning authorization")

    ranked = [

        row for row in priority["satellites"]

        if row["priority_score"] is not None
    ]

    return {

        "mode": mode,

        "provider": "CelesTrak",

        "snapshot_name":
            priority.get("snapshot_name", "pilot_001"),

        "screening_seconds":
            priority.get("screening_seconds"),

        "scorable_encounters":
            priority.get("scorable_encounters"),

        "invalid_propagation_objects":
            priority.get("invalid_propagation_objects"),

        "refinement_failures":
            priority.get("refinement_failures"),

        "analysis_epoch_utc":
            priority["analysis_epoch_utc"],

        "active_objects":
            priority["active_objects"],

        "debris_objects":
            priority["debris_objects"],

        "refined_encounters":
            priority["refined_encounters"],

        "priority_distribution":
            priority["priority_distribution"],

        "search_start_seconds":
            priority["search_start_seconds"],

        "search_end_seconds":
            priority["search_end_seconds"],

        "coverage": priority["coverage"],

        "priority_method":
            priority["priority_method"],

        "trained_ml_model": False,

        "collision_probability_available": False,

        "top_satellites": ranked[:15],

        "plans": plans,

        "planning_elapsed_seconds":
            planning["elapsed_seconds"],

        "planning_authorized": False,

        "safety_assessment": "NOT_DETERMINED"
    }

