"""OrbitGuard V1 local-demo coordination API.

Two independent demo operators submit, revise, withdraw, and view
*planned intents* for the same synthetic conjunction event. Ownership is enforced server-side using operator
credentials configured in environment variables.

NOT a real spacecraft-control interface, operational authentication system,
or automatic trajectory reanalysis. Only a fixed synthetic demo is seeded.
"""

from datetime import datetime, timezone
from os import getenv
from secrets import compare_digest
from threading import Lock
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Security
from fastapi.security import APIKeyHeader
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy import DateTime, ForeignKey, Integer, String, update
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base, SessionLocal, engine
from app.services.fleet_registry import FLEET, OWNED_SATELLITES


router = APIRouter(prefix="/api/v1/coordination", tags=["Operator coordination"])
_api_key_header = APIKeyHeader(name="X-Operator-Key", auto_error=False)
_init_lock = Lock()
_initialized = False


class DemoOperator(Base):
    __tablename__ = "coord_demo_operators"

    operator_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)


class DemoOwnership(Base):
    __tablename__ = "coord_demo_ownership"

    norad_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    operator_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("coord_demo_operators.operator_id"), nullable=False
    )


class CoordinationEvent(Base):
    __tablename__ = "coord_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    object_a_norad_id: Mapped[int] = mapped_column(Integer, nullable=False)
    object_b_norad_id: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CoordinationIntent(Base):
    __tablename__ = "coord_intents"

    intent_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("coord_events.event_id"), nullable=False
    )
    operator_id: Mapped[str] = mapped_column(String(32), nullable=False)
    norad_id: Mapped[int] = mapped_column(Integer, nullable=False)
    direction: Mapped[str] = mapped_column(String(20), nullable=False)
    delta_v_m_s: Mapped[float] = mapped_column(nullable=False)
    planned_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CoordinationIntentLifecycle(Base):
    """Adds withdrawal status without altering the existing Step 21 SQLite table.

    Existing intents without a row here remain active/planned. The original
    intent row retains the last submitted or revised maneuver parameters.
    """

    __tablename__ = "coord_intent_lifecycle"

    intent_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("coord_intents.intent_id"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    updated_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class SubmitIntent(BaseModel):
    norad_id: int = Field(gt=0)
    direction: Literal[
        "prograde", "retrograde", "radial_out", "radial_in",
        "normal_plus", "normal_minus",
    ]
    delta_v_m_s: float = Field(gt=0, le=10, allow_inf_nan=False)
    planned_at_utc: AwareDatetime


class ReviseIntent(BaseModel):
    """Partial replacement. At least one actual field must be supplied."""

    direction: Literal[
        "prograde", "retrograde", "radial_out", "radial_in",
        "normal_plus", "normal_minus",
    ] | None = None
    delta_v_m_s: float | None = Field(default=None, gt=0, le=10, allow_inf_nan=False)
    planned_at_utc: AwareDatetime | None = None

    @model_validator(mode="after")
    def require_non_null_update(self):
        if not self.model_fields_set:
            raise ValueError("Supply at least one field to update")
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("Updated fields must not be null")
        return self


def _as_utc(value: datetime) -> datetime:
    """SQLite may return a naive datetime originally stored as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _initialize_demo_db() -> None:
    """Idempotent seeding of two *synthetic* owners and one synthetic event."""
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        Base.metadata.create_all(
            bind=engine,
            tables=[
                DemoOperator.__table__, DemoOwnership.__table__,
                CoordinationEvent.__table__, CoordinationIntent.__table__,
                CoordinationIntentLifecycle.__table__,
            ],
        )
        with SessionLocal() as db:
            if db.get(DemoOperator, "operator_a") is None:
                db.add(DemoOperator(operator_id="operator_a", display_name="Demo Operator A"))
            if db.get(DemoOperator, "operator_b") is None:
                db.add(DemoOperator(operator_id="operator_b", display_name="Demo Operator B"))
            db.flush()
            # All six demo satellites now have verified synthetic owners.
            # Intent creation still requires membership in the selected event pair.
            for norad_id, owner_id in OWNED_SATELLITES.items():
                owner = db.get(DemoOwnership, norad_id)
                if owner is None:
                    db.add(DemoOwnership(norad_id=norad_id, operator_id=owner_id))
                elif owner.operator_id != owner_id:
                    raise RuntimeError(
                        f"Fleet ownership mismatch for synthetic object {norad_id}; "
                        "check existing coordination data before continuing"
                    )
            if db.get(CoordinationEvent, "DEMO-001") is None:
                db.add(CoordinationEvent(
                    event_id="DEMO-001", object_a_norad_id=10001,
                    object_b_norad_id=10002, version=0,
                ))
            db.commit()
        _initialized = True


def _authenticated_operator(api_key: str | None = Security(_api_key_header)) -> str:
    key_a = getenv("ORBITGUARD_OPERATOR_A_KEY")
    key_b = getenv("ORBITGUARD_OPERATOR_B_KEY")
    if (not key_a or not key_b or len(key_a) < 16 or len(key_b) < 16
            or compare_digest(key_a, key_b)):
        raise HTTPException(
            status_code=503,
            detail="Configure two distinct operator keys (at least 16 characters) in environment variables",
        )
    if not api_key:
        raise HTTPException(status_code=401, detail="X-Operator-Key is required")
    if compare_digest(api_key, key_a):
        return "operator_a"
    if compare_digest(api_key, key_b):
        return "operator_b"
    raise HTTPException(status_code=401, detail="Invalid operator key")


def _accessible_event(db, event_id: str, operator_id: str) -> CoordinationEvent:
    event = db.get(CoordinationEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Coordination event not found")
    owners = (
        db.get(DemoOwnership, event.object_a_norad_id),
        db.get(DemoOwnership, event.object_b_norad_id),
    )
    if not any(owner is not None and owner.operator_id == operator_id for owner in owners):
        raise HTTPException(status_code=403, detail="Operator is not a participant in this event")
    return event


def _intent_dict(intent: CoordinationIntent, lifecycle: CoordinationIntentLifecycle | None = None) -> dict:
    planned = _as_utc(intent.planned_at_utc)
    created = _as_utc(intent.created_at_utc)
    return {
        "intent_id": intent.intent_id,
        "event_id": intent.event_id,
        "operator_id": intent.operator_id,
        "norad_id": intent.norad_id,
        "direction": intent.direction,
        "delta_v_m_s": intent.delta_v_m_s,
        "planned_at_utc": planned.isoformat(),
        "created_at_utc": created.isoformat(),
        "updated_at_utc": (
            _as_utc(lifecycle.updated_at_utc).isoformat() if lifecycle else created.isoformat()
        ),
        "status": lifecycle.status if lifecycle else "planned",
    }


def _owned_intent(db, event_id: str, intent_id: str, operator_id: str) -> CoordinationIntent:
    intent = db.get(CoordinationIntent, intent_id)
    if intent is None or intent.event_id != event_id:
        raise HTTPException(status_code=404, detail="Intent not found in this event")
    if intent.operator_id != operator_id:
        raise HTTPException(status_code=403, detail="Only the submitting operator may change this intent")
    ownership = db.get(DemoOwnership, intent.norad_id)
    if ownership is None or ownership.operator_id != operator_id:
        raise HTTPException(status_code=403, detail="Operator does not own the satellite")
    return intent


def _check_current_version(db, event: CoordinationEvent, expected_version: int) -> None:
    if event.version != expected_version:
        raise HTTPException(status_code=409, detail={
            "message": "Event changed. Read the latest event version and retry.",
            "current_version": event.version,
        })


def _advance_version(db, event_id: str, expected_version: int) -> None:
    """Atomic compare-and-swap, so concurrent writers cannot overwrite silently."""
    affected = db.execute(
        update(CoordinationEvent)
        .where(CoordinationEvent.event_id == event_id)
        .where(CoordinationEvent.version == expected_version)
        .values(version=CoordinationEvent.version + 1)
    )
    if affected.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Event version changed. Reload and retry.")


@router.get("/me", summary="Identify the operator from its API key")
def who_am_i(operator_id: str = Depends(_authenticated_operator)):
    _initialize_demo_db()
    with SessionLocal() as db:
        satellites = db.query(DemoOwnership).filter_by(operator_id=operator_id).all()
        return {
            "operator_id": operator_id,
            "owned_norad_ids": sorted(s.norad_id for s in satellites),
        }


@router.get("/fleet", summary="Show synthetic fleet ownership and current planning limitations")
def list_demo_fleet(operator_id: str = Depends(_authenticated_operator)):
    _initialize_demo_db()
    with SessionLocal() as db:
        owned = {row.norad_id: row.operator_id for row in db.query(DemoOwnership).all()}
    objects = []
    for entry in FLEET:
        norad_id = entry["norad_id"]
        registered_owner = owned.get(norad_id)
        if registered_owner != entry["operator_id"]:
            raise HTTPException(
                status_code=409,
                detail=f"Inconsistent synthetic ownership for object {norad_id}",
            )
        pair_only = norad_id in (10001, 10002)
        objects.append({
            **entry,
            "eligible_for_selected_pair_event": registered_owner is not None,
            "owned_by_current_operator": registered_owner == operator_id,
            "maneuver_enabled_for_current_demo_pair": (
                pair_only and registered_owner == operator_id
            ),
            "note": (
                "Editable for its owner when this satellite is selected in the event pair"
                if registered_owner is not None else "Debris is monitoring-only"
            ),
        })
    return {
        "operator_id": operator_id,
        "tracked_objects": len(objects),
        "registered_operator_satellites": len(OWNED_SATELLITES),
        "objects": objects,
        "synthetic_demo": True,
    }


@router.get("/events/{event_id}", summary="View a shared conjunction event")
def get_event(event_id: str, operator_id: str = Depends(_authenticated_operator)):
    _initialize_demo_db()
    with SessionLocal() as db:
        event = _accessible_event(db, event_id, operator_id)
        return {
            "event_id": event.event_id,
            "object_a_norad_id": event.object_a_norad_id,
            "object_b_norad_id": event.object_b_norad_id,
            "version": event.version,
            "synthetic_demo": True,
        }


@router.post("/events/{event_id}/intents", status_code=201,
             summary="Submit an intent for a satellite owned by this operator")
def submit_intent(
    event_id: str,
    request: SubmitIntent,
    operator_id: str = Depends(_authenticated_operator),
):
    _initialize_demo_db()
    with SessionLocal() as db:
        event = _accessible_event(db, event_id, operator_id)
        if request.norad_id not in (event.object_a_norad_id, event.object_b_norad_id):
            raise HTTPException(status_code=422, detail="Satellite is not part of this event")
        ownership = db.get(DemoOwnership, request.norad_id)
        if ownership is None or ownership.operator_id != operator_id:
            raise HTTPException(status_code=403, detail="You do not own this satellite")
        planned = request.planned_at_utc.astimezone(timezone.utc)
        if planned <= datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="Maneuver time must be in the future")
        intent = CoordinationIntent(
            intent_id=str(uuid4()),
            event_id=event_id,
            operator_id=operator_id,
            norad_id=request.norad_id,
            direction=request.direction,
            delta_v_m_s=request.delta_v_m_s,
            planned_at_utc=planned,
            created_at_utc=datetime.now(timezone.utc),
        )
        db.add(intent)
        db.execute(
            update(CoordinationEvent)
            .where(CoordinationEvent.event_id == event_id)
            .values(version=CoordinationEvent.version + 1)
        )
        db.commit()
        db.refresh(intent)
        db.refresh(event)
        return {"event_version": event.version, "intent": _intent_dict(intent)}


@router.get("/events/{event_id}/intents", summary="List authorized shared maneuver intents")
def list_intents(event_id: str, operator_id: str = Depends(_authenticated_operator)):
    _initialize_demo_db()
    with SessionLocal() as db:
        event = _accessible_event(db, event_id, operator_id)
        intents = (
            db.query(CoordinationIntent)
            .filter_by(event_id=event_id)
            .order_by(CoordinationIntent.created_at_utc, CoordinationIntent.intent_id)
            .all()
        )
        lifecycles = {
            state.intent_id: state
            for state in db.query(CoordinationIntentLifecycle)
            .filter(CoordinationIntentLifecycle.intent_id.in_([i.intent_id for i in intents]))
            .all()
        } if intents else {}
        return {
            "event_id": event_id,
            "event_version": event.version,
            "intents": [_intent_dict(intent, lifecycles.get(intent.intent_id)) for intent in intents],
            "synthetic_demo": True,
        }


@router.patch(
    "/events/{event_id}/intents/{intent_id}",
    summary="Revise your own planned intent; reject stale event versions",
)
def revise_intent(
    event_id: str,
    intent_id: str,
    request: ReviseIntent,
    expected_version: int = Header(ge=0, alias="If-Match"),
    operator_id: str = Depends(_authenticated_operator),
):
    _initialize_demo_db()
    with SessionLocal() as db:
        event = _accessible_event(db, event_id, operator_id)
        intent = _owned_intent(db, event_id, intent_id, operator_id)
        lifecycle = db.get(CoordinationIntentLifecycle, intent_id)
        if lifecycle is not None and lifecycle.status in ("withdrawn", "archived"):
            raise HTTPException(status_code=409, detail="Withdrawn or archived intents cannot be revised")
        _check_current_version(db, event, expected_version)

        planned = (
            request.planned_at_utc.astimezone(timezone.utc)
            if request.planned_at_utc is not None
            else _as_utc(intent.planned_at_utc)
        )
        if planned <= datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="Maneuver time must be in the future")

        direction = request.direction if request.direction is not None else intent.direction
        delta_v = request.delta_v_m_s if request.delta_v_m_s is not None else intent.delta_v_m_s
        unchanged = (
            direction == intent.direction
            and delta_v == intent.delta_v_m_s
            and planned == _as_utc(intent.planned_at_utc)
        )
        if unchanged:
            raise HTTPException(status_code=422, detail="At least one intent value must change")

        intent.direction = direction
        intent.delta_v_m_s = delta_v
        intent.planned_at_utc = planned
        now = datetime.now(timezone.utc)
        if lifecycle is None:
            lifecycle = CoordinationIntentLifecycle(
                intent_id=intent_id, status="planned", updated_at_utc=now
            )
            db.add(lifecycle)
        else:
            lifecycle.updated_at_utc = now
        _advance_version(db, event_id, expected_version)
        db.commit()
        db.refresh(event)
        db.refresh(intent)
        db.refresh(lifecycle)
        return {"event_version": event.version, "intent": _intent_dict(intent, lifecycle)}


@router.delete(
    "/events/{event_id}/intents/{intent_id}",
    summary="Withdraw your own planned intent while retaining its record",
)
def withdraw_intent(
    event_id: str,
    intent_id: str,
    expected_version: int = Header(ge=0, alias="If-Match"),
    operator_id: str = Depends(_authenticated_operator),
):
    _initialize_demo_db()
    with SessionLocal() as db:
        event = _accessible_event(db, event_id, operator_id)
        intent = _owned_intent(db, event_id, intent_id, operator_id)
        lifecycle = db.get(CoordinationIntentLifecycle, intent_id)
        if lifecycle is not None and lifecycle.status in ("withdrawn", "archived"):
            raise HTTPException(status_code=409, detail="Withdrawn or archived intents cannot be withdrawn again")
        _check_current_version(db, event, expected_version)

        now = datetime.now(timezone.utc)
        if lifecycle is None:
            lifecycle = CoordinationIntentLifecycle(
                intent_id=intent_id, status="withdrawn", updated_at_utc=now
            )
            db.add(lifecycle)
        else:
            lifecycle.status = "withdrawn"
            lifecycle.updated_at_utc = now
        _advance_version(db, event_id, expected_version)
        db.commit()
        db.refresh(event)
        db.refresh(intent)
        db.refresh(lifecycle)
        return {"event_version": event.version, "intent": _intent_dict(intent, lifecycle)}
