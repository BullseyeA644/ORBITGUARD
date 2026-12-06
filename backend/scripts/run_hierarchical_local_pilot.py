import json
import heapq
import time

from pathlib import Path
from itertools import count, product
from dataclasses import asdict
from collections import defaultdict
from hashlib import sha256

from astropy.utils import iers

from app.services.research_maneuver_dataset import (
    _parse_omm_epoch
)

from app.services.hierarchical_trajectory_bank import (
    Candidate,
    TrajectoryBank
)

from scripts.generate_maneuver_dataset_v4 import (
    DIRECTIONS
)

REVIEW_KM = 3.0
TARGET_KM = 5.0
SECONDARY_KM = 1.0

DURATION = 9000

DV_MM_S = [250, 500, 1000, 2000]

MAX_PLANS = 5
MAX_SECONDS = 60
MAX_NODES = 10000


# ==========================================
# TOP-K LOCAL BRANCH AND BOUND
# ==========================================

def search_alternatives(
    domains,
    pair_ok,
    limit=MAX_PLANS,
    max_nodes=MAX_NODES,
    max_seconds=MAX_SECONDS
):

    order = sorted(
        domains,
        key=lambda n: (len(domains[n]), n)
    )

    options = {
        n: sorted(
            set(domains[n]),
            key=lambda c: (c.dv_mm_s, c)
        )
        for n in order
    }

    assert order
    assert all(options.values())

    suffix = [0] * (len(order)+1)

    for i in range(len(order)-1, -1, -1):

        suffix[i] = (
            suffix[i+1]
            + options[order[i]][0].dv_mm_s
        )

    serial = count()

    queue = [
        (suffix[0], 0, next(serial), 0, ())
    ]

    plans = []

    nodes = 0
    conflicts = 0
    unknown = 0
    unknown_bound = None

    started = time.monotonic()

    reason = "SEARCH_COMPLETE"

    while queue:

        if len(plans) >= limit:

            reason = "TOP_K_FOUND"
            break

        if nodes >= max_nodes:

            reason = "NODE_LIMIT"
            break

        if time.monotonic()-started >= max_seconds:

            reason = "TIME_LIMIT"
            break

        bound, _, _, cost, path = heapq.heappop(
            queue
        )

        nodes += 1

        depth = len(path)

        if depth > 1:

            checks = [
                pair_ok(previous, path[-1])
                for previous in path[:-1]
            ]

            if any(x is False for x in checks):

                conflicts += 1
                continue

            if any(x is None for x in checks):

                unknown += 1

                unknown_bound = (
                    bound
                    if unknown_bound is None
                    else min(unknown_bound, bound)
                )

                continue

            assert all(x is True for x in checks)

        if depth == len(order):

            plans.append({
                "cost_mm_s": cost,
                "choices": path
            })

            continue

        for candidate in options[order[depth]]:

            new_cost = cost + candidate.dv_mm_s

            lower_bound = (
                new_cost + suffix[depth+1]
            )

            heapq.heappush(
                queue,
                (
                    lower_bound,
                    -(depth+1),
                    next(serial),
                    new_cost,
                    path + (candidate,)
                )
            )

    pending = []

    if queue:
        pending.append(queue[0][0])

    if unknown_bound is not None:
        pending.append(unknown_bound)

    if len(plans) >= limit:

        proven = (
            not pending
            or min(pending) >= plans[-1]["cost_mm_s"]
        )

    else:

        proven = not pending

    if plans:

        status = (
            "TOP_ALTERNATIVES_PROVEN"
            if proven
            else "PARTIAL_ALTERNATIVES"
        )

    else:

        status = (
            "NO_FEASIBLE_RETAINED_PLAN"
            if proven
            else "UNRESOLVED"
        )

    return {

        "status": status,

        "stop_reason": reason,

        "plans": plans,

        "nodes": nodes,

        "conflict_prunes": conflicts,

        "unknown_branches": unknown,

        "elapsed_seconds":
            round(time.monotonic()-started, 3)
    }


# ==========================================
# VERIFY TOP-K SEARCH AGAINST EXHAUSTIVE
# ==========================================

def self_test():

    domains = {
        n: [
            Candidate(n),
            Candidate(n, "prograde", 250, 100),
            Candidate(n, "retrograde", 500, 200)
        ]
        for n in [1, 2, 3]
    }

    def compatible(a, b):

        return not (
            a.dv_mm_s == 0
            and b.dv_mm_s == 0
        )

    oracle = sorted(
        sum(c.dv_mm_s for c in combination)
        for combination in product(*domains.values())
        if all(
            compatible(combination[i], combination[j])
            for i in range(3)
            for j in range(i+1, 3)
        )
    )[:5]

    result = search_alternatives(
        domains, compatible
    )

    assert [
        p["cost_mm_s"]
        for p in result["plans"]
    ] == oracle

    assert result["status"] == "TOP_ALTERNATIVES_PROVEN"

    unresolved = search_alternatives(
        domains,
        lambda a, b: None
    )

    assert unresolved["status"] == "UNRESOLVED"

    print("Top-5 exhaustive comparison: PASS")
    print("Unknown compatibility test: PASS")


# ==========================================
# CONSTRUCT REAL ENCOUNTER CLUSTERS
# ==========================================

def build_clusters(encounters):

    graph = defaultdict(set)
    edges = {}

    for e in encounters:

        if e["review_status"] != "scorable":
            continue

        if float(e["miss_distance_km"]) > REVIEW_KM:
            continue

        a = int(e["object_a"])
        b = int(e["object_b"])

        key = tuple(sorted((a, b)))

        graph[a].add(b)
        graph[b].add(a)

        edges[key] = e

    visited = set()
    clusters = []

    for node in sorted(graph):

        if node in visited:
            continue

        stack = [node]
        visited.add(node)

        members = []

        while stack:

            current = stack.pop()
            members.append(current)

            for neighbor in graph[current]:

                if neighbor not in visited:

                    visited.add(neighbor)
                    stack.append(neighbor)

        members.sort()

        cluster_edges = {

            (a, b): edges[(a, b)]

            for a in members

            for b in graph[a]

            if a < b
        }

        clusters.append({
            "members": members,
            "edges": cluster_edges
        })

    return clusters


# ==========================================
# OPTIMIZE ONE CLUSTER
# ==========================================

def optimize_cluster(cluster, bank):

    members = cluster["members"]

    baseline = {}
    required = set(cluster["edges"])

    anchors = defaultdict(set)

    for i, a in enumerate(members):

        for b in members[i+1:]:

            key = (a, b)

            result = bank.compare(
                Candidate(a),
                Candidate(b)
            )

            baseline[key] = result

            # Include additional internal close
            # approaches found by full-window J2.

            if result["distance"] <= REVIEW_KM:

                required.add(key)

    for a, b in required:

        original = baseline[(a, b)]

        if (
            original["distance"] < TARGET_KM
            or original["edge"]
        ):

            anchors[a].add(original["tca"])
            anchors[b].add(original["tca"])

    # Generate hypothetical maneuver options.

    domains = {}

    for norad in members:

        candidates = {Candidate(norad)}

        for tca in sorted(anchors[norad]):

            leads = (
                [5, 20, 60]
                if tca < 1200
                else [20, 60]
            )

            for lead in leads:

                burn = max(
                    0, int(tca)-lead*60
                )

                if burn >= tca:
                    continue

                for direction in DIRECTIONS:

                    for dv in DV_MM_S:

                        candidates.add(

                            Candidate(
                                norad,
                                direction,
                                dv,
                                burn
                            )
                        )

        domains[norad] = list(candidates)

    print("\nCluster:", members)

    print(
        "Candidate counts:",
        {n: len(d) for n, d in domains.items()}
    )

    for pair, result in baseline.items():

        print(
            "Baseline pair:", pair,
            "| Distance(km):",
            round(result["distance"], 6),
            "| TCA(s):",
            round(result["tca"], 3),
            "| Required target:",
            pair in required
        )

    failures = []

    def pair_ok(a, b):

        key = tuple(sorted(
            (a.norad_id, b.norad_id)
        ))

        try:

            result = bank.compare(a, b)

        except Exception as exc:

            failures.append(str(exc))

            return None

        distance = result["distance"]

        if key in required:

            return bool(
                distance >= TARGET_KM
                and not result["edge"]
            )

        # Other internal pairs must not
        # enter the secondary threshold.

        return bool(
            distance > SECONDARY_KM
        )

    stats_before = dict(bank.stats)

    result = search_alternatives(
        domains, pair_ok
    )

    serialized = []

    print("\nStatus:", result["status"])
    print("Stop reason:", result["stop_reason"])

    for index, plan in enumerate(result["plans"], 1):

        choices = plan["choices"]

        assert all(
            pair_ok(choices[i], choices[j]) is True
            for i in range(len(choices))
            for j in range(i+1, len(choices))
        )

        checks = []

        for i, a in enumerate(choices):

            for b in choices[i+1:]:

                closest = bank.compare(a, b)

                checks.append({

                    "objects": [
                        a.norad_id, b.norad_id
                    ],

                    **closest
                })

        serialized.append({

            "alternative_id": f"plan-{index}",

            "total_delta_v_m_s":
                plan["cost_mm_s"]/1000,

            "maneuvers": [
                asdict(c) for c in choices
            ],

            "internal_pair_results": checks
        })

        print(
            "\nAlternative:", index,
            "| Total delta-v(m/s):",
            plan["cost_mm_s"]/1000
        )

        for c in choices:

            print(
                "  Object:", c.norad_id,
                "|", c.direction,
                "| Delta-v:", c.delta_v_m_s,
                "| Burn(s):", c.burn_s
            )

        for check in checks:

            print(
                "  Pair:", check["objects"],
                "| Separation(km):",
                round(check["distance"], 6)
            )

    stats = {

        k: v-stats_before[k]

        for k, v in bank.stats.items()
    }

    print("\nSearch nodes:", result["nodes"])
    print("Conflict prunes:", result["conflict_prunes"])
    print("Elapsed(s):", result["elapsed_seconds"])
    print("Propagation statistics:", stats)
    print("Evaluation errors:", len(failures))

    return {

        "members": members,

        "required_pairs": sorted(required),

        "candidate_counts": {
            n: len(d) for n, d in domains.items()
        },

        "status": result["status"],

        "stop_reason": result["stop_reason"],

        "search_nodes": result["nodes"],

        "alternatives": serialized,

        "statistics": stats,

        "evaluation_errors": failures,

        "global_verification": "PENDING",

        "maneuver_authorized": False
    }


# ==========================================
# REAL CATALOGUE PILOT
# ==========================================

def main():

    self_test()

    root = Path("data/extended_gp_cache")

    pointer = json.loads(
        (root/"latest_analysis.json").read_text()
    )

    name = pointer["analysis_name"]

    assert Path(name).name == name

    folder = root/"analyses"/name

    catalog_path = folder/"eligible_leo_catalog.json"

    catalog = json.loads(catalog_path.read_text())

    data = json.loads(
        (folder/"dynamic_encounters.json").read_text()
    )

    assert sha256(catalog_path.read_bytes()).hexdigest() == (
        data["source_catalog_sha256"]
    )

    assert catalog["analysis_epoch_utc"] == (
        data["analysis_epoch_utc"]
    )

    output = (
        Path("data/hierarchical_pilot")
        / name
        / "local_alternatives.json"
    )

    if output.exists():

        raise FileExistsError(output)

    records = {
        int(r["norad_id"]): r
        for r in catalog["records"]
    }

    epoch = _parse_omm_epoch(
        catalog["analysis_epoch_utc"]
    )

    clusters = build_clusters(
        data["encounters"]
    )

    selected = []

    for size in [2, 3]:

        eligible = [

            c for c in clusters

            if len(c["members"]) == size

            and all(
                e["pair_type"] == "active_active"
                for e in c["edges"].values()
            )
        ]

        assert eligible, f"No eligible cluster of size {size}"

        selected.append(

            min(
                eligible,

                key=lambda c: min(
                    e["miss_distance_km"]
                    for e in c["edges"].values()
                )
            )
        )

    bank = TrajectoryBank(
        records, epoch, DURATION
    )

    print("\n=== LOCAL CLUSTER OPTIMIZATION ===")

    results = []

    with iers.conf.set_temp(
        "auto_download", True
    ):

        for cluster in selected:

            results.append(
                optimize_cluster(cluster, bank)
            )

    report = {

        "analysis_name": name,

        "analysis_epoch_utc":
            catalog["analysis_epoch_utc"],

        "catalog_sha256":
            data["source_catalog_sha256"],

        "window_seconds": [0, DURATION],

        "review_km": REVIEW_KM,

        "target_km": TARGET_KM,

        "secondary_km": SECONDARY_KM,

        "clusters": results,

        "statistics": bank.stats,

        "hypothetical": True,

        "global_verification": "PENDING",

        "collision_probability": False
    }

    output.parent.mkdir(
        parents=True, exist_ok=True
    )

    with output.open("x", encoding="utf-8") as f:

        json.dump(report, f, indent=2)

    print("\n=== LOCAL OPTIMIZATION SUMMARY ===")

    for cluster in results:

        print(
            "Objects:", len(cluster["members"]),
            "| Alternatives:", len(cluster["alternatives"]),
            "| Status:", cluster["status"]
        )

    print("Total trajectory statistics:", bank.stats)

    print("Saved:", output.resolve())

    print("\nLOCAL CLUSTER PILOT COMPLETE")


if __name__ == "__main__":

    main()

