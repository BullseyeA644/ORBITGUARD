import json
import math
import time

import numpy as np

from pathlib import Path
from itertools import combinations
from hashlib import sha256

from astropy import units as u

from astropy.time import Time

from astropy.coordinates import (
    GCRS,
    TEME,
    CartesianRepresentation
)

from astropy.utils import iers
from scipy.optimize import minimize_scalar
from sgp4.api import SatrecArray

from app.services.research_maneuver_dataset import (
    _parse_omm_epoch,
    _build_satrec
)

from app.services.hierarchical_trajectory_bank import (
    Candidate,
    TrajectoryBank
)

from app.services.hierarchical_maneuver_search import (
    Alternative,
    solve
)

ANALYSIS = "analysis_20261201T102839_714096Z"

ROOT = Path("data/hierarchical_pilot") / ANALYSIS

SOURCE = (
    Path("data/extended_gp_cache/analyses")
    / ANALYSIS
)

OUTPUT = ROOT / "catalogue_pilot_v1.json"

STEP = 10.0
BROAD_RADIUS_KM = 150.0
REFINEMENT_MARGIN_KM = 5.0
BATCH_SIZE = 128


def load(path):

    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )


# ==========================================
# 1. COMMON COORDINATE FRAME
# ==========================================

def moving_positions(bank, candidate, seconds):

    seconds = np.atleast_1d(
        np.asarray(seconds, dtype=float)
    )

    trajectory = bank.get(candidate)

    positions = np.empty(
        (len(seconds), 3)
    )

    if trajectory.after is None:

        positions[:] = (
            trajectory.before.sol(seconds)[:3].T
        )

    else:

        before = seconds < trajectory.burn

        after = ~before

        if before.any():

            positions[before] = (
                trajectory.before.sol(
                    seconds[before]
                )[:3].T
            )

        if after.any():

            positions[after] = (
                trajectory.after.sol(
                    seconds[after]
                )[:3].T
            )

    obstime = (
        Time(bank.epoch) + seconds*u.s
    )

    gcrs = GCRS(

        CartesianRepresentation(
            positions.T*u.km
        ),

        obstime=obstime
    )

    teme = gcrs.transform_to(
        TEME(obstime=obstime)
    )

    result = (
        teme.cartesian.xyz.to_value(u.km).T
    )

    if not np.isfinite(result).all():

        raise ValueError(
            "Invalid transformed trajectory"
        )

    return result


# ==========================================
# 2. REFINE OUTSIDE-OBJECT ENCOUNTERS
# ==========================================

def refine_interval(
    bank,
    candidate,
    sat,
    left,
    right
):

    def distance(t):

        moving = moving_positions(
            bank, candidate, [t]
        )[0]

        instant = (
            Time(bank.epoch) + t*u.s
        ).utc

        error, position, velocity = sat.sgp4(
            float(instant.jd1),
            float(instant.jd2)
        )

        if error:

            raise ValueError(
                f"SGP4 refinement error {error}"
            )

        result = float(np.linalg.norm(
            moving - np.asarray(position)
        ))

        if not math.isfinite(result):

            raise ValueError(
                "Invalid refined distance"
            )

        return result

    optimum = minimize_scalar(

        distance,

        bounds=(left, right),

        method="bounded",

        options={"xatol": 0.01}
    )

    if not optimum.success:

        raise RuntimeError(
            "Distance refinement failed"
        )

    return min(

        [
            (distance(left), left),
            (distance(right), right),
            (float(optimum.fun), float(optimum.x))
        ],

        key=lambda x: x[0]
    )


# ==========================================
# 3. LOAD RETAINED ALTERNATIVES
# ==========================================

def main():

    started = time.perf_counter()

    if OUTPUT.exists():

        raise FileExistsError(OUTPUT)

    local = load(
        ROOT/"local_alternatives_v2.json"
    )

    previous = load(
        ROOT/"global_pilot_v1.json"
    )

    catalog_path = (
        SOURCE/"eligible_leo_catalog.json"
    )

    catalog = load(catalog_path)

    assert sha256(
        catalog_path.read_bytes()
    ).hexdigest() == local["catalog_sha256"]

    assert (
        catalog["analysis_epoch_utc"]
        == local["analysis_epoch_utc"]
    )

    records = {

        int(r["norad_id"]): r

        for r in catalog["records"]
    }

    epoch = _parse_omm_epoch(
        catalog["analysis_epoch_utc"]
    )

    start, end = local["window_seconds"]

    bank = TrajectoryBank(
        records, epoch, end
    )

    target = float(local["target_km"])

    secondary = float(local["secondary_km"])

    domains = {}
    plans = {}
    required = {}
    planning_objects = set()
    unresolved = []

    for i, cluster in enumerate(
        local["clusters"], 1
    ):

        cid = f"cluster-{i}"

        if not cluster["alternatives"]:

            unresolved.append(cid)

            continue

        members = set(cluster["members"])

        assert not (
            planning_objects & members
        )

        planning_objects.update(members)

        domains[cid] = []

        required[cid] = {

            tuple(sorted(p))

            for p in cluster["required_pairs"]
        }

        for plan in cluster["alternatives"]:

            name = plan["alternative_id"]

            choices = tuple(
                Candidate(**c)
                for c in plan["maneuvers"]
            )

            assert {
                c.norad_id for c in choices
            } == members

            cost = sum(
                c.dv_mm_s for c in choices
            )

            domains[cid].append(
                Alternative(name, cost)
            )

            plans[(cid, name)] = choices

    candidates = sorted({

        c

        for choices in plans.values()

        for c in choices

        if c.dv_mm_s > 0
    })

    outside = sorted(
        set(records) - planning_objects
    )

    assert candidates
    assert outside

    print("\n=== INCREMENTAL SCREENING INPUT ===")

    print("Catalogue objects:", len(records))

    print(
        "Planning objects:",
        len(planning_objects)
    )

    print("Fixed outside objects:", len(outside))

    print(
        "Unique maneuver trajectories:",
        len(candidates)
    )

    # Include every burn boundary in the grid.

    times = np.unique(np.concatenate([

        np.arange(start, end, STEP),

        [end],

        [
            c.burn_s

            for c in candidates

            if start < c.burn_s < end
        ]
    ]))

    instants = (
        Time(epoch) + times*u.s
    ).utc

    jd = np.ascontiguousarray(
        instants.jd1
    )

    fr = np.ascontiguousarray(
        instants.jd2
    )

    screening = {

        c: {
            "conflicts": {},
            "invalid_objects": set(),
            "refinement_errors": [],
            "broad_pairs": 0,
            "refined_pairs": 0,
            "refined_intervals": 0,
            "closest_refined": None
        }

        for c in candidates
    }

    sats = []
    valid_ids = []
    invalid_builds = []

    for norad in outside:

        try:

            sat = _build_satrec(
                records[norad]["raw_omm"]
            )[2]

            sats.append(sat)
            valid_ids.append(norad)

        except Exception as exc:

            invalid_builds.append(
                (norad, str(exc))
            )

    assert sats

    with iers.conf.set_temp(
        "auto_download", True
    ):

        moving = {

            c: moving_positions(
                bank, c, times
            )

            for c in candidates
        }

        # ======================================
        # 4. ONE SHARED OUTSIDE-OBJECT PASS
        # ======================================

        for offset in range(
            0, len(sats), BATCH_SIZE
        ):

            block = sats[
                offset:offset+BATCH_SIZE
            ]

            ids = valid_ids[
                offset:offset+BATCH_SIZE
            ]

            errors, positions, velocities = (
                SatrecArray(block).sgp4(jd, fr)
            )

            valid = (

                (errors == 0).all(axis=1)

                & np.isfinite(
                    positions
                ).all(axis=(1, 2))
            )

            bad_ids = {

                ids[i]

                for i in np.flatnonzero(~valid)
            }

            good_indices = np.flatnonzero(valid)

            for c in candidates:

                summary = screening[c]

                summary["invalid_objects"].update(
                    bad_ids
                )

                if not len(good_indices):

                    continue

                relative = (

                    positions[good_indices]

                    - moving[c][None, :, :]
                )

                distance_sq = np.einsum(

                    "ijk,ijk->ij",

                    relative,

                    relative
                )

                # Broad sample-distance filter.

                nearby = np.flatnonzero(

                    distance_sq.min(axis=1)

                    <= BROAD_RADIUS_KM**2
                )

                summary["broad_pairs"] += (
                    len(nearby)
                )

                for k in nearby:

                    index = int(
                        good_indices[k]
                    )

                    norad = ids[index]

                    r = relative[k]

                    # Closest point on each
                    # interpolated relative segment.

                    r0 = r[:-1]

                    change = r[1:] - r0

                    numerator = -np.einsum(
                        "ij,ij->i", r0, change
                    )

                    denominator = np.einsum(
                        "ij,ij->i", change, change
                    )

                    fraction = np.divide(

                        numerator,

                        denominator,

                        out=np.zeros_like(numerator),

                        where=denominator > 0
                    )

                    fraction = np.clip(
                        fraction, 0, 1
                    )

                    closest = (

                        r0

                        + fraction[:, None]*change
                    )

                    segment_distance = (
                        np.linalg.norm(
                            closest, axis=1
                        )
                    )

                    relevant = np.flatnonzero(

                        segment_distance

                        <= secondary
                        + REFINEMENT_MARGIN_KM
                    )

                    if not len(relevant):

                        continue

                    summary["refined_pairs"] += 1

                    best = (float("inf"), None)

                    for j in relevant:

                        try:

                            result = refine_interval(

                                bank,

                                c,

                                block[index],

                                float(times[j]),

                                float(times[j+1])
                            )

                            summary[
                                "refined_intervals"
                            ] += 1

                            if result[0] < best[0]:

                                best = result

                        except Exception as exc:

                            summary[
                                "refinement_errors"
                            ].append({

                                "norad_id": norad,

                                "error": str(exc)
                            })

                    if best[1] is None:

                        continue

                    event = {

                        "outside_norad_id": norad,

                        "distance_km": best[0],

                        "tca_seconds": best[1]
                    }

                    closest_event = (
                        summary["closest_refined"]
                    )

                    if (

                        closest_event is None

                        or best[0] <
                        closest_event["distance_km"]
                    ):

                        summary["closest_refined"] = (
                            event
                        )

                    if best[0] <= secondary:

                        summary["conflicts"][norad] = (
                            event
                        )

            completed = min(
                offset+BATCH_SIZE, len(sats)
            )

            if (
                completed % 2048 == 0
                or completed == len(sats)
            ):

                print(

                    "Outside objects processed:",

                    completed,

                    "/", len(sats),

                    flush=True
                )

        # ======================================
        # 5. FILTER ALTERNATIVES
        # ======================================

        candidate_status = {}

        print("\n=== OUTSIDE SCREENING RESULTS ===")

        for c, summary in screening.items():

            if summary["conflicts"]:

                status = False

            elif (

                invalid_builds

                or summary["invalid_objects"]

                or summary["refinement_errors"]
            ):

                status = None

            else:

                status = True

            candidate_status[c] = status

            print(

                c.norad_id,

                c.direction,

                c.delta_v_m_s,

                c.burn_s,

                "| Outside conflicts:",
                len(summary["conflicts"]),

                "| Invalid:",
                len(summary["invalid_objects"]),

                "| Refinement errors:",
                len(summary["refinement_errors"]),

                "| Status:",

                "NO_DETECTED_CONFLICT"
                if status is True
                else "CONFLICT"
                if status is False
                else "UNKNOWN"
            )

            for event in list(
                summary["conflicts"].values()
            )[:5]:

                print("  Conflict:", event)

        # ======================================
        # 6. GLOBAL OPTIMIZATION WITH
        #    OUTSIDE CONSTRAINTS INCLUDED
        # ======================================

        def evaluate(a, b, threshold, primary):

            try:

                result = bank.compare(
                    a, b,
                    start=start,
                    end=end
                )

                if primary:

                    return bool(

                        result["distance"] >= threshold

                        and not result["edge"]
                    )

                return bool(
                    result["distance"] > threshold
                )

            except Exception:

                return None

        def combine(checks):

            if any(x is False for x in checks):

                return False

            if any(x is None for x in checks):

                return None

            return True

        def fixed_ok(cid, alternative):

            choices = plans[
                (cid, alternative.name)
            ]

            checks = [

                candidate_status[c]

                for c in choices

                if c.dv_mm_s
            ]

            if any(x is False for x in checks):

                return False

            for a, b in combinations(
                choices, 2
            ):

                primary = tuple(sorted((

                    a.norad_id,

                    b.norad_id

                ))) in required[cid]

                checks.append(evaluate(

                    a, b,

                    target if primary else secondary,

                    primary
                ))

            return combine(checks)

        def pair_ok(c1, a1, c2, a2):

            checks = []

            for a in plans[(c1, a1.name)]:

                for b in plans[(c2, a2.name)]:

                    if not a.dv_mm_s and not b.dv_mm_s:

                        continue

                    check = evaluate(
                        a, b, secondary, False
                    )

                    if check is False:

                        return False

                    checks.append(check)

            return combine(checks)

        result = solve(

            domains,

            fixed_ok,

            pair_ok,

            max_nodes=20000,

            max_seconds=60
        )

    # ======================================
    # 7. SAVE RESULTS
    # ======================================

    print("\n=== UPDATED GLOBAL OPTIMIZATION ===")

    print(json.dumps(result, indent=2))

    serialized = []

    for c, summary in screening.items():

        serialized.append({

            "candidate": {

                "norad_id": c.norad_id,

                "direction": c.direction,

                "dv_mm_s": c.dv_mm_s,

                "burn_s": c.burn_s
            },

            "outside_status":
                candidate_status[c],

            **summary,

            "invalid_objects": sorted(
                summary["invalid_objects"]
            ),

            "conflicts": list(
                summary["conflicts"].values()
            )
        })

    report = {

        "analysis_name": ANALYSIS,

        "catalog_sha256":
            local["catalog_sha256"],

        "window_seconds": [start, end],

        "outside_object_count": len(outside),

        "unique_maneuver_candidates":
            len(candidates),

        "previous_global_result":
            previous["result"],

        "result": result,

        "unresolved_clusters": unresolved,

        "outside_screening": serialized,

        "invalid_catalogue_records":
            invalid_builds,

        "screening_method": {

            "moving": "J2 GCRS converted to TEME",

            "outside": "SGP4 TEME",

            "step_seconds": STEP,

            "broad_radius_km":
                BROAD_RADIUS_KM,

            "refinement_margin_km":
                REFINEMENT_MARGIN_KM,

            "continuous_guarantee": False
        },

        "maneuver_authorized": False,

        "collision_probability": False
    }

    with OUTPUT.open(
        "x", encoding="utf-8"
    ) as file:

        json.dump(report, file, indent=2)

    print("\n=== FINAL SUMMARY ===")

    print("Outside objects screened:", len(outside))

    print("Invalid catalogue records:", len(invalid_builds))

    print(

        "Candidates with detected conflicts:",

        sum(
            s is False
            for s in candidate_status.values()
        )
    )

    print(

        "Candidates with no detected conflicts:",

        sum(
            s is True
            for s in candidate_status.values()
        )
    )

    print(

        "Candidates with unknown results:",

        sum(
            s is None
            for s in candidate_status.values()
        )
    )

    print("Selected:", result["selection"])

    print("Total delta-v:", result["total_delta_v_m_s"])

    print("Unresolved clusters:", unresolved)

    print("Saved:", OUTPUT.resolve())

    print(

        "Elapsed seconds:",

        round(time.perf_counter()-started, 2)
    )

    print("\nCATALOGUE SCREENING PILOT COMPLETE")


if __name__ == "__main__":

    main()

