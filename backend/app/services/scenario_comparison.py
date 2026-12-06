"""Compare OrbitGuard's baseline and controlled hypothetical orbital scenarios.

All differences are computed at matching UTC times in the GCRS frame.
The numerical control separates propagator-model differences from an
intentional change to the initial state vector.
"""

from datetime import datetime, timedelta

import numpy as np
from astropy import units as u
from astropy.coordinates import (
    CartesianDifferential,
    CartesianRepresentation,
    GCRS,
    TEME,
)
from astropy.time import Time

from app.models.space_object import SpaceObject
from app.providers.celestrak_adapter import celestrak_to_solution
from app.providers.simulated_adapter import create_simulated_solution
from app.services.numerical_propagator import propagate_state_vector
from app.services.orbit_propagator import propagate_object


def _position(result: dict) -> np.ndarray:
    """Read a position vector in kilometres."""
    return np.array(
        [result["position_km"][axis] for axis in ("x", "y", "z")],
        dtype=float,
    )


def _sgp4_position_in_gcrs(sgp4_result: dict) -> np.ndarray:
    """Convert an SGP4 TEME state to GCRS at the same timestamp."""
    if "error" in sgp4_result:
        raise ValueError(f"SGP4 error: {sgp4_result['error']}")

    obstime = Time(datetime.fromisoformat(sgp4_result["timestamp"]))
    position = _position(sgp4_result)
    velocity = np.array(
        [sgp4_result["velocity_km_s"][axis] for axis in ("vx", "vy", "vz")],
        dtype=float,
    )
    teme_state = TEME(
        CartesianRepresentation(
            position * u.km,
            differentials=CartesianDifferential(velocity * u.km / u.s),
        ),
        obstime=obstime,
    )
    gcrs_state = teme_state.transform_to(GCRS(obstime=obstime))
    return gcrs_state.cartesian.xyz.to_value(u.km)


def compare_scenarios(
    obj: SpaceObject,
    sample_minutes: tuple[int, ...] = (0, 5, 10, 20),
    radial_offset_km: float = 0.1,
    velocity_offset_km_s: float = 0.00001,
) -> dict:
    """Compare one object's predicted position under three model/scenario paths.

    Baseline: CelesTrak OMM propagated with SGP4.
    Control: unperturbed state propagated numerically.
    Hypothetical: perturbed state propagated numerically.
    """
    if not sample_minutes or any(
        not isinstance(m, int) or isinstance(m, bool) or m < 0 or m > 1440
        for m in sample_minutes
    ):
        raise ValueError("Sample times must be integer minutes from 0 to 1440")

    base = celestrak_to_solution(obj)
    control = create_simulated_solution(
        obj, radial_offset_km=0.0, velocity_offset_km_s=0.0
    )
    hypothetical = create_simulated_solution(
        obj,
        radial_offset_km=radial_offset_km,
        velocity_offset_km_s=velocity_offset_km_s,
    )

    samples = []
    for minutes in sample_minutes:
        timestamp = base.epoch_utc + timedelta(minutes=minutes)
        sgp4_result = propagate_object(obj, at_time=timestamp)
        baseline_gcrs = _sgp4_position_in_gcrs(sgp4_result)
        control_gcrs = _position(propagate_state_vector(control, timestamp))
        hypothetical_gcrs = _position(
            propagate_state_vector(hypothetical, timestamp)
        )

        samples.append(
            {
                "minutes_from_epoch": minutes,
                "timestamp_utc": timestamp.isoformat(),
                "propagator_difference_km": float(
                    np.linalg.norm(baseline_gcrs - control_gcrs)
                ),
                "scenario_difference_km": float(
                    np.linalg.norm(control_gcrs - hypothetical_gcrs)
                ),
                "total_difference_km": float(
                    np.linalg.norm(baseline_gcrs - hypothetical_gcrs)
                ),
            }
        )

    return {
        "norad_id": obj.norad_id,
        "name": obj.name,
        "baseline_source": base.source_id,
        "hypothetical_source": hypothetical.source_id,
        "same_dependency_group": (
            base.dependency_group == hypothetical.dependency_group
        ),
        "reference_frame": "GCRS",
        "radial_offset_km": radial_offset_km,
        "velocity_offset_km_s": velocity_offset_km_s,
        "samples": samples,
        "note": (
            "Hypothetical comparison, not independent source validation. "
            "Propagator differences are reported separately. "
            "These are position differences for ONE object, not conjunction miss distances."
        ),
    }