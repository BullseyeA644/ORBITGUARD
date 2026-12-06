import json
import math
import random
import time

import pandas as pd

from pathlib import Path
from hashlib import sha256
from collections import Counter, defaultdict
from astropy.utils import iers

import scripts.generate_maneuver_dataset_v4 as gen

from scripts.prepare_ai_encounter_dataset import (
    make_context,
    features,
    add_label
)

ROOT = Path("data/extended_gp_cache")

rng = random.Random(42)

# Configuration: small targeted experiment

BANDS = [
    (0, 1),
    (1, 3),
    (3, 4.8),
    (4.8, 5),
    (5, 5.2),
    (5.2, 7)
]

SAMPLES_PER_BAND = 24

MANEUVER_COUNTS = [12, 12, 6, 6, 0, 0]

MAX_NEIGHBORS = 12

DVS = [0.1, 0.25, 0.5, 1.0, 2.0]

LEADS = [20, 60]

NO_BURN = [
    ("none", 0.0, 0, "No burn")
]

MANEUVER_SPECS = NO_BURN + [

    (
        direction,
        dv,
        lead,
        f"{direction}_{dv}_{lead}"
    )

    for direction in gen.DIRECTIONS
    for dv in DVS
    for lead in LEADS
]


def load(path):

    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )


def pair_key(a, b):

    return tuple(sorted((int(a), int(b))))


def main():

    started = time.perf_counter()

    pointer = load(
        ROOT / "latest_analysis.json"
    )

    name = pointer["analysis_name"]

    assert Path(name).name == name

    folder = ROOT / "analyses" / name

    catalog_path = (
        folder / "eligible_leo_catalog.json"
    )

    catalog = load(catalog_path)

    discovery = load(
        folder / "dynamic_encounters.json"
    )

    catalog_hash = sha256(
        catalog_path.read_bytes()
    ).hexdigest()

    assert catalog_hash == (
        discovery["source_catalog_sha256"]
    )

    assert (
        catalog["analysis_epoch_utc"]
        == discovery["analysis_epoch_utc"]
    )

    context = make_context(catalog)

    epoch = context[0]

    records = {

        int(r["norad_id"]): r

        for r in catalog["records"]
    }

    # Avoid reusing previously evaluated pairs.

    previous = pd.read_csv(
        "data/ai_training/encounter_ai_evaluation.csv"
    )

    previous_pairs = {

        pair_key(a, b)

        for a, b in zip(
            previous["object_a_norad_id"],
            previous["object_b_norad_id"]
        )
    }

    # ======================================
    # 1. STRATIFIED CHALLENGING ENCOUNTERS
    # ======================================

    pools = defaultdict(list)

    for encounter in discovery["encounters"]:

        if encounter["review_status"] != "scorable":

            continue

        if pair_key(
            encounter["object_a"],
            encounter["object_b"]
        ) in previous_pairs:

            continue

        distance = float(
            encounter["miss_distance_km"]
        )

        for index, (low, high) in enumerate(BANDS):

            if low <= distance < high:

                pools[index].append(encounter)

                break

    used_objects = set()

    selected = []

    for index, band in enumerate(BANDS):

        pool = pools[index]

        rng.shuffle(pool)

        # Improve representation of rarer
        # active-debris encounters.

        debris = [
            e for e in pool
            if e.get("pair_type") == "active_debris"
        ]

        priority = debris[:8] + pool

        chosen = []

        for encounter in priority:

            a = int(encounter["object_a"])
            b = int(encounter["object_b"])

            if a in used_objects or b in used_objects:

                continue

            chosen.append(encounter)

            used_objects.update([a, b])

            if len(chosen) >= SAMPLES_PER_BAND:

                break

        assert chosen, f"No samples for {band}"

        rng.shuffle(chosen)

        maneuver_count = min(
            MANEUVER_COUNTS[index],
            len(chosen)
        )

        for j, encounter in enumerate(chosen):

            # Predetermine the holdout before
            # generating any reference labels.

            split = (
                "evaluation"
                if j % 3 == 0
                else "development"
            )

            selected.append({

                "encounter": encounter,

                "band": band,

                "dataset_split": split,

                "maneuver": j < maneuver_count
            })

        print(

            "Band:", band,

            "| Selected:", len(chosen),

            "| Maneuver families:", maneuver_count
        )

    # ======================================
    # 2. BUILD SECONDARY NEIGHBOR INDEX
    # ======================================

    maneuver_ids = {

        int(item["encounter"]["object_a"])

        for item in selected

        if item["maneuver"]
    }

    neighbor_index = defaultdict(list)

    for encounter in discovery["encounters"]:

        a = int(encounter["object_a"])
        b = int(encounter["object_b"])

        if a in maneuver_ids:

            neighbor_index[a].append(
                (b, encounter)
            )

        if b in maneuver_ids:

            neighbor_index[b].append(
                (a, encounter)
            )

    families = []

    for index, item in enumerate(selected, 1):

        encounter = item["encounter"]

        a = int(encounter["object_a"])
        b = int(encounter["object_b"])

        tca = float(encounter["tca_seconds"])

        start = max(
            0,
            math.floor((tca-3600)/10)*10
        )

        end = min(
            10800,
            math.ceil((tca+900)/10)*10
        )

        nearest = {}

        if item["maneuver"]:

            for other, e in neighbor_index[a]:

                if other in (a, b):

                    continue

                if not (
                    start <= e["tca_seconds"] <= end
                ):

                    continue

                distance = float(
                    e["miss_distance_km"]
                )

                nearest[other] = min(

                    nearest.get(other, math.inf),

                    distance
                )

        ordered = sorted(
            nearest,
            key=lambda n: (nearest[n], n)
        )

        family = {

            "scenario_id": f"targeted-{index:04d}",

            "primary_encounter": encounter,

            "secondary_objects": [

                {"norad_id": n}

                for n in ordered[:MAX_NEIGHBORS]
            ],

            "window_start_seconds": start,

            "window_end_seconds": end,

            "screening_truncated":
                len(ordered) > MAX_NEIGHBORS,

            "dataset_split":
                item["dataset_split"],

            "maneuver":
                item["maneuver"]
        }

        families.append(family)

    print("\n=== TARGETED CONFIGURATION ===")

    print("Assessment families:", len(families))

    print(
        "Maneuver families:",
        sum(f["maneuver"] for f in families)
    )

    print(
        "Candidates per maneuver family:",
        len(MANEUVER_SPECS)
    )

    print(
        "Primary objects are disjoint across families."
    )

    # ======================================
    # 3. OUTPUTS AND RESUMABLE CHECKPOINTS
    # ======================================

    output = (

        Path("data/ai_training")

        / f"targeted_{name}"
    )

    checkpoints = output / "checkpoints"

    checkpoints.mkdir(
        parents=True, exist_ok=True
    )

    signature = sha256(

        catalog_path.read_bytes()

        + (
            folder / "dynamic_encounters.json"
        ).read_bytes()

        + Path(__file__).read_bytes()

        + Path(gen.__file__).read_bytes()

        + json.dumps(
            families, sort_keys=True
        ).encode()

    ).hexdigest()

    manifest_path = output / "manifest.json"

    if manifest_path.exists():

        assert (
            load(manifest_path)["signature"]
            == signature
        ), "Checkpoint configuration mismatch"

    else:

        manifest = {

            "signature": signature,

            "analysis_name": name,

            "analysis_epoch_utc":
                catalog["analysis_epoch_utc"],

            "families": families,

            "candidate_specs": MANEUVER_SPECS,

            "collision_probability": False,

            "coverage":
                "Selected catalogue and retained neighbors only",

            "evaluation":
                "Held-out primary objects from same snapshot"
        }

        with manifest_path.open(
            "x", encoding="utf-8"
        ) as f:

            json.dump(manifest, f, indent=2)

    # ======================================
    # 4. GENERATE J2 REFERENCE LABELS
    # ======================================

    assessment_rows = []

    maneuver_frames = []

    with iers.conf.set_temp(
        "auto_download", True
    ):

        for i, family in enumerate(families, 1):

            fid = family["scenario_id"]

            checkpoint = checkpoints / f"{fid}.csv"

            gen.SPECS = (

                MANEUVER_SPECS

                if family["maneuver"]

                else NO_BURN
            )

            expected = len(gen.SPECS) * (

                1 + len(family["secondary_objects"])
            )

            if checkpoint.exists():

                frame = pd.read_csv(checkpoint)

            else:

                rows = gen.generate_family(
                    family, records, epoch
                )

                frame = pd.DataFrame(rows)

                assert len(frame) == expected

                temporary = checkpoint.with_suffix(
                    ".tmp"
                )

                frame.to_csv(
                    temporary, index=False
                )

                temporary.replace(checkpoint)

            assert len(frame) == expected

            baseline = frame[

                (frame["feature_is_primary"] == 1)

                & (frame["feature_delta_v_m_s"] == 0)
            ]

            assert len(baseline) == 1

            baseline = baseline.iloc[0]

            row = features(

                context,

                family["primary_encounter"]
            )

            row.update({

                "group_id": fid,

                "pair_type":
                    family["primary_encounter"].get(
                        "pair_type", "active_debris"
                    ),

                "dataset_split":
                    family["dataset_split"]
            })

            assessment_rows.append(

                add_label(

                    row,

                    baseline["label_pair_miss_after_km"],

                    bool(
                        baseline["label_pair_window_edge_after"]
                    )
                )
            )

            if family["maneuver"]:

                frame["dataset_split"] = (
                    family["dataset_split"]
                )

                maneuver_frames.append(frame)

            print(

                f"{i}/{len(families)}",

                fid,

                "| Candidates:", len(gen.SPECS),

                "| Rows:", len(frame),

                "| Split:", family["dataset_split"],

                flush=True
            )

    # ======================================
    # 5. EXPORT BOTH TRAINING DATASETS
    # ======================================

    risk = pd.DataFrame(assessment_rows)

    maneuver = pd.concat(
        maneuver_frames, ignore_index=True
    )

    for data, filename in [

        (risk, "targeted_encounter_ai.csv"),

        (maneuver, "targeted_maneuver_ai.csv.gz")

    ]:

        destination = output / filename

        temp = output / (filename + ".tmp")

        data.to_csv(

            temp,

            index=False,

            compression=(
                "gzip"
                if filename.endswith(".gz")
                else None
            )
        )

        temp.replace(destination)

    print("\n=== ENCOUNTER MODEL DATA ===")

    for split, frame in risk.groupby(
        "dataset_split"
    ):

        valid = frame[
            ~frame["label_window_edge"]
        ]

        disagreements = (

            (valid["feature_sgp4_miss_km"] <= 5)
            .astype(int)

            != valid["label_review_within_5km"]

        ).sum()

        print(

            split,

            "| Rows:", len(valid),

            "| Positive:",
            valid["label_review_within_5km"].sum(),

            "| SGP4/J2 disagreements:",
            disagreements
        )

    print("\n=== MANEUVER MODEL DATA ===")

    print("Pair rows:", len(maneuver))

    primary = maneuver[
        maneuver["feature_is_primary"] == 1
    ]

    print("Candidates:", len(primary))

    baseline = primary[
        primary["feature_delta_v_m_s"] == 0
    ]

    for split, frame in baseline.groupby(
        "dataset_split"
    ):

        close = frame[

            (frame["label_pair_miss_after_km"] < 5)

            & (frame["label_pair_window_edge_after"] == 0)
        ]

        print(

            split,

            "| Families:", len(frame),

            "| J2 close families:", len(close)
        )

    print("\n=== GOOGLE COLAB FILES ===")

    print(
        (output / "targeted_encounter_ai.csv").resolve()
    )

    print(
        (output / "targeted_maneuver_ai.csv.gz").resolve()
    )

    print(
        "Elapsed seconds:",
        round(time.perf_counter()-started, 2)
    )

    print("\nTARGETED DATASET COMPLETE")


if __name__ == "__main__":

    main()

