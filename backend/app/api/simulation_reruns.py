"""Versioned reruns of the local synthetic coordination event.

Rerun keeps the *event ID* and both operators, but advances to a fresh run
with a future orbital epoch. The previous run's intent state and its analysis
(if computable) are archived; old intents are marked archived to prevent them
from affecting the new run. No spacecraft command is issued.
"""

from datetime import datetime, timedelta, timezone
import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.api import coordination
from app.api import coordination_analysis as analysis
from app.db.database import Base
from app.services.screening_gate import assess_conjunction_screening
from app.services.synthetic_approach import scenario_for_event
from app.services.fleet_pair_orbits import pair_summary

router = APIRouter(prefix="/api/v1/coordination", tags=["Operator coordination"])


class SimulationRunRecord(Base):
    """One record for each run of a synthetic event. Immutable when archived."""

    __tablename__ = "coord_demo_simulation_runs"
    __table_args__ = (UniqueConstraint("event_id", "run_number"),)

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("coord_events.event_id"), nullable=False
    )
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    epoch_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    archived_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    event_version_at_archive: Mapped[int | None] = mapped_column(Integer)
    saved_analysis_json: Mapped[str | None] = mapped_column(Text)
    saved_intents_json: Mapped[str | None] = mapped_column(Text)


class RerunRequest(BaseModel):
    # Lead is to the synthetic orbital state epoch, NOT guaranteed time-to-TCA.
    lead_minutes: Literal[30, 60, 120, 180] = 60


def _init_runs_table():
    Base.metadata.create_all(
        bind=coordination.engine,
        tables=[analysis.DemoAnalysisEpoch.__table__, SimulationRunRecord.__table__],
    )


def _datetime(value):
    return coordination._as_utc(value).isoformat()


def _run_data(row: SimulationRunRecord):
    return {
        "run_id": row.run_id,
        "event_id": row.event_id,
        "run_number": row.run_number,
        "analysis_epoch_utc": _datetime(row.epoch_utc),
        "created_at_utc": _datetime(row.created_at_utc),
        "status": "archived" if row.archived_at_utc else "current",
        "archived_at_utc": _datetime(row.archived_at_utc) if row.archived_at_utc else None,
        "event_version_at_archive": row.event_version_at_archive,
    }


def _ensure_initial_run(db, event_id, epoch):
    rows = (
        db.query(SimulationRunRecord)
        .filter_by(event_id=event_id)
        .order_by(SimulationRunRecord.run_number.desc())
        .all()
    )
    if rows:
        return rows[0]
    first = SimulationRunRecord(
        run_id=str(uuid4()),
        event_id=event_id,
        run_number=1,
        epoch_utc=epoch,
        created_at_utc=datetime.now(timezone.utc),
    )
    db.add(first)
    db.flush()
    return first


def _active_items(db, event_id):
    # Uses the same active-plan definition as the shared analysis endpoint.
    return analysis._active_intents(db, event_id)


def _archive_analysis(event_id, version, epoch, active,
                      scenario_type="legacy_nearby_v1", pair_ids=(10001, 10002)):
    try:
        report = analysis._calculate(event_id, version, epoch, active, scenario_type, pair_ids)
        report["screening_assessment"] = assess_conjunction_screening(report)
        return {"status": "computed", "analysis": report}
    except (ValueError, TypeError) as exc:
        # Preserve the old run configuration even if it was not evaluable.
        return {"status": "not_evaluable", "reason": str(exc)}


@router.get("/events/{event_id}/runs", summary="List current and archived event runs")
def list_event_runs(
    event_id: str,
    operator_id: str = Depends(coordination._authenticated_operator),
):
    coordination._initialize_demo_db()
    _init_runs_table()
    with coordination.SessionLocal() as db:
        coordination._accessible_event(db, event_id, operator_id)
        epoch_row = db.get(analysis.DemoAnalysisEpoch, event_id)
        if epoch_row is None:
            return {"event_id": event_id, "runs": [], "note": "Load analysis to initialize this legacy event."}
        row = _ensure_initial_run(db, event_id, coordination._as_utc(epoch_row.epoch_utc))
        db.commit()
        rows = db.query(SimulationRunRecord).filter_by(event_id=event_id).order_by(
            SimulationRunRecord.run_number.desc()
        ).all()
        return {"event_id": event_id, "current_run_number": rows[0].run_number,
                "runs": [_run_data(r) for r in rows]}


@router.get("/events/{event_id}/runs/{run_id}", summary="View archived simulation results")
def get_event_run(
    event_id: str, run_id: str,
    operator_id: str = Depends(coordination._authenticated_operator),
):
    coordination._initialize_demo_db()
    _init_runs_table()
    with coordination.SessionLocal() as db:
        coordination._accessible_event(db, event_id, operator_id)
        row = db.get(SimulationRunRecord, run_id)
        if row is None or row.event_id != event_id:
            raise HTTPException(status_code=404, detail="Run not found in event")
        return {
            **_run_data(row),
            "archived_intents": json.loads(row.saved_intents_json) if row.saved_intents_json else None,
            "archived_result": json.loads(row.saved_analysis_json) if row.saved_analysis_json else None,
        }


@router.post("/events/{event_id}/rerun", summary="Archive this demo run and restart a future simulation")
async def rerun_event(
    event_id: str,
    request: RerunRequest,
    if_match: int = Header(ge=0, alias="If-Match"),
    operator_id: str = Depends(coordination._authenticated_operator),
):
    coordination._initialize_demo_db()
    _init_runs_table()
    with coordination.SessionLocal() as db:
        event = coordination._accessible_event(db, event_id, operator_id)
        coordination._check_current_version(db, event, if_match)
        active = _active_items(db, event_id)
        epoch = analysis._get_or_create_epoch(db, event_id, active)
        scenario_type = scenario_for_event(db, event_id)
        pair_ids = (event.object_a_norad_id, event.object_b_norad_id)

    # Snapshot the old predictions before changing the epoch or intent status.
    archive = await run_in_threadpool(
        _archive_analysis, event_id, if_match, epoch, active, scenario_type, pair_ids
    )
    old_intents = [
        {**plan, "planned_at_utc": _datetime(plan["planned_at_utc"])}
        for _, plan in sorted(active.items())
    ]
    new_epoch = datetime.now(timezone.utc) + timedelta(minutes=request.lead_minutes)
    now = datetime.now(timezone.utc)

    with coordination.SessionLocal() as db:
        event = coordination._accessible_event(db, event_id, operator_id)
        coordination._check_current_version(db, event, if_match)
        epoch_row = db.get(analysis.DemoAnalysisEpoch, event_id)
        if epoch_row is None or coordination._as_utc(epoch_row.epoch_utc) != epoch:
            raise HTTPException(status_code=409, detail="Simulation epoch changed. Refresh and retry.")
        current = _ensure_initial_run(db, event_id, epoch)
        if current.archived_at_utc is not None:
            raise HTTPException(status_code=409, detail="Simulation run was already archived")

        # Compare-and-swap is atomic across concurrent operator requests.
        coordination._advance_version(db, event_id, if_match)

        # Retain historical intent records. Already withdrawn intents stay withdrawn; active ones become archived.
        intents = db.query(coordination.CoordinationIntent).filter_by(event_id=event_id).all()
        if intents:
            lifecycle = {
                row.intent_id: row for row in db.query(coordination.CoordinationIntentLifecycle)
                .filter(coordination.CoordinationIntentLifecycle.intent_id.in_(
                    [intent.intent_id for intent in intents]
                )).all()
            }
            for intent in intents:
                row = lifecycle.get(intent.intent_id)
                if row is None:
                    db.add(coordination.CoordinationIntentLifecycle(
                        intent_id=intent.intent_id, status="archived", updated_at_utc=now,
                    ))
                elif row.status not in ("withdrawn", "archived"):
                    row.status = "archived"
                    row.updated_at_utc = now

        current.archived_at_utc = now
        current.event_version_at_archive = if_match
        current.saved_intents_json = json.dumps(old_intents)
        current.saved_analysis_json = json.dumps(archive, default=str)
        epoch_row.epoch_utc = new_epoch
        db.add(SimulationRunRecord(
            run_id=str(uuid4()), event_id=event_id,
            run_number=current.run_number + 1,
            epoch_utc=new_epoch, created_at_utc=now,
        ))
        db.commit()
        run_number = current.run_number + 1

    return {
        "event_id": event_id,
        "event_version": if_match + 1,
        "run_number": run_number,
        "analysis_epoch_utc": new_epoch.isoformat(),
        "lead_minutes": request.lead_minutes,
        "scenario": pair_summary(new_epoch, scenario_type, *pair_ids),
        "previous_run_archived": True,
        "previous_active_intents_archived": len(old_intents),
        "message": (
            "Existing event reused with a new future synthetic run. Previous run and "
            "intents are archived; old intents are excluded from live analysis. "
            "Both operators see the new event version. The epoch is not the TCA."
        ),
    }
