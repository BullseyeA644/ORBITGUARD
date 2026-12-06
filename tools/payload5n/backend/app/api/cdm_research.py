"""Checkpoint 5G: authenticated, read-only CDM research Pc endpoint.

No persistence, external fetch, operational maneuver approval, or risk-tier
classification. Reuses the validated 5E parser, 5F research calculator and 5K tail diagnostic.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

from app.api.coordination import _authenticated_operator
from app.services.cdm_ingestion import CDMValidationError, parse_cdm_kvn
from app.services.cdm_itrf_adapter import (
    CDMFrameConversionError, transform_itrf_cdm_to_gcrs,
)
from app.services.cdm_probability import PcValidationError
# Checkpoint 5L: preserve the established route contract and its test patch point.
# The wrapper runs the original Pc calculator first. It adds a log-space upper
# bound only for independently certified numerical underflow.
from app.services.cdm_tail_diagnostic import (
    evaluate_cdm_pc_with_tail_diagnostic as evaluate_cdm_pc,
)


router = APIRouter(prefix='/api/v1/cdm', tags=['CDM research assessment'])


class CDMResearchPcRequest(BaseModel):
    """Caller explicitly supplies the message, collision envelope and assumptions."""

    model_config = ConfigDict(extra='forbid')

    cdm_kvn: StrictStr = Field(
        ..., min_length=1, max_length=1_000_000,
        description='CCSDS CDM 1.0/2.0 KVN text. Never persisted by this endpoint.',
    )
    hard_body_radius_m: float = Field(
        ..., gt=0, le=1_000_000, allow_inf_nan=False,
        description='Combined hard-body radius in metres, from a documented source.',
    )
    radius_provenance: StrictStr = Field(
        ..., min_length=1, max_length=256,
        description='Evidence/source for the supplied combined radius. No radius inference.',
    )
    assume_independent_position_errors: StrictBool = Field(
        ...,
        description='Must explicitly be true; independence is assumed, not proven.',
    )


@router.post(
    '/research/pc',
    summary='Read-only research Pc from an externally supplied, validated CDM',
    description=(
        'Requires operator authentication. Runs the existing 5E CDM parser and '
        '5F short-encounter Gaussian Pc calculator with 5K extreme-tail diagnostics. Not operational clearance, '
        'a maneuver recommendation, or verification of CDM provenance. ITRF states are '
        'transformed to GCRF only with available final Earth-orientation data.'
    ),
)
def calculate_research_cdm_pc(
    payload: CDMResearchPcRequest,
    response: Response,
    operator_id: str = Depends(_authenticated_operator),
) -> dict:
    # FastAPI executes synchronous route functions in its thread pool, keeping
    # the event loop free during the SciPy integration. No data is persisted.
    response.headers['Cache-Control'] = 'no-store'

    try:
        parsed = parse_cdm_kvn(payload.cdm_kvn)
    except CDMValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={'code': 'CDM_VALIDATION_FAILED', 'message': str(exc)},
            headers={'Cache-Control': 'no-store'},
        ) from exc

    # Only this research endpoint opts into the existing, read-only adapter.
    # The original CDM bytes, SHA-256 and research-only constraints are preserved.
    source_frame = parsed.get('object_states_frame')
    if source_frame == 'ITRF':
        try:
            parsed = transform_itrf_cdm_to_gcrs(parsed)
        except CDMFrameConversionError as exc:
            # Preserve the original 422 error contract for unsupported/unsafe
            # calculation inputs, including 2026 predicted-only EOP dates.
            raise HTTPException(
                status_code=422,
                detail={'code': 'RESEARCH_PC_NOT_COMPUTABLE',
                        'message': f'ITRF frame conversion unavailable: {exc}'},
                headers={'Cache-Control': 'no-store'},
            ) from exc

    try:
        result = evaluate_cdm_pc(
            parsed,
            hard_body_radius_m=payload.hard_body_radius_m,
            radius_provenance=payload.radius_provenance,
            assume_independent_position_errors=payload.assume_independent_position_errors,
        )
    except PcValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={'code': 'RESEARCH_PC_NOT_COMPUTABLE', 'message': str(exc)},
            headers={'Cache-Control': 'no-store'},
        ) from exc

    # A tail bound contains no numeric integral. The already validated
    # transformed or inertial geometry remains useful in the dashboard.
    if (result.get('status') == 'numerically_unresolvable'
            and 'relative_speed_m_s' not in result):
        derived_speed = parsed.get('geometry_check', {}).get('derived_relative_speed_m_s')
        if isinstance(derived_speed, (int, float)):
            result['relative_speed_m_s'] = derived_speed

    if source_frame == 'ITRF':
        # A provenance record, not an endorsement of externally supplied data.
        result.setdefault('notes', []).append(
            'Source CDM states were Earth-fixed ITRF. Astropy transformed both '
            'position and velocity to GCRF at TCA using non-predicted IERS data. '
            'Input provenance, cross-covariance independence and radius are still unverified.'
        )

    # Preserve every field, caveat and numerical result from the 5F function.
    # Include only parsed metadata needed to interpret the result. Raw message,
    # full state vectors and covariance matrices are not echoed to the caller.
    validation = {
        'input_type': parsed['input_type'],
        'input_sha256': parsed['input_sha256'],
        'message_id': parsed['message_id'],
        'conjunction_id': parsed.get('conjunction_id'),
        'tca_utc': parsed['tca_utc'],
        'reported_miss_distance_m': parsed['miss_distance_m'],
        'geometry_check': parsed['geometry_check'],
        'object_designators': [obj['object_designator'] for obj in parsed['objects']],
        'cdm_intake_status': parsed['status'],
    }
    if source_frame == 'ITRF':
        validation.update({
            'source_reference_frame': 'ITRF',
            'calculation_reference_frame': parsed['object_states_frame'],
            'state_transform': parsed.get('state_transform'),
        })
    return {**result, 'cdm_validation': validation}
