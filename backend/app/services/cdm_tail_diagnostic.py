"""Checkpoint 5K: read-only, logarithmic upper bound for unresolvable research Pc.

This module does NOT change the existing CDM parser, frame adapter, research Pc
calculator, HTTP API or maneuver behavior. It first invokes the original 5F
calculator. Only if that calculator raises its exact underflow/zero-integration
error does this module attempt a conservative, log-space *upper bound*.

For X ~ N(mu, C) in the two-dimensional encounter plane and unit direction u,
    P(||X|| <= R) <= P(u.X <= R)
                   = Phi((R - u.mu) / sqrt(u.T C u)).
Use u parallel to C^-1 mu to tighten the bound for distant encounters.
This is an upper bound under the *same unverified Gaussian assumptions*, NOT Pc.

A fallback is reported only if its upper bound is below 1e-325, clearly below
binary64's smallest positive subnormal (~4.94e-324). Other integration failures
are propagated without changes; they must not be reclassified as negligible risk.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.special import log_ndtr

from app.services.cdm_probability import (
    MAX_COV_CONDITION,
    MAX_RADIUS_M,
    PcValidationError,
    _finite_array,
    _finite_scalar,
    _rtn_basis,
    _symmetric_psd,
    evaluate_cdm_pc,
)

# More conservative than the binary64 subnormal limit, near 10**(-323.306).
NUMERICALLY_UNRESOLVABLE_LOG10_THRESHOLD = -325.0
UNDERFLOW_ERROR = 'Pc underflow or integration returned zero; no zero-risk claim allowed'


def gaussian_disk_log10_upper_bound(
    mean_xy_m: Any, covariance_xy_m2: Any, radius_m: float,
) -> dict:
    """Return a valid upper bound in log10 space for a Gaussian disk probability.

    The bound is obtained by enclosing the disk in a half-plane. Never return
    this as a numerical estimate or a lower bound on the actual collision Pc.
    """
    radius = _finite_scalar(radius_m, 'radius_m')
    if not 0 < radius <= MAX_RADIUS_M:
        raise PcValidationError('radius_m must be positive and at most 1,000,000 m')

    mean = _finite_array(mean_xy_m, (2,), 'mean_xy_m')
    cov = _finite_array(covariance_xy_m2, (2, 2), 'covariance_xy_m2')
    _symmetric_psd(cov, 'encounter-plane covariance')
    eigenvalues = np.linalg.eigvalsh(cov)
    if eigenvalues[0] <= 0:
        raise PcValidationError('encounter-plane covariance must be positive definite')
    if eigenvalues[1] / eigenvalues[0] > MAX_COV_CONDITION:
        raise PcValidationError('encounter-plane covariance is numerically ill-conditioned')

    # With zero mean, any unit axis gives an upper bound, but not a useful
    # certificate of numerical underflow. Normally this branch is not reached.
    if float(np.linalg.norm(mean)) == 0:
        direction = np.array([1.0, 0.0])
    else:
        try:
            precision_weighted_mean = np.linalg.solve(cov, mean)
        except np.linalg.LinAlgError as exc:
            raise PcValidationError('Cannot construct Gaussian tail bound') from exc
        norm = float(np.linalg.norm(precision_weighted_mean))
        if not math.isfinite(norm) or norm <= 0:
            raise PcValidationError('Cannot construct Gaussian tail bound')
        direction = precision_weighted_mean / norm

    projected_mean = float(direction @ mean)
    projected_variance = float(direction @ cov @ direction)
    if not math.isfinite(projected_variance) or projected_variance <= 0:
        raise PcValidationError('Gaussian tail projected variance is invalid')

    z = (radius - projected_mean) / math.sqrt(projected_variance)
    log10_bound = float(log_ndtr(z) / math.log(10))
    if not math.isfinite(log10_bound) or log10_bound > 1e-12:
        raise PcValidationError('Gaussian tail upper bound could not be evaluated')

    return {
        'log10_probability_upper_bound': min(0.0, log10_bound),
        'gaussian_tail_z': z,
        'bound_method': 'gaussian_projection_halfspace_logcdf',
        'bound_is_probability_estimate': False,
    }


def _project_encounter_for_bound(parsed_cdm: dict) -> tuple[np.ndarray, np.ndarray]:
    """Reconstruct 5F's encounter plane, AFTER 5F validated all preconditions.

    This must remain consistent with the established 5F geometry. A separate
    call can compare it against the diagnostic's intermediate values if 5F is
    revised in a later checkpoint.
    """
    positions: list[np.ndarray] = []
    velocities: list[np.ndarray] = []
    covariances: list[np.ndarray] = []
    for i, obj in enumerate(parsed_cdm['objects'], start=1):
        state = obj['state_at_tca']
        p = _finite_array(state['position_km'], (3,), f'OBJECT{i} position') * 1000.0
        v = _finite_array(state['velocity_km_s'], (3,), f'OBJECT{i} velocity') * 1000.0
        cov6 = _finite_array(obj['covariance_rtn_6x6_si'], (6, 6), f'OBJECT{i} RTN covariance')
        _symmetric_psd(cov6, f'OBJECT{i} RTN covariance')
        basis = _rtn_basis(p, v, f'OBJECT{i}')
        positions.append(p)
        velocities.append(v)
        covariances.append(basis @ cov6[:3, :3] @ basis.T)

    dr = positions[1] - positions[0]
    dv = velocities[1] - velocities[0]
    along = dv / float(np.linalg.norm(dv))
    projected_dr = dr - float(dr @ along) * along
    projected_norm = float(np.linalg.norm(projected_dr))
    if projected_norm > 1e-6:
        axis1 = projected_dr / projected_norm
    else:
        seeds = np.eye(3)
        seed = seeds[int(np.argmin(np.abs(seeds @ along)))]
        axis1 = seed - float(seed @ along) * along
        axis1 /= np.linalg.norm(axis1)
    axis2 = np.cross(along, axis1)
    plane = np.vstack((axis1, axis2))
    combined_cov = covariances[0] + covariances[1]
    return plane @ dr, plane @ combined_cov @ plane.T


def evaluate_cdm_pc_with_tail_diagnostic(
    parsed_cdm: dict, *, hard_body_radius_m: float,
    radius_provenance: str,
    assume_independent_position_errors: bool = False,
) -> dict:
    """Run original Pc first, add a bounded diagnostic only on clear underflow.

    The 5F calculator still owns all scientific and numeric input gates. An
    invalid CDM, unsuitable frame, bad TCA alignment or failed integration for
    any other reason raises the original PcValidationError unchanged.
    """
    try:
        return evaluate_cdm_pc(
            parsed_cdm,
            hard_body_radius_m=hard_body_radius_m,
            radius_provenance=radius_provenance,
            assume_independent_position_errors=assume_independent_position_errors,
        )
    except PcValidationError as exc:
        if str(exc) != UNDERFLOW_ERROR:
            raise
        original_error = exc

    mean, covariance = _project_encounter_for_bound(parsed_cdm)
    bound = gaussian_disk_log10_upper_bound(mean, covariance, hard_body_radius_m)
    if bound['log10_probability_upper_bound'] > NUMERICALLY_UNRESOLVABLE_LOG10_THRESHOLD:
        # A zero from 5F with a not-tiny upper bound might indicate an
        # integration bug or insufficient numerical precision. Do not recast.
        raise original_error

    return {
        'analysis_type': 'research_short_encounter_2d_pc',
        'input_sha256': parsed_cdm.get('input_sha256'),
        'message_id': parsed_cdm.get('message_id'),
        'cdm_version': parsed_cdm.get('cdm_version'),
        'reference_frame': parsed_cdm.get('object_states_frame'),
        'hard_body_radius_m': float(hard_body_radius_m),
        'hard_body_radius_provenance': radius_provenance.strip(),
        'assumed_independent_position_errors': True,
        'gaussian_error_assumption': True,
        'straight_line_short_encounter_approximation': True,
        'deterministic_relative_velocity_assumption': True,
        'projected_miss_distance_m': float(np.linalg.norm(mean)),
        'encounter_covariance_2x2_m2': covariance.tolist(),
        'computed_collision_probability': None,
        'integration_method': None,
        'provider_reported_collision_probability': parsed_cdm.get('provider_reported_collision_probability'),
        'data_provenance': parsed_cdm.get('data_provenance'),
        'status': 'numerically_unresolvable',
        'operational_clearance': False,
        'automatic_maneuver_recommendation': False,
        **bound,
        'notes': [
            'Existing research Pc calculation failed with numerical zero or underflow.',
            'A rigorous Gaussian half-plane upper bound is reported in log10 space, NOT a collision-probability estimate.',
            'This is not a zero-risk result or an operational risk classification.',
            'The upper bound inherits the unverified input covariances, assumed independence, and short-encounter Gaussian model.',
            'No maneuvers are approved or recommended.',
        ],
    }
