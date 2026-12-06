"""Step 43: authenticated, read-only real GP catalogue independent of DEMO events."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from app.api.coordination import _authenticated_operator
from app.services.real_gp_catalog import ProviderFetchError, get_station_catalog

router = APIRouter(prefix="/api/v1/coordination", tags=["Real orbital catalogue"])


@router.get("/real-data/stations", summary="Read cached CelesTrak real GP station elements")
async def real_station_orbital_elements(operator_id: str = Depends(_authenticated_operator)):
    # No event writes, maneuver writes or synthetic state conversion.
    try:
        return await run_in_threadpool(get_station_catalog)
    except ProviderFetchError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
