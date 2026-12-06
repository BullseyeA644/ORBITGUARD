
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    String, Integer, Float, Boolean,
    ForeignKey, JSON
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class SimulationRun(Base):
    __tablename__ = "simulation_runs"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4())
    )

    created_at_utc: Mapped[str] = mapped_column(
        String(40),
        default=utc_now
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default="completed"
    )

    checked_objects: Mapped[int] = mapped_column(Integer)
    pairs_checked: Mapped[int] = mapped_column(Integer)
    pairs_excluded: Mapped[int] = mapped_column(Integer)

    duration_minutes: Mapped[int] = mapped_column(Integer)
    threshold_km: Mapped[float] = mapped_column(Float)

    extra_data: Mapped[dict] = mapped_column(
        JSON,
        default=dict
    )


class ConjunctionEvent(Base):
    __tablename__ = "conjunction_events"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4())
    )

    simulation_run_id: Mapped[str] = mapped_column(
        ForeignKey("simulation_runs.id")
    )

    object_a_id: Mapped[int] = mapped_column(Integer)
    object_b_id: Mapped[int] = mapped_column(Integer)

    tca_utc: Mapped[str] = mapped_column(String(40))
    miss_distance_km: Mapped[float] = mapped_column(Float)
    relative_speed_km_s: Mapped[float] = mapped_column(Float)

    screening_triggered: Mapped[bool] = mapped_column(Boolean)

    source_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )

    scenario_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )

    extra_data: Mapped[dict] = mapped_column(
        JSON,
        default=dict
    )
