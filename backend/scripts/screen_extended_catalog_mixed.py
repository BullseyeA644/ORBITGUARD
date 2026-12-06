import sys
import csv
import json
import math
import time

import numpy as np

from pathlib import Path
from hashlib import sha256
from collections import Counter
from datetime import datetime, timezone, timedelta

from scipy.spatial import cKDTree
from scipy.optimize import minimize_scalar

from sgp4.api import SatrecArray, jday

from scripts.refresh_extended_catalog import (
    ROOT,
    LATEST,
    GROUPS,
    verify_snapshot
)

from app.services.research_maneuver_dataset import (
    _build_satrec,
    _parse_omm_epoch
)

# ==========================================
# CONFIGURATION
# ==========================================

MU = 398600.4418
EARTH_RADIUS_KM = 6378.137

MIN_PERIGEE_KM = 150
MAX_APOGEE_KM = 2000

MAX_ELEMENT_AGE_HOURS = 48

START_SECONDS = 3600
END_SECONDS = 9000

PLANNING_END_SECONDS = 10800

STEP_SECONDS = 10

SEARCH_RADIUS_KM = 150
COARSE_LIMIT_KM = 60
FINAL_LIMIT_KM = 50

BATCH_SIZE = 24

LOW_RELATIVE_SPEED_KM_S = 0.1


def write_json(path, payload):

    with path.open("x", encoding="utf-8") as file:

        json.dump(
            payload,
            file,
            indent=2,
            allow_nan=False
        )


def main():

    started = time.perf_counter()

    # ======================================
    # 1. LOAD LATEST VERIFIED SNAPSHOT
    # ======================================

    pointer = json.loads(
        LATEST.read_text(encoding="utf-8")
    )

    name = pointer["snapshot_name"]

    assert Path(name).name == name

    snapshot = ROOT / name

    sources = verify_snapshot(snapshot)

    epoch = (
        _parse_omm_epoch(sys.argv[1])
        if len(sys.argv) > 1
        else datetime.now(timezone.utc)
    )

    end_epoch = epoch + timedelta(
        seconds=PLANNING_END_SECONDS
    )

    analysis_dir = (

        ROOT / "analyses"

        / datetime.now(timezone.utc).strftime(
            "analysis_%Y%m%dT%H%M%S_%fZ"
        )
    )

    analysis_dir.mkdir(
        parents=True,
        exist_ok=False
    )

    print("\nDYNAMIC EXTENDED CATALOGUE SCREENING")

    print("Snapshot:", snapshot.name)

    print("Analysis epoch:", epoch.isoformat())

    # ======================================
    # 2. LOAD AND VALIDATE ORBITAL RECORDS
    # ======================================

    raw_records = []

    rejected = Counter()

    id_counts = Counter()

    for group in GROUPS:

        with (snapshot / f"{group}.csv").open(
            encoding="utf-8-sig",
            newline=""
        ) as file:

            for row in csv.DictReader(file):

                norad = int(row["NORAD_CAT_ID"])

                id_counts[norad] += 1

                raw_records.append(
                    (group, norad, row)
                )

    records = []
    satellites = []

    for group, norad, row in raw_records:

        # Exclude ambiguous duplicate identities.

        if id_counts[norad] > 1:

            rejected["duplicate_identity"] += 1
            continue

        try:

            mean_motion = float(
                row["MEAN_MOTION"]
            )

            eccentricity = float(
                row["ECCENTRICITY"]
            )

            if not (

                math.isfinite(mean_motion)

                and math.isfinite(eccentricity)

                and mean_motion > 0

                and 0 <= eccentricity < 1
            ):

                raise ValueError(
                    "Invalid orbital geometry"
                )

            n = mean_motion * 2 * math.pi / 86400

            semimajor = (
                MU / n**2
            )**(1/3)

            perigee = (
                semimajor * (1-eccentricity)
                - EARTH_RADIUS_KM
            )

            apogee = (
                semimajor * (1+eccentricity)
                - EARTH_RADIUS_KM
            )

            if (

                perigee < MIN_PERIGEE_KM

                or apogee > MAX_APOGEE_KM
            ):

                rejected["outside_leo_scope"] += 1
                continue

            element_epoch = _parse_omm_epoch(
                row["EPOCH"]
            )

            age = max(

                abs(
                    (epoch-element_epoch)
                    .total_seconds()
                ),

                abs(
                    (end_epoch-element_epoch)
                    .total_seconds()
                )

            ) / 3600

            if age > MAX_ELEMENT_AGE_HOURS:

                rejected["element_age"] += 1
                continue

            checked_id, _, satellite = (
                _build_satrec(row)
            )

            assert checked_id == norad

            records.append({

                "norad_id": norad,

                "object_name":
                    row["OBJECT_NAME"],

                "population": group,

                "source_sha256":
                    sources[group]["sha256"],

                "approx_perigee_km":
                    round(perigee, 3),

                "approx_apogee_km":
                    round(apogee, 3),

                "raw_omm": row
            })

            satellites.append(satellite)

        except (ValueError, TypeError, KeyError,
                ArithmeticError):

            rejected["invalid_orbital_record"] += 1

    assert len(records) == len(satellites)

    population = np.array([
        row["population"] for row in records
    ])

    is_active = population == "active"

    assert is_active.any()
    assert (~is_active).any()

    print("\nFILTERING RESULTS")

    print("Raw records:", len(raw_records))

    print("Eligible active-group objects:",
          int(is_active.sum()))

    print("Eligible debris objects:",
          int((~is_active).sum()))

    print("Rejected:", dict(rejected))

    # ======================================
    # 3. PREPARE SGP4 PROPAGATION
    # ======================================

    sat_array = SatrecArray(satellites)

    jd, fr = jday(

        epoch.year,
        epoch.month,
        epoch.day,
        epoch.hour,
        epoch.minute,

        epoch.second + epoch.microsecond/1e6
    )

    times = np.arange(

        START_SECONDS,

        END_SECONDS + STEP_SECONDS,

        STEP_SECONDS,

        dtype=float
    )

    coarse = {}

    invalid_objects = set()

    print("\nSTARTING KDTREE SCREENING")

    print("Time samples:", len(times))

    screening_started = time.perf_counter()

    # ======================================
    # 4. BATCHED SPATIAL SCREENING
    # ======================================

    norad_ids = np.array([
        r["norad_id"] for r in records
    ])

    def record_coarse(ia, ib, positions, velocities, j, instant):
        if len(ia) == 0:
            return

        relative_position = (

            positions[ib, j]

            - positions[ia, j]
        )

        relative_velocity = (

            velocities[ib, j]

            - velocities[ia, j]
        )

        speed_squared = np.sum(

            relative_velocity**2,

            axis=1
        )

        dt = np.divide(

            -np.sum(

                relative_position
                * relative_velocity,

                axis=1
            ),

            speed_squared,

            out=np.zeros_like(speed_squared),

            where=speed_squared > 1e-15
        )

        dt = np.clip(

            dt,

            max(-5.0, START_SECONDS-instant),

            min(5.0, END_SECONDS-instant)
        )

        distance = np.linalg.norm(

            relative_position

            + relative_velocity*dt[:, None],

            axis=1
        )

        retained = np.flatnonzero(
            distance <= COARSE_LIMIT_KM
        )

        for k in retained:

            key = (
                int(ia[k]),
                int(ib[k])
            )

            d = float(distance[k])

            previous = coarse.get(key)

            if previous is None or d < previous[0]:

                coarse[key] = (

                    d,

                    float(instant + dt[k])
                )


    for offset in range(
        0, len(times), BATCH_SIZE
    ):

        batch = times[
            offset:offset+BATCH_SIZE
        ]

        fractions = fr + batch/86400

        whole = np.floor(fractions)

        errors, positions, velocities = (
            sat_array.sgp4(

                jd + whole,

                fractions-whole
            )
        )

        valid = (

            (errors == 0)

            & np.isfinite(positions).all(axis=2)

            & np.isfinite(velocities).all(axis=2)
        )

        invalid_objects.update(

            np.flatnonzero(
                ~valid.all(axis=1)
            ).tolist()
        )

        for j, instant in enumerate(batch):

            active_idx = np.flatnonzero(

                valid[:, j] & is_active
            )

            debris_idx = np.flatnonzero(

                valid[:, j] & ~is_active
            )

            if not len(active_idx):

                continue

            pa = positions[active_idx, j]

            tree_a = cKDTree(pa)

            # Active satellite versus debris.

            if len(debris_idx):

                pb = positions[debris_idx, j]

                tree_b = cKDTree(pb)

                nearby = tree_a.query_ball_tree(

                    tree_b,

                    r=SEARCH_RADIUS_KM
                )

                counts = np.array(
                    [len(x) for x in nearby],
                    dtype=int
                )

                if counts.sum():

                    ia = active_idx[
                        np.repeat(
                            np.arange(len(active_idx)),
                            counts
                        )
                    ]

                    ib = debris_idx[
                        np.concatenate([
                            np.asarray(x, dtype=int)
                            for x in nearby if x
                        ])
                    ]

                    record_coarse(
                        ia, ib,
                        positions, velocities,
                        j, instant
                    )

            # Active satellite versus active satellite.
            # query_pairs returns unique unordered pairs.

            pairs = tree_a.query_pairs(

                r=SEARCH_RADIUS_KM,

                output_type="ndarray"
            )

            if len(pairs):

                ia = active_idx[pairs[:, 0]]

                ib = active_idx[pairs[:, 1]]

                # Canonical NORAD ordering.

                swap = norad_ids[ia] > norad_ids[ib]

                left = np.where(swap, ib, ia)

                right = np.where(swap, ia, ib)

                record_coarse(
                    left, right,
                    positions, velocities,
                    j, instant
                )

        completed = min(
            offset+BATCH_SIZE,
            len(times)
        )

        print(

            "Samples:", completed, "/", len(times),

            "| Coarse pairs:", len(coarse),

            flush=True
        )

    screening_seconds = (
        time.perf_counter()-screening_started
    )

    print("\nCOARSE SCREENING COMPLETE")

    print("Unique coarse pairs:", len(coarse))

    print("Objects with invalid propagation:",
          len(invalid_objects))

    # ======================================
    # 5. REFINE CLOSEST APPROACHES
    # ======================================

    def distance_squared(a, b, seconds):

        fraction = fr + seconds/86400

        whole = math.floor(fraction)

        ea, pa, _ = satellites[a].sgp4(

            jd + whole,

            fraction-whole
        )

        eb, pb, _ = satellites[b].sgp4(

            jd + whole,

            fraction-whole
        )

        if ea != 0 or eb != 0:

            raise ValueError(
                "SGP4 refinement error"
            )

        relative = np.asarray(pa)-np.asarray(pb)

        value = float(relative @ relative)

        if not math.isfinite(value):

            raise ValueError(
                "Nonfinite separation"
            )

        return value

    encounters = []

    refinement_failures = 0

    skipped_invalid_pairs = 0

    print("\nREFINING CLOSEST APPROACHES")

    for index, ((a, b), (_, estimate)) in enumerate(
        coarse.items(), 1
    ):

        if a in invalid_objects or b in invalid_objects:

            skipped_invalid_pairs += 1
            continue

        low = max(
            START_SECONDS,
            estimate-15
        )

        high = min(
            END_SECONDS,
            estimate+15
        )

        try:

            result = minimize_scalar(

                lambda t: distance_squared(a, b, t),

                bounds=(low, high),

                method="bounded",

                options={"xatol": 0.01}
            )

            if not result.success:

                raise ValueError(
                    "Refinement did not converge"
                )

            options = [

                (
                    distance_squared(a, b, low),
                    float(low)
                ),

                (
                    distance_squared(a, b, high),
                    float(high)
                ),

                (
                    float(result.fun),
                    float(result.x)
                )
            ]

            d2, tca = min(options)

            miss = math.sqrt(d2)

            if miss > FINAL_LIMIT_KM:

                continue

            window_edge = (

                abs(tca-START_SECONDS) <= 0.02

                or abs(tca-END_SECONDS) <= 0.02
            )

            local_edge = (

                abs(tca-low) <= 0.02

                or abs(tca-high) <= 0.02
            )

            status = (

                "window_edge"

                if window_edge

                else "local_refinement_edge"

                if local_edge

                else "scorable"
            )

            fraction = fr + tca/86400

            whole = math.floor(fraction)

            ea, _, va = satellites[a].sgp4(
                jd + whole, fraction-whole
            )

            eb, _, vb = satellites[b].sgp4(
                jd + whole, fraction-whole
            )

            if ea != 0 or eb != 0:

                raise ValueError(
                    "Relative velocity propagation failed"
                )

            relative_speed = float(

                np.linalg.norm(
                    np.asarray(va)-np.asarray(vb)
                )
            )

            if not math.isfinite(relative_speed):

                raise ValueError(
                    "Nonfinite relative speed"
                )

            pair_type = (
                "active_active"
                if is_active[b]
                else "active_debris"
            )

            # Preserve slow relative-motion encounters
            # for review instead of scoring them blindly.

            if (
                pair_type == "active_active"

                and relative_speed
                    <= LOW_RELATIVE_SPEED_KM_S

                and status == "scorable"
            ):

                status = "low_relative_speed_review"

            encounters.append({

                "pair_type": pair_type,

                "relative_speed_m_s":
                    relative_speed * 1000,

                "association_verification":
                    "not_assessed",

                "object_a":
                    records[a]["norad_id"],

                "object_b":
                    records[b]["norad_id"],

                "object_a_name":
                    records[a]["object_name"],

                "object_b_name":
                    records[b]["object_name"],

                "counterpart_population":
                    records[b]["population"],

                "debris_population":
                    None if is_active[b]
                    else records[b]["population"],

                "tca_seconds": tca,

                "tca_utc": (

                    epoch + timedelta(seconds=tca)

                ).isoformat(),

                "miss_distance_km": miss,

                "review_status": status
            })

        except (
            ValueError,
            ArithmeticError,
            RuntimeError
        ):

            refinement_failures += 1

        if index % 1000 == 0:

            print(

                "Refined:", index,

                "/", len(coarse),

                flush=True
            )

    encounters.sort(
        key=lambda x: x["miss_distance_km"]
    )

    # ======================================
    # 6. SAVE ELIGIBLE CATALOGUE
    # ======================================

    eligible = [

        record

        for i, record in enumerate(records)

        if i not in invalid_objects
    ]

    catalog = {

        "schema_version":
            "research_leo_catalog_v1",

        "analysis_epoch_utc":
            epoch.isoformat(),

        "screening_end_utc":
            end_epoch.isoformat(),

        "snapshot_name":
            snapshot.name,

        "sources": sources,

        "record_count": len(eligible),

        "records": eligible
    }

    unique_pairs = set()

    eligible_ids = {
        r["norad_id"]: r["population"]
        for r in eligible
    }

    for e in encounters:

        a = e["object_a"]
        b = e["object_b"]

        assert a != b

        assert eligible_ids[a] == "active"

        identity = tuple(sorted((a, b)))

        assert identity not in unique_pairs

        unique_pairs.add(identity)

        if e["pair_type"] == "active_active":

            assert eligible_ids[b] == "active"
            assert a < b

        else:

            assert eligible_ids[b] != "active"

    print("\nUNIQUE PAIR VALIDATION PASSED")

    catalog_path = (

        analysis_dir

        / "eligible_leo_catalog.json"
    )

    write_json(catalog_path, catalog)

    # ======================================
    # 7. SAVE ENCOUNTER RESULTS
    # ======================================

    discovery = {

        "schema_version":
            "orbitguard_dynamic_encounters_v2",

        "analysis_epoch_utc":
            epoch.isoformat(),

        "source_catalog_sha256":

            sha256(
                catalog_path.read_bytes()
            ).hexdigest(),

        "population_source_field":
            "population",

        "search_start_seconds":
            START_SECONDS,

        "search_end_seconds":
            END_SECONDS,

        "sample_step_seconds":
            STEP_SECONDS,

        "coarse_pair_count":
            len(coarse),

        "encounter_count":
            len(encounters),

        "invalid_propagation_objects":
            len(invalid_objects),

        "invalid_coarse_pairs":
            skipped_invalid_pairs,

        "refinement_failures":
            refinement_failures,

        "rejected_record_counts":
            dict(rejected),

        "coverage": {

            "active_vs_debris": True,

            "active_vs_active": True,

            "association_verification_complete": False,

            "low_relative_speed_review_m_s":
                LOW_RELATIVE_SPEED_KM_S * 1000,

            "debris_vs_debris": False,

            "maximum_retained_distance_km":
                FINAL_LIMIT_KM,

            "exhaustive": False
        },

        "screening_seconds":
            screening_seconds,

        "encounters": encounters
    }

    write_json(

        analysis_dir / "dynamic_encounters.json",

        discovery
    )

    # ======================================
    # 8. PRINT SUMMARY
    # ======================================

    final_counts = Counter(
        r["population"] for r in eligible
    )

    status_counts = Counter(
        e["review_status"] for e in encounters
    )

    print("\nFINAL DYNAMIC SCREENING RESULTS")

    print("Active-group objects:",
          final_counts["active"])

    print("Debris objects:",
          len(eligible)-final_counts["active"])

    print("Total eligible objects:", len(eligible))

    print("Coarse pairs:", len(coarse))

    print("Retained encounters:", len(encounters))

    print("Encounter statuses:", dict(status_counts))

    print("Refinement failures:", refinement_failures)

    print("Invalid propagation objects:",
          len(invalid_objects))

    print("\nMIXED SCREENING BREAKDOWN")

    for pair_type in [
        "active_debris",
        "active_active"
    ]:

        subset = [
            e for e in encounters
            if e["pair_type"] == pair_type
        ]

        valid_subset = [
            e for e in subset
            if e["review_status"] == "scorable"
        ]

        print("\nPair type:", pair_type)

        print("Retained encounters:", len(subset))

        print("Scorable encounters:", len(valid_subset))

        print("Review statuses:", dict(Counter(
            e["review_status"] for e in subset
        )))

        for threshold in [0.1, 0.5, 1, 5, 10]:

            print(

                "Within", threshold, "km:",

                sum(
                    e["miss_distance_km"] <= threshold
                    for e in valid_subset
                )
            )

        print("Five closest scorable pairs:")

        for e in valid_subset[:5]:

            print(

                e["object_a_name"],

                "|", e["object_b_name"],

                "| Miss(m):",
                round(e["miss_distance_km"]*1000, 2),

                "| Relative speed(m/s):",
                round(e["relative_speed_m_s"], 2)
            )

    print("\nSCORABLE DISTANCE DISTRIBUTION")

    scored = [

        e for e in encounters

        if e["review_status"] == "scorable"
    ]

    for threshold in [0.1, 0.5, 1, 5, 10, 50]:

        count = sum(

            e["miss_distance_km"] <= threshold

            for e in scored
        )

        print("Within", threshold, "km:", count)

    print("\nTOP 10 SCORABLE ENCOUNTERS")

    for i, e in enumerate(scored[:10], 1):

        print(

            i,

            "|", e["object_a_name"],

            "|", e["object_b_name"],

            "| Miss (m):",

            round(e["miss_distance_km"]*1000, 2),

            "| TCA (min):",

            round(e["tca_seconds"]/60, 2)
        )

    print("\nCoarse screening seconds:",
          round(screening_seconds, 2))

    print("Total execution seconds:",
          round(time.perf_counter()-started, 2))

    print("\nSaved analysis directory:")

    print(analysis_dir.resolve())

    print("\nDYNAMIC SCREENING COMPLETE")


if __name__ == "__main__":

    main()

