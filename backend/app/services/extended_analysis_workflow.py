
import json
import os
import subprocess
import sys

from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

from app.services.extended_priority_report import (
    EXTENDED_CACHE,
    ANALYSES,
    LATEST_ANALYSIS_POINTER,
    get_extended_priority_report
)

BASE = Path(__file__).resolve().parents[2]

LOCK = EXTENDED_CACHE / "analysis_workflow.lock"


class WorkflowBusy(Exception):
    pass


class WorkflowError(Exception):
    pass


def run_extended_analysis():

    EXTENDED_CACHE.mkdir(
        parents=True, exist_ok=True
    )

    try:

        handle = LOCK.open("x")

    except FileExistsError:

        raise WorkflowBusy(
            "An analysis is already running or requires lock review."
        )

    try:

        with handle:

            handle.write(str(os.getpid()))

        return execute_workflow()

    finally:

        LOCK.unlink(missing_ok=True)


def execute_workflow():

    log_dir = EXTENDED_CACHE / "workflow_logs"

    log_dir.mkdir(exist_ok=True)

    run_id = uuid4().hex

    log = log_dir / f"{run_id}.log"

    def run(module, *args):

        with log.open(
            "a", encoding="utf-8"
        ) as file:

            file.write(f"\n=== {module} ===\n")

        try:

            result = subprocess.run(

                [
                    sys.executable,
                    "-u",
                    "-m",
                    module,
                    *map(str, args)
                ],

                cwd=BASE,

                capture_output=True,

                text=True,

                encoding="utf-8",

                errors="replace",

                timeout=300
            )

        except subprocess.TimeoutExpired as exc:

            with log.open(
                "a", encoding="utf-8"
            ) as file:

                file.write("\nStage timed out.\n")

            raise WorkflowError(
                f"Analysis stage timed out: {module}"
            ) from exc

        with log.open(
            "a", encoding="utf-8"
        ) as file:

            file.write(result.stdout)
            file.write(result.stderr)

        if result.returncode != 0:

            raise WorkflowError(
                f"Analysis stage failed: {module}"
            )

        return result.stdout

    # ======================================
    # 1. REFRESH OR REUSE VERIFIED CACHE
    # ======================================

    refresh_output = run(
        "scripts.refresh_extended_catalog"
    )

    state = json.loads(

        (EXTENDED_CACHE / "refresh_state.json")
        .read_text(encoding="utf-8")

    ) if (
        EXTENDED_CACHE / "refresh_state.json"
    ).exists() else {}

    if state.get("blocked_after_error"):

        raise WorkflowError(
            "Provider refresh requires manual review"
        )

    snapshot = json.loads(

        (EXTENDED_CACHE / "latest_snapshot.json")
        .read_text(encoding="utf-8")
    )

    existing = {

        p.name

        for p in ANALYSES.glob("analysis_*")

        if p.is_dir()
    }

    # ======================================
    # 2. RUN NEW ENCOUNTER SCREENING
    # ======================================

    output = run(
        "scripts.screen_extended_catalog_mixed"
    )

    marker = "Saved analysis directory:"

    if output.count(marker) != 1:

        raise WorkflowError(
            "Unable to identify completed screening"
        )

    directory = output.split(
        marker, 1
    )[1].strip().splitlines()[0].strip()

    folder = Path(directory).resolve()

    if (

        folder.parent != ANALYSES.resolve()

        or not folder.name.startswith("analysis_")

        or folder.name in existing

        or not folder.is_dir()

    ):

        raise WorkflowError(
            "Unexpected analysis directory"
        )

    catalog = json.loads(

        (folder / "eligible_leo_catalog.json")
        .read_text(encoding="utf-8")
    )

    if catalog["snapshot_name"] != (
        snapshot["snapshot_name"]
    ):

        raise WorkflowError(
            "Catalogue snapshot changed during workflow"
        )

    # ======================================
    # 3. PRIORITY RANKING
    # ======================================

    run(

        "scripts.rank_extended_catalog",

        folder
    )

    # ======================================
    # 4. HYPOTHETICAL MANEUVER PLANNING
    # ======================================

    run(

        "scripts.run_priority_planning",

        folder
    )

    # ======================================
    # 5. VERIFY COMPLETED ANALYSIS
    # ======================================

    report = get_extended_priority_report(
        folder
    )

    if report["mode"] != (
        "dynamic_real_gp_snapshot"
    ):

        raise WorkflowError(
            "Unexpected report mode"
        )

    for plan in report["plans"]:

        if (

            not plan.get("best_candidate")

            or plan["status"] not in (

                "HYPOTHETICAL_CANDIDATE_SELECTED",

                "NO_BURN_SELECTED_IN_SHORTLIST"
            )

            or plan.get("planning_authorized")
            is not False

        ):

            raise WorkflowError(
                "Incomplete hypothetical planning report"
            )

    # ======================================
    # 6. PUBLISH ATOMICALLY
    # ======================================

    pointer = {

        "analysis_name": folder.name,

        "analysis_epoch_utc":
            report["analysis_epoch_utc"],

        "published_at_utc":
            datetime.now(timezone.utc).isoformat()
    }

    temporary = (

        EXTENDED_CACHE

        / f"latest_analysis_{run_id}.tmp"
    )

    with temporary.open(
        "x", encoding="utf-8"
    ) as file:

        json.dump(
            pointer, file, indent=2
        )

        file.flush()

        os.fsync(file.fileno())

    temporary.replace(
        LATEST_ANALYSIS_POINTER
    )

    return {

        "status": "ANALYSIS_COMPLETE",

        "analysis_name": folder.name,

        "analysis_epoch_utc":
            report["analysis_epoch_utc"],

        "snapshot_name":
            report["snapshot_name"],

        "catalogue_refreshed":
            "REFRESH SUCCESSFUL" in refresh_output,

        "active_objects":
            report["active_objects"],

        "debris_objects":
            report["debris_objects"],

        "refined_encounters":
            report["refined_encounters"],

        "planning_cases":
            len(report["plans"]),

        "planning_authorized": False
    }
