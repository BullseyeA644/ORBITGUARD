"""Read-only covariance sensitivity for supplied CDMs, research only.

Scales BOTH object RTN 6x6 covariance matrices by variance multipliers.
It changes assumed 1-sigma errors by 0.5x, 1x, 2x, retaining correlation.
No modification to source CDM, database, operational maneuver decisions.
"""
from __future__ import annotations

from copy import deepcopy

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.coordination import _authenticated_operator
from app.api.cdm_research import CDMResearchPcRequest
from app.services.cdm_ingestion import CDMValidationError, parse_cdm_kvn
from app.services.cdm_itrf_adapter import CDMFrameConversionError, transform_itrf_cdm_to_gcrs
from app.services.cdm_probability import PcValidationError
from app.services.cdm_tail_diagnostic import evaluate_cdm_pc_with_tail_diagnostic

router = APIRouter(prefix='/api/v1/cdm', tags=['CDM research assessment'])


@router.post('/research/covariance-sensitivity')
def covariance_sensitivity(
    payload: CDMResearchPcRequest,
    response: Response,
    operator_id: str = Depends(_authenticated_operator),
) -> dict:
    response.headers['Cache-Control'] = 'no-store'
    try:
        parsed = parse_cdm_kvn(payload.cdm_kvn)
        if parsed.get('object_states_frame') == 'ITRF':
            parsed = transform_itrf_cdm_to_gcrs(parsed)
        rows = []
        for sigma_multiplier in (0.5, 1.0, 2.0):
            scenario = deepcopy(parsed)
            covariance_factor = sigma_multiplier ** 2
            for obj in scenario['objects']:
                obj['covariance_rtn_6x6_si'] = [
                    [float(value) * covariance_factor for value in row]
                    for row in obj['covariance_rtn_6x6_si']
                ]
            computed = evaluate_cdm_pc_with_tail_diagnostic(
                scenario,
                hard_body_radius_m=payload.hard_body_radius_m,
                radius_provenance=payload.radius_provenance,
                assume_independent_position_errors=payload.assume_independent_position_errors,
            )
            rows.append({
                'sigma_multiplier': sigma_multiplier,
                'covariance_variance_multiplier': covariance_factor,
                'status': computed.get('status'),
                'computed_collision_probability': computed.get('computed_collision_probability'),
                'log10_probability_upper_bound': computed.get('log10_probability_upper_bound'),
                'bound_is_probability_estimate': computed.get('bound_is_probability_estimate'),
                'encounter_covariance_2x2_m2': computed.get('encounter_covariance_2x2_m2'),
                'projected_miss_distance_m': computed.get('projected_miss_distance_m'),
            })
    except (CDMValidationError, CDMFrameConversionError, PcValidationError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail={'code': 'RESEARCH_COVARIANCE_NOT_COMPUTABLE', 'message': str(exc)},
            headers={'Cache-Control': 'no-store'},
        ) from exc
    return {
        'analysis_type': 'research_hypothetical_covariance_sensitivity',
        'input_sha256': parsed['input_sha256'],
        'message_id': parsed['message_id'],
        'reference_frame': parsed['object_states_frame'],
        'hard_body_radius_m': payload.hard_body_radius_m,
        'assumed_independent_position_errors': True,
        'covariance_scaling_scope': 'both_object_RTN_6x6',
        'scale_definition': 'Multiply every 1-sigma standard deviation by 0.5, 1, or 2; covariance entries by the squared factor.',
        'rows': rows,
        'status': 'research_only_unverified_input',
        'operational_clearance': False,
        'automatic_maneuver_recommendation': False,
        'limits': [
            'Hypothetical uncertainty variation, not observed or calibrated covariance.',
            'Both object covariances scaled together; cross-object correlation remains unknown.',
            '2D short-encounter Gaussian assumptions and numerical limitations apply.',
            'A larger covariance does not necessarily produce a larger collision probability.',
            'No real GP covariance inference or automated maneuver decisions.',
        ],
    }
