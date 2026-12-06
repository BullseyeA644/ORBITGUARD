"""Read-only real CelesTrak SGP4 screening; independent of DEMO events."""
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from app.api.coordination import _authenticated_operator
from app.services.real_gp_catalog import ProviderFetchError
from app.services.real_sgp4_screening import RealSgp4ScreeningError, screen_real_station_catalog
from app.services.real_adaptive_screening import screen_real_station_catalog_adaptive
from app.services.screening_review import summarize_screening

router = APIRouter(prefix='/api/v1/coordination', tags=['Real GP propagation'])


@router.get('/real-data/stations/screening', summary='Propagate cached real station elements with SGP4 and screen pairs')
async def real_station_sgp4_screening(operator_id: str = Depends(_authenticated_operator)):
    try:
        return await run_in_threadpool(screen_real_station_catalog)
    except (ProviderFetchError, RealSgp4ScreeningError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get('/real-data/stations/screening/extended', summary='60-minute geometric follow-up on real station records')
async def real_station_extended_screening(
    horizon_minutes: int = Query(default=60, ge=60, le=180, description='Allowed: 60, 90, 180 minutes'),
    operator_id: str = Depends(_authenticated_operator),
):
    if horizon_minutes not in (60, 90, 180):
        raise HTTPException(status_code=422, detail="horizon_minutes must be 60, 90 or 180")
    try:
        return await run_in_threadpool(screen_real_station_catalog_adaptive, horizon_minutes=horizon_minutes)
    except (ProviderFetchError, RealSgp4ScreeningError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get('/real-data/stations/screening/review', summary='Audience-friendly separation of independent candidates and station-related reviews')
async def real_station_review(
    horizon_minutes: int = Query(default=15, ge=15, le=180),
    operator_id: str = Depends(_authenticated_operator),
):
    if horizon_minutes not in (15, 60, 90, 180):
        raise HTTPException(status_code=422, detail='horizon_minutes must be 15, 60, 90 or 180')
    try:
        if horizon_minutes == 15:
            result = await run_in_threadpool(screen_real_station_catalog)
        else:
            result = await run_in_threadpool(screen_real_station_catalog_adaptive, horizon_minutes=horizon_minutes)
        return summarize_screening(result)
    except (ProviderFetchError, RealSgp4ScreeningError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get(
    '/real-data/priority-planning',
    summary='Historical satellite priority and hypothetical planning results'
)
async def extended_priority_replay(
    operator_id: str = Depends(_authenticated_operator),
):
    from app.services.extended_priority_report import (
        get_extended_priority_report
    )

    try:
        return await run_in_threadpool(
            get_extended_priority_report
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(
            status_code=503,
            detail='Historical priority report unavailable or invalid'
        ) from exc


@router.post(
    '/real-data/priority-planning/run',
    summary='Run a new extended hypothetical analysis'
)
async def run_priority_analysis(
    operator_id: str = Depends(_authenticated_operator),
):
    from app.services.extended_analysis_workflow import (
        run_extended_analysis,
        WorkflowBusy,
        WorkflowError
    )

    try:

        return await run_in_threadpool(
            run_extended_analysis
        )

    except WorkflowBusy as exc:

        raise HTTPException(
            status_code=409,
            detail=str(exc)
        ) from exc

    except WorkflowError as exc:

        raise HTTPException(
            status_code=503,
            detail=str(exc)
        ) from exc

    except (OSError, ValueError, KeyError, TypeError) as exc:

        raise HTTPException(
            status_code=503,
            detail="Extended analysis unavailable. Previous report preserved."
        ) from exc


# ORBITGUARD_HIERARCHICAL_API_V1

@router.get(
    "/real-data/hierarchical-planning",
    summary="Experimental hierarchical planning report"
)
async def hierarchical_planning_report(
    operator_id: str = Depends(_authenticated_operator),
):

    from app.services.hierarchical_analysis_workflow import (
        get_hierarchical_report,
        HierarchicalError
    )

    try:

        return await run_in_threadpool(
            get_hierarchical_report
        )

    except (
        OSError, ValueError, KeyError,
        TypeError, HierarchicalError
    ) as exc:

        raise HTTPException(
            status_code=503,
            detail="Hierarchical report unavailable or invalid"
        ) from exc


@router.post(
    "/real-data/hierarchical-planning/run",
    summary="Run experimental hierarchical planning"
)
async def run_hierarchical_planning(
    operator_id: str = Depends(_authenticated_operator),
):

    from app.services.hierarchical_analysis_workflow import (
        run_hierarchical_analysis,
        HierarchicalBusy,
        HierarchicalError
    )

    try:

        return await run_in_threadpool(
            run_hierarchical_analysis
        )

    except HierarchicalBusy as exc:

        raise HTTPException(
            status_code=409,
            detail=str(exc)
        ) from exc

    except (
        OSError, ValueError, KeyError,
        TypeError, HierarchicalError
    ) as exc:

        raise HTTPException(
            status_code=503,
            detail=str(exc)
        ) from exc
