"""Read-only authenticated ten-object space traffic demonstration."""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
from app.services.fixed_window_evaluation import resolve_fixed_window
from app.services.synthetic_approach import scenario_for_event, converging_pair, SCENARIO_APPROACH, SCENARIO_LEGACY
from app.services.traffic_overview import build_traffic_overview

router = APIRouter(prefix="/api/v1/coordination", tags=["Space traffic overview"])


@router.get("/traffic/events/{event_id}/overview", summary="Screen ten simulated objects and show 3D trajectories")
async def traffic_overview(event_id: str,
                           samples: int = Query(default=91, ge=24, le=180),
                           operator_id: str = Depends(coordination._authenticated_operator)):
    coordination._initialize_demo_db()
    with coordination.SessionLocal() as db:
        event = coordination._accessible_event(db, event_id, operator_id)
        version = event.version
        active = analysis._active_intents(db, event_id)
        epoch = analysis._get_or_create_epoch(db, event_id, active)
        scenario = scenario_for_event(db, event_id)
        pair_ids = (event.object_a_norad_id, event.object_b_norad_id)

    selected = analysis._demo_pair(epoch, scenario, *pair_ids)
    window = await run_in_threadpool(resolve_fixed_window, selected[0], selected[1], epoch)
    # Catalogue A1/B1 always retain their own orbit states, even if the
    # selected event coordinates a different pair (A2/B3 etc.).
    pair = selected if pair_ids == (10001, 10002) else converging_pair(epoch)
    try:
        result = await run_in_threadpool(
            build_traffic_overview,
            event_id=event_id, event_version=version, epoch=window["start"],
            end=window["end"], pair=pair, samples=samples, selected_pair=pair_ids,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with coordination.SessionLocal() as db:
        latest = coordination._accessible_event(db, event_id, operator_id)
        if latest.version != version:
            raise HTTPException(status_code=409, detail="Event changed during traffic analysis. Refresh.")
    return result
