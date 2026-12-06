"""Authenticated, isolated GP update-consistency exploration. Never authorizes maneuvers."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.concurrency import run_in_threadpool

from app.api.coordination import _authenticated_operator
from app.services.real_gp_catalog import ProviderFetchError
from app.services.gp_temporal_consistency import (
    TemporalDataError, capture_cached_station_snapshot, analyze_history,
    synthetic_benchmark,
)

router = APIRouter(prefix='/api/v1/coordination/real-data/stations',
                   tags=['GP temporal anomaly research'])


@router.post('/update-consistency/capture')
async def capture_gp_revision(response: Response,
                              operator_id: str = Depends(_authenticated_operator)):
    """Persist only original-provider GP records, using existing two-hour cache policy."""
    response.headers['Cache-Control'] = 'no-store'
    try:
        return await run_in_threadpool(capture_cached_station_snapshot)
    except (ProviderFetchError, TemporalDataError, OSError, ValueError) as exc:
        raise HTTPException(503, detail=str(exc), headers={'Cache-Control': 'no-store'}) from exc


@router.get('/update-consistency/report')
async def report_gp_revisions(response: Response,
                              operator_id: str = Depends(_authenticated_operator)):
    """Read local historical GP revisions. No provider call and no data mutation."""
    response.headers['Cache-Control'] = 'no-store'
    try:
        return await run_in_threadpool(analyze_history)
    except (TemporalDataError, OSError, ValueError) as exc:
        raise HTTPException(422, detail=str(exc), headers={'Cache-Control': 'no-store'}) from exc


@router.get('/update-consistency/benchmark')
async def benchmark_gp_revision_detection(response: Response,
                                           operator_id: str = Depends(_authenticated_operator)):
    """Illustrative synthetic feature injection only, not empirical anomaly accuracy."""
    response.headers['Cache-Control'] = 'no-store'
    return await run_in_threadpool(synthetic_benchmark)

@router.get('/update-consistency/benchmark/compare')
async def compare_gp_revision_detector_benchmarks(response: Response,
                                                   operator_id: str = Depends(_authenticated_operator)):
    """Research-only identical synthetic examples for rules, Isolation Forest, and LOF."""
    from app.services.gp_temporal_lof_comparison import synthetic_three_method_comparison
    response.headers['Cache-Control'] = 'no-store'
    return await run_in_threadpool(synthetic_three_method_comparison)
