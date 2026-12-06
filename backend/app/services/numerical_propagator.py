
"""Numerical orbit propagation for OrbitGuard."""

from datetime import datetime, timezone

import numpy as np
from scipy.integrate import solve_ivp

from astropy import units as u
from astropy.coordinates import (
    CartesianDifferential,
    CartesianRepresentation,
    GCRS,
    TEME,
)
from astropy.time import Time
from astropy.utils import iers

from app.models.orbit_solution import OrbitSolution


MU_EARTH_KM3_S2 = 398600.4418

# Allow offline use of bundled Earth orientation data
iers.conf.auto_download = False


def _gravity(_seconds: float, state: np.ndarray) -> np.ndarray:
    """Calculate Earth's gravitational acceleration."""

    position = state[:3]
    radius = float(np.linalg.norm(position))

    if radius < 6371.0:
        raise ValueError("State is inside Earth")

    acceleration = (
        -MU_EARTH_KM3_S2 * position / radius**3
    )

    return np.concatenate((state[3:], acceleration))


def _initial_gcrs_state(solution: OrbitSolution) -> np.ndarray:
    """Read position and velocity, converting TEME to GCRS."""

    data = solution.data

    position = np.array(
        [data["position_km"][axis] for axis in ("x", "y", "z")],
        dtype=float,
    )

    velocity = np.array(
        [data["velocity_km_s"][axis] for axis in ("vx", "vy", "vz")],
        dtype=float,
    )

    if not np.all(np.isfinite(position)):
        raise ValueError("Invalid position")

    if not np.all(np.isfinite(velocity)):
        raise ValueError("Invalid velocity")

    if solution.frame == "GCRS":
        return np.concatenate((position, velocity))

    if solution.frame != "TEME":
        raise ValueError("Only TEME and GCRS are supported")

    epoch = Time(solution.epoch_utc)

    representation = CartesianRepresentation(
        position * u.km,
        differentials=CartesianDifferential(
            velocity * u.km / u.s
        ),
    )

    gcrs = TEME(
        representation,
        obstime=epoch
    ).transform_to(GCRS(obstime=epoch))

    gcrs_position = gcrs.cartesian.xyz.to_value(u.km)

    gcrs_velocity = (
        gcrs.cartesian.differentials["s"]
        .d_xyz.to_value(u.km / u.s)
    )

    return np.concatenate(
        (gcrs_position, gcrs_velocity)
    )


def propagate_state_vector(
    solution: OrbitSolution,
    at_time: datetime,
    max_duration_hours: float = 24.0,
) -> dict:
    """Predict a satellite's future position and velocity."""

    if solution.representation != "STATE_VECTOR":
        raise ValueError("Expected a STATE_VECTOR solution")

    if at_time.tzinfo is None or at_time.utcoffset() is None:
        raise ValueError("Time must include timezone information")

    if not np.isfinite(max_duration_hours) or max_duration_hours <= 0:
        raise ValueError("Invalid propagation duration")

    epoch = solution.epoch_utc.astimezone(timezone.utc)
    target = at_time.astimezone(timezone.utc)

    elapsed_seconds = (target - epoch).total_seconds()

    if abs(elapsed_seconds) > max_duration_hours * 3600:
        raise ValueError("Requested time exceeds propagation window")

    state0 = _initial_gcrs_state(solution)

    if elapsed_seconds == 0:
        final_state = state0

    else:
        result = solve_ivp(
            _gravity,
            t_span=(0.0, elapsed_seconds),
            y0=state0,
            method="DOP853",
            rtol=1e-10,
            atol=1e-12,
            max_step=60.0,
        )

        if not result.success:
            raise RuntimeError(result.message)

        final_state = result.y[:, -1]

    x, y, z, vx, vy, vz = map(float, final_state)

    return {
        "solution_id": solution.solution_id,
        "norad_id": solution.norad_id,
        "timestamp": target.isoformat(),
        "reference_frame": "GCRS",
        "method": "two_body_numerical",
        "elapsed_seconds": elapsed_seconds,
        "position_km": {
            "x": x,
            "y": y,
            "z": z
        },
        "velocity_km_s": {
            "vx": vx,
            "vy": vy,
            "vz": vz
        },
        "note": "Hypothetical screening model, not operational collision safety."
    }
