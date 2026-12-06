
import json
import os
import sys
import uuid
import threading
import subprocess

from datetime import datetime, timezone
from pathlib import Path
from hashlib import sha256

BACKEND = Path(__file__).resolve().parents[2]

CACHE = BACKEND / "data/extended_gp_cache"
ROOT = BACKEND / "data/hierarchical_runs"

LATEST = ROOT / "latest.json"

PILOT = (
    BACKEND / "data/hierarchical_pilot"
    / "analysis_20261201T102839_714096Z"
)

LOCK = threading.Lock()


class HierarchicalBusy(RuntimeError):
    pass


class HierarchicalError(RuntimeError):
    pass


def load(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )


def safe_name(name):

    if (
        not isinstance(name, str)
        or not name
        or name in (".", "..")
        or Path(name).name != name
    ):
        raise ValueError("Invalid directory identifier")

    return name


def latest_analysis():

    pointer = load(
        CACHE / "latest_analysis.json"
    )

    return safe_name(pointer["analysis_name"])



# ORBITGUARD_RESEARCH_RESULTS_V2

def research_metrics(local, report, folder):

    import re
    import math
    from itertools import combinations

    benchmarks = BACKEND / "data/hierarchical_benchmarks"

    def optional_report(name):

        try:
            return load(benchmarks / name)
        except (OSError, ValueError, TypeError):
            return None

    result = report["result"]
    selection = result.get("selection") or {}

    baseline = {}
    log_text = ""

    log = folder / "workflow.log"

    if log.exists():

        log_text = log.read_text(
            encoding="utf-8",
            errors="replace"
        )

        pattern = (
            r"Baseline pair:\s*"
            r"\((\d+),\s*(\d+)\)"
            r"\s*\|\s*Distance\(km\):"
            r"\s*([0-9.eE+-]+)"
        )

        for a, b, d in re.findall(pattern, log_text):

            baseline[
                tuple(sorted((int(a), int(b))))
            ] = float(d)

    discovered = local.get("discovered_cluster_count")

    if discovered is None:

        match = re.search(
            r"Discovered clusters:\s*(\d+)",
            log_text
        )

        if match:
            discovered = int(match.group(1))

    # --------------------------------------
    # CURRENT MANEUVER RESULTS
    # --------------------------------------

    rows = []
    domains = []
    unselected = []

    for i, cluster in enumerate(local["clusters"], 1):

        cid = f"cluster-{i}"
        alternatives = cluster["alternatives"]

        if alternatives:
            domains.append(len(alternatives))

        chosen = next(
            (
                p for p in alternatives
                if p["alternative_id"] == selection.get(cid)
            ),
            None
        )

        if chosen is None:

            unselected.append(cid)
            continue

        required = {
            tuple(sorted(p))
            for p in cluster["required_pairs"]
        }

        for pair in chosen["internal_pair_results"]:

            key = tuple(sorted(pair["objects"]))

            if key not in required:
                continue

            rows.append({

                "cluster_id": cid,
                "objects": list(key),
                "j2_before_km": baseline.get(key),
                "j2_after_km": pair["distance"],

                "j2_target_met": (
                    pair["distance"] >= local["target_km"]
                    and not pair["edge"]
                ),

                "hybrid_after_km": None,
                "sgp4_before_km": None
            })

    matrix_entries = sum(
        a*b for a, b in combinations(domains, 2)
    )

    # --------------------------------------
    # HISTORICAL SCREENING BENCHMARK
    # --------------------------------------

    screening = optional_report(
        "screening_benchmark_20261201T125914192444Z.json"
    )

    screening_summary = None

    if screening:

        screening_summary = {

            "analysis_name": screening["analysis_name"],

            "results": [

                {
                    "objects": r["objects"],
                    "median_seconds": r["median_seconds"],
                    "speedup": r["kdtree_speedup_vs_brute"],
                    "exact_agreement":
                        r["exact_sampled_pair_agreement"]
                }

                for r in screening["results"]
            ]
        }

    # --------------------------------------
    # HISTORICAL PHYSICS BENCHMARK
    # --------------------------------------

    altitude = optional_report(
        "altitude_sensitivity_20261201T130112656579Z.json"
    )

    altitude_summary = None

    if altitude:

        altitude_summary = {

            "analysis_name": altitude["analysis_name"],

            "sample_count": sum(
                r["successful_objects"]
                for r in altitude["results"]
            ),

            "bands": [

                {
                    "band": r["altitude_band_km"],
                    **r["summary"][-1]
                }

                for r in altitude["results"]
                if r["summary"]
            ]
        }

    # --------------------------------------
    # EXACT-RUN HYBRID VERIFICATION
    # --------------------------------------

    proof = optional_report(
        "hybrid_lower_bound_20261201T131428797088Z.json"
    )

    hybrid_global = optional_report(
        "hybrid_global_20261201T131147334591Z.json"
    )

    hybrid_local = optional_report(
        "hybrid_comparison_20261201T130504547236Z.json"
    )

    verification = None

    if proof and hybrid_global and hybrid_local:

        try:

            matched = (

                proof["source_run_id"] == folder.name

                and hybrid_global["source_run_id"] == folder.name

                and all(
                    r["analysis_name"] == local["analysis_name"]
                    and r["catalog_sha256"] == local["catalog_sha256"]
                    for r in [proof, hybrid_global, hybrid_local]
                )

                and proof["status"] == "OPTIMAL_RETAINED_SPACE"

                and proof["selection"] == selection

                and proof["lower_bound_m_s"]
                    == proof["total_delta_v_m_s"]
                    == result["total_delta_v_m_s"]

                and proof["outside_screening_reused"] is True

                and proof["outside_report"]
                    == "hybrid_global_20261201T131147334591Z.json"

                and proof["maneuver_authorized"] is False

                and hybrid_global["maneuver_authorized"] is False

                and hybrid_global["window_seconds"]
                    == local["window_seconds"]

                and hybrid_local["window_seconds"]
                    == local["window_seconds"]

                and sha256(
                    (folder/"finals2000A.all").read_bytes()
                ).hexdigest() == hybrid_global["iers_sha256"]
                    == hybrid_local["iers_sha256"]

                and bool(proof["checks"])

                and all(
                    c["passed"] is True
                    for c in proof["checks"]
                )
            )

            if matched:

                verified_pairs = {

                    tuple(sorted(c["objects"])):
                        c["distance_km"]

                    for c in proof["checks"]

                    if c["primary"]
                    and c["scope"] == "INTERNAL"
                }

                sgp4_baseline = {

                    tuple(sorted(p["objects"])):
                        p["sgp4_before_km"]

                    for r in hybrid_local["results"]
                    if selection.get(r["cluster_id"])
                       == r["alternative_id"]

                    for p in r["pairs"]
                    if p["required"]
                }

                expected = {
                    tuple(r["objects"])
                    for r in rows
                }

                assert expected == set(verified_pairs)

                for row in rows:

                    key = tuple(row["objects"])

                    row["hybrid_after_km"] = verified_pairs[key]

                    row["sgp4_before_km"] = sgp4_baseline.get(key)

                verification = {

                    "status": proof["status"],

                    "lower_bound_m_s":
                        proof["lower_bound_m_s"],

                    "verified_cost_m_s":
                        proof["total_delta_v_m_s"],

                    "internal_checks": sum(
                        c["scope"] == "INTERNAL"
                        for c in proof["checks"]
                    ),

                    "cross_checks": sum(
                        c["scope"] == "CROSS"
                        for c in proof["checks"]
                    ),

                    "failed_checks": sum(
                        not c["passed"]
                        for c in proof["checks"]
                    ),

                    "outside_objects":
                        hybrid_global["outside_object_count"],

                    "outside_candidates":
                        hybrid_global["unique_maneuver_candidates"],

                    "outside_conflicts": sum(
                        r["outside_status"] is False
                        for r in hybrid_global["outside_screening"]
                    ),

                    "outside_unknown": sum(
                        r["outside_status"] is None
                        for r in hybrid_global["outside_screening"]
                    ),

                    "complete_combinations":
                        proof["complete_combinations_verified"],

                    "saved_benchmark": True
                }

        except (KeyError, TypeError, ValueError, OSError, AssertionError):

            verification = None

            for row in rows:
                row["hybrid_after_km"] = None
                row["sgp4_before_km"] = None

    return {

        "discovered_clusters": discovered,

        "pilot_clusters": len(local["clusters"]),

        "unselected_clusters": unselected,

        "maneuver_effectiveness": rows,

        "retained_combinations":
            math.prod(domains) if domains else 0,

        "full_compatibility_matrix_entries": matrix_entries,

        "actual_compatibility_checks":
            result.get("statistics", {}).get(
                "compatibility_checks", 0
            ),

        "screening_benchmark": screening_summary,

        "altitude_benchmark": altitude_summary,

        "hybrid_verification": verification
    }


def get_hierarchical_report():

    if LATEST.exists():

        pointer = load(LATEST)

        folder = ROOT / safe_name(
            pointer["run_id"]
        )

        local_path = folder / "local_alternatives_v2.json"
        report_path = folder / "catalogue_pilot_v1.json"

        origin = "hierarchical_workflow"

    else:

        local_path = PILOT / "local_alternatives_v2.json"
        report_path = PILOT / "catalogue_pilot_v1.json"

        origin = "validated_research_pilot"

    local = load(local_path)
    report = load(report_path)

    name = safe_name(local["analysis_name"])

    source = (
        CACHE / "analyses" / name
        / "eligible_leo_catalog.json"
    )

    fingerprint = sha256(
        source.read_bytes()
    ).hexdigest()

    if (
        fingerprint != local["catalog_sha256"]
        or fingerprint != report["catalog_sha256"]
        or name != report["analysis_name"]
    ):
        raise HierarchicalError(
            "Catalogue fingerprint mismatch"
        )

    if report.get("maneuver_authorized") is not False:

        raise HierarchicalError(
            "Invalid research report"
        )

    catalogue = load(source)

    result = report["result"]

    selected = result.get("selection") or {}

    clusters = []

    maneuvers = []

    for i, cluster in enumerate(
        local["clusters"], 1
    ):

        cid = f"cluster-{i}"

        alternatives = cluster["alternatives"]

        chosen = next(
            (
                p for p in alternatives
                if p["alternative_id"]
                == selected.get(cid)
            ),
            None
        )

        if cid in selected and chosen is None:

            raise HierarchicalError(
                "Missing selected alternative"
            )

        clusters.append({

            "cluster_id": cid,

            "members": cluster["members"],

            "required_pairs": cluster["required_pairs"],

            "status": cluster["status"],

            "alternative_count": len(alternatives),

            "selected_alternative": chosen
        })

        if chosen:

            for candidate in chosen["maneuvers"]:

                maneuvers.append({

                    **candidate,

                    "cluster_id": cid,

                    "delta_v_m_s":
                        candidate["dv_mm_s"] / 1000
                })

    screening = report.get(
        "outside_screening", []
    )

    return {

        "mode": "experimental_hierarchical_planning",

        "research": research_metrics(
            local, report, local_path.parent
        ),

        "origin": origin,

        "analysis_name": name,

        "analysis_epoch_utc":
            local["analysis_epoch_utc"],

        "latest_analysis_name":
            latest_analysis(),

        "matches_latest_analysis":
            name == latest_analysis(),

        "catalogue_objects":
            len(catalogue["records"]),

        "outside_objects_screened":
            report.get("outside_object_count", 0),

        "screening_performed":
            report.get("screening_performed", True),

        "window_seconds":
            local["window_seconds"],

        "target_km":
            local["target_km"],

        "secondary_km":
            local["secondary_km"],

        "clusters": clusters,

        "result": result,

        "selected_maneuvers": maneuvers,

        "unresolved_clusters":
            report["unresolved_clusters"],

        "outside_summary": {

            "candidates": len(screening),

            "no_detected_conflict": sum(
                r["outside_status"] is True
                for r in screening
            ),

            "conflict": sum(
                r["outside_status"] is False
                for r in screening
            ),

            "unknown": sum(
                r["outside_status"] is None
                for r in screening
            )
        },

        "screening_method":
            report.get("screening_method"),

        "all_clusters_optimized": False,

        "continuous_guarantee": False,

        "collision_probability": False,

        "maneuver_authorized": False,

        "synthetic_test_only": False
    }


def run_hierarchical_analysis():

    if not LOCK.acquire(blocking=False):

        raise HierarchicalBusy(
            "Hierarchical analysis already running"
        )

    try:

        name = latest_analysis()

        run_id = (
            datetime.now(timezone.utc)
            .strftime("%Y%m%dT%H%M%SZ")
            + "-" + uuid.uuid4().hex[:10]
        )

        folder = ROOT / run_id

        folder.mkdir(
            parents=True,
            exist_ok=False
        )

        log = folder / "workflow.log"

        with log.open(
            "x", encoding="utf-8"
        ) as output:

            completed = subprocess.run(

                [
                    sys.executable,
                    "-u",
                    "-m",
                    "scripts.run_hierarchical_analysis",
                    name,
                    str(folder)
                ],

                cwd=str(BACKEND),

                stdout=output,

                stderr=subprocess.STDOUT,

                timeout=900
            )

        if completed.returncode != 0:

            raise HierarchicalError(
                "Hierarchical analysis failed. "
                f"Inspect workflow.log in run {run_id}"
            )

        report = load(
            folder / "catalogue_pilot_v1.json"
        )

        local = load(
            folder / "local_alternatives_v2.json"
        )

        if (
            report["analysis_name"] != name
            or local["analysis_name"] != name
            or report["catalog_sha256"]
            != local["catalog_sha256"]
            or report["maneuver_authorized"]
            is not False
        ):
            raise HierarchicalError(
                "Incomplete hierarchical report"
            )

        pointer = {

            "run_id": run_id,

            "analysis_name": name,

            "published_at_utc":
                datetime.now(timezone.utc).isoformat()
        }

        temporary = ROOT / f"{run_id}.tmp"

        with temporary.open(
            "x", encoding="utf-8"
        ) as file:

            json.dump(pointer, file, indent=2)

            file.flush()

            os.fsync(file.fileno())

        temporary.replace(LATEST)

        return {

            "status": "HIERARCHICAL_ANALYSIS_COMPLETE",

            "analysis_name": name,

            "run_id": run_id,

            "optimization_status":
                report["result"]["status"],

            "maneuver_authorized": False
        }

    except subprocess.TimeoutExpired as exc:

        raise HierarchicalError(
            "Hierarchical workflow exceeded its time budget"
        ) from exc

    finally:

        LOCK.release()
