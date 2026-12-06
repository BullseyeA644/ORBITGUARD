
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query

from app.api._celestrak import load_space_objects
from app.providers.celestrak import fetch_space_objects
from app.services.conjunction_detector import find_closest_approach
from app.services.traffic_screening import screen_traffic
from app.services.assembly_registry import excluded_pairs_for
from app.db.database import SessionLocal
from app.db.tables import SimulationRun, ConjunctionEvent
from sqlalchemy import select
KNOWN_SAME_ASSEMBLY_PAIRS = {
    frozenset({25544, 36086})  # ISS and POISK
}


router = APIRouter(
    prefix="/api/v1/conjunctions",
    tags=["Conjunctions"]
)


@router.get("/closest")
async def get_closest_approach(
    norad_id_a: int,
    norad_id_b: int,
    duration_minutes: int = Query(default=90, ge=1, le=1440)
):
    if norad_id_a == norad_id_b:
        raise HTTPException(
            status_code=400,
            detail="Choose two different objects"
        )
    if frozenset({norad_id_a, norad_id_b}) in KNOWN_SAME_ASSEMBLY_PAIRS:
       return {
        "status": "excluded",
        "reason": "Known components of the same spacecraft assembly",
        "screening_triggered": False
    }    

    objects = await load_space_objects(fetch_space_objects)

    object_map = {obj.norad_id: obj for obj in objects}

    a = object_map.get(norad_id_a)
    b = object_map.get(norad_id_b)

    if a is None or b is None:
        raise HTTPException(
            status_code=404,
            detail="Object not found in the current CelesTrak group"
        )

    return find_closest_approach(
        a,
        b,
        datetime.now(timezone.utc),
        duration_minutes=duration_minutes
    )

@router.get("/scan")
async def scan_conjunctions(
    max_objects: int = Query(default=10, ge=2, le=20),
    duration_minutes: int = Query(default=15, ge=1, le=120),
    threshold_km: float = Query(default=10.0, gt=0)
):
    objects = await load_space_objects(fetch_space_objects)

    results = screen_traffic(
        objects,
        max_objects=max_objects,
        duration_minutes=duration_minutes,
        screening_threshold_km=threshold_km,
        excluded_pairs=excluded_pairs_for(objects)
    )

    return results

@router.post("/scan-and-save")
async def scan_and_save(
    max_objects: int = Query(default=10, ge=2, le=20),
    duration_minutes: int = Query(default=15, ge=1, le=120),
    threshold_km: float = Query(default=10.0, gt=0)
):
    # 1. Fetch real orbital data
    objects = await load_space_objects(fetch_space_objects)

    # 2. Run our existing conjunction screening
    results = screen_traffic(
        objects,
        max_objects=max_objects,
        duration_minutes=duration_minutes,
        screening_threshold_km=threshold_km,
        excluded_pairs=excluded_pairs_for(objects)
    )

    # 3. Open SQLite database session
    with SessionLocal() as db:

        # 4. Create one simulation record
        run = SimulationRun(
            checked_objects=results["checked_objects"],
            pairs_checked=results["pairs_checked"],
            pairs_excluded=results["pairs_excluded"],
            duration_minutes=duration_minutes,
            threshold_km=threshold_km,
            extra_data={
                "source": "celestrak",
                "errors": results["errors"]
            }
        )

        db.add(run)
        db.flush()

        # 5. Save each detected conjunction
        for event in results["events"]:
            db_event = ConjunctionEvent(
                simulation_run_id=run.id,
                object_a_id=event["object_a"]["norad_id"],
                object_b_id=event["object_b"]["norad_id"],
                tca_utc=event["tca_utc"],
                miss_distance_km=event["miss_distance_km"],
                relative_speed_km_s=event["relative_speed_km_s"],
                screening_triggered=event["screening_triggered"],
                source_id="celestrak",
                scenario_id="celestrak_stations",
                extra_data={
                    "object_a_name": event["object_a"]["name"],
                    "object_b_name": event["object_b"]["name"],
                    "reference_frame": event.get("reference_frame"),
                    "method": event.get("method")
                }
            )
            db.add(db_event)

        # 6. Save everything permanently
        db.commit()

        return {
            "simulation_id": run.id,
            "saved_events": len(results["events"]),
            "results": results
        }

@router.get("/history")
def get_simulation_history():

    with SessionLocal() as db:

        statement = (
            select(SimulationRun)
            .order_by(SimulationRun.created_at_utc.desc())
            .limit(20)
        )

        runs = db.scalars(statement).all()

        history = []

        for run in runs:
            history.append({
                "simulation_id": run.id,
                "created_at_utc": run.created_at_utc,
                "status": run.status,
                "checked_objects": run.checked_objects,
                "pairs_checked": run.pairs_checked,
                "pairs_excluded": run.pairs_excluded,
                "duration_minutes": run.duration_minutes,
                "threshold_km": run.threshold_km
            })

        return {
            "count": len(history),
            "simulations": history
        }

@router.get("/history/{simulation_id}")
def get_simulation_details(simulation_id: str):

    with SessionLocal() as db:

        # Find the requested simulation
        run = db.get(SimulationRun, simulation_id)

        if run is None:
            raise HTTPException(
                status_code=404,
                detail="Simulation not found"
            )

        # Find conjunctions belonging to this simulation
        statement = (
            select(ConjunctionEvent)
            .where(
                ConjunctionEvent.simulation_run_id == simulation_id
            )
            .order_by(ConjunctionEvent.tca_utc)
        )

        events = db.scalars(statement).all()

        return {
            "simulation_id": run.id,
            "created_at_utc": run.created_at_utc,
            "status": run.status,
            "checked_objects": run.checked_objects,
            "pairs_checked": run.pairs_checked,
            "pairs_excluded": run.pairs_excluded,
            "duration_minutes": run.duration_minutes,
            "threshold_km": run.threshold_km,
            "event_count": len(events),
            "events": [
                {
                    "event_id": event.id,
                    "object_a_id": event.object_a_id,
                    "object_b_id": event.object_b_id,
                    "tca_utc": event.tca_utc,
                    "miss_distance_km": event.miss_distance_km,
                    "relative_speed_km_s": event.relative_speed_km_s,
                    "source_id": event.source_id,
                    "scenario_id": event.scenario_id
                }
                for event in events
            ]
        }

    
