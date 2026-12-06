import json
import math

import numpy as np
import pandas as pd

from pathlib import Path
from datetime import timedelta
from functools import lru_cache
from collections import Counter
from hashlib import sha256

from sgp4.api import jday
from astropy.utils import iers

from app.services.research_maneuver_dataset import (
    _parse_omm_epoch,
    _build_satrec,
    omm_to_teme_state_vector
)

from scripts.generate_maneuver_dataset_v4 import (
    build_j2_trajectory,
    approach
)

ROOT = Path("data")

PILOT = (
    ROOT / "research_gp_snapshots/pilot_001"
)

CACHE = ROOT / "extended_gp_cache"

OUTPUT = ROOT / "ai_training"

THRESHOLD_KM = 5.0

SAMPLES_PER_BAND = 12

RNG = np.random.default_rng(42)


def load(path):

    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )


def make_context(catalog):

    epoch = _parse_omm_epoch(
        catalog["analysis_epoch_utc"]
    )

    records = {

        int(r["norad_id"]): r["raw_omm"]

        for r in catalog["records"]
    }

    @lru_cache(maxsize=None)
    def get_sat(norad):

        return _build_satrec(
            records[norad]
        )[2]

    return epoch, records, get_sat


def state_at(satellite, instant):

    jd, fr = jday(

        instant.year,
        instant.month,
        instant.day,
        instant.hour,
        instant.minute,

        instant.second
        + instant.microsecond / 1e6
    )

    error, position, velocity = (
        satellite.sgp4(jd, fr)
    )

    if error != 0:

        raise ValueError(
            f"SGP4 error: {error}"
        )

    return (
        np.asarray(position),
        np.asarray(velocity)
    )


# ==========================================
# FEATURES AVAILABLE BEFORE J2 VERIFICATION
# ==========================================

def features(context, encounter):

    epoch, records, get_sat = context

    a = int(encounter["object_a"])
    b = int(encounter["object_b"])

    tca = float(encounter["tca_seconds"])

    instant = epoch + timedelta(
        seconds=tca
    )

    pa, va = state_at(
        get_sat(a), instant
    )

    pb, vb = state_at(
        get_sat(b), instant
    )

    ra = records[a]
    rb = records[b]

    age_a = abs(

        (
            epoch - _parse_omm_epoch(
                ra["EPOCH"]
            )
        ).total_seconds()

    ) / 3600

    age_b = abs(

        (
            epoch - _parse_omm_epoch(
                rb["EPOCH"]
            )
        ).total_seconds()

    ) / 3600

    return {

        "object_a_norad_id": a,

        "object_b_norad_id": b,

        "analysis_epoch_utc":
            epoch.isoformat(),

        "feature_sgp4_miss_km":
            float(encounter["miss_distance_km"]),

        "feature_tca_minutes":
            tca / 60,

        "feature_relative_speed_km_s":
            float(np.linalg.norm(va-vb)),

        "feature_mean_orbit_radius_km":
            float(
                (
                    np.linalg.norm(pa)
                    + np.linalg.norm(pb)
                ) / 2
            ),

        "feature_max_element_age_hours":
            max(age_a, age_b),

        "feature_element_age_difference_hours":
            abs(age_a-age_b),

        "feature_inclination_difference_deg":
            abs(
                float(ra["INCLINATION"])
                - float(rb["INCLINATION"])
            ),

        "feature_mean_motion_difference":
            abs(
                float(ra["MEAN_MOTION"])
                - float(rb["MEAN_MOTION"])
            ),

        "feature_max_eccentricity":
            max(
                float(ra["ECCENTRICITY"]),
                float(rb["ECCENTRICITY"])
            )
    }


def add_label(row, miss, edge):

    return {

        **row,

        "label_j2_miss_km":
            float(miss),

        "label_window_edge":
            bool(edge),

        "label_review_within_5km":

            None if edge else int(
                miss <= THRESHOLD_KM
            ),

        "label_review_within_1km":

            None if edge else int(
                miss <= 1.0
            )
    }


def as_bool(value):

    if isinstance(value, str):

        return value.lower() in (
            "true", "1"
        )

    return bool(value)


def summarize(name, rows):

    frame = pd.DataFrame(rows)

    valid = frame[
        ~frame["label_window_edge"]
    ]

    print("\n", name)

    print("Total rows:", len(frame))

    print("Usable labelled rows:", len(valid))

    print(
        "J2 within 5 km:",
        int(valid["label_review_within_5km"].sum())
    )

    print(
        "J2 within 1 km:",
        int(valid["label_review_within_1km"].sum())
    )

    sgp4_review = (
        valid["feature_sgp4_miss_km"] <= 5
    ).astype(int)

    print(

        "SGP4/J2 threshold disagreements:",

        int(
            (
                sgp4_review
                != valid["label_review_within_5km"]
            ).sum()
        )
    )

    return frame


def main():

    # ======================================
    # 1. LOAD EXISTING V4 TRAINING LABELS
    # ======================================

    pilot_catalog = load(
        PILOT / "eligible_leo_catalog.json"
    )

    pilot_context = make_context(
        pilot_catalog
    )

    family_data = load(
        PILOT / "v4_encounter_families.json"
    )

    if isinstance(family_data, list):

        families = family_data

    else:

        families = family_data.get("families")

    assert isinstance(families, list)

    assert len(families) == 300

    family_map = {

        str(f["scenario_id"]): f

        for f in families
    }

    v4_path = (
        PILOT / "maneuver_training_v4_pairs.csv.gz"
    )

    data = pd.read_csv(

        v4_path,

        usecols=[

            "group_id",
            "object_a_norad_id",
            "other_norad_id",
            "feature_is_primary",
            "feature_delta_v_m_s",
            "label_pair_miss_after_km",
            "label_pair_window_edge_after"
        ]
    )

    baseline = data[

        (data["feature_is_primary"] == 1)

        & (data["feature_delta_v_m_s"] == 0)

    ]

    assert len(baseline) == 300

    assert baseline["group_id"].is_unique

    print("\n=== MODEL 1 TRAINING DATA ===")

    train_rows = []

    for _, r in baseline.iterrows():

        family = family_map[
            str(r["group_id"])
        ]

        encounter = family[
            "primary_encounter"
        ]

        assert int(encounter["object_a"]) == (
            int(r["object_a_norad_id"])
        )

        assert int(encounter["object_b"]) == (
            int(r["other_norad_id"])
        )

        row = features(
            pilot_context,
            encounter
        )

        row["group_id"] = str(
            r["group_id"]
        )

        row["pair_type"] = "active_debris"

        row["dataset_split"] = "development"

        train_rows.append(

            add_label(

                row,

                r["label_pair_miss_after_km"],

                as_bool(
                    r["label_pair_window_edge_after"]
                )
            )
        )

    train = summarize(
        "DEVELOPMENT DATA",
        train_rows
    )

    # ======================================
    # 2. LOAD DIFFERENT ORBITAL SNAPSHOT
    # ======================================

    pointer = load(
        CACHE / "latest_analysis.json"
    )

    name = pointer["analysis_name"]

    assert Path(name).name == name

    folder = CACHE / "analyses" / name

    catalog_path = (
        folder / "eligible_leo_catalog.json"
    )

    catalog = load(catalog_path)

    discovery = load(
        folder / "dynamic_encounters.json"
    )

    assert sha256(
        catalog_path.read_bytes()
    ).hexdigest() == discovery[
        "source_catalog_sha256"
    ]

    assert (
        catalog["analysis_epoch_utc"]
        == discovery["analysis_epoch_utc"]
    )

    def source_signature(c):

        return {

            group: meta["sha256"]

            for group, meta in c["sources"].items()
        }

    assert source_signature(catalog) != (
        source_signature(pilot_catalog)
    )

    context = make_context(catalog)

    epoch, records, _ = context

    assert epoch > pilot_context[0]

    # ======================================
    # 3. SMALL STRATIFIED EVALUATION SAMPLE
    # ======================================

    bands = [

        (0, 1),

        (1, 3),

        (3, 5),

        (5, 7),

        (7, 10),

        (10, 50.00001)
    ]

    train_ids = (

        set(train["object_a_norad_id"])

        | set(train["object_b_norad_id"])
    )

    pools = {}

    for e in discovery["encounters"]:

        if e["review_status"] != "scorable":

            continue

        if (

            int(e["object_a"]) in train_ids

            or int(e["object_b"]) in train_ids

        ):

            continue

        pair_type = e.get(
            "pair_type", "active_debris"
        )

        miss = e["miss_distance_km"]

        for i, (low, high) in enumerate(bands):

            if low <= miss < high:

                pools.setdefault(
                    (pair_type, i), []
                ).append(e)

                break

    selected = []

    for pair_type in [

        "active_debris",

        "active_active"
    ]:

        for i in range(len(bands)):

            pool = pools.get(
                (pair_type, i), []
            )

            count = min(
                SAMPLES_PER_BAND, len(pool)
            )

            indices = RNG.choice(

                len(pool),

                size=count,

                replace=False
            )

            selected.extend(

                pool[int(j)]

                for j in indices
            )

    print("\n=== MODEL 1 EVALUATION SAMPLE ===")

    print(
        "Sampled pairs:", len(selected)
    )

    print(
        "Pair types:", dict(Counter(
            e.get("pair_type", "active_debris")
            for e in selected
        ))
    )

    # ======================================
    # 4. CALCULATE INDEPENDENT J2 BASELINES
    # ======================================

    test_rows = []

    failures = []

    with iers.conf.set_temp(
        "auto_download", True
    ):

        for i, encounter in enumerate(
            selected, 1
        ):

            try:

                row = features(
                    context, encounter
                )

                a = row["object_a_norad_id"]

                b = row["object_b_norad_id"]

                tca = float(
                    encounter["tca_seconds"]
                )

                start = max(

                    0,

                    math.floor(
                        (tca-3600)/10
                    )*10
                )

                end = min(

                    10800,

                    math.ceil(
                        (tca+900)/10
                    )*10
                )

                duration = end-start

                local_epoch = (
                    epoch + timedelta(
                        seconds=start
                    )
                )

                solution_a = (
                    omm_to_teme_state_vector(
                        records[a],
                        local_epoch
                    )
                )

                solution_b = (
                    omm_to_teme_state_vector(
                        records[b],
                        local_epoch
                    )
                )

                trajectory_a = (
                    build_j2_trajectory(
                        solution_a,
                        duration,
                        max_step=60.0
                    )
                )

                trajectory_b = (
                    build_j2_trajectory(
                        solution_b,
                        duration,
                        max_step=60.0
                    )
                )

                result = approach(

                    trajectory_a, 0,

                    trajectory_b,

                    0, duration
                )

                row["group_id"] = (
                    f"evaluation-{a}-{b}"
                )

                row["pair_type"] = encounter.get(
                    "pair_type", "active_debris"
                )

                row["dataset_split"] = "evaluation"

                test_rows.append(

                    add_label(

                        row,

                        result["distance"],

                        result["edge"]
                    )
                )

            except Exception as exc:

                failures.append({

                    "object_a":
                        encounter["object_a"],

                    "object_b":
                        encounter["object_b"],

                    "error": str(exc)
                })

            if i % 10 == 0:

                print(

                    "Evaluated:", i,

                    "/", len(selected),

                    flush=True
                )

    assert test_rows

    test = summarize(

        "HELD-OUT SNAPSHOT EVALUATION",

        test_rows
    )

    print("Evaluation failures:", len(failures))

    assert not (

        train_ids

        & (
            set(test["object_a_norad_id"])

            | set(test["object_b_norad_id"])
        )
    )

    print("Shared training/test objects: 0")

    # ======================================
    # 5. EXPORT MODEL 1 DATASETS
    # ======================================

    OUTPUT.mkdir(
        parents=True,
        exist_ok=True
    )

    train_path = (
        OUTPUT / "encounter_ai_development.csv"
    )

    test_path = (
        OUTPUT / "encounter_ai_evaluation.csv"
    )

    manifest_path = (
        OUTPUT / "encounter_ai_manifest.json"
    )

    for path in [
        train_path, test_path, manifest_path
    ]:

        if path.exists():

            raise FileExistsError(path)

    train.to_csv(
        train_path,
        index=False,
        mode="x"
    )

    test.to_csv(
        test_path,
        index=False,
        mode="x"
    )

    manifest = {

        "target":
            "j2_geometric_review_threshold",

        "review_threshold_km": 5,

        "collision_probability": False,

        "training_epoch":
            pilot_catalog["analysis_epoch_utc"],

        "evaluation_epoch":
            catalog["analysis_epoch_utc"],

        "evaluation_sampling":
            "stratified_by_sgp4_distance_and_pair_type",

        "evaluation_failures": failures,

        "development_rows": len(train),

        "evaluation_rows": len(test),

        "maneuver_training_dataset":
            str(v4_path),

        "maneuver_training_rows":
            len(data)
    }

    with manifest_path.open(
        "x", encoding="utf-8"
    ) as file:

        json.dump(
            manifest, file, indent=2
        )

    print("\n=== FILES FOR GOOGLE COLAB ===")

    print(train_path.resolve())

    print(test_path.resolve())

    print(v4_path.resolve())

    print("\nAI DATASET PREPARATION COMPLETE")


if __name__ == "__main__":

    main()

