import json
import math
import time

from pathlib import Path
from hashlib import sha256
from itertools import product, combinations

from astropy.utils import iers

from app.services.research_maneuver_dataset import (
    _parse_omm_epoch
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

OUTPUT = ROOT / "global_pilot_v1.json"


def load(path):

    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )


def main():

    started = time.perf_counter()

    if OUTPUT.exists():
        raise FileExistsError(OUTPUT)

    local = load(
        ROOT / "local_alternatives_v2.json"
    )

    catalog_path = (
        SOURCE / "eligible_leo_catalog.json"
    )

    catalog = load(catalog_path)

    assert sha256(
        catalog_path.read_bytes()
    ).hexdigest() == local["catalog_sha256"]

    assert local["analysis_epoch_utc"] == (
        catalog["analysis_epoch_utc"]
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

    target = local["target_km"]
    secondary = local["secondary_km"]

    domains = {}
    plans = {}
    required = {}
    fixed_objects = set()
    unresolved = []

    # ======================================
    # 1. Load local alternatives
    # ======================================

    for i, cluster in enumerate(
        local["clusters"], 1
    ):

        cid = f"cluster-{i}"

        if not cluster["alternatives"]:

            fixed_objects.update(
                cluster["members"]
            )

            unresolved.append(cid)

            continue

        domains[cid] = []

        required[cid] = {
            tuple(sorted(pair))
            for pair in cluster["required_pairs"]
        }

        for plan in cluster["alternatives"]:

            name = plan["alternative_id"]

            candidates = tuple(
                Candidate(**c)
                for c in plan["maneuvers"]
            )

            assert sorted(
                c.norad_id for c in candidates
            ) == sorted(cluster["members"])

            cost = sum(
                c.dv_mm_s for c in candidates
            )

            assert math.isclose(
                cost/1000,
                plan["total_delta_v_m_s"]
            )

            domains[cid].append(
                Alternative(name, cost)
            )

            plans[(cid, name)] = candidates

    assert len(domains) >= 2

    print("\n=== GLOBAL SEARCH INPUT ===")

    print("Feasible cluster domains:", len(domains))

    print(
        "Local alternatives:",
        {k: len(v) for k, v in domains.items()}
    )

    print("Unresolved clusters:", unresolved)
    print("Fixed outside objects:", sorted(fixed_objects))

    print(
        "Possible combinations:",
        math.prod(len(v) for v in domains.values())
    )

    # ======================================
    # 2. Physics compatibility functions
    # ======================================

    failures = []
    fixed_cache = {}
    cross_cache = {}

    def evaluate_pair(a, b, distance_target, primary=False):

        try:

            result = bank.compare(
                a, b, start=start, end=end
            )

            distance = result["distance"]

            if not math.isfinite(distance):
                return None

            if primary:

                return bool(
                    distance >= distance_target
                    and not result["edge"]
                )

            return bool(
                distance > distance_target
            )

        except Exception as exc:

            failures.append(str(exc))
            return None

    def combine_checks(checks):

        if any(c is False for c in checks):
            return False

        if any(c is None for c in checks):
            return None

        return True

    def fixed_ok(cid, alternative):

        key = (cid, alternative.name)

        if key in fixed_cache:
            return fixed_cache[key]

        choices = plans[key]

        checks = []

        # Reverify local cluster constraints.

        for a, b in combinations(choices, 2):

            pair = tuple(sorted(
                (a.norad_id, b.norad_id)
            ))

            primary = pair in required[cid]

            checks.append(
                evaluate_pair(
                    a, b,
                    target if primary else secondary,
                    primary=primary
                )
            )

        # Screen modified trajectories against
        # fixed objects in unresolved pilot clusters.

        for a in choices:

            if not a.dv_mm_s:
                continue

            for other in sorted(fixed_objects):

                checks.append(
                    evaluate_pair(
                        a,
                        Candidate(other),
                        secondary
                    )
                )

        result = combine_checks(checks)

        fixed_cache[key] = result

        return result

    def pair_ok(c1, a1, c2, a2):

        key = tuple(sorted(
            ((c1, a1.name), (c2, a2.name))
        ))

        if key in cross_cache:
            return cross_cache[key]

        first = plans[key[0]]
        second = plans[key[1]]

        checks = []

        for a in first:

            for b in second:

                # Unchanged pairs cannot introduce
                # a new maneuver-related conflict.

                if not a.dv_mm_s and not b.dv_mm_s:
                    continue

                check = evaluate_pair(
                    a, b, secondary
                )

                checks.append(check)

                if check is False:

                    cross_cache[key] = False
                    return False

        result = combine_checks(checks)

        cross_cache[key] = result

        return result

    # ======================================
    # 3. Lazy global Branch and Bound
    # ======================================

    with iers.conf.set_temp(
        "auto_download", True
    ):

        result = solve(

            domains,

            fixed_ok,

            pair_ok,

            max_nodes=20000,

            max_seconds=60

        )

        search_stats = dict(bank.stats)

        lazy_entries = len(cross_cache)

        print("\n=== GLOBAL OPTIMIZER RESULT ===")

        print(json.dumps(
            result, indent=2
        ))

        print(
            "Lazy compatibility entries:",
            lazy_entries
        )

        print(
            "Trajectory statistics:",
            search_stats
        )

        # ==================================
        # 4. Exhaustive reference validation
        # ==================================

        names = sorted(domains)

        oracle_cost = None
        unknown = 0
        feasible = 0
        examined = 0

        for combo in product(
            *(domains[n] for n in names)
        ):

            examined += 1

            checks = [
                fixed_ok(n, a)
                for n, a in zip(names, combo)
            ]

            if any(c is False for c in checks):
                continue

            for i, j in combinations(
                range(len(names)), 2
            ):

                checks.append(
                    pair_ok(
                        names[i], combo[i],
                        names[j], combo[j]
                    )
                )

            validity = combine_checks(checks)

            if validity is None:

                unknown += 1
                continue

            if not validity:
                continue

            feasible += 1

            cost = sum(
                a.cost_mm_s for a in combo
            )

            if oracle_cost is None:

                oracle_cost = cost

            else:

                oracle_cost = min(
                    oracle_cost, cost
                )

        expected = (
            None if oracle_cost is None
            else oracle_cost/1000
        )

        print("\n=== EXHAUSTIVE REFERENCE ===")

        print("Combinations examined:", examined)
        print("Compatible combinations:", feasible)
        print("Unknown combinations:", unknown)
        print("Minimum delta-v:", expected)

        if (
            unknown == 0
            and result["status"] in [
                "OPTIMAL_RETAINED_SPACE",
                "INFEASIBLE_RETAINED_SPACE"
            ]
        ):

            assert (
                result["total_delta_v_m_s"]
                == expected
            )

            print("Global optimality comparison: PASS")

        # ==================================
        # 5. Display compatibility matrix
        # ==================================

        if len(names) == 2:

            c1, c2 = names

            print("\n=== COMPATIBILITY MATRIX ===")

            print(
                "Rows:", c1,
                "| Columns:", c2
            )

            print(
                " ",
                *[a.name for a in domains[c2]]
            )

            for a in domains[c1]:

                row = []

                for b in domains[c2]:

                    value = pair_ok(
                        c1, a, c2, b
                    )

                    row.append(
                        "OK" if value is True
                        else "X" if value is False
                        else "?"
                    )

                print(a.name, *row)

    report = {

        "analysis_name": ANALYSIS,

        "result": result,

        "oracle_delta_v_m_s": expected,

        "compatible_combinations": feasible,

        "unknown_combinations": unknown,

        "lazy_compatibility_entries":
            lazy_entries,

        "search_statistics": search_stats,

        "final_statistics": bank.stats,

        "unresolved_clusters": unresolved,

        "fixed_outside_objects":
            sorted(fixed_objects),

        "coverage":
            "Selected clusters and fixed pilot objects only",

        "full_catalogue_verified": False,

        "maneuver_authorized": False,

        "evaluation_errors": failures
    }

    with OUTPUT.open(
        "x", encoding="utf-8"
    ) as file:

        json.dump(report, file, indent=2)

    print("\n=== FINAL SUMMARY ===")

    print("Selected:", result["selection"])
    print("Delta-v:", result["total_delta_v_m_s"])
    print("Unresolved clusters:", unresolved)
    print("Evaluation errors:", len(failures))
    print("Saved:", OUTPUT.resolve())

    print(
        "Elapsed seconds:",
        round(time.perf_counter()-started, 2)
    )

    print("\nGLOBAL COMPATIBILITY PILOT COMPLETE")


if __name__ == "__main__":

    main()

