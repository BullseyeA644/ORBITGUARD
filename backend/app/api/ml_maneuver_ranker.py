"""Read-only authenticated ML shortlisting for hypothetical demo maneuvers."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

import app.api.coordination as coordination
import app.api.coordination_analysis as analysis
from app.services.synthetic_approach import scenario_for_event
from app.services.ml_maneuver_ranker import rank_candidates

router = APIRouter(prefix='/api/v1/coordination', tags=['ML maneuver shortlisting (synthetic)'])


@router.get('/events/{event_id}/ml/maneuver-rankings',
            summary='Train surrogate, shortlist candidate burns, verify with numerical two-body solver')
async def ml_maneuver_rankings(event_id: str,
                               operator_id: str = Depends(coordination._authenticated_operator)):
    coordination._initialize_demo_db()
    with coordination.SessionLocal() as db:
        event = coordination._accessible_event(db, event_id, operator_id)
        version = event.version
        active = analysis._active_intents(db, event_id)
        epoch = analysis._get_or_create_epoch(db, event_id, active)
        scenario_type = scenario_for_event(db, event_id)
        pair_ids = (event.object_a_norad_id, event.object_b_norad_id)
        owned_id = pair_ids[0] if operator_id == 'operator_a' else pair_ids[1]
        ownership = db.get(coordination.DemoOwnership, owned_id)
        if ownership is None or ownership.operator_id != operator_id:
            raise HTTPException(status_code=403, detail='Only a satellite owner can rank its own maneuvers')

    def run():
        primary = analysis._calculate(event_id, version, epoch, active, scenario_type, pair_ids)
        pair = analysis._demo_pair(epoch, scenario_type, *pair_ids)
        return rank_candidates(primary=primary, pair_states=pair, active=active, owner_id=owned_id)

    try:
        result = await run_in_threadpool(run)
    except (RuntimeError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with coordination.SessionLocal() as db:
        latest = coordination._accessible_event(db, event_id, operator_id)
        if latest.version != version:
            raise HTTPException(status_code=409, detail='Event updated during ML ranking. Refresh and retry.')
    return result
