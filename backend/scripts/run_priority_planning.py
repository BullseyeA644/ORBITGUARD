import sys
import json
import math
import time
import numpy as np

from pathlib import Path
from datetime import timedelta
from hashlib import sha256

from sgp4.api import SatrecArray, jday
from astropy.utils import iers

from app.services.research_maneuver_dataset import (
    _parse_omm_epoch,
    _build_satrec,
    omm_to_teme_state_vector
)

from scripts.generate_maneuver_dataset_v4 import (
    SPECS,
    build_j2_trajectory,
    make_state_solution,
    apply_impulsive_maneuver,
    approach,
    combined_minimum,
    rtn_basis,
    impulse_rtn,
    cw_displacement,
    cw_grid,
    cw_pair_minimum
)

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path("data/research_gp_snapshots/pilot_001")

OUTPUT = ROOT / "extended_priority_plans.json"

THRESHOLDS = [0.1, 0.5, 1.0, 5.0, 10.0]

MAX_NEIGHBORS = 12

assert len(SPECS) == 289

# ==========================================
# 1. LOAD THE HISTORICAL PRIORITY QUEUE
# ==========================================

if OUTPUT.exists():

    raise SystemExit(
        "Planning report already exists. No overwrite."
    )

catalog_raw = (
    ROOT / "eligible_leo_catalog.json"
).read_bytes()

catalog = json.loads(catalog_raw)

report = json.loads(
    (ROOT / "extended_satellite_priorities.json")
    .read_text(encoding="utf-8")
)

assert sha256(catalog_raw).hexdigest() == (
    report["catalog_sha256"]
)

epoch = _parse_omm_epoch(
    catalog["analysis_epoch_utc"]
)

assert epoch == _parse_omm_epoch(
    report["analysis_epoch_utc"]
)

records = {}
satellites = []

end_epoch = epoch + timedelta(hours=3)

for record in catalog["records"]:

    norad, element_epoch, satellite = (
        _build_satrec(record["raw_omm"])
    )

    age = max(
        abs((epoch-element_epoch).total_seconds()),
        abs((end_epoch-element_epoch).total_seconds())
    ) / 3600

    if age <= 48:

        records[int(norad)] = record
        satellites.append(satellite)

ids = np.array(list(records))

index_map = {
    int(n): i for i, n in enumerate(ids)
}

sat_array = SatrecArray(satellites)

jd, fr = jday(
    epoch.year,
    epoch.month,
    epoch.day,
    epoch.hour,
    epoch.minute,
    epoch.second + epoch.microsecond/1e6
)

# ==========================================
# 2. DISCOVER SECONDARY NEIGHBORS
# ==========================================

def discover_neighbors(a, b, start, end):

    ai = index_map[a]

    times = np.arange(
        start, end+10, 10.0
    )

    minima = np.full(len(ids), np.inf)

    invalid_samples = 0

    for offset in range(0, len(times), 24):

        batch = times[offset:offset+24]

        fraction = fr + batch/86400

        errors, p, v = sat_array.sgp4(
            jd + np.floor(fraction),
            fraction - np.floor(fraction)
        )

        valid = (
            (errors == 0)
            & np.isfinite(p).all(axis=2)
            & np.isfinite(v).all(axis=2)
        )

        assert valid[ai].all()

        invalid_samples += int(
            (~valid).sum()
        )

        r = p-p[ai:ai+1]

        rv = v-v[ai:ai+1]

        denominator = np.sum(rv**2, axis=2)

        dt = np.divide(
            -np.sum(r*rv, axis=2),
            denominator,
            out=np.zeros_like(denominator),
            where=denominator > 1e-15
        )

        dt = np.clip(
            dt,
            np.maximum(-5, start-batch),
            np.minimum(5, end-batch)
        )

        distance = np.linalg.norm(
            r+rv*dt[:, :, None],
            axis=2
        )

        distance[~valid] = np.inf

        minima = np.minimum(
            minima,
            distance.min(axis=1)
        )

    candidates = [

        (int(n), float(d))

        for n, d in zip(ids, minima)

        if n not in (a, b) and d <= 51
    ]

    candidates.sort(
        key=lambda item: item[1]
    )

    retained = candidates[:MAX_NEIGHBORS]

    return (
        [n for n, _ in retained],
        len(candidates),
        invalid_samples
    )


# ==========================================
# 3. PLAN ONE SATELLITE
# ==========================================

def plan(item):

    a_id = int(item["satellite_norad_id"])
    b_id = int(
        item.get("counterpart_norad_id",
                 item.get("debris_norad_id"))
    )

    assert records[a_id]["population"] == "active"
    pair_type = item.get(
        "pair_type", "active_debris"
    )

    assert a_id != b_id

    if pair_type == "active_active":

        assert records[b_id]["population"] == "active"

    else:

        assert pair_type == "active_debris"
        assert records[b_id]["population"] != "active"

    tca = float(item["tca_seconds"])

    start = max(
        0, math.floor((tca-3600)/10)*10
    )

    end = min(
        10800,
        math.ceil((tca+900)/10)*10
    )

    duration = end-start

    local_epoch = epoch + timedelta(
        seconds=start
    )

    local_tca = tca-start

    neighbors, discovered, invalid = (
        discover_neighbors(
            a_id, b_id, start, end
        )
    )

    others = [b_id] + neighbors

    print(
        "Secondary candidates discovered:", discovered,
        "| Retained:", len(neighbors),
        flush=True
    )

    solutions = {}
    trajectories = {}

    for norad in [a_id] + others:

        solution = omm_to_teme_state_vector(
            records[norad]["raw_omm"],
            local_epoch
        )

        solutions[norad] = solution

        trajectories[norad] = build_j2_trajectory(
            solution,
            duration,
            max_step=30.0
        )

    a = trajectories[a_id]

    baseline = {

        n: approach(
            a, 0, trajectories[n], 0, duration
        )

        for n in others
    }

    # --------------------------------------
    # Common geometric ranking policy
    # --------------------------------------

    def assess(spec, metrics):

        direction, dv, lead, name = spec

        crossings = []

        for n in neighbors:

            d0 = baseline[n]["distance"]
            d1 = metrics[n]["distance"]

            for threshold in THRESHOLDS:

                if d0 > threshold >= d1:

                    crossings.append({

                        "norad_id": int(n),

                        "threshold_km": threshold
                    })

        primary_before = baseline[b_id]["distance"]

        primary_after = metrics[b_id]["distance"]

        improvement = (
            primary_after-primary_before
        )

        utility = improvement-dv

        eligible = (

            not crossings

            and not baseline[b_id]["edge"]

            and not metrics[b_id]["edge"]
        )

        if name == "No burn":

            eligible = True

        return {

            "spec": spec,

            "candidate_name": name,

            "direction": direction,

            "delta_v_m_s": float(dv),

            "burn_lead_minutes": lead,

            "primary_before_km":
                float(primary_before),

            "primary_after_km":
                float(primary_after),

            "primary_improvement_km":
                float(improvement),

            "geometric_utility":
                float(utility),

            "eligible": bool(eligible),

            "primary_window_edge":
                bool(metrics[b_id]["edge"]),

            "new_secondary_crossings":
                crossings,

            "secondary_pairs": [

                {
                    "norad_id": int(n),

                    "name": records[n]["raw_omm"][
                        "OBJECT_NAME"
                    ],

                    "before_km":
                        float(baseline[n]["distance"]),

                    "after_km":
                        float(metrics[n]["distance"]),

                    "window_edge":
                        bool(metrics[n]["edge"])
                }

                for n in neighbors
            ]
        }

    def rank_key(row):

        return (

            not row["eligible"],

            -row["geometric_utility"],

            row["delta_v_m_s"],

            row["candidate_name"]
        )

    no_burn = assess(
        SPECS[0], baseline
    )

    def geometry(spec):

        direction, dv, lead, _ = spec

        burn = max(
            0.0, local_tca-lead*60
        )

        state = a.sol(burn)

        radius = float(
            np.linalg.norm(state[:3])
        )

        impulse = impulse_rtn(
            state, direction, dv
        )

        return burn, state, radius, impulse

    # ======================================
    # STAGE 1: FIXED-TCA CW
    # ======================================

    stage1_start = time.perf_counter()

    fast_results = []

    for spec in SPECS[1:]:

        burn, state, radius, impulse = (
            geometry(spec)
        )

        metrics = {}

        for n in others:

            original = baseline[n]

            t = original["tca"]

            state_a = a.sol(t)

            relative = rtn_basis(state_a) @ (
                trajectories[n].sol(t)[:3]
                - state_a[:3]
            )

            displacement = cw_displacement(
                impulse,
                max(0.0, t-burn),
                radius
            )

            distance = float(
                np.linalg.norm(
                    relative-displacement
                )
            )

            metrics[n] = {

                "distance": distance,

                "tca": t,

                "edge": original["edge"]
            }

        fast_results.append(
            assess(spec, metrics)
        )

    shortlisted = sorted(
        fast_results, key=rank_key
    )[:19]

    stage1_seconds = (
        time.perf_counter()-stage1_start
    )

    print(
        "Stage 1 complete: 289 -> 20",
        flush=True
    )

    # ======================================
    # STAGE 2: FULL-WINDOW CW
    # ======================================

    stage2_start = time.perf_counter()

    preburn_cache = {}

    cw_results = []

    for candidate in shortlisted:

        spec = candidate["spec"]

        burn, state, radius, impulse = (
            geometry(spec)
        )

        if burn not in preburn_cache:

            preburn_cache[burn] = {

                n: approach(
                    a, 0,
                    trajectories[n],
                    0, burn
                ) if burn > 1e-8 else None

                for n in others
            }

        times, displaced = cw_grid(
            a, burn, duration,
            impulse, radius
        )

        metrics = {

            n: cw_pair_minimum(
                a,
                trajectories[n],
                burn,
                duration,
                impulse,
                radius,
                times,
                displaced,
                preburn_cache[burn][n]
            )

            for n in others
        }

        cw_results.append(
            assess(spec, metrics)
        )

    finalists = [

        row for row in sorted(
            cw_results, key=rank_key
        )

        if row["eligible"]

    ][:4]

    stage2_seconds = (
        time.perf_counter()-stage2_start
    )

    print(
        "Stage 2 complete: 20 ->",
        1+len(finalists),
        flush=True
    )

    # ======================================
    # STAGE 3: NUMERICAL J2 VERIFICATION
    # ======================================

    stage3_start = time.perf_counter()

    verified = [no_burn]

    for index, candidate in enumerate(
        finalists, 1
    ):

        spec = candidate["spec"]

        direction, dv, lead, name = spec

        burn, state, _, _ = geometry(spec)

        burn_datetime = (
            local_epoch
            + timedelta(seconds=burn)
        )

        solution = make_state_solution(

            solutions[a_id],

            state,

            burn_datetime,

            f"priority-{a_id}",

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

        metrics = {}

        for n in others:

            after = approach(
                post,
                burn,
                trajectories[n],
                burn,
                duration
            )

            metrics[n] = combined_minimum(
                preburn_cache[burn][n],
                after,
                0,
                duration
            )

        result = assess(
            spec, metrics
        )

        result["burn_time_utc"] = (
            burn_datetime.isoformat()
        )

        verified.append(result)

    verified.sort(key=rank_key)

    best = verified[0]

    stage3_seconds = (
        time.perf_counter()-stage3_start
    )

    return {

        **item,

        "status": (
            "HYPOTHETICAL_CANDIDATE_SELECTED"
            if best["candidate_name"] != "No burn"
            else "NO_BURN_SELECTED_IN_SHORTLIST"
        ),

        "baseline_j2_miss_km":
            float(baseline[b_id]["distance"]),

        "secondary_objects_discovered":
            discovered,

        "secondary_objects_retained":
            len(neighbors),

        "secondary_screening_truncated":
            discovered > len(neighbors),

        "invalid_screening_samples":
            invalid,

        "candidate_counts": {

            "initial": 289,

            "cw_shortlist": 20,

            "j2_verified": len(verified)
        },

        "timing_seconds": {

            "fixed_tca_screening":
                stage1_seconds,

            "full_window_cw":
                stage2_seconds,

            "j2_verification":
                stage3_seconds
        },

        "best_candidate": best,

        "verified_candidates": verified,

        "planning_authorized": False,

        "safety_assessment": "NOT_DETERMINED"
    }


# ==========================================
# 4. PROCESS THE PRIORITY QUEUE AUTOMATICALLY
# ==========================================

results = []

started = time.perf_counter()

print("\nORBITGUARD AUTOMATED RESEARCH PLANNING")

with iers.conf.set_temp(
    "auto_download", True
):

    for item in report["research_planning_queue"]:

        print("\n" + "="*60)

        print(
            "Queue position:", item["queue_position"],
            "| Satellite:", item["satellite_name"],
            "| Priority:", item["priority_score"],
            flush=True
        )

        case_start = time.perf_counter()

        try:

            result = plan(item)

            best = result["best_candidate"]

            result["elapsed_seconds"] = (
                time.perf_counter()-case_start
            )

            results.append(result)

            print("Selected:", best["candidate_name"])

            print(
                "SGP4 baseline (m):",
                round(
                    item["baseline_sgp4_miss_km"]*1000,
                    2
                )
            )

            print(
                "J2 baseline (m):",
                round(
                    best["primary_before_km"]*1000,
                    2
                )
            )

            print(
                "J2 after (m):",
                round(
                    best["primary_after_km"]*1000,
                    2
                )
            )

            print(
                "Improvement (m):",
                round(
                    best["primary_improvement_km"]*1000,
                    2
                )
            )

            print(
                "New secondary threshold events:",
                len(best["new_secondary_crossings"])
            )

            print(
                "Elapsed seconds:",
                round(result["elapsed_seconds"], 2),
                flush=True
            )

        except Exception as exc:

            results.append({

                **item,

                "status": "RESEARCH_SIMULATION_FAILED",

                "error": str(exc)
            })

            print(
                "Simulation failed:", exc,
                flush=True
            )

# ==========================================
# 5. SAVE FINAL PLANNING RESULTS
# ==========================================

output = {

    "schema_version":
        "extended_priority_plans_v1",

    "mode":
        "historical_real_input_hypothetical_planning",

    "analysis_epoch_utc": epoch.isoformat(),

    "catalog_sha256":
        report["catalog_sha256"],

    "collision_probability_available": False,

    "elapsed_seconds":
        time.perf_counter()-started,

    "plans": results
}

with OUTPUT.open("x", encoding="utf-8") as file:

    json.dump(
        output,
        file,
        indent=2,
        allow_nan=False
    )

print("\nFINAL PRIORITY PLANNING SUMMARY")

for result in results:

    best = result.get("best_candidate", {})

    print(

        result["queue_position"],

        "|", result["satellite_name"],

        "|", result["status"],

        "| Candidate:",
        best.get("candidate_name", "Unavailable")
    )

print("\nSaved:", OUTPUT.resolve())

print("\nAUTOMATED RESEARCH PLANNING COMPLETE")

