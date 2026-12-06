import csv
import json
import time
import argparse
import numpy as np

from pathlib import Path
from datetime import timedelta
from hashlib import sha256
from scipy.optimize import brentq
from astropy.utils import iers

from app.services.research_maneuver_dataset import (
    _parse_omm_epoch,
    omm_to_teme_state_vector
)

from app.services.research_j2_propagator import (
    build_j2_trajectory
)

from app.services.maneuver_engine import (
    apply_impulsive_maneuver
)

from scripts.generate_pilot_maneuver_dataset import (
    make_state_solution
)

ROOT = Path("data/research_gp_snapshots/pilot_001")

CATALOG = ROOT / "eligible_leo_catalog.json"
FAMILIES = ROOT / "v3_encounter_families.json"

CHECKPOINTS = ROOT / "v3_checkpoints"
OUTPUT = ROOT / "maneuver_training_v3.csv"

DIRECTIONS = [
    "prograde", "retrograde",
    "radial_out", "radial_in",
    "normal_plus", "normal_minus"
]

DV_VALUES = [
    0.025, 0.05, 0.075, 0.1,
    0.15, 0.25, 0.35, 0.5
]

LEAD_TIMES = [3, 5, 7.5, 10, 12.5, 15]

FUEL_PENALTY = 1.0
MU = 398600.4418
STEP = 10.0

SPECS = [("none", 0.0, 0, "No burn")]

for direction in DIRECTIONS:
    for dv in DV_VALUES:
        for lead in LEAD_TIMES:
            SPECS.append((
                direction, dv, lead,
                f"{direction}_{dv:g}mps_lead{lead:g}m"
            ))

assert len(SPECS) == 289


def unit(v):
    return v / np.linalg.norm(v)


def rtn_basis(state):

    r = unit(state[:3])
    n = unit(np.cross(state[:3], state[3:]))
    t = np.cross(n, r)

    return np.stack([r, t, n])


def vectors(prefix, v):

    return {
        f"{prefix}_r": float(v[0]),
        f"{prefix}_t": float(v[1]),
        f"{prefix}_n": float(v[2])
    }


def impulse_rtn(state, direction, dv):

    basis = rtn_basis(state)

    directions = {
        "none": np.zeros(3),
        "prograde": unit(state[3:]),
        "retrograde": -unit(state[3:]),
        "radial_out": basis[0],
        "radial_in": -basis[0],
        "normal_plus": basis[2],
        "normal_minus": -basis[2]
    }

    return basis @ (directions[direction] * dv)


def cw_displacement(dv, dt, radius):

    if dt <= 0:
        return np.zeros(3)

    n = np.sqrt(MU / radius**3)

    s = np.sin(n * dt)
    c = np.cos(n * dt)

    vr, vt, vn = dv / 1000.0

    return np.array([
        (s*vr + 2*(1-c)*vt) / n,
        (-2*(1-c)*vr + (4*s-3*n*dt)*vt) / n,
        s*vn / n
    ])


def cw_separation(a, b, tca, burn, dv, radius):

    state_a = a.sol(tca)
    state_b = b.sol(tca)

    relative = rtn_basis(state_a) @ (
        state_b[:3] - state_a[:3]
    )

    displacement = cw_displacement(
        dv, tca-burn, radius
    )

    return float(
        np.linalg.norm(relative-displacement)
    )


# Vectorized closest approach calculation.
# Refine sampled distance-rate sign changes.

def approach(a, offset, b, start, end):

    times = np.append(
        np.arange(start, end, STEP),
        end
    )

    relative = a.sol(times-offset) - b.sol(times)

    distances = np.linalg.norm(
        relative[:3], axis=0
    )

    rates = np.sum(
        relative[:3] * relative[3:],
        axis=0
    )

    best_index = int(np.argmin(distances))

    best_time = float(times[best_index])
    best_distance = float(distances[best_index])

    def distance_rate(t):

        state = a.sol(t-offset) - b.sol(t)

        return float(
            np.dot(state[:3], state[3:])
        )

    brackets = np.flatnonzero(
        (rates[:-1] < 0) & (rates[1:] > 0)
    )

    for i in brackets:

        t = brentq(
            distance_rate,
            times[i],
            times[i+1],
            xtol=0.001
        )

        state = a.sol(t-offset) - b.sol(t)

        d = float(np.linalg.norm(state[:3]))

        if d < best_distance:
            best_distance = d
            best_time = float(t)

    if not np.isfinite(best_distance):
        raise ValueError("Invalid closest approach")

    return {
        "distance": best_distance,
        "tca": best_time,
        "edge": (
            abs(best_time-start) <= 0.05
            or abs(best_time-end) <= 0.05
        )
    }


def combined_minimum(before, after, start, end):

    options = [after]

    if before is not None:
        options.append(before)

    result = dict(
        min(options, key=lambda x: x["distance"])
    )

    result["edge"] = (
        abs(result["tca"]-start) <= 0.05
        or abs(result["tca"]-end) <= 0.05
    )

    return result


def flag(metric, threshold):

    return (
        metric["distance"] <= threshold
        or metric["edge"]
    )


def count_flags(metrics, threshold):

    return sum(
        flag(x, threshold)
        for x in metrics
    )


def minimum_distance(metrics):

    if not metrics:
        return None

    return min(x["distance"] for x in metrics)


def generate_family(family, records, epoch):

    fid = family["scenario_id"]
    encounter = family["primary_encounter"]

    a_id = int(encounter["object_a"])
    b_id = int(encounter["object_b"])

    neighbors = [
        int(x["norad_id"])
        for x in family["secondary_objects"]
    ]

    others = [b_id] + neighbors

    start = float(family["window_start_seconds"])
    end = float(family["window_end_seconds"])

    sgp4_tca = float(encounter["tca_seconds"])

    trajectories = {}
    solutions = {}

    for norad in [a_id] + others:

        solution = omm_to_teme_state_vector(
            records[norad]["raw_omm"], epoch
        )

        solutions[norad] = solution

        trajectories[norad] = build_j2_trajectory(
            solution, end, max_step=30.0
        )

    a = trajectories[a_id]
    b = trajectories[b_id]

    baseline = {
        norad: approach(
            a, 0, trajectories[norad], start, end
        )
        for norad in others
    }

    primary_before = baseline[b_id]

    secondary_before = [
        baseline[n] for n in neighbors
    ]

    tca = primary_before["tca"]

    tca_a = a.sol(tca)
    tca_b = b.sol(tca)

    relative_speed = float(
        np.linalg.norm(tca_b[3:]-tca_a[3:])
    )

    tca_relative = rtn_basis(tca_a) @ (
        tca_b[:3]-tca_a[:3]
    )

    preburn_cache = {}
    rows = []

    for index, (direction, dv, lead, name) in enumerate(
        SPECS, 1
    ):

        if direction == "none":

            burn = tca
            burn_utc = None
            outcomes = baseline

        else:

            burn = sgp4_tca - lead*60.0

            if not start-1e-8 <= burn < end:
                raise ValueError(
                    f"Invalid burn time: {fid}, {name}"
                )

            burn_datetime = epoch + timedelta(
                seconds=burn
            )

            burn_utc = burn_datetime.isoformat()

            burn_solution = make_state_solution(
                solutions[a_id],
                a.sol(burn),
                burn_datetime,
                fid,
                index
            )

            maneuvered = apply_impulsive_maneuver(
                burn_solution,
                burn_datetime,
                direction=direction,
                delta_v_m_s=dv
            )

            post = build_j2_trajectory(
                maneuvered,
                end-burn,
                max_step=30.0
            )

            if lead not in preburn_cache:

                preburn_cache[lead] = {
                    n: approach(
                        a, 0, trajectories[n],
                        start, burn
                    ) if burn > start+1e-8 else None
                    for n in others
                }

            outcomes = {}

            for norad in others:

                after = approach(
                    post, burn,
                    trajectories[norad],
                    burn, end
                )

                outcomes[norad] = combined_minimum(
                    preburn_cache[lead][norad],
                    after,
                    start,
                    end
                )

        state_a = a.sol(burn)
        state_b = b.sol(burn)

        basis = rtn_basis(state_a)

        radius = float(
            np.linalg.norm(state_a[:3])
        )

        velocity = float(
            np.linalg.norm(state_a[3:])
        )

        delta_v = impulse_rtn(
            state_a, direction, dv
        )

        primary_after = outcomes[b_id]

        secondary_after = [
            outcomes[n] for n in neighbors
        ]

        cw_primary = cw_separation(
            a, b, tca, burn, delta_v, radius
        )

        cw_secondary = [
            cw_separation(
                a,
                trajectories[n],
                baseline[n]["tca"],
                burn,
                delta_v,
                radius
            )
            for n in neighbors
        ]

        cw_changes = [
            d - baseline[n]["distance"]
            for d, n in zip(cw_secondary, neighbors)
        ]

        new_flags = sum(
            not flag(x, 10) and flag(y, 10)
            for x, y in zip(
                secondary_before, secondary_after
            )
        )

        cleared_flags = sum(
            flag(x, 10) and not flag(y, 10)
            for x, y in zip(
                secondary_before, secondary_after
            )
        )

        row = {
            "group_id": fid,
            "candidate_name": name,

            "object_a_norad_id": a_id,
            "object_b_norad_id": b_id,

            "source_debris_population":
                encounter["debris_population"],

            "feature_primary_tca_seconds_from_epoch":
                tca,

            "feature_primary_miss_before_km":
                primary_before["distance"],

            "feature_primary_relative_speed_km_s":
                relative_speed,

            "feature_primary_window_edge_before":
                int(primary_before["edge"]),

            "feature_secondary_neighbor_count":
                len(neighbors),

            "feature_has_secondary":
                int(bool(neighbors)),

            "feature_secondary_candidates_within_50km":
                family["secondary_candidates_within_50km"],

            "feature_secondary_screening_truncated":
                int(
                    family["secondary_candidates_within_50km"]
                    > len(neighbors)
                ),

            "feature_secondary_min_miss_before_km":
                minimum_distance(secondary_before),

            "feature_secondary_window_edges_before":
                sum(x["edge"] for x in secondary_before),

            "feature_sgp4_tca_seconds_from_epoch":
                sgp4_tca,

            "feature_direction": direction,
            "feature_delta_v_m_s": dv,
            "feature_burn_lead_minutes": lead,
            "feature_burn_orbit_radius_km": radius,
            "feature_burn_orbit_speed_km_s": velocity,
            "feature_actual_lead_seconds": tca-burn,

            **vectors(
                "feature_relative_position_km",
                basis @ (state_b[:3]-state_a[:3])
            ),

            **vectors(
                "feature_relative_velocity_km_s",
                basis @ (state_b[3:]-state_a[3:])
            ),

            **vectors(
                "feature_primary_tca_relative_km",
                tca_relative
            ),

            **vectors(
                "feature_delta_v_rtn_m_s",
                delta_v
            ),

            "feature_cw_primary_improvement_km":
                cw_primary-primary_before["distance"],

            "feature_cw_secondary_min_after_km":
                min(cw_secondary)
                if cw_secondary else None,

            "feature_cw_worst_secondary_change_km":
                min(cw_changes)
                if cw_changes else None,

            "burn_time_utc": burn_utc,

            "label_primary_miss_after_km":
                primary_after["distance"],

            "label_primary_improvement_km":
                primary_after["distance"]
                - primary_before["distance"],

            "label_primary_flagged_after_10km":
                flag(primary_after, 10),

            "label_primary_window_edge_after":
                primary_after["edge"],

            "label_secondary_min_miss_after_km":
                minimum_distance(secondary_after),

            "label_secondary_new_flags_10km":
                new_flags,

            "label_secondary_cleared_flags_10km":
                cleared_flags,

            "label_secondary_window_edges_after":
                sum(x["edge"] for x in secondary_after),

            "label_secondary_within_10km":
                sum(
                    x["distance"] <= 10
                    for x in secondary_after
                ),

            "label_secondary_new_within_10km":
                sum(
                    x["distance"] > 10
                    and y["distance"] <= 10
                    for x, y in zip(
                        secondary_before,
                        secondary_after
                    )
                ),

            "label_geometric_score":
                primary_after["distance"]
                - FUEL_PENALTY*dv,

            "safety_assessment":
                "NOT_DETERMINED"
        }

        for threshold in [10, 30, 50]:

            row[
                f"feature_secondary_flags_before_{threshold}km"
            ] = count_flags(
                secondary_before, threshold
            )

            row[
                f"label_secondary_flags_after_{threshold}km"
            ] = count_flags(
                secondary_after, threshold
            )

        rows.append(row)

        if index % 50 == 0:

            print(
                f"  {fid}: {index}/289 candidates",
                flush=True
            )

    # Retain original conservative ranking policy.

    rows.sort(key=lambda r: (
        r["label_secondary_new_flags_10km"],
        int(r["label_primary_flagged_after_10km"]),
        r["label_secondary_flags_after_10km"],
        -r["label_geometric_score"],
        r["feature_delta_v_m_s"],
        r["candidate_name"]
    ))

    for rank, row in enumerate(rows, 1):

        row["label_candidate_rank"] = rank
        row["label_rank_score"] = -rank
        row["label_preferred_candidate"] = rank == 1

    assert len(rows) == 289
    assert len({r["candidate_name"] for r in rows}) == 289

    return rows


def main():

    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()

    catalog_raw = CATALOG.read_bytes()
    families_raw = FAMILIES.read_bytes()

    catalog = json.loads(catalog_raw)
    family_data = json.loads(families_raw)

    assert sha256(catalog_raw).hexdigest() == (
        family_data["catalog_sha256"]
    )

    signature = sha256(
        catalog_raw
        + families_raw
        + Path(__file__).read_bytes()
    ).hexdigest()

    epoch = _parse_omm_epoch(
        catalog["analysis_epoch_utc"]
    )

    records = {
        int(x["norad_id"]): x
        for x in catalog["records"]
    }

    families = family_data["families"]

    assert len(families) == 100

    CHECKPOINTS.mkdir(exist_ok=True)

    if args.pilot:

        selected = [
            min(families, key=lambda f:
                len(f["secondary_objects"])),

            max(families, key=lambda f:
                len(f["secondary_objects"]))
        ]

    else:
        selected = families

    print("V3 PHYSICS DATASET GENERATION")
    print("Families in this run:", len(selected))
    print("Candidates per family:", len(SPECS))
    print("Checkpoint folder:", CHECKPOINTS)

    all_rows = []

    run_start = time.perf_counter()

    with iers.conf.set_temp("auto_download", True):

        for family in selected:

            fid = family["scenario_id"]

            checkpoint = CHECKPOINTS / f"{fid}.json"

            started = time.perf_counter()

            if checkpoint.exists():

                payload = json.loads(
                    checkpoint.read_text(encoding="utf-8")
                )

                assert payload["signature"] == signature

                rows = payload["rows"]

                assert len(rows) == 289
                assert all(
                    r["group_id"] == fid for r in rows
                )

                print(fid, "| Checkpoint reused")

            else:

                print(
                    "\nGenerating:", fid,
                    "| Neighbors:",
                    len(family["secondary_objects"]),
                    flush=True
                )

                rows = generate_family(
                    family, records, epoch
                )

                temporary = checkpoint.with_suffix(".tmp")

                temporary.write_text(
                    json.dumps({
                        "signature": signature,
                        "rows": rows
                    }, allow_nan=False),
                    encoding="utf-8"
                )

                temporary.replace(checkpoint)

                print(
                    fid,
                    "| Rows:", len(rows),
                    "| Best:", rows[0]["candidate_name"],
                    "| Seconds:",
                    round(time.perf_counter()-started, 2),
                    flush=True
                )

            all_rows.extend(rows)

    print("\nRows completed:", len(all_rows))

    print(
        "Elapsed seconds:",
        round(time.perf_counter()-run_start, 2)
    )

    if args.pilot:

        print("PILOT COMPLETE")
        print("Completed checkpoints preserved.")
        return

    assert len(all_rows) == 28900

    if OUTPUT.exists():
        raise FileExistsError(
            "Final dataset already exists."
        )

    temporary = OUTPUT.with_suffix(".tmp")

    with temporary.open(
        "w", newline="", encoding="utf-8-sig"
    ) as f:

        writer = csv.DictWriter(
            f, fieldnames=list(all_rows[0].keys())
        )

        writer.writeheader()
        writer.writerows(all_rows)

    temporary.replace(OUTPUT)

    print("\nV3 DATASET GENERATION COMPLETE")
    print("Rows:", len(all_rows))
    print("Columns:", len(all_rows[0]))
    print("Saved:", OUTPUT.resolve())


if __name__ == "__main__":
    main()

