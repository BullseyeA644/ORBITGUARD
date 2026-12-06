"""Step 26B: fixed-window reanalysis of shared synthetic maneuver intents.

GET /api/v1/coordination/events/{event_id}/analysis

The latest persisted intent state is analyzed on each GET, so a new event
version is automatically reflected in the next response for either authorized
operator. No push notifications and no on-write background job are provided.
Only the synthetic NORAD pair 10001 and 10002 is supported. All states are synthetic.

Screening outputs are geometric two-body predictions, not collision probability.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, mapped_column

import app.api.coordination as coordination
from app.db.database import Base
from app.models.orbit_solution import OrbitSolution
from app.services.fixed_window_evaluation import (
    evaluate_piecewise_encounter,
    resolve_fixed_window,
)
from app.services.screening_gate import assess_conjunction_screening
from app.services.fleet_pair_orbits import get_pair_orbits, pair_summary
from app.services.synthetic_approach import (
    SCENARIO_APPROACH, SCENARIO_LEGACY, converging_pair,
    scenario_for_event, scenario_summary, PRESET_BY_TYPE, preset_pair,
)


router = APIRouter(
    prefix="/api/v1/coordination", tags=["Operator coordination analysis"]
)

# Event epoch is persisted by Step 23. Step 26B derives a deterministic
# fixed window from the no-burn baseline. Changes to operator intents do not
# move its boundaries. See fixed_window_evaluation.py for duration limits.
MAX_PROPAGATION_SECONDS = 24 * 3600


class DemoAnalysisEpoch(Base):
    """Persist a stable simulation epoch across operator requests/versions."""

    __tablename__ = "coord_demo_analysis_epochs"

    event_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("coord_events.event_id"), primary_key=True
    )
    epoch_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def _demo_solution(norad_id: int, epoch: datetime) -> OrbitSolution:
    """Two nearby but distinct hypothetical GCRS state vectors."""
    if norad_id == 10001:
        y_km = 0.0
    elif norad_id == 10002:
        y_km = 0.04
    else:
        raise ValueError("Step 23 demo has no orbital state for this object")
    return OrbitSolution(
        solution_id=f"coord-demo-{norad_id}-{epoch.isoformat()}",
        norad_id=norad_id,
        source_id="controlled_coordination_demo",
        dependency_group="controlled_coordination_demo",
        source_kind="simulation",
        epoch_utc=epoch,
        frame="GCRS",
        representation="STATE_VECTOR",
        data={
            "position_km": {"x": 7000.0, "y": y_km, "z": 0.0},
            "velocity_km_s": {"vx": 0.0, "vy": 7.546, "vz": 0.0},
        },
        is_hypothetical=True,
    )


def _demo_pair(epoch: datetime, scenario_type: str,
               a_id: int = 10001, b_id: int = 10002) -> tuple[OrbitSolution, OrbitSolution]:
    """Legacy event remains unchanged; newly created events approach over time."""
    selected = get_pair_orbits(epoch, scenario_type, a_id, b_id)
    if selected is not None:
        return selected
    if scenario_type in PRESET_BY_TYPE:
        if (a_id, b_id) != (10001, 10002):
            raise ValueError("Presentation presets require the A1/B1 operator-owned pair")
        return preset_pair(epoch, scenario_type)
    if scenario_type == SCENARIO_APPROACH:
        return converging_pair(epoch)
    if scenario_type == SCENARIO_LEGACY:
        return _demo_solution(10001, epoch), _demo_solution(10002, epoch)
    raise ValueError(f"Unknown synthetic scenario type: {scenario_type}")


def _active_intents(db, event_id: str) -> dict[int, dict]:
    """Return at most one active burn per object. Never guess between duplicates."""
    intents = (
        db.query(coordination.CoordinationIntent)
        .filter_by(event_id=event_id)
        .order_by(coordination.CoordinationIntent.created_at_utc)
        .all()
    )
    lifecycles = {
        item.intent_id: item.status
        for item in db.query(coordination.CoordinationIntentLifecycle)
        .filter(coordination.CoordinationIntentLifecycle.intent_id.in_(
            [intent.intent_id for intent in intents]
        ))
        .all()
    } if intents else {}

    active: dict[int, dict] = {}
    for item in intents:
        if lifecycles.get(item.intent_id, "planned") in ("withdrawn", "archived"):
            continue
        if item.norad_id in active:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Multiple active intents exist for satellite {item.norad_id}. "
                    "Step 23 supports one planned burn per satellite. "
                    "Withdraw the extra intent before requesting analysis."
                ),
            )
        active[item.norad_id] = {
            "intent_id": item.intent_id,
            "operator_id": item.operator_id,
            "norad_id": item.norad_id,
            "planned_at_utc": coordination._as_utc(item.planned_at_utc),
            "direction": item.direction,
            "delta_v_m_s": item.delta_v_m_s,
        }
    return active


def _get_or_create_epoch(db, event_id: str, active: dict[int, dict]) -> datetime:
    # Existing coordination tables are created by Step 22. Add only our table.
    Base.metadata.create_all(
        bind=coordination.engine, tables=[DemoAnalysisEpoch.__table__]
    )
    first_burn = min(
        (item["planned_at_utc"] for item in active.values()), default=None
    )
    initial_epoch = (
        first_burn - timedelta(minutes=1)
        if first_burn is not None else datetime.now(timezone.utc)
    )
    db.execute(
        sqlite_insert(DemoAnalysisEpoch)
        .values(event_id=event_id, epoch_utc=initial_epoch)
        .on_conflict_do_nothing(index_elements=["event_id"])
    )
    db.commit()
    row = db.get(DemoAnalysisEpoch, event_id)
    return coordination._as_utc(row.epoch_utc)


def _unavailable_case(label: str, reason: str) -> dict:
    return {
        "case": label,
        "available": False,
        "reason": reason,
        "applied_intent_ids": [],
        "closest_approach": None,
        "miss_distance_change_from_neither_km": None,
    }


def _evaluate_case(
    label: str,
    use_a: bool,
    use_b: bool,
    orbit_a: OrbitSolution,
    orbit_b: OrbitSolution,
    active: dict[int, dict],
    start: datetime,
    end: datetime,
    *,
    baseline: dict | None = None,
) -> dict:
    a_id, b_id = orbit_a.norad_id, orbit_b.norad_id
    required = [
        norad_id for enabled, norad_id in ((use_a, a_id), (use_b, b_id))
        if enabled and norad_id not in active
    ]
    if required:
        return _unavailable_case(
            label, "No active intent for satellite(s): " + ", ".join(map(str, required))
        )

    plan_a = active[a_id] if use_a else None
    plan_b = active[b_id] if use_b else None
    for plan in (plan_a, plan_b):
        if plan is not None and not start <= plan["planned_at_utc"] < end:
            return _unavailable_case(
                label,
                f"Intent {plan['intent_id']} has a burn outside the fixed "
                "encounter window. Create a new demo event or change the "
                "planned burn time within the event window.",
            )

    if baseline is not None and not use_a and not use_b:
        closest = {**baseline, "tca_at_burn_boundary": False,
                   "piecewise_segments_evaluated": 1}
    else:
        closest = evaluate_piecewise_encounter(
            orbit_a, orbit_b, plan_a, plan_b, start, end
        )

    applied = [
        plan["intent_id"] for plan in (plan_a, plan_b) if plan is not None
    ]
    return {
        "case": label,
        "available": True,
        "reason": None,
        "applied_intent_ids": applied,
        "closest_approach": closest,
        "miss_distance_change_from_neither_km": None,
    }


def _calculate(event_id: str, event_version: int, epoch: datetime,
               active: dict[int, dict], scenario_type: str = SCENARIO_LEGACY,
               pair_ids: tuple[int, int] = (10001, 10002)) -> dict:
    expected_ids = set(pair_ids)
    if not set(active).issubset(expected_ids):
        raise ValueError("Active intent does not belong to the selected satellite pair")
    if any(intent["planned_at_utc"] < epoch for intent in active.values()):
        raise ValueError(
            "An active maneuver predates the demo orbit epoch. "
            "Use a new demo event or withdraw the outdated intent."
        )

    a, b = _demo_pair(epoch, scenario_type, *pair_ids)
    window = resolve_fixed_window(a, b, epoch)
    start, end = window["start"], window["end"]
    if (end - epoch).total_seconds() > MAX_PROPAGATION_SECONDS:
        raise ValueError("Fixed window exceeds supported 24-hour horizon")

    cases = [
        _evaluate_case("neither", False, False, a, b, active, start, end,
                       baseline=window["baseline"]),
        _evaluate_case("operator_a_only", True, False, a, b, active, start, end),
        _evaluate_case("operator_b_only", False, True, a, b, active, start, end),
        _evaluate_case("both", True, True, a, b, active, start, end),
    ]
    baseline_km = cases[0]["closest_approach"]["miss_distance_km"]
    for case in cases:
        if case["available"]:
            case["miss_distance_change_from_neither_km"] = round(
                case["closest_approach"]["miss_distance_km"] - baseline_km, 6
            )

    any_edge = any(
        case["available"] and
        case["closest_approach"]["tca_at_window_boundary"]
        for case in cases
    )
    return {
        "event_id": event_id,
        "event_version": event_version,
        "analysis_type": "synthetic_demo_fixed_window_reanalysis",
        "scenario": pair_summary(epoch, scenario_type, *pair_ids),
        "pair_norad_ids": list(pair_ids),
        "analysis_epoch_utc": epoch.isoformat(),
        "evaluation_start_utc": start.isoformat(),
        "evaluation_end_utc": end.isoformat(),
        "evaluation_window": {
            "source": "baseline_only_fixed_epoch",
            "duration_minutes": window["duration_minutes"],
            "right_extensions_used": window["extensions_used"],
            "status": window["status"],
            "baseline_tca_at_window_boundary": window["baseline_tca_at_window_boundary"],
            "any_available_case_tca_at_window_boundary": any_edge,
            "window_identical_across_intent_revisions": True,
            "window_complete_for_all_cases": not any_edge,
        },
        "reference_frame": "GCRS",
        "propagation_model": "two_body_numerical",
        "cases": cases,
        "active_intents": [
            {
                "intent_id": item["intent_id"],
                "operator_id": item["operator_id"],
                "norad_id": item["norad_id"],
                "direction": item["direction"],
                "delta_v_m_s": item["delta_v_m_s"],
                "planned_at_utc": item["planned_at_utc"].isoformat(),
            }
            for _, item in sorted(active.items())
        ],
        "notes": [
            "Both operators see analysis for the same event version and stored simulation epoch.",
            "Window depends only on unchanged baseline orbit, not on operator intents.",
            "Baseline right-edge minimum extends the window up to 30 minutes;"
            " a left-edge minimum cannot be extended before the source state epoch.",
            "Maneuvers are piecewise: no orbit changes before its burn instant.",
            "Burns outside the fixed event window are marked unavailable, not simulated.",
            "A boundary TCA is incomplete even if the baseline was extended.",
            "Results recalculate on GET; no automatic push or background recomputation.",
            "Synthetic orbits share one simulation source, not independent orbit observations.",
            "Geometric miss distance is not collision probability or an operational safety guarantee.",
            "Only the selected synthetic pair is analyzed; secondary objects and covariance are excluded.",
        ],
    }


@router.get(
    "/events/{event_id}/analysis",
    summary="Recompute four coordinated maneuver cases from the latest shared intents",
)
async def shared_intent_analysis(
    event_id: str,
    operator_id: str = Depends(coordination._authenticated_operator),
):
    coordination._initialize_demo_db()
    with coordination.SessionLocal() as db:
        event = coordination._accessible_event(db, event_id, operator_id)
        version = event.version
        active = _active_intents(db, event_id)
        epoch = _get_or_create_epoch(db, event_id, active)
        scenario_type = scenario_for_event(db, event_id)
        pair_ids = (event.object_a_norad_id, event.object_b_norad_id)

    try:
        result = await run_in_threadpool(_calculate, event_id, version, epoch, active, scenario_type, pair_ids)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result["screening_assessment"] = assess_conjunction_screening(result)

    # An edit/withdrawal during computation must not produce an apparently
    # current response for an out-of-date snapshot.
    with coordination.SessionLocal() as db:
        latest = coordination._accessible_event(db, event_id, operator_id)
        if latest.version != version:
            raise HTTPException(
                status_code=409,
                detail="Intents changed during analysis. Request the latest analysis again.",
            )
    return result
