"""Create fresh, shared *synthetic* coordination events for the local demo.

This endpoint creates only the existing fixed two-object test scenario. Both
operators use the same event ID, and the server stores one immutable orbital
epoch per event. It does NOT fetch a new real conjunction or command satellites.
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Literal

from app.api import coordination
from app.api.coordination_analysis import DemoAnalysisEpoch
from app.db.database import Base
from app.services.fleet_pair_orbits import FLEET_PAIR_SCENARIO, valid_pair, pair_summary
from app.services.synthetic_approach import (
    DemoScenarioConfig, SCENARIO_APPROACH, PRESET_DEFINITIONS, PRESET_BY_ID, scenario_summary,
)


router = APIRouter(prefix="/api/v1/coordination", tags=["Operator coordination"])

# With an epoch 15 minutes in the future, a new demo event has a roughly
# 30-minute test horizon. The UI defaults to a burn inside that window.
DEMO_LEAD_MINUTES = 15


def _ensure_epoch_table() -> None:
    Base.metadata.create_all(
        bind=coordination.engine,
        tables=[DemoAnalysisEpoch.__table__, DemoScenarioConfig.__table__],
    )


def _event_item(event, epoch: datetime | None, scenario_type: str | None = None) -> dict:
    return {
        "event_id": event.event_id,
        "version": event.version,
        "object_a_norad_id": event.object_a_norad_id,
        "object_b_norad_id": event.object_b_norad_id,
        "analysis_epoch_utc": coordination._as_utc(epoch).isoformat() if epoch else None,
        "synthetic_demo": True,
        "scenario_type": scenario_type,
    }


@router.get("/events", summary="List shared synthetic events for this operator")
def list_demo_events(operator_id: str = Depends(coordination._authenticated_operator)):
    coordination._initialize_demo_db()
    _ensure_epoch_table()
    with coordination.SessionLocal() as db:
        events = db.query(coordination.CoordinationEvent).all()
        epochs = {row.event_id: row.epoch_utc for row in db.query(DemoAnalysisEpoch).all()}
        scenarios = {row.event_id: row.scenario_type for row in db.query(DemoScenarioConfig).all()}
        visible = []
        for event in events:
            try:
                coordination._accessible_event(db, event.event_id, operator_id)
            except HTTPException as exc:
                if exc.status_code == 403:
                    continue
                raise
            visible.append(_event_item(event, epochs.get(event.event_id), scenarios.get(event.event_id)))
        visible.sort(key=lambda item: (item["analysis_epoch_utc"] or "", item["event_id"]), reverse=True)
        return {"events": visible, "count": len(visible)}


@router.post("/events", status_code=201,
             summary="Create a fresh future-epoch synthetic event for both demo operators")
def create_demo_event(operator_id: str = Depends(coordination._authenticated_operator)):
    coordination._initialize_demo_db()
    _ensure_epoch_table()
    with coordination.SessionLocal() as db:
        # The pair and its owners are fixed for the local synthetic demonstration.
        for norad_id, owner_id in ((10001, "operator_a"), (10002, "operator_b")):
            ownership = db.get(coordination.DemoOwnership, norad_id)
            if ownership is None or ownership.operator_id != owner_id:
                raise HTTPException(
                    status_code=409,
                    detail="Synthetic ownership configuration has changed. Cannot create demo event.",
                )
        if operator_id not in ("operator_a", "operator_b"):
            raise HTTPException(status_code=403, detail="Only demo participants can create events")

        event_id = f"DEMO-{uuid4().hex[:10].upper()}"
        # In the unlikely case of an ID collision, use a fresh ID.
        while db.get(coordination.CoordinationEvent, event_id) is not None:
            event_id = f"DEMO-{uuid4().hex[:10].upper()}"
        epoch = datetime.now(timezone.utc) + timedelta(minutes=DEMO_LEAD_MINUTES)
        event = coordination.CoordinationEvent(
            event_id=event_id,
            object_a_norad_id=10001,
            object_b_norad_id=10002,
            version=0,
        )
        db.add(event)
        db.flush()
        db.add(DemoAnalysisEpoch(event_id=event_id, epoch_utc=epoch))
        db.add(DemoScenarioConfig(event_id=event_id, scenario_type=SCENARIO_APPROACH))
        db.commit()
        return {
            **_event_item(event, epoch, SCENARIO_APPROACH),
            "event_version": 0,
            "created_by_operator_id": operator_id,
            "scenario": scenario_summary(epoch, SCENARIO_APPROACH),
            "message": (
                "Future-epoch converging synthetic encounter created. Satellites begin kilometres apart "
                "and approach an interior TCA about 10 minutes after the orbit epoch. "
                "Both operators share this event, and its baseline window stays fixed across intent revisions."
            ),
        }


class FleetPairEventRequest(BaseModel):
    """Choose a specific operator-owned A/B pair for a synthetic what-if event."""
    object_a_norad_id: int = Field(gt=0)
    object_b_norad_id: int = Field(gt=0)
    epoch_lead_minutes: Literal[15, 30, 60, 120] = 30


@router.post("/events/pairs", status_code=201,
             summary="Create a shared event for a selected operator A / operator B pair")
def create_pair_event(request: FleetPairEventRequest,
                      operator_id: str = Depends(coordination._authenticated_operator)):
    coordination._initialize_demo_db()
    _ensure_epoch_table()
    a_id, b_id = request.object_a_norad_id, request.object_b_norad_id
    if not valid_pair(a_id, b_id):
        raise HTTPException(status_code=422, detail=(
            "Select one Operator A satellite (A1/A2/A3) and one Operator B "
            "satellite (B1/B2/B3). Debris cannot maneuver."))
    with coordination.SessionLocal() as db:
        for norad_id, expected_owner in ((a_id, "operator_a"), (b_id, "operator_b")):
            row = db.get(coordination.DemoOwnership, norad_id)
            if row is None or row.operator_id != expected_owner:
                raise HTTPException(status_code=409, detail="Fleet ownership does not match the database")
        if operator_id not in ("operator_a", "operator_b"):
            raise HTTPException(status_code=403, detail="Operator is not a fleet participant")
        epoch = datetime.now(timezone.utc) + timedelta(minutes=request.epoch_lead_minutes)
        event_id = f"DEMO-{uuid4().hex[:10].upper()}"
        while db.get(coordination.CoordinationEvent, event_id) is not None:
            event_id = f"DEMO-{uuid4().hex[:10].upper()}"
        scenario_type = (SCENARIO_APPROACH if (a_id, b_id) == (10001, 10002)
                         else FLEET_PAIR_SCENARIO)
        event = coordination.CoordinationEvent(
            event_id=event_id, object_a_norad_id=a_id,
            object_b_norad_id=b_id, version=0,
        )
        db.add(event)
        db.flush()
        db.add(DemoAnalysisEpoch(event_id=event_id, epoch_utc=epoch))
        db.add(DemoScenarioConfig(event_id=event_id, scenario_type=scenario_type))
        db.commit()
        return {
            **_event_item(event, epoch, scenario_type),
            "event_version": 0,
            "created_by_operator_id": operator_id,
            "scenario": pair_summary(epoch, scenario_type, a_id, b_id),
            "note": ("Synthetic catalogue pair selected; not necessarily a close encounter. "
                     "Only this pair is eligible for maneuvers in this event, "
                     "and each operator owns its own satellite."),
        }


class PresetEventRequest(BaseModel):
    epoch_lead_minutes: Literal[15, 30, 60, 120] = 30


@router.get("/presentation-presets", summary="List three reproducible presentation scenarios")
def list_preset_events(operator_id: str = Depends(coordination._authenticated_operator)):
    """The presets are published configuration, not live conjunction alerts."""
    if operator_id not in ("operator_a", "operator_b"):
        raise HTTPException(status_code=403, detail="Demo operator required")
    return {"presets": list(PRESET_DEFINITIONS), "count": len(PRESET_DEFINITIONS)}


@router.post("/events/presets/{preset_id}", status_code=201,
             summary="Create a shared, future-epoch presentation scenario")
def create_preset_event(preset_id: str, request: PresetEventRequest,
                        operator_id: str = Depends(coordination._authenticated_operator)):
    preset = PRESET_BY_ID.get(preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail="Unknown presentation preset")
    coordination._initialize_demo_db()
    _ensure_epoch_table()
    if operator_id not in ("operator_a", "operator_b"):
        raise HTTPException(status_code=403, detail="Demo operator required")
    with coordination.SessionLocal() as db:
        for norad_id, owner in ((10001, "operator_a"), (10002, "operator_b")):
            row = db.get(coordination.DemoOwnership, norad_id)
            if row is None or row.operator_id != owner:
                raise HTTPException(status_code=409, detail="Demo fleet ownership mismatch")
        event_id = f"DEMO-{uuid4().hex[:10].upper()}"
        while db.get(coordination.CoordinationEvent, event_id) is not None:
            event_id = f"DEMO-{uuid4().hex[:10].upper()}"
        epoch = datetime.now(timezone.utc) + timedelta(minutes=request.epoch_lead_minutes)
        event = coordination.CoordinationEvent(
            event_id=event_id, object_a_norad_id=10001,
            object_b_norad_id=10002, version=0,
        )
        db.add(event)
        db.flush()
        db.add(DemoAnalysisEpoch(event_id=event_id, epoch_utc=epoch))
        db.add(DemoScenarioConfig(event_id=event_id, scenario_type=preset["scenario_type"]))
        db.commit()
        return {
            **_event_item(event, epoch, preset["scenario_type"]),
            "event_version": 0,
            "created_by_operator_id": operator_id,
            "preset_id": preset_id,
            "scenario": scenario_summary(epoch, preset["scenario_type"]),
            "message": "A future synthetic scenario was created for both operators; no spacecraft maneuver was submitted.",
        }
