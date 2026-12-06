
import sys
import json
import numpy as np

from pathlib import Path
from hashlib import sha256

from astropy import units as u
from astropy.time import Time
from astropy.utils import iers
from astropy.utils.data import cache_contents

from app.services.hierarchical_analysis_workflow import (
    CACHE, PILOT, safe_name
)

from app.services.research_maneuver_dataset import (
    _parse_omm_epoch
)

from app.services.hierarchical_trajectory_bank import (
    TrajectoryBank
)

from scripts.run_hierarchical_local_pilot_v2 import (
    build_clusters,
    optimize_cluster,
    REVIEW_KM,
    TARGET_KM,
    SECONDARY_KM,
    DURATION
)

from scripts import (
    run_hierarchical_catalogue_pilot as screen
)


def load(path):

    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )


def save(path, payload):

    with path.open(
        "x", encoding="utf-8"
    ) as file:

        json.dump(payload, file, indent=2)


def validated_iers(epoch, duration, folder):

    iers.conf.auto_download = False

    times = Time(epoch) + np.array(
        [-2, duration + 2]
    ) * u.s

    sources = [

        PILOT / "iers_data" / "finals2000A.all"
    ]

    sources.extend(

        Path(path)

        for url, path in cache_contents().items()

        if "finals2000a" in url.lower()
    )

    sources.append(
        Path(iers.IERS_A_FILE)
    )

    for source in dict.fromkeys(sources):

        if not source.is_file():
            continue

        try:

            table = iers.IERS_A.open(
                str(source)
            )

            dut1, su = table.ut1_utc(
                times, return_status=True
            )

            px, py, sp = table.pm_xy(
                times, return_status=True
            )

            if not all(
                np.isfinite(v.value).all()
                for v in [dut1, px, py]
            ):
                continue

            if (
                np.any(np.asarray(su) < 0)
                or np.any(np.asarray(sp) < 0)
            ):
                continue

            mjd = np.asarray(
                table["MJD"].value
            )

            for column, status in [

                ("UT1Flag", su),

                ("PolPMFlag", sp)
            ]:

                if np.any(
                    np.asarray(status)
                    == iers.FROM_IERS_A_PREDICTION
                ):

                    predicted = mjd[
                        np.asarray(table[column])
                        == "P"
                    ]

                    if (
                        not len(predicted)
                        or max(times.mjd)
                        - min(predicted) > 30
                    ):

                        raise ValueError(
                            "Stale IERS prediction"
                        )

            content = source.read_bytes()

            pinned = folder / "finals2000A.all"

            with pinned.open("xb") as file:

                file.write(content)

            print(
                "Validated IERS:",
                sha256(content).hexdigest()
            )

            return iers.IERS_A.open(
                str(pinned)
            )

        except Exception as exc:

            print(
                "IERS source rejected:",
                str(exc)
            )

    raise RuntimeError(
        "No suitable local IERS table. "
        "Refresh Earth orientation data first."
    )


def select_clusters(clusters):

    eligible = [

        c for c in clusters

        if all(

            e["pair_type"] == "active_active"

            for e in c["edges"].values()
        )
    ]

    def distance(cluster):

        return min(

            e["miss_distance_km"]

            for e in cluster["edges"].values()
        )

    selected = []

    for size in [2, 3]:

        options = [

            c for c in eligible

            if len(c["members"]) == size
        ]

        if options:

            selected.append(

                min(
                    options,
                    key=lambda c: (
                        distance(c),
                        c["members"]
                    )
                )
            )

    moderate = [

        c for c in eligible

        if len(c["members"]) == 2

        and c not in selected

        and 1.0 <= distance(c) <= 3.0
    ]

    moderate.sort(

        key=lambda c: (
            abs(distance(c)-2.5),
            c["members"]
        )
    )

    selected.extend(moderate[:2])

    return selected


def main(name, folder):

    name = safe_name(name)

    source = CACHE / "analyses" / name

    path = source / "eligible_leo_catalog.json"

    catalogue = load(path)

    encounters = load(
        source / "dynamic_encounters.json"
    )

    fingerprint = sha256(
        path.read_bytes()
    ).hexdigest()

    assert fingerprint == (
        encounters["source_catalog_sha256"]
    )

    assert catalogue["analysis_epoch_utc"] == (
        encounters["analysis_epoch_utc"]
    )

    records = {

        int(r["norad_id"]): r

        for r in catalogue["records"]
    }

    epoch = _parse_omm_epoch(
        catalogue["analysis_epoch_utc"]
    )

    table = validated_iers(
        epoch, DURATION, folder
    )

    clusters = build_clusters(
        encounters["encounters"]
    )

    selected = select_clusters(clusters)

    print("Discovered clusters:", len(clusters))
    print("Selected pilot clusters:", len(selected))

    bank = TrajectoryBank(
        records, epoch, DURATION
    )

    with iers.earth_orientation_table.set(table):

        results = [

            optimize_cluster(cluster, bank)

            for cluster in selected
        ]

        local = {

            "analysis_name": name,

            "analysis_epoch_utc":
                catalogue["analysis_epoch_utc"],

            "catalog_sha256": fingerprint,

            "window_seconds": [0, DURATION],

            "review_km": REVIEW_KM,

            "target_km": TARGET_KM,

            "secondary_km": SECONDARY_KM,

            "discovered_cluster_count": len(clusters),

            "clusters": results,

            "statistics": bank.stats,

            "hypothetical": True,

            "global_verification": "PENDING",

            "collision_probability": False
        }

        save(

            folder / "local_alternatives_v2.json",

            local
        )

        if not any(
            c["alternatives"] for c in results
        ):

            save(

                folder / "catalogue_pilot_v1.json",

                {

                    "analysis_name": name,

                    "catalog_sha256": fingerprint,

                    "outside_object_count": 0,

                    "outside_screening": [],

                    "screening_performed": False,

                    "unresolved_clusters": [

                        f"cluster-{i}"

                        for i in range(
                            1, len(results)+1
                        )
                    ],

                    "result": {

                        "status": "UNRESOLVED",

                        "stop_reason":
                            "NO_LOCAL_ALTERNATIVES",

                        "selection": {},

                        "total_delta_v_m_s": None,

                        "statistics": {}
                    },

                    "maneuver_authorized": False
                }
            )

            return

        # Reuse the tested catalogue engine in this
        # isolated worker process.

        screen.ANALYSIS = name

        screen.ROOT = folder

        screen.SOURCE = source

        screen.OUTPUT = (
            folder / "catalogue_pilot_v1.json"
        )

        # This workflow goes directly to outside
        # screening, without a separate small pilot.

        save(

            folder / "global_pilot_v1.json",

            {
                "result": {
                    "status": "NOT_RUN"
                }
            }
        )

        screen.main()


if __name__ == "__main__":

    main(
        sys.argv[1],
        Path(sys.argv[2]).resolve()
    )
