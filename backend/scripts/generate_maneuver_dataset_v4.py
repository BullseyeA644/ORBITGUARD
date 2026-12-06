import csv
import json
import time
import argparse
import numpy as np

from pathlib import Path
from datetime import timedelta
from hashlib import sha256
from scipy.optimize import minimize_scalar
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

from scripts.generate_maneuver_dataset_v3 import (
    rtn_basis,
    impulse_rtn,
    cw_displacement,
    make_state_solution,
    approach,
    combined_minimum,
    vectors
)

ROOT = Path("data/research_gp_snapshots/pilot_001")

CATALOG = ROOT / "eligible_leo_catalog.json"
FAMILIES = ROOT / "v4_encounter_families.json"

CHECKPOINTS = ROOT / "v4_pair_checkpoints"

MU = 398600.4418

DIRECTIONS = [
    "prograde", "retrograde",
    "radial_out", "radial_in",
    "normal_plus", "normal_minus"
]

DV_VALUES = [
    0.025, 0.05, 0.1, 0.25,
    0.5, 0.75, 1.0, 2.0
]

LEAD_TIMES = [5, 10, 20, 30, 45, 60]

THRESHOLDS = {
    "100m": 0.1,
    "500m": 0.5,
    "1km": 1.0,
    "5km": 5.0,
    "10km": 10.0
}

SPECS = [("none", 0.0, 0, "No burn")]

for direction in DIRECTIONS:
    for dv in DV_VALUES:
        for lead in LEAD_TIMES:

            SPECS.append((
                direction,
                dv,
                lead,
                f"{direction}_{dv:g}mps_lead{lead}m"
            ))

assert len(SPECS) == 289


# ==========================================
# CW FULL-WINDOW APPROXIMATION
# ==========================================

def cw_grid(a, burn, end, impulse, radius):

    times = np.append(
        np.arange(burn, end, 10.0),
        end
    )

    states = a.sol(times).T

    positions = states[:, :3]
    velocities = states[:, 3:]

    radial = positions / np.linalg.norm(
        positions, axis=1, keepdims=True
    )

    normal = np.cross(positions, velocities)

    normal /= np.linalg.norm(
        normal, axis=1, keepdims=True
    )

    transverse = np.cross(normal, radial)

    n = np.sqrt(MU / radius**3)

    dt = times - burn

    s = np.sin(n*dt)
    c = np.cos(n*dt)

    vr, vt, vn = impulse / 1000.0

    dr = (s*vr + 2*(1-c)*vt) / n

    dtrans = (
        -2*(1-c)*vr
        + (4*s-3*n*dt)*vt
    ) / n

    dn = s*vn / n

    displaced = (
        positions
        + radial*dr[:, None]
        + transverse*dtrans[:, None]
        + normal*dn[:, None]
    )

    return times, displaced


def cw_pair_minimum(
    a, b, burn, end,
    impulse, radius,
    times, displaced,
    before
):

    relative = displaced - b.sol(times)[:3].T

    distances = np.linalg.norm(
        relative, axis=1
    )

    index = int(np.argmin(distances))

    best_t = float(times[index])
    best_d = float(distances[index])

    def distance(t):

        state = a.sol(t)

        displacement = cw_displacement(
            impulse, t-burn, radius
        )

        position = (
            state[:3]
            + rtn_basis(state).T @ displacement
        )

        return float(np.linalg.norm(
            position-b.sol(t)[:3]
        ))

    # Refine sampled local minima and boundary intervals.

    local_minima = np.flatnonzero(
        (distances[1:-1] <= distances[:-2])
        & (distances[1:-1] <= distances[2:])
    ) + 1

    indices = set(local_minima.tolist())
    indices.add(index)

    for i in indices:

        lo = float(times[max(0, i-1)])

        hi = float(times[
            min(len(times)-1, i+1)
        ])

        if hi <= lo:
            continue

        result = minimize_scalar(
            distance,
            bounds=(lo, hi),
            method="bounded",
            options={"xatol": 0.001}
        )

        if result.success and result.fun < best_d:

            best_d = float(result.fun)
            best_t = float(result.x)

    after = {
        "distance": best_d,
        "tca": best_t,
        "edge": False
    }

    return combined_minimum(
        before, after, 0, end
    )


# ==========================================
# GENERATE ONE ENCOUNTER FAMILY
# ==========================================

def generate_family(family, records, epoch):

    fid = family["scenario_id"]

    encounter = family["primary_encounter"]

    a_id = int(encounter["object_a"])
    b_id = int(encounter["object_b"])

    neighbors = [
        int(n["norad_id"])
        for n in family["secondary_objects"]
    ]

    others = [b_id] + neighbors

    window_start = float(
        family["window_start_seconds"]
    )

    window_end = float(
        family["window_end_seconds"]
    )

    local_epoch = epoch + timedelta(
        seconds=window_start
    )

    duration = window_end-window_start

    sgp4_tca = (
        float(encounter["tca_seconds"])
        - window_start
    )

    trajectories = {}
    solutions = {}

    # Reset the starting epoch for each family.

    for norad in [a_id] + others:

        solution = omm_to_teme_state_vector(
            records[norad]["raw_omm"],
            local_epoch
        )

        solutions[norad] = solution

        trajectories[norad] = (
            build_j2_trajectory(
                solution,
                duration,
                max_step=30.0
            )
        )

    a = trajectories[a_id]

    baseline = {

        norad: approach(
            a, 0,
            trajectories[norad],
            0, duration
        )

        for norad in others
    }

    primary_tca = baseline[b_id]["tca"]

    preburn_cache = {}

    rows = []

    for index, (direction, dv, lead, name) in enumerate(
        SPECS, 1
    ):

        if direction == "none":

            burn = primary_tca

            state_a = a.sol(burn)

            post = None

        else:

            burn = sgp4_tca-lead*60.0

            if not -1e-8 <= burn < duration:

                raise ValueError(
                    f"Invalid burn time: {fid}, {name}"
                )

            burn = max(0.0, burn)

            state_a = a.sol(burn)

            burn_datetime = (
                local_epoch
                + timedelta(seconds=burn)
            )

            solution = make_state_solution(
                solutions[a_id],
                state_a,
                burn_datetime,
                fid,
                index
            )

            maneuvered = apply_impulsive_maneuver(
                solution,
                burn_datetime,
                direction=direction,
                delta_v_m_s=dv
            )

            post = build_j2_trajectory(
                maneuvered,
                duration-burn,
                max_step=30.0
            )

            if lead not in preburn_cache:

                preburn_cache[lead] = {

                    norad: approach(
                        a, 0,
                        trajectories[norad],
                        0, burn
                    ) if burn > 1e-8 else None

                    for norad in others
                }

        basis = rtn_basis(state_a)

        radius = float(
            np.linalg.norm(state_a[:3])
        )

        speed = float(
            np.linalg.norm(state_a[3:])
        )

        impulse = impulse_rtn(
            state_a, direction, dv
        )

        eccentricity_vector = (
            np.cross(
                state_a[3:],
                np.cross(
                    state_a[:3],
                    state_a[3:]
                )
            ) / MU
            - state_a[:3]/radius
        )

        eccentricity = float(
            np.linalg.norm(
                eccentricity_vector
            )
        )

        if post is not None:

            times, displaced = cw_grid(
                a, burn, duration,
                impulse, radius
            )

        # Generate one record for each individual pair.

        for norad in others:

            b = trajectories[norad]

            original = baseline[norad]

            pair_tca = original["tca"]

            state_b = b.sol(burn)

            tca_a = a.sol(pair_tca)
            tca_b = b.sol(pair_tca)

            tca_basis = rtn_basis(tca_a)

            if post is None:

                actual = original
                analytical = original

            else:

                preburn = (
                    preburn_cache[lead][norad]
                )

                after = approach(
                    post, burn, b,
                    burn, duration
                )

                actual = combined_minimum(
                    preburn,
                    after,
                    0,
                    duration
                )

                analytical = cw_pair_minimum(
                    a, b,
                    burn, duration,
                    impulse, radius,
                    times, displaced,
                    preburn
                )

            d0 = original["distance"]
            d1 = actual["distance"]
            dcw = analytical["distance"]

            row = {

                "group_id": fid,
                "candidate_name": name,

                "object_a_norad_id": a_id,
                "other_norad_id": norad,

                "pair_type":
                    "primary"
                    if norad == b_id
                    else "secondary",

                "feature_is_primary":
                    int(norad == b_id),

                "feature_direction": direction,

                "feature_delta_v_m_s": dv,

                "feature_burn_lead_minutes":
                    lead,

                "feature_pair_lead_seconds":
                    pair_tca-burn,

                "feature_primary_lead_seconds":
                    primary_tca-burn,

                "feature_window_duration_seconds":
                    duration,

                "feature_pair_miss_before_km":
                    d0,

                "feature_pair_window_edge_before":
                    int(original["edge"]),

                "feature_burn_orbit_radius_km":
                    radius,

                "feature_burn_orbit_speed_km_s":
                    speed,

                "feature_orbit_eccentricity":
                    eccentricity,

                "feature_pair_relative_speed_km_s":
                    float(np.linalg.norm(
                        tca_b[3:]-tca_a[3:]
                    )),

                "feature_secondary_neighbor_count":
                    len(neighbors),

                "feature_screening_truncated":
                    int(family["screening_truncated"]),

                **vectors(
                    "feature_relative_position_km",
                    basis @ (
                        state_b[:3]-state_a[:3]
                    )
                ),

                **vectors(
                    "feature_relative_velocity_km_s",
                    basis @ (
                        state_b[3:]-state_a[3:]
                    )
                ),

                **vectors(
                    "feature_pair_tca_relative_km",
                    tca_basis @ (
                        tca_b[:3]-tca_a[:3]
                    )
                ),

                **vectors(
                    "feature_pair_tca_relative_velocity_km_s",
                    tca_basis @ (
                        tca_b[3:]-tca_a[3:]
                    )
                ),

                **vectors(
                    "feature_delta_v_rtn_m_s",
                    impulse
                ),

                "feature_cw_miss_after_km":
                    dcw,

                "feature_cw_improvement_km":
                    dcw-d0,

                "feature_cw_window_edge_after":
                    int(analytical["edge"]),

                "label_pair_miss_after_km":
                    d1,

                "label_pair_improvement_km":
                    d1-d0,

                "label_cw_residual_km":
                    d1-dcw,

                "label_pair_window_edge_after":
                    int(actual["edge"]),

                "safety_assessment":
                    "NOT_DETERMINED"
            }

            # Keep geometric thresholds separate
            # from window-edge uncertainty.

            for tag, threshold in THRESHOLDS.items():

                row[f"label_within_{tag}"] = int(
                    d1 <= threshold
                )

                row[f"label_new_within_{tag}"] = int(
                    d0 > threshold
                    and d1 <= threshold
                )

                row[f"label_cleared_{tag}"] = int(
                    d0 <= threshold
                    and d1 > threshold
                    and not actual["edge"]
                )

            rows.append(row)

        if index % 50 == 0:

            print(
                f"  {fid}: {index}/289 candidates",
                flush=True
            )

    expected = len(SPECS)*len(others)

    assert len(rows) == expected

    assert len({
        (r["candidate_name"], r["other_norad_id"])
        for r in rows
    }) == expected

    return rows


# ==========================================
# CHECKPOINTED DATASET GENERATION
# ==========================================

def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--pilot", action="store_true"
    )

    args = parser.parse_args()

    catalog_raw = CATALOG.read_bytes()
    families_raw = FAMILIES.read_bytes()

    catalog = json.loads(catalog_raw)
    family_data = json.loads(families_raw)

    assert sha256(catalog_raw).hexdigest() == (
        family_data["catalog_sha256"]
    )

    families = family_data["families"]

    assert len(families) == 300

    epoch = _parse_omm_epoch(
        catalog["analysis_epoch_utc"]
    )

    records = {
        int(r["norad_id"]): r
        for r in catalog["records"]
    }

    CHECKPOINTS.mkdir(exist_ok=True)

    signature = sha256(
        catalog_raw
        + families_raw
        + Path(__file__).read_bytes()
        + Path(
            "scripts/generate_maneuver_dataset_v3.py"
        ).read_bytes()
        + Path(
            "app/services/research_j2_propagator.py"
        ).read_bytes()
        + Path(
            "app/services/research_maneuver_dataset.py"
        ).read_bytes()
        + Path(
            "app/services/maneuver_engine.py"
        ).read_bytes()
    ).hexdigest()

    manifest = CHECKPOINTS / "manifest.json"

    if manifest.exists():

        saved = json.loads(
            manifest.read_text(encoding="utf-8")
        )

        assert saved["signature"] == signature, (
            "Checkpoint configuration mismatch"
        )

    else:

        with manifest.open("x", encoding="utf-8") as f:

            json.dump(
                {"signature": signature},
                f,
                indent=2
            )

    if args.pilot:

        selected = {}

        # Include rare close approaches and
        # representative threshold families.

        for threshold in [0.1, 0.5, 1, 5, 10]:

            matches = [
                f for f in families
                if threshold in
                f["challenge_thresholds_km"]
            ]

            if matches:

                family = max(
                    matches,
                    key=lambda f:
                        len(f["secondary_objects"])
                )

                selected[
                    family["scenario_id"]
                ] = family

        for family in [
            min(families, key=lambda f:
                len(f["secondary_objects"])),

            max(families, key=lambda f:
                len(f["secondary_objects"]))
        ]:

            selected[
                family["scenario_id"]
            ] = family

        selected = list(selected.values())

    else:

        selected = families

    print("V4 PAIR-LEVEL DATASET GENERATION")
    print("Families in this run:", len(selected))
    print("Candidates per family:", len(SPECS))

    total_rows = 0

    started = time.perf_counter()

    crossing_totals = {
        tag: 0 for tag in THRESHOLDS
    }

    crossing_families = {
        tag: set() for tag in THRESHOLDS
    }

    with iers.conf.set_temp(
        "auto_download", True
    ):

        for family in selected:

            fid = family["scenario_id"]

            checkpoint = CHECKPOINTS / f"{fid}.csv"

            family_start = time.perf_counter()

            if checkpoint.exists():

                with checkpoint.open(
                    encoding="utf-8-sig",
                    newline=""
                ) as f:

                    rows = list(csv.DictReader(f))

                print(fid, "| Checkpoint reused")

            else:

                print(
                    "\nGenerating:", fid,
                    "| Secondary objects:",
                    len(family["secondary_objects"]),
                    flush=True
                )

                rows = generate_family(
                    family, records, epoch
                )

                temporary = checkpoint.with_suffix(
                    ".tmp"
                )

                with temporary.open(
                    "w",
                    encoding="utf-8-sig",
                    newline=""
                ) as f:

                    writer = csv.DictWriter(
                        f,
                        fieldnames=list(rows[0].keys())
                    )

                    writer.writeheader()
                    writer.writerows(rows)

                temporary.replace(checkpoint)

            expected = 289*(
                1+len(family["secondary_objects"])
            )

            assert len(rows) == expected

            total_rows += len(rows)

            for tag in THRESHOLDS:

                count = sum(
                    int(r[f"label_new_within_{tag}"])
                    for r in rows
                    if r["pair_type"] == "secondary"
                )

                crossing_totals[tag] += count

                if count:

                    crossing_families[tag].add(fid)

            print(
                fid,
                "| Pair rows:", len(rows),
                "| Seconds:",
                round(
                    time.perf_counter()-family_start,
                    2
                ),
                flush=True
            )

    print("\nV4 GENERATION SUMMARY")
    print("Families completed:", len(selected))
    print("Pair rows generated:", total_rows)

    print(
        "Elapsed seconds:",
        round(time.perf_counter()-started, 2)
    )

    print("\nNEW SECONDARY THRESHOLD CROSSINGS")

    for tag in THRESHOLDS:

        print(
            tag,
            "| Positive pair rows:",
            crossing_totals[tag],
            "| Affected families:",
            len(crossing_families[tag])
        )

    print("\nCheckpoint folder:", CHECKPOINTS.resolve())

    print(
        "PILOT COMPLETE"
        if args.pilot
        else "FULL GENERATION COMPLETE"
    )


if __name__ == "__main__":
    main()

