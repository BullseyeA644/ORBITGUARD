"""J2 numerical propagation for offline maneuver research."""

import numpy as np
from scipy.integrate import solve_ivp

from app.services.numerical_propagator import propagate_state_vector

MU = 398600.4418
RE = 6378.137
J2 = 1.08262668e-3


def dynamics_j2(t, state):

    r = state[:3]
    v = state[3:]

    x, y, z = r
    radius = np.linalg.norm(r)

    gravity = -MU * r / radius**3

    factor = 1.5 * J2 * MU * RE**2 / radius**5

    q = 5 * z**2 / radius**2

    perturbation = factor * np.array([
        x * (q - 1),
        y * (q - 1),
        z * (q - 3)
    ])

    return np.concatenate([
        v,
        gravity + perturbation
    ])


def build_j2_trajectory(
    solution,
    duration_seconds,
    *,
    max_step=60.0
):
    """Build a continuous GCRS trajectory using central gravity and J2."""

    duration_seconds = float(duration_seconds)

    if not np.isfinite(duration_seconds) or not 0 < duration_seconds <= 86400:
        raise ValueError("Invalid propagation duration")

    if not np.isfinite(max_step) or max_step <= 0:
        raise ValueError("Invalid integration step")

    initial = propagate_state_vector(
        solution,
        solution.epoch_utc
    )

    p = initial["position_km"]
    v = initial["velocity_km_s"]

    y0 = np.array([
        p["x"], p["y"], p["z"],
        v["vx"], v["vy"], v["vz"]
    ], dtype=float)

    trajectory = solve_ivp(
        dynamics_j2,
        (0.0, duration_seconds),
        y0,
        method="DOP853",
        rtol=1e-10,
        atol=1e-12,
        max_step=max_step,
        dense_output=True
    )

    if not trajectory.success:
        raise RuntimeError(trajectory.message)

    return trajectory
