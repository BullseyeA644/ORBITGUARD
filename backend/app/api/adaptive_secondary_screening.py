"""Step 39: authenticated, read-only, bounded adaptive secondary screening."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
from app.services.synthetic_approach import scenario_for_event, converging_pair
from app.services.adaptive_secondary_screening import build_adaptive_secondary_screening

router = APIRouter(prefix="/api/v1/coordination", tags=["Adaptive secondary screening"])


@router.get("/events/{event_id}/secondary-screening/adaptive",
            summary="Extend secondary screening to a maximum 60-minute window")
async def adaptive_secondary_screening(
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
        selected = analysis._demo_pair(epoch, scenario_type, *pair_ids)
        anchor_pair = selected if pair_ids == (10001, 10002) else converging_pair(epoch)
        return build_adaptive_secondary_screening(
            event_id=event_id, event_version=version,
            start=datetime.fromisoformat(primary["evaluation_start_utc"]),
            end=datetime.fromisoformat(primary["evaluation_end_utc"]),
            pair_ids=pair_ids, pair_states=selected,
            catalogue_anchor_pair=anchor_pair,
            primary_cases=primary["cases"], active_intents=active,
        )
    try:
        result = await run_in_threadpool(calculate)
    except (ValueError, RuntimeError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    with coordination.SessionLocal() as db:
        latest = coordination._accessible_event(db, event_id, operator_id)
        if latest.version != version:
            raise HTTPException(status_code=409, detail="Event changed during adaptive screening. Refresh.")
    return result
