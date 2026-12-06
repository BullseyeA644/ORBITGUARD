"""Checkpoint 5J: read-only ITRF/ITRS to GCRS state adapter for research CDMs.

This adapter does not change the original CDM or compute collision probability.
It converts both Cartesian position AND velocity at the CDM's TCA, preserving
SI-valued CDM RTN covariance elements for the downstream RTN reconstruction.

The input RTN covariance is defined from pseudo-inertial RTN axes. Its numeric
entries must not be rotated as if they were Earth-fixed XYZ covariance.

Strictly requires final/non-predicted UT1 and polar-motion IERS data, rejects
numerically inconsistent transformed geometry, and never downloads EOP data.
The result is still an unverified research input, not an operational product.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import math
from typing import Any

import numpy as np


class CDMFrameConversionError(ValueError):
    """ITRF->GCRS state conversion unavailable or its checks failed."""


def _vector(values: Any, name: str) -> np.ndarray:
    try:
        v = np.asarray(values, dtype=float)
    except (ValueError, TypeError, OverflowError) as exc:
        raise CDMFrameConversionError(f'{name} is not numeric') from exc
    if v.shape != (3,) or not np.all(np.isfinite(v)):
        raise CDMFrameConversionError(f'{name} must be a finite XYZ vector')
    return v


def transform_itrf_cdm_to_gcrs(parsed_cdm: dict) -> dict:
    """Return a deep-copied CDM with transformed TCA states in GCRS.

    Existing ``evaluate_cdm_pc`` accepts this result only if all of its
    independent research assumptions and safety checks also pass.  No API,
    simulation state, or operator permissions are changed here.

    Limit: CCSDS CDM's RTN 6x6 values are retained AS RTN components. This
    function is not a general 6x6 ITRF->GCRS covariance Jacobian converter.
    """
    if not isinstance(parsed_cdm, dict):
        raise CDMFrameConversionError('Expected a validated CDM mapping')
    if parsed_cdm.get('input_type') not in {'CCSDS_CDM_KVN_1.0', 'CCSDS_CDM_KVN_2.0'}:
        raise CDMFrameConversionError('Unsupported CDM input type')
    if parsed_cdm.get('status') != 'parsed_unverified':
        raise CDMFrameConversionError('CDM has existing data-quality warnings')
    objects = parsed_cdm.get('objects')
    if not isinstance(objects, list) or len(objects) != 2 or any(not isinstance(o, dict) for o in objects):
        raise CDMFrameConversionError('Exactly two CDM objects required')
    if parsed_cdm.get('object_states_frame') != 'ITRF' or any(o.get('reference_frame') != 'ITRF' for o in objects):
        raise CDMFrameConversionError('Adapter requires two ITRF CDM states')
    try:
        dt = datetime.fromisoformat(parsed_cdm['tca_utc'])
        if dt.tzinfo is None or dt.utcoffset().total_seconds() != 0:
            raise ValueError('TCA needs a UTC offset')
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise CDMFrameConversionError('Invalid UTC TCA timestamp') from exc

    # Delay importing Astropy so this optional research adapter does not
    # interfere with startup of the existing OrbitGuard backend.
    try:
        from astropy import units as u
        from astropy.coordinates import CartesianDifferential, CartesianRepresentation, GCRS, ITRS
        from astropy.time import Time
        from astropy.utils import iers
    except ImportError as exc:
        raise CDMFrameConversionError('Astropy is required for ITRF state conversion') from exc

    # Check both final UT1 and final polar-motion data.  No predicted or
    # out-of-range Earth-orientation data in this scientific comparison.
    with iers.conf.set_temp('auto_download', False):
        try:
            epoch = Time(dt.astimezone(timezone.utc), scale='utc')
            _ut1, ut1_status = epoch.get_delta_ut1_utc(return_status=True)
            _px, _py, pm_status = iers.earth_orientation_table.get().pm_xy(epoch, return_status=True)
            accepted = {int(iers.FROM_IERS_B), int(iers.FROM_IERS_A)}
            if int(ut1_status) not in accepted or int(pm_status) not in accepted:
                raise CDMFrameConversionError('IERS UT1 or polar motion missing or predicted at TCA')
        except CDMFrameConversionError:
            raise
        except Exception as exc:
            raise CDMFrameConversionError('Cannot validate IERS Earth-orientation data') from exc

        original_positions = []
        updated_positions = []
        updated_velocities = []
        result = deepcopy(parsed_cdm)
        try:
            for index, obj in enumerate(result['objects']):
                state = obj['state_at_tca']
                p = _vector(state['position_km'], f'OBJECT{index+1} position')
                v = _vector(state['velocity_km_s'], f'OBJECT{index+1} velocity')
                original_positions.append(p)
                representation = CartesianRepresentation(
                    p * u.km,
                    differentials=CartesianDifferential(v * u.km / u.s),
                )
                fixed = ITRS(representation, obstime=epoch)
                inertial = fixed.transform_to(GCRS(obstime=epoch))
                p_out = _vector(inertial.cartesian.xyz.to_value(u.km), 'transformed position')
                v_out = _vector(inertial.cartesian.differentials['s'].d_xyz.to_value(u.km / u.s),
                                'transformed velocity')
                if np.linalg.norm(p_out) <= 0:
                    raise CDMFrameConversionError('Transformed position is invalid')
                updated_positions.append(p_out)
                updated_velocities.append(v_out)
                state['position_km'] = p_out.tolist()
                state['velocity_km_s'] = v_out.tolist()
                obj['source_reference_frame'] = 'ITRF'
                obj['reference_frame'] = 'GCRF'
        except CDMFrameConversionError:
            raise
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise CDMFrameConversionError('ITRF->GCRS state transform failed') from exc
        except Exception as exc:
            raise CDMFrameConversionError('ITRF->GCRS state transform unavailable') from exc

    before_m = float(np.linalg.norm(original_positions[1] - original_positions[0]) * 1000)
    after_m = float(np.linalg.norm(updated_positions[1] - updated_positions[0]) * 1000)
    if not math.isfinite(after_m) or abs(after_m - before_m) > max(0.1, 1e-8 * before_m):
        raise CDMFrameConversionError('Relative separation changed unexpectedly in frame transform')

    speed_m_s = float(np.linalg.norm(updated_velocities[1] - updated_velocities[0]) * 1000)
    miss_m = float(result['miss_distance_m'])
    geometric_ok = abs(after_m - miss_m) <= max(10.0, 0.01 * miss_m)
    provider_speed = result.get('provider_reported_relative_speed_m_s')
    speed_ok = (provider_speed is None or
                abs(speed_m_s - float(provider_speed)) <= max(1.0, 0.01 * float(provider_speed)))
    result['geometry_check'] = {
        'relative_position_norm_m': after_m,
        'difference_from_reported_m': abs(after_m - miss_m),
        'consistent_with_reported_miss_distance': bool(geometric_ok),
        'derived_relative_speed_m_s': speed_m_s,
        'consistent_with_reported_relative_speed': bool(speed_ok),
    }
    result['original_object_states_frame'] = 'ITRF'
    result['object_states_frame'] = 'GCRF'
    result['state_transform'] = {
        'source_frame': 'ITRF',
        'target_frame': 'GCRF',
        'epoch_utc': parsed_cdm['tca_utc'],
        'method': 'astropy_ITRS_to_GCRS_cartesian_position_and_velocity',
        'iers_ut1_source': 'IERS_B' if int(ut1_status) == int(iers.FROM_IERS_B) else 'IERS_A',
        'iers_polar_motion_source': 'IERS_B' if int(pm_status) == int(iers.FROM_IERS_B) else 'IERS_A',
        'original_input_sha256_preserved': True,
        'rtn_covariance_components_unchanged': True,
    }
    result['status'] = ('parsed_unverified' if geometric_ok and speed_ok
                        else 'parsed_with_geometry_warning')
    result['operational_clearance'] = False
    result['maneuver_recommendation'] = False
    result['computed_collision_probability'] = None
    result.setdefault('notes', []).extend([
        'ITRF Cartesian position and velocity were transformed to GCRS at TCA using Astropy and non-predicted IERS data.',
        'CDM RTN covariance entries retained unchanged; downstream RTN basis uses transformed inertial state.',
        'The original CDM hash refers to the unmodified input. Source authentication and covariance accuracy remain unverified.',
    ])
    return result
