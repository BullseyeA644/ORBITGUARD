import csv
import json
from pathlib import Path
from datetime import timedelta
from hashlib import sha256

import numpy as np
from scipy.optimize import minimize_scalar
from astropy.utils import iers

from app.models.orbit_solution import OrbitSolution
from app.services.research_maneuver_dataset import (
    _parse_omm_epoch,
    omm_to_teme_state_vector
)
from app.services.research_j2_propagator import build_j2_trajectory
from app.services.maneuver_engine import apply_impulsive_maneuver


DATA = Path("data/research_gp_snapshots/pilot_001")

CATALOG = DATA / "eligible_leo_catalog.json"
SHORTLIST = DATA / "encounter_shortlist.json"
FAMILIES = DATA / "pilot_encounter_families_expanded.json"

OUTPUT_CSV = DATA / "maneuver_training_pilot_v1.csv"
OUTPUT_JSON = DATA / "maneuver_training_pilot_v1.json"

DIRECTIONS = [
    "prograde",
    "retrograde",
    "radial_out",
    "radial_in",
    "normal_plus",
    "normal_minus"
]

DELTA_V_VALUES = [0.05, 0.1, 0.25, 0.5]
LEAD_TIMES = [5, 10, 15]

SAMPLE_STEP = 10
NEIGHBOR_LIMIT_KM = 50.0

THRESHOLD_10 = 10.0
THRESHOLD_30 = 30.0
THRESHOLD_50 = 50.0

FUEL_PENALTY = 1.0


def closest_approach(
    trajectory_a,
    offset_a,
    trajectory_b,
    offset_b,
    start,
    end
):
    """Find one minimum separation using sampling and local refinement."""

    def distance(seconds):

        a = trajectory_a.sol(float(seconds) - offset_a)
        b = trajectory_b.sol(float(seconds) - offset_b)

        result = float(np.linalg.norm(a[:3] - b[:3]))

        if not np.isfinite(result):
            raise ValueError("Non-finite separation")

        return result

    if end < start:
        raise ValueError("Invalid evaluation interval")

    if end - start <= 1e-8:

        return {
            "miss_distance_km": distance(start),
            "tca_seconds": float(start),
            "window_edge": False,
            "refinement": "single_point"
        }

    times = np.arange(start, end, SAMPLE_STEP, dtype=float)

    if len(times) == 0 or times[-1] < end - 1e-8:
        times = np.append(times, end)

    distances = np.array([distance(t) for t in times])

    best = int(np.argmin(distances))

    best_time = float(times[best])
    best_distance = float(distances[best])
    status = "sample_only"

    if best not in (0, len(times) - 1):

        result = minimize_scalar(
            distance,
            bounds=(times[best - 1], times[best + 1]),
            method="bounded",
            options={"xatol": 0.001, "maxiter": 100}
        )

        if result.success and result.fun <= best_distance + 1e-9:

            best_time = float(result.x)
            best_distance = float(result.fun)
            status = "refined"

    return {
        "miss_distance_km": best_distance,
        "tca_seconds": best_time,
        "window_edge": (
            abs(best_time - start) <= 0.05
            or abs(best_time - end) <= 0.05
        ),
        "refinement": status
    }


def after_burn_approach(
    baseline_a,
    maneuvered_a,
    other,
    burn_seconds,
    start,
    end
):
    """Use the original trajectory before burn and J2 trajectory after burn."""

    segments = []

    if burn_seconds > start + 1e-8:

        segments.append(
            closest_approach(
                baseline_a, 0,
                other, 0,
                start, burn_seconds
            )
        )

    segments.append(
        closest_approach(
            maneuvered_a, burn_seconds,
            other, 0,
            burn_seconds, end
        )
    )

    best = dict(
        min(segments, key=lambda x: x["miss_distance_km"])
    )

    # An interval-edge minimum remains unresolved.
    best["window_edge"] = (
        abs(best["tca_seconds"] - start) <= 0.05
        or abs(best["tca_seconds"] - end) <= 0.05
    )

    return best


def screening_flag(metric, threshold):

    # Do not interpret an unresolved window-edge minimum as cleared.
    return (
        metric["miss_distance_km"] <= threshold
        or metric["window_edge"]
    )


def classification(before, after, threshold):

    before_flag = screening_flag(before, threshold)
    after_flag = screening_flag(after, threshold)

    if after["window_edge"] and after["miss_distance_km"] > threshold:
        return "window_edge_unresolved"

    if not before_flag and after_flag:
        return "newly_flagged"

    if before_flag and not after_flag:
        return "cleared"

    if before_flag and after_flag:
        return "still_flagged"

    return "not_flagged"


def metric_copy(metric):

    return {
        "miss_distance_km": round(
            float(metric["miss_distance_km"]), 9
        ),
        "tca_seconds": round(
            float(metric["tca_seconds"]), 3
        ),
        "window_edge": bool(metric["window_edge"]),
        "refinement": metric["refinement"]
    }


def make_state_solution(
    original,
    state,
    burn_time,
    family_id,
    candidate_number
):

    return OrbitSolution(
        solution_id=(
            f"pilot-{family_id}-{original.norad_id}-{candidate_number}"
        ),
        norad_id=original.norad_id,
        source_id="research_j2_preburn_state",
        dependency_group=original.dependency_group,
        source_kind="simulation",
        epoch_utc=burn_time,
        frame="GCRS",
        representation="STATE_VECTOR",
        data={
            "position_km": {
                "x": float(state[0]),
                "y": float(state[1]),
                "z": float(state[2])
            },
            "velocity_km_s": {
                "vx": float(state[3]),
                "vy": float(state[4]),
                "vz": float(state[5])
            }
        },
        quality_status="unverified",
        is_hypothetical=False,
        version=1
    )


def main():

    for path in (
        CATALOG,
        SHORTLIST,
        FAMILIES
    ):

        if not path.exists():
            raise FileNotFoundError(path)

    if OUTPUT_CSV.exists() or OUTPUT_JSON.exists():
        raise FileExistsError(
            "Dataset output already exists. Existing files preserved."
        )

    catalog_raw = CATALOG.read_bytes()
    shortlist_raw = SHORTLIST.read_bytes()
    families_raw = FAMILIES.read_bytes()

    catalog = json.loads(catalog_raw)
    shortlist = json.loads(shortlist_raw)
    family_data = json.loads(families_raw)

    catalog_hash = sha256(catalog_raw).hexdigest()
    shortlist_hash = sha256(shortlist_raw).hexdigest()

    if catalog_hash != shortlist["source_catalog_sha256"]:
        raise ValueError("Shortlist catalogue hash mismatch")

    if catalog_hash != family_data["catalog_sha256"]:
        raise ValueError("Expanded family catalogue hash mismatch")

    if shortlist_hash != family_data["shortlist_sha256"]:
        raise ValueError("Expanded family shortlist hash mismatch")

    epoch = _parse_omm_epoch(catalog["analysis_epoch_utc"])

    records = {
        int(r["norad_id"]): r
        for r in catalog["records"]
    }

    families = family_data["families"]

    if len(families) != 15:
        raise ValueError("Expected exactly 15 pilot families")

    all_rows = []
    detailed_families = []

    total_neighbors = 0

    print("PHYSICS-LABELLED DATASET GENERATION")
    print("Analysis epoch:", epoch)
    print("Families:", len(families))
    print("Propagation: J2 numerical")
    print()

    for family_index, family in enumerate(families, 1):

        family_id = family["scenario_id"]
        encounter = family["primary_encounter"]

        a_id = int(encounter["object_a"])
        b_id = int(encounter["object_b"])

        # Retain only nearby secondary objects.
        neighbors = [
            n for n in family["secondary_objects"]
            if float(n["estimated_baseline_miss_km"])
            <= NEIGHBOR_LIMIT_KM
        ]

        if not neighbors:
            raise ValueError(
                f"No eligible secondary objects in {family_id}"
            )

        if len(neighbors) > 8:
            raise ValueError("Neighbor limit exceeded")

        neighbor_ids = [
            int(n["norad_id"])
            for n in neighbors
        ]

        object_ids = [a_id, b_id] + neighbor_ids

        if len(object_ids) != len(set(object_ids)):
            raise ValueError(
                f"Duplicate object ID in {family_id}"
            )

        start = float(family["window_start_seconds"])
        end = float(family["window_end_seconds"])

        sgp4_tca = float(encounter["tca_seconds"])

        if not start <= sgp4_tca <= end:
            raise ValueError("Primary TCA outside evaluation window")

        # Convert every original OMM record to a common-epoch state.
        solutions = {}
        trajectories = {}

        for norad_id in object_ids:

            record = records[norad_id]

            solution = omm_to_teme_state_vector(
                record["raw_omm"],
                epoch
            )

            solutions[norad_id] = solution

            trajectories[norad_id] = build_j2_trajectory(
                solution,
                end,
                max_step=30.0
            )

        a_solution = solutions[a_id]
        a_trajectory = trajectories[a_id]
        b_trajectory = trajectories[b_id]

        # Original primary encounter.
        primary_before = closest_approach(
            a_trajectory, 0,
            b_trajectory, 0,
            start, end
        )

        if primary_before["window_edge"]:
            raise ValueError(
                f"Primary baseline is unresolved at window edge: {family_id}"
            )

        # Original secondary encounters.
        secondary_before = []

        for neighbor in neighbors:

            norad = int(neighbor["norad_id"])

            metric = closest_approach(
                a_trajectory, 0,
                trajectories[norad], 0,
                start, end
            )

            secondary_before.append({
                "norad_id": norad,
                "object_name": neighbor["object_name"],
                "estimated_selection_miss_km": float(
                    neighbor["estimated_baseline_miss_km"]
                ),
                "metric": metric
            })

        # Relative velocity at the original J2 primary TCA.
        tca_state_a = a_trajectory.sol(
            primary_before["tca_seconds"]
        )

        tca_state_b = b_trajectory.sol(
            primary_before["tca_seconds"]
        )

        relative_speed = float(
            np.linalg.norm(
                tca_state_a[3:] - tca_state_b[3:]
            )
        )

        before_metrics = [
            item["metric"]
            for item in secondary_before
        ]

        def count_flags(metrics, threshold):

            return sum(
                screening_flag(metric, threshold)
                for metric in metrics
            )

        baseline_features = {
            "feature_primary_tca_seconds_from_epoch":
                round(primary_before["tca_seconds"], 3),

            "feature_primary_miss_before_km":
                round(primary_before["miss_distance_km"], 9),

            "feature_primary_relative_speed_km_s":
                round(relative_speed, 9),

            "feature_secondary_neighbor_count":
                len(neighbors),

            "feature_secondary_min_miss_before_km":
                round(min(
                    x["miss_distance_km"]
                    for x in before_metrics
                ), 9),

            "feature_secondary_flags_before_10km":
                count_flags(before_metrics, THRESHOLD_10),

            "feature_secondary_flags_before_30km":
                count_flags(before_metrics, THRESHOLD_30),

            "feature_secondary_flags_before_50km":
                count_flags(before_metrics, THRESHOLD_50),

            "feature_secondary_window_edges_before":
                sum(x["window_edge"] for x in before_metrics)
        }

        candidate_items = []

        candidate_specs = [
            ("none", 0.0, 0, "No burn")
        ]

        for direction in DIRECTIONS:
            for dv in DELTA_V_VALUES:
                for lead in LEAD_TIMES:

                    candidate_specs.append((
                        direction,
                        dv,
                        lead,
                        f"{direction}_{dv:g}mps_lead{lead}m"
                    ))

        for candidate_number, (
            direction, dv, lead, candidate_name
        ) in enumerate(candidate_specs, 1):

            if direction == "none":

                burn_seconds = None
                burn_time_utc = None

                primary_after = dict(primary_before)

                secondary_after = [
                    dict(x["metric"])
                    for x in secondary_before
                ]

                feature_state = tca_state_a

            else:

                # Burn lead time is measured from the original
                # SGP4-discovered primary encounter TCA.
                burn_seconds = sgp4_tca - lead * 60.0

                if not start - 1e-8 <= burn_seconds < end:
                    raise ValueError(
                        f"Invalid burn time in {family_id}"
                    )

                burn_datetime = epoch + timedelta(
                    seconds=burn_seconds
                )

                feature_state = a_trajectory.sol(burn_seconds)

                burn_solution = make_state_solution(
                    a_solution,
                    feature_state,
                    burn_datetime,
                    family_id,
                    candidate_number
                )

                # Use the existing ORBITGUARD maneuver convention.
                maneuvered = apply_impulsive_maneuver(
                    burn_solution,
                    burn_datetime,
                    direction=direction,
                    delta_v_m_s=dv
                )

                maneuvered_trajectory = build_j2_trajectory(
                    maneuvered,
                    end - burn_seconds,
                    max_step=30.0
                )

                primary_after = after_burn_approach(
                    a_trajectory,
                    maneuvered_trajectory,
                    b_trajectory,
                    burn_seconds,
                    start,
                    end
                )

                secondary_after = []

                for neighbor in neighbors:

                    norad = int(neighbor["norad_id"])

                    metric = after_burn_approach(
                        a_trajectory,
                        maneuvered_trajectory,
                        trajectories[norad],
                        burn_seconds,
                        start,
                        end
                    )

                    secondary_after.append(metric)

                burn_time_utc = burn_datetime.isoformat()

            before_primary_flag = screening_flag(
                primary_before, THRESHOLD_10
            )

            after_primary_flag = screening_flag(
                primary_after, THRESHOLD_10
            )

            before_flags_10 = [
                screening_flag(x["metric"], THRESHOLD_10)
                for x in secondary_before
            ]

            after_flags_10 = [
                screening_flag(x, THRESHOLD_10)
                for x in secondary_after
            ]

            new_10 = sum(
                not before and after
                for before, after in zip(
                    before_flags_10, after_flags_10
                )
            )

            cleared_10 = sum(
                before and not after
                for before, after in zip(
                    before_flags_10, after_flags_10
                )
            )

            secondary_after_counts = {
                threshold: count_flags(
                    secondary_after, threshold
                )
                for threshold in (
                    THRESHOLD_10,
                    THRESHOLD_30,
                    THRESHOLD_50
                )
            }

            secondary_after_min = min(
                x["miss_distance_km"]
                for x in secondary_after
            )

            burn_radius = float(
                np.linalg.norm(feature_state[:3])
            )

            burn_speed = float(
                np.linalg.norm(feature_state[3:])
            )

            primary_improvement = (
                primary_after["miss_distance_km"]
                - primary_before["miss_distance_km"]
            )

            geometric_score = (
                primary_after["miss_distance_km"]
                - FUEL_PENALTY * dv
            )

            row = {
                "group_id": family_id,
                "candidate_name": candidate_name,
                "object_a_norad_id": a_id,
                "object_a_name": encounter["object_a_name"],
                "object_b_norad_id": b_id,
                "object_b_name": encounter["object_b_name"],
                "source_debris_population": encounter["debris_population"],

                **baseline_features,

                "feature_sgp4_tca_seconds_from_epoch":
                    round(sgp4_tca, 3),

                "feature_burn_lead_minutes": lead,
                "feature_direction": direction,
                "feature_delta_v_m_s": float(dv),
                "feature_burn_orbit_radius_km": round(burn_radius, 6),
                "feature_burn_orbit_speed_km_s": round(burn_speed, 9),

                "burn_time_utc": burn_time_utc,

                "label_primary_miss_after_km":
                    round(primary_after["miss_distance_km"], 9),

                "label_primary_improvement_km":
                    round(primary_improvement, 9),

                "label_primary_flagged_after_10km":
                    bool(after_primary_flag),

                "label_primary_window_edge_after":
                    bool(primary_after["window_edge"]),

                "label_secondary_min_miss_after_km":
                    round(secondary_after_min, 9),

                "label_secondary_new_flags_10km": int(new_10),
                "label_secondary_cleared_flags_10km": int(cleared_10),

                "label_secondary_flags_after_10km":
                    secondary_after_counts[10.0],

                "label_secondary_flags_after_30km":
                    secondary_after_counts[30.0],

                "label_secondary_flags_after_50km":
                    secondary_after_counts[50.0],

                "label_secondary_window_edges_after":
                    sum(x["window_edge"] for x in secondary_after),

                "label_geometric_score":
                    round(geometric_score, 9),

                "label_candidate_rank": None,
                "label_rank_score": None,
                "label_preferred_candidate": None,

                "safety_assessment": "NOT_DETERMINED"
            }

            secondary_pair_details = []

            for before_item, after_item in zip(
                secondary_before, secondary_after
            ):

                secondary_pair_details.append({
                    "other_norad_id": before_item["norad_id"],
                    "object_name": before_item["object_name"],

                    "before": metric_copy(
                        before_item["metric"]
                    ),

                    "after": metric_copy(after_item),

                    "classification_10km": classification(
                        before_item["metric"],
                        after_item,
                        THRESHOLD_10
                    ),

                    "classification_30km": classification(
                        before_item["metric"],
                        after_item,
                        THRESHOLD_30
                    )
                })

            candidate_items.append({
                "row": row,
                "primary_before": metric_copy(primary_before),
                "primary_after": metric_copy(primary_after),
                "secondary_pairs": secondary_pair_details
            })

        # Mirror the existing ORBITGUARD secondary ranking priorities.
        candidate_items.sort(key=lambda item: (
            item["row"]["label_secondary_new_flags_10km"],
            int(item["row"]["label_primary_flagged_after_10km"]),
            item["row"]["label_secondary_flags_after_10km"],
            -item["row"]["label_geometric_score"],
            item["row"]["feature_delta_v_m_s"],
            item["row"]["candidate_name"]
        ))

        detailed_candidates = []

        for rank, item in enumerate(candidate_items, 1):

            item["row"]["label_candidate_rank"] = rank
            item["row"]["label_rank_score"] = -rank
            item["row"]["label_preferred_candidate"] = (
                rank == 1
            )

            all_rows.append(item["row"])

            detailed_candidates.append({
                "summary": item["row"],
                "primary_pair": {
                    "before": item["primary_before"],
                    "after": item["primary_after"]
                },
                "secondary_pairs": item["secondary_pairs"]
            })

        total_neighbors += len(neighbors)

        detailed_families.append({
            "family_id": family_id,
            "primary_encounter": encounter,
            "assessment_window": {
                "start_seconds": start,
                "end_seconds": end
            },
            "secondary_objects_screened": len(neighbors),
            "baseline_primary": metric_copy(primary_before),
            "baseline_secondary": secondary_pair_details
            if False else [
                {
                    "norad_id": x["norad_id"],
                    "object_name": x["object_name"],
                    "metric": metric_copy(x["metric"])
                }
                for x in secondary_before
            ],
            "candidates": detailed_candidates
        })

        print(
            f"{family_index:02d}/15 | {family_id} | "
            f"Neighbors: {len(neighbors)} | "
            f"Candidates: {len(candidate_items)} | "
            f"Baseline primary miss: "
            f"{primary_before['miss_distance_km']:.6f} km"
        )

    expected = len(families) * (
        1 + len(DIRECTIONS) * len(DELTA_V_VALUES) * len(LEAD_TIMES)
    )

    if len(all_rows) != expected:
        raise ValueError(
            f"Unexpected row count: {len(all_rows)}, expected {expected}"
        )

    columns = list(all_rows[0].keys())

    with OUTPUT_CSV.open(
        "x",
        newline="",
        encoding="utf-8-sig"
    ) as file:

        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(all_rows)

    payload = {
        "schema_version": "orbitguard_maneuver_training_pilot_v1",

        "analysis_epoch_utc": epoch.isoformat(),

        "source_integrity": {
            "eligible_catalog_sha256": catalog_hash,
            "encounter_shortlist_sha256": shortlist_hash,
            "expanded_families_sha256": sha256(
                families_raw
            ).hexdigest()
        },

        "dataset_design": {
            "family_count": len(families),
            "secondary_neighbor_limit_km": NEIGHBOR_LIMIT_KM,
            "secondary_relationship_count": total_neighbors,
            "maneuvers_per_family": 72,
            "no_burn_per_family": 1,
            "total_rows": len(all_rows),
            "directions": DIRECTIONS,
            "delta_v_m_s": DELTA_V_VALUES,
            "burn_lead_minutes": LEAD_TIMES,
            "sample_step_seconds": SAMPLE_STEP,
            "propagation_model": "J2_GCRS_research_approximation",
            "fuel_penalty_km_per_m_s": FUEL_PENALTY,
            "ranking_priority": [
                "fewest newly flagged secondary approaches",
                "fewest primary flags after maneuver",
                "fewest remaining secondary flags",
                "highest geometric score",
                "lower delta-v"
            ],
            "thresholds_km": [10.0, 30.0, 50.0],
            "train_test_split_rule":
                "Group by family_id, never randomly split candidate rows"
        },

        "limitations": [
            "Hypothetical maneuvers only.",
            "J2 research propagation, not an operational orbit determination system.",
            "No atmospheric drag, solar radiation pressure or third-body perturbations.",
            "No covariance or collision probability calculation.",
            "Finite-window edge minima remain unresolved.",
            "Screening thresholds are illustrative, not operational safety limits.",
            "Training labels describe the selected simplified physics model."
        ],

        "families": detailed_families
    }

    with OUTPUT_JSON.open(
        "x",
        encoding="utf-8"
    ) as file:

        json.dump(
            payload,
            file,
            indent=2,
            allow_nan=False
        )

    preferred = [
        row for row in all_rows
        if row["label_preferred_candidate"]
    ]

    print()
    print("DATASET GENERATION COMPLETE")
    print("Families:", len(families))
    print("Secondary relationships:", total_neighbors)
    print("Candidate rows:", len(all_rows))
    print("Preferred candidates:", len(preferred))
    print()
    print("CSV:", OUTPUT_CSV.resolve())
    print("JSON:", OUTPUT_JSON.resolve())


if __name__ == "__main__":

    with iers.conf.set_temp("auto_download", True):
        main()

