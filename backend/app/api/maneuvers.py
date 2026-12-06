"""Research-only API for multi-scenario hypothetical maneuver ranking.

POST /api/v1/maneuvers/rank accepts externally supplied orbit solutions.
GET  /api/v1/maneuvers/demo evaluates a reproducible synthetic example.

This service does NOT authenticate satellite ownership, issue maneuvers,
quantify collision probability, or establish operational safety. Do not
expose it to untrusted users until authorization and resource limits are added.
"""

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime, BaseModel, Field

from app.models.orbit_solution import OrbitSolution
from app.services.maneuver_ranking_with_secondary import rank_maneuvers_with_secondary


router = APIRouter(prefix="/api/v1/maneuvers", tags=["Maneuver analysis"])


class ManeuverCandidate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    direction: Literal[
        "prograde", "retrograde", "radial_out", "radial_in",
        "normal_plus", "normal_minus",
    ]
    delta_v_m_s: float = Field(gt=0, le=10, allow_inf_nan=False)


class OrbitScenario(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    object_a: OrbitSolution
    object_b: OrbitSolution
    neighbors: list[OrbitSolution] = Field(min_length=1, max_length=8)


class ManeuverRankingRequest(BaseModel):
    scenarios: list[OrbitScenario] = Field(min_length=1, max_length=3)
    burn_time: AwareDatetime
    candidates: list[ManeuverCandidate] = Field(
        default_factory=lambda: [
            ManeuverCandidate(name="Small prograde", direction="prograde", delta_v_m_s=0.1),
            ManeuverCandidate(name="Small retrograde", direction="retrograde", delta_v_m_s=0.1),
        ],
        min_length=1,
        max_length=4,
    )
    evaluation_minutes: int = Field(default=2, ge=1, le=20)
    step_seconds: int = Field(default=60, ge=10, le=600)
    threshold_km: float = Field(default=0.02, gt=0, allow_inf_nan=False)


async def _run_analysis(request: ManeuverRankingRequest) -> dict:
    """Use a worker thread so propagation does not block FastAPI's event loop."""
    names = [item.name for item in request.scenarios]
    if len(set(names)) != len(names):
        raise HTTPException(status_code=422, detail="Scenario names must be unique")

    scenario_pairs = {
        item.name: (item.object_a, item.object_b)
        for item in request.scenarios
    }
    neighbors = {
        item.name: item.neighbors
        for item in request.scenarios
    }
    try:
        return await run_in_threadpool(
            rank_maneuvers_with_secondary,
            scenarios=scenario_pairs,
            neighbors_by_scenario=neighbors,
            burn_time=request.burn_time,
            candidates=[item.model_dump() for item in request.candidates],
            evaluation_minutes=request.evaluation_minutes,
            step_seconds=request.step_seconds,
            threshold_km=request.threshold_km,
        )
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/rank", summary="Rank hypothetical maneuvers over supplied orbital scenarios")
async def rank_maneuvers(request: ManeuverRankingRequest):
    """The caller supplies every orbit and every nearby object to screen."""
    return await _run_analysis(request)


def _demo_solution(norad_id: int, x_km: float, y_km: float, *, label: str) -> OrbitSolution:
    """Simple nearby synthetic orbits, with no relationship to real spacecraft."""
    epoch = datetime(2026, 11, 8, tzinfo=timezone.utc)
    return OrbitSolution(
        solution_id=f"demo-{label}-{norad_id}",
        norad_id=norad_id,
        source_id="controlled_demo",
        dependency_group="controlled_demo",
        source_kind="simulation",
        epoch_utc=epoch,
        frame="GCRS",
        representation="STATE_VECTOR",
        data={
            "position_km": {"x": x_km, "y": y_km, "z": 0.0},
            "velocity_km_s": {"vx": 0.0, "vy": 7.546, "vz": 0.0},
        },
        is_hypothetical=True,
    )


@router.get("/demo", summary="Run the controlled three-object maneuver demonstration")
async def maneuver_demo():
    """Reproducible sample for browser testing, without live catalog requests."""
    a = _demo_solution(10001, 7000.0, 0.0, label="a")
    b = _demo_solution(10002, 7000.0, 0.025, label="b")
    c = _demo_solution(10003, 7000.0, -0.03, label="c")
    alternative_a = _demo_solution(10001, 7000.005, 0.0, label="alt-a")
    request = ManeuverRankingRequest(
        scenarios=[
            OrbitScenario(name="original", object_a=a, object_b=b, neighbors=[c]),
            OrbitScenario(name="hypothetical", object_a=alternative_a, object_b=b, neighbors=[c]),
        ],
        burn_time=a.epoch_utc + timedelta(seconds=30),
        candidates=[
            ManeuverCandidate(name="Prograde 0.1", direction="prograde", delta_v_m_s=0.1),
            ManeuverCandidate(name="Retrograde 0.1", direction="retrograde", delta_v_m_s=0.1),
        ],
        evaluation_minutes=2,
        step_seconds=60,
        threshold_km=0.02,
    )
    return await _run_analysis(request)
