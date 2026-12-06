"""Step 41A: authenticated read-only solution disagreement exercise.

GET /api/v1/coordination/events/{event_id}/multi-source/assessment
"""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
from app.services.synthetic_approach import scenario_for_event
from app.services.multi_source_assessment import build_multi_source_assessment

router = APIRouter(prefix="/api/v1/coordination", tags=["Multi-source assessment (synthetic)"])


@router.get("/events/{event_id}/multi-source/assessment",
            summary="Compare nominal and alternate synthetic orbit solutions across four cases")
async def multi_source_assessment(
    event_id: str,
    operator_id: str = Depends(coordination._authenticated_operator),
):
    coordination._initialize_demo_db()
    with coordination.SessionLocal() as db:
        event = coordination._accessible_event(db, event_id, operator_id)
        version = event.version
        active = analysis._active_intents(db, event_id)
        epoch = analysis._get_or_create_epoch(db, event_id, active)
        scenario_type = scenario_for_event(db, event_id)
        pair_ids = (event.object_a_norad_id, event.object_b_norad_id)

    def calculate():
        primary = analysis._calculate(event_id, version, epoch, active, scenario_type, pair_ids)
        orbit_a, orbit_b = analysis._demo_pair(epoch, scenario_type, *pair_ids)
        return build_multi_source_assessment(
            primary=primary, orbit_a=orbit_a, orbit_b=orbit_b, active=active,
        )

    try:
        result = await run_in_threadpool(calculate)
    except (RuntimeError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    with coordination.SessionLocal() as db:
        latest = coordination._accessible_event(db, event_id, operator_id)
        if latest.version != version:
            raise HTTPException(status_code=409, detail="Event changed during multi-source assessment. Refresh.")
    return result
