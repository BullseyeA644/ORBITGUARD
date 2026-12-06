"""Checkpoint 5F: offline, non-operational, short-encounter 2D Gaussian Pc.

This is an independent computation beside cdm_ingestion.py.  It does not
write a Pc into the parsed CDM and does not modify APIs or maneuver decisions.

Model: rectilinear relative motion, two spherical hard-body envelopes,
Gaussian *independent object position errors*, deterministic relative velocity,
and two orbital states/covariances at a common TCA in one inertial frame.

CCSDS RTN 6x6 covariances are in SI units.  Only their 3x3 POSITION block
is used for the short-term 2D collision-plane approximation.

References: NASA Spaceflight Safety Handbook, Annex A; NASA CARA Pc2D_Foster;
Orekit Alfano2005 (numerical regression benchmarks only).  This is not a
certified implementation of those software products.
"""
from __future__ import annotations

import math
import warnings
from typing import Any

import numpy as np
from scipy.integrate import IntegrationWarning, quad
from scipy.special import ndtr


class PcValidationError(ValueError):
    """Unmet model preconditions or untrustworthy numeric result."""


# Only inertial frames; ITRF is Earth-fixed and needs a separate frame/velocity
# transformation, which this research prototype intentionally does not provide.
INERTIAL_FRAMES = frozenset({'GCRF', 'EME2000'})
MIN_RELATIVE_SPEED_M_S = 100.0  # conservatively restrict short-encounter model
MAX_TCA_ALIGNMENT = 0.01       # |cos(angle(relative r, relative v))|
MAX_COV_CONDITION = 1e14       # refuse near-singular projected covariance
MAX_RADIUS_M = 1e6            # reject unrealistic/overflow-prone collision envelope


def _finite_scalar(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise PcValidationError(f'{name} must be a finite number')
    try:
        x = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise PcValidationError(f'{name} must be a finite number') from exc
    if not math.isfinite(x):
        raise PcValidationError(f'{name} must be a finite number')
    return x


def _finite_array(value: Any, shape: tuple[int, ...], name: str) -> np.ndarray:
    try:
        a = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PcValidationError(f'{name} must contain numeric values') from exc
    if a.shape != shape or not np.all(np.isfinite(a)):
        raise PcValidationError(f'{name} must be a finite {shape} array')
    return a


def _symmetric_psd(matrix: np.ndarray, name: str) -> None:
    if not np.allclose(matrix, matrix.T, rtol=1e-12, atol=1e-12):
        raise PcValidationError(f'{name} is not symmetric')
    diag = np.diag(matrix)
    if np.any(diag < 0):
        raise PcValidationError(f'{name} has negative variance')
    if np.any((diag == 0) & (np.any(matrix != 0, axis=0))):
        raise PcValidationError(f'{name} has nonzero cross-terms at zero variance')
    scale = np.sqrt(np.where(diag > 0, diag, 1.0))
    normalized = matrix / np.outer(scale, scale)
    if float(np.linalg.eigvalsh(normalized).min()) < -1e-8:
        raise PcValidationError(f'{name} is not positive semidefinite')


def _cdf_interval(lower: float, upper: float) -> float:
    """Accurate Phi(upper)-Phi(lower), including the large positive tail."""
    if lower >= 0:
        return max(0.0, float(ndtr(-lower) - ndtr(-upper)))
    return max(0.0, float(ndtr(upper) - ndtr(lower)))


def gaussian_disk_probability(
    mean_xy_m: Any, covariance_xy_m2: Any, radius_m: float,
) -> dict:
    """Integral of N(mean_xy, covariance_xy) over a disk centered at (0,0).

    Rotate to covariance principal axes; integrate the Gaussian X marginal
    times the conditional Y probability over the circular cross-section.
    Unlike a rectangular approximation, this integrates the actual disk.
    """
    radius = _finite_scalar(radius_m, 'radius_m')
    if not 0 < radius <= MAX_RADIUS_M:
        raise PcValidationError('radius_m must be positive and at most 1,000,000 m')
    mean = _finite_array(mean_xy_m, (2,), 'mean_xy_m')
    cov = _finite_array(covariance_xy_m2, (2, 2), 'covariance_xy_m2')
    _symmetric_psd(cov, 'encounter-plane covariance')
    eigenvalues, basis = np.linalg.eigh(cov)
    if eigenvalues[0] <= 0:
        raise PcValidationError('encounter-plane covariance must be positive definite')
    if eigenvalues[1] / eigenvalues[0] > MAX_COV_CONDITION:
        raise PcValidationError('encounter-plane covariance is numerically ill-conditioned')
    # The circular integration domain is invariant under this rotation.
    transformed_mean = basis.T @ mean
    sigma = np.sqrt(eigenvalues)
    # Integrate the wider dimension to avoid sharply peaked X densities.
    # eigvalsh returns ascending eigenvalues; select the wider as X.
    mx, my = float(transformed_mean[1]), float(transformed_mean[0])
    sx, sy = float(sigma[1]), float(sigma[0])

    def integrand(x: float) -> float:
        bound = math.sqrt(max(0.0, (radius - abs(x)) * (radius + abs(x))))
        p_y = _cdf_interval((-bound - my) / sy, (bound - my) / sy)
        z = (x - mx) / sx
        return math.exp(-0.5 * z * z) / (math.sqrt(2 * math.pi) * sx) * p_y

    # Split where the conditional CDF transitions and around narrow features.
    splits = [-radius, radius]
    for center, width in ((mx, sx),):
        for q in (-12, -6, -3, -1, 0, 1, 3, 6, 12):
            point = center + q * width
            if -radius < point < radius:
                splits.append(point)
    if abs(my) < radius:
        crossing = math.sqrt(max(0.0, radius**2 - my**2))
        if 0 < crossing < radius:
            splits.extend([-crossing, crossing])
    splits = sorted(set(splits))

    with warnings.catch_warnings():
        warnings.simplefilter('error', IntegrationWarning)
        try:
            values = [quad(integrand, a, b, epsabs=1e-34, epsrel=1e-9, limit=300)
                      for a, b in zip(splits[:-1], splits[1:])]
        except (IntegrationWarning, ValueError, OverflowError) as exc:
            raise PcValidationError('Numerical collision probability integration failed') from exc
    pc = float(sum(value for value, _ in values))
    error = float(sum(err for _, err in values))
    if not math.isfinite(pc) or pc <= 0:
        raise PcValidationError('Pc underflow or integration returned zero; no zero-risk claim allowed')
    if pc > 1 + 1e-10 or error > max(1e-32, 2e-6 * pc):
        raise PcValidationError('Collision probability integration failed convergence checks')
    return {
        'probability': min(pc, 1.0),
        'estimated_absolute_quadrature_error': error,
        'method': 'gaussian_disk_conditional_1d_quadrature',
        'covariance_principal_std_m': [float(v) for v in sigma],
    }


def _rtn_basis(position_m: np.ndarray, velocity_m_s: np.ndarray, name: str) -> np.ndarray:
    r_norm = float(np.linalg.norm(position_m))
    h = np.cross(position_m, velocity_m_s)
    h_norm = float(np.linalg.norm(h))
    if r_norm <= 0 or h_norm / (r_norm * max(float(np.linalg.norm(velocity_m_s)), 1e-100)) < 1e-10:
        raise PcValidationError(f'{name}: degenerate RTN basis')
    r_hat = position_m / r_norm
    n_hat = h / h_norm
    t_hat = np.cross(n_hat, r_hat)
    return np.column_stack((r_hat, t_hat, n_hat))


def evaluate_cdm_pc(
    parsed_cdm: dict, *, hard_body_radius_m: float,
    radius_provenance: str,
    assume_independent_position_errors: bool = False,
) -> dict:
    """Research-only 2D Pc using validated parsed CDM 1.0/2.0 data.

    Explicitly requires an input radius + provenance and opt-in to assuming
    independent object errors; absence of cross-covariance is not proof of
    statistical independence.  The original parsed CDM is never modified.
    """
    if not isinstance(parsed_cdm, dict):
        raise PcValidationError('parsed_cdm must be a parsed CDM dictionary')
    if parsed_cdm.get('input_type') not in {'CCSDS_CDM_KVN_1.0', 'CCSDS_CDM_KVN_2.0'}:
        raise PcValidationError('Only validated CDM 1.0/2.0 KVN subset supported')
    if not assume_independent_position_errors:
        raise PcValidationError('Explicit independent-position-errors assumption required')
    if not isinstance(radius_provenance, str) or not radius_provenance.strip():
        raise PcValidationError('An explicit hard-body radius provenance is required')
    radius = _finite_scalar(hard_body_radius_m, 'hard_body_radius_m')
    if not 0 < radius <= MAX_RADIUS_M:
        raise PcValidationError('hard_body_radius_m must be positive and at most 1,000,000 m')
    if parsed_cdm.get('status') != 'parsed_unverified':
        raise PcValidationError('CDM data quality warning or invalid intake status')
    checks = parsed_cdm.get('geometry_check')
    if not isinstance(checks, dict) or not checks.get('consistent_with_reported_miss_distance') or not checks.get('consistent_with_reported_relative_speed'):
        raise PcValidationError('Missing or inconsistent CDM geometry checks')
    objects = parsed_cdm.get('objects')
    if not isinstance(objects, list) or len(objects) != 2:
        raise PcValidationError('Exactly two CDM objects are required')
    frames = [obj.get('reference_frame') if isinstance(obj, dict) else None for obj in objects]
    if frames[0] not in INERTIAL_FRAMES or frames[1] != frames[0] or parsed_cdm.get('object_states_frame') != frames[0]:
        raise PcValidationError('Both objects must use the same supported inertial frame')

    positions, velocities, position_covariances = [], [], []
    for i, obj in enumerate(objects, start=1):
        name = f'OBJECT{i}'
        state = obj.get('state_at_tca')
        if not isinstance(state, dict):
            raise PcValidationError(f'{name}: missing Cartesian state')
        # Positions in km, velocities in km/s, covariances already in SI.
        position = _finite_array(state.get('position_km'), (3,), f'{name} position') * 1000.0
        velocity = _finite_array(state.get('velocity_km_s'), (3,), f'{name} velocity') * 1000.0
        if np.any(np.abs(position) > 1e13) or np.any(np.abs(velocity) > 1e7) or not np.all(np.isfinite(position)) or not np.all(np.isfinite(velocity)):
            raise PcValidationError(f'{name}: state outside supported numeric range')
        cov6 = _finite_array(obj.get('covariance_rtn_6x6_si'), (6, 6), f'{name} RTN covariance')
        _symmetric_psd(cov6, f'{name} RTN covariance')
        R = _rtn_basis(position, velocity, name)
        cov3 = R @ cov6[:3, :3] @ R.T
        positions.append(position)
        velocities.append(velocity)
        position_covariances.append(cov3)

    dr = positions[1] - positions[0]
    dv = velocities[1] - velocities[0]
    speed = float(np.linalg.norm(dv))
    if speed < MIN_RELATIVE_SPEED_M_S:
        raise PcValidationError('Relative speed too low for short-encounter model')
    distance = float(np.linalg.norm(dr))
    reported_miss = _finite_scalar(parsed_cdm.get('miss_distance_m'), 'miss_distance_m')
    if abs(reported_miss - distance) > max(10.0, 0.01 * reported_miss):
        raise PcValidationError('CDM miss distance inconsistent with states')
    along_velocity = dv / speed
    longitudinal = float(np.dot(dr, along_velocity))
    if distance > 0 and abs(longitudinal) / distance > MAX_TCA_ALIGNMENT:
        raise PcValidationError('Relative position is not perpendicular to velocity at TCA')
    projected_dr = dr - longitudinal * along_velocity
    projected_norm = float(np.linalg.norm(projected_dr))
    if projected_norm > 1e-6:
        first_axis = projected_dr / projected_norm
    else:
        seeds = np.eye(3)
        seed = seeds[int(np.argmin(np.abs(seeds @ along_velocity)))]
        first_axis = seed - float(np.dot(seed, along_velocity)) * along_velocity
        first_axis /= np.linalg.norm(first_axis)
    second_axis = np.cross(along_velocity, first_axis)
    plane = np.vstack((first_axis, second_axis))
    combined_cov = position_covariances[0] + position_covariances[1]
    encounter_cov = plane @ combined_cov @ plane.T
    mean_xy = plane @ dr

    integral = gaussian_disk_probability(mean_xy, encounter_cov, radius)
    # Provider probability, if any, is not treated as a target or ground truth.
    return {
        'analysis_type': 'research_short_encounter_2d_pc',
        'input_sha256': parsed_cdm.get('input_sha256'),
        'message_id': parsed_cdm.get('message_id'),
        'cdm_version': parsed_cdm.get('cdm_version'),
        'reference_frame': frames[0],
        'hard_body_radius_m': radius,
        'hard_body_radius_provenance': radius_provenance.strip(),
        'assumed_independent_position_errors': True,
        'gaussian_error_assumption': True,
        'straight_line_short_encounter_approximation': True,
        'deterministic_relative_velocity_assumption': True,
        'relative_speed_m_s': speed,
        'tca_longitudinal_displacement_m': longitudinal,
        'projected_miss_distance_m': float(np.linalg.norm(mean_xy)),
        'encounter_covariance_2x2_m2': encounter_cov.tolist(),
        'computed_collision_probability': integral['probability'],
        'integration_method': integral['method'],
        'estimated_absolute_quadrature_error': integral['estimated_absolute_quadrature_error'],
        'provider_reported_collision_probability': parsed_cdm.get('provider_reported_collision_probability'),
        'data_provenance': parsed_cdm.get('data_provenance'),
        'status': 'research_estimate_unverified_input',
        'operational_clearance': False,
        'automatic_maneuver_recommendation': False,
        'notes': [
            'No cross-object covariance was supplied; independent position errors were assumed, not verified.',
            'Only the position blocks of each RTN 6x6 covariance were rotated and projected.',
            'Hard-body radius was explicitly supplied; no size was inferred from TLE or AREA_PC.',
            'This 2D short-encounter Gaussian model is unsuitable for slow or nonlinear encounters.',
            'Provider-reported Pc is independent metadata and is not a validation reference.',
            'Unverified CDM origin; not authorized for operational safety or maneuver recommendations.',
        ],
    }
