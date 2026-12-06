"""Read-only interpretation and explicitly synthetic covariance consistency example."""
from fastapi import APIRouter, Depends, HTTPException
import numpy as np
from pydantic import BaseModel, Field
from typing import List
from app.api.coordination import _authenticated_operator
from app.api.multi_source_assessment import multi_source_assessment
from app.services.multi_source_decision_support import build_decision_support
from app.services.orbit_state_consistency import compare_independent_positions

router = APIRouter(prefix="/api/v1/coordination", tags=["Multi-source decision support (research)"])

@router.get("/events/{event_id}/multi-source/decision-support")
async def synthetic_decision_support(event_id: str, operator_id: str = Depends(_authenticated_operator)):
    # Reuses existing authorized, version-checked endpoint and same event snapshot.
    existing = await multi_source_assessment(event_id, operator_id)
    return build_decision_support(existing)

class SyntheticConsistencyRequest(BaseModel):
    position_a_m: List[float] = Field(min_length=3, max_length=3)
    position_b_m: List[float] = Field(min_length=3, max_length=3)
    covariance_a_m2: List[List[float]]
    covariance_b_m2: List[List[float]]
    reference_frame: str = 'GCRS'
    same_epoch: bool
    same_frame: bool
    independent_gaussian_errors_assumed: bool
    covariance_provenance: str

@router.post("/multi-source/research/synthetic-position-consistency")
async def synthetic_position_consistency(payload: SyntheticConsistencyRequest,
                                         operator_id: str = Depends(_authenticated_operator)):
    try:
        return compare_independent_positions(
            a_m=payload.position_a_m, b_m=payload.position_b_m,
            covariance_a_m2=payload.covariance_a_m2,
            covariance_b_m2=payload.covariance_b_m2,
            independent_errors_assumed=payload.independent_gaussian_errors_assumed,
            same_epoch=payload.same_epoch, same_frame=payload.same_frame,
            frame=payload.reference_frame, evidence=payload.covariance_provenance)
    except (ValueError, TypeError, np.linalg.LinAlgError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
