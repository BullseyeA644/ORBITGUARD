from dataclasses import dataclass
from itertools import count, product
from time import monotonic

import heapq
import random


@dataclass(frozen=True)
class Alternative:

    name: str
    cost_mm_s: int


def solve(
    domains,
    fixed_ok,
    pair_ok,
    max_nodes=20000,
    max_seconds=30
):

    # Search smaller domains first.
    order = sorted(
        domains,
        key=lambda c: (len(domains[c]), c)
    )

    options = {}

    for cluster in order:

        values = sorted(
            domains[cluster],
            key=lambda a: (a.cost_mm_s, a.name)
        )

        if not values:
            raise ValueError("Empty candidate domain")

        assert len({a.name for a in values}) == len(values)

        assert all(
            isinstance(a.cost_mm_s, int)
            and a.cost_mm_s >= 0
            for a in values
        )

        options[cluster] = values

    # Minimum remaining fuel cost.
    suffix = [0] * (len(order) + 1)

    for i in range(len(order)-1, -1, -1):

        suffix[i] = (
            suffix[i+1]
            + options[order[i]][0].cost_mm_s
        )

    fixed_cache = {}
    pair_cache = {}

    stats = {
        "nodes": 0,
        "fixed_checks": 0,
        "compatibility_checks": 0,
        "cache_hits": 0,
        "conflict_prunes": 0,
        "cost_prunes": 0,
        "unknown_branches": 0
    }

    def check_fixed(cluster, alternative):

        key = (cluster, alternative.name)

        if key not in fixed_cache:

            fixed_cache[key] = fixed_ok(
                cluster, alternative
            )

            stats["fixed_checks"] += 1

        else:
            stats["cache_hits"] += 1

        return fixed_cache[key]

    def check_pair(c1, a1, c2, a2):

        key = (c1, a1.name, c2, a2.name)

        if key not in pair_cache:

            pair_cache[key] = pair_ok(
                c1, a1, c2, a2
            )

            stats["compatibility_checks"] += 1

        else:
            stats["cache_hits"] += 1

        return pair_cache[key]

    serial = count()

    queue = [
        (suffix[0], next(serial), 0, ())
    ]

    best_cost = None
    best_path = None
    unknown_bound = None

    started = monotonic()

    stop_reason = "SEARCH_COMPLETE"

    while queue:

        # Remaining branches cannot improve fuel cost.
        if (
            best_cost is not None
            and queue[0][0] >= best_cost
        ):

            stats["cost_prunes"] += len(queue)

            queue.clear()

            break

        if stats["nodes"] >= max_nodes:

            stop_reason = "NODE_LIMIT"
            break

        if monotonic() - started >= max_seconds:

            stop_reason = "TIME_LIMIT"
            break

        bound, _, cost, path = heapq.heappop(queue)

        stats["nodes"] += 1

        depth = len(path)

        # Verify only the newly added alternative.
        if depth:

            cluster = order[depth-1]
            alternative = path[-1]

            checks = [
                check_fixed(cluster, alternative)
            ]

            if checks[0] is not False:

                for j in range(depth-1):

                    result = check_pair(
                        order[j], path[j],
                        cluster, alternative
                    )

                    checks.append(result)

                    if result is False:
                        break

            if any(x is False for x in checks):

                stats["conflict_prunes"] += 1
                continue

            # Unknown compatibility is not approval.
            if any(x is None for x in checks):

                stats["unknown_branches"] += 1

                unknown_bound = (
                    bound
                    if unknown_bound is None
                    else min(unknown_bound, bound)
                )

                continue

            if not all(x is True for x in checks):

                raise ValueError(
                    "Compatibility must be True, False or None"
                )

        # A complete verified combination.
        if depth == len(order):

            if best_cost is None or cost < best_cost:

                best_cost = cost
                best_path = path

            continue

        # Expand next cluster.
        cluster = order[depth]

        for alternative in options[cluster]:

            new_cost = cost + alternative.cost_mm_s

            lower_bound = (
                new_cost + suffix[depth+1]
            )

            if (
                best_cost is not None
                and lower_bound >= best_cost
            ):

                stats["cost_prunes"] += 1
                continue

            heapq.heappush(
                queue,
                (
                    lower_bound,
                    next(serial),
                    new_cost,
                    path + (alternative,)
                )
            )

    pending_bounds = []

    if queue:

        pending_bounds.append(queue[0][0])

    if unknown_bound is not None:

        pending_bounds.append(unknown_bound)

    unproven = (

        bool(pending_bounds)

        and (

            best_cost is None

            or min(pending_bounds) < best_cost

        )

    )

    if best_path is not None:

        status = (

            "FEASIBLE_UNPROVEN"

            if unproven

            else "OPTIMAL_RETAINED_SPACE"

        )

    else:

        status = (

            "UNRESOLVED"

            if unproven

            else "INFEASIBLE_RETAINED_SPACE"

        )

    return {

        "status": status,

        "stop_reason": stop_reason,

        "total_delta_v_m_s":

            None if best_cost is None

            else best_cost / 1000,

        "selection":

            None if best_path is None

            else {

                cluster: alternative.name

                for cluster, alternative

                in zip(order, best_path)

            },

        "statistics": stats

    }


def self_test():

    # Test 1: Cheapest individual options conflict.

    domains = {

        "A": [

            Alternative("A1", 300),
            Alternative("A2", 500),
            Alternative("A3", 750)

        ],

        "B": [

            Alternative("B1", 200),
            Alternative("B2", 400),
            Alternative("B3", 600)

        ]

    }

    def compatible(c1, a1, c2, a2):

        forbidden = {

            frozenset(("A1", "B1")),
            frozenset(("A1", "B2"))

        }

        return frozenset(
            (a1.name, a2.name)
        ) not in forbidden

    result = solve(

        domains,

        lambda c, a: True,

        compatible

    )

    assert result["status"] == "OPTIMAL_RETAINED_SPACE"

    assert result["total_delta_v_m_s"] == 0.7

    assert result["selection"] == {
        "A": "A2", "B": "B1"
    }

    print("\n=== GLOBAL COMBINATION TEST ===")

    print(result)


    # Test 2: Unknown interactions cannot be approved.

    result2 = solve(

        domains,

        lambda c, a: (
            None if a.name == "A1" else True
        ),

        compatible

    )

    assert result2["status"] == "FEASIBLE_UNPROVEN"

    print("\nUnknown compatibility test: PASS")


    # Test 3: No qualifying combination.

    result3 = solve(

        domains,

        lambda c, a: True,

        lambda *args: False

    )

    assert result3["selection"] is None

    assert (
        result3["status"]
        == "INFEASIBLE_RETAINED_SPACE"
    )

    print("Infeasible combination test: PASS")


    # Test 4: Computational budget.

    result4 = solve(

        domains,

        lambda c, a: True,

        compatible,

        max_nodes=1

    )

    assert result4["status"] == "UNRESOLVED"

    print("Computational budget test: PASS")


    # Test 5: Compare against exhaustive search.

    rng = random.Random(42)

    total_exhaustive = 0
    total_search_nodes = 0

    for trial in range(30):

        trial_domains = {

            f"C{i}": [

                Alternative(
                    f"C{i}-{j}",
                    rng.randint(0, 1000)
                )

                for j in range(4)

            ]

            for i in range(5)

        }

        bad = set()

        names = sorted(trial_domains)

        for i, c1 in enumerate(names):

            for c2 in names[i+1:]:

                for a in trial_domains[c1]:

                    for b in trial_domains[c2]:

                        if rng.random() < 0.15:

                            bad.add(
                                frozenset((a.name, b.name))
                            )

        def trial_compatible(c1, a1, c2, a2):

            return frozenset(
                (a1.name, a2.name)
            ) not in bad

        oracle = None

        for combo in product(
            *(trial_domains[c] for c in names)
        ):

            total_exhaustive += 1

            valid = all(

                trial_compatible(
                    names[i], combo[i],
                    names[j], combo[j]
                )

                for i in range(len(combo))

                for j in range(i+1, len(combo))

            )

            if valid:

                cost = sum(
                    a.cost_mm_s for a in combo
                )

                oracle = (

                    cost if oracle is None

                    else min(oracle, cost)

                )

        result = solve(

            trial_domains,

            lambda c, a: True,

            trial_compatible

        )

        expected = (

            None if oracle is None

            else oracle / 1000

        )

        assert result["total_delta_v_m_s"] == expected

        assert result["status"] in (

            "OPTIMAL_RETAINED_SPACE",

            "INFEASIBLE_RETAINED_SPACE"

        )

        total_search_nodes += (
            result["statistics"]["nodes"]
        )

    print("\n=== EXHAUSTIVE VALIDATION ===")

    print("Random test problems: 30")

    print("Matching optimal outcomes: 30/30")

    print(
        "Exhaustive complete combinations:",
        total_exhaustive
    )

    print(
        "Branch and Bound search nodes:",
        total_search_nodes
    )

    print("\nHIERARCHICAL SEARCH TESTS PASSED")


if __name__ == "__main__":

    self_test()

