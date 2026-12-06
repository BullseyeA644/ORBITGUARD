"""Compare a two-object conjunction under controlled orbit scenarios.

Both scenarios use the SAME two-body numerical propagator in GCRS.
The alternative is derived from CelesTrak, NOT an independent orbit source.
For research screening only; no covariance or collision probability.
"""

from datetime import timedelta
from math import ceil, isfinite

import numpy as np
from scipy.optimize import brentq

from app.providers.simulated_adapter import create_simulated_solution
from app.services.numerical_propagator import propagate_state_vector


def _state(solution, timestamp):
    result = propagate_state_vector(solution, timestamp)
    if result["reference_frame"] != "GCRS":
        raise ValueError("Expected GCRS state")
    position = np.array(
        [result["position_km"][axis] for axis in ("x", "y", "z")],
        dtype=float,
    )
    velocity = np.array(
        [result["velocity_km_s"][axis] for axis in ("vx", "vy", "vz")],
        dtype=float,
    )
    return position, velocity


def _closest_approach(solution_a, solution_b, start, duration_s, step_seconds):
    """Find one lowest separation within the requested time interval."""

    # Cache time samples because both distance and speed are needed at TCA.
    cache = {}

    def separation(seconds):
        seconds = float(seconds)
        if seconds not in cache:
            timestamp = start + timedelta(seconds=seconds)
            pos_a, vel_a = _state(solution_a, timestamp)
            pos_b, vel_b = _state(solution_b, timestamp)
            delta_r = pos_a - pos_b
            delta_v = vel_a - vel_b
            cache[seconds] = (
                float(np.linalg.norm(delta_r)),
                float(np.linalg.norm(delta_v)),
                float(np.dot(delta_r, delta_v)),
            )
        return cache[seconds]

    count = max(1, ceil(duration_s / step_seconds))
    samples = np.linspace(0.0, float(duration_s), count + 1)
    sampled = [separation(t) for t in samples]

    # dr · dv changing from negative to positive signals closest approach.
    # Refine the time between samples with a root finder.
    candidates = [float(t) for t in samples]
    for i in range(len(samples) - 1):
        left = sampled[i][2]
        right = sampled[i + 1][2]
        if left < 0 < right:
            root = brentq(
                lambda sec: separation(sec)[2],
                float(samples[i]),
                float(samples[i + 1]),
                xtol=0.01,
            )
            candidates.append(float(root))
    best_seconds = min(candidates, key=lambda sec: separation(sec)[0])
    miss_km, relative_speed, _ = separation(best_seconds)

    return {
        "tca_utc": (start + timedelta(seconds=best_seconds)).isoformat(),
        "miss_distance_km": round(miss_km, 6),
        "relative_speed_km_s": round(relative_speed, 6),
        "tca_at_window_boundary": (
            best_seconds < 0.01 or duration_s - best_seconds < 0.01
        ),
    }


def compare_pair_scenarios(
    object_a,
    object_b,
    *,
    duration_minutes=20,
    step_seconds=120,
    radial_offset_km=0.1,
    velocity_offset_km_s=0.00001,
):
    """Compare a nominal pair and a hypothetical change to object A's orbit."""
    if object_a.norad_id == object_b.norad_id:
        raise ValueError("Choose two different objects")
    if not 1 <= duration_minutes <= 120:
        raise ValueError("duration_minutes must be between 1 and 120")
    if not 10 <= step_seconds <= 600:
        raise ValueError("step_seconds must be between 10 and 600")
    if not all(isfinite(v) for v in (radial_offset_km, velocity_offset_km_s)):
        raise ValueError("Offsets must be finite numbers")

    nominal_a = create_simulated_solution(
        object_a, radial_offset_km=0.0, velocity_offset_km_s=0.0
    )
    nominal_b = create_simulated_solution(
        object_b, radial_offset_km=0.0, velocity_offset_km_s=0.0
    )
    alternate_a = create_simulated_solution(
        object_a,
        radial_offset_km=radial_offset_km,
        velocity_offset_km_s=velocity_offset_km_s,
    )

    # Both objects must be compared at exactly the same times.
    start = max(nominal_a.epoch_utc, nominal_b.epoch_utc)
    duration_s = duration_minutes * 60
    epoch_gap_s = (
        start - min(nominal_a.epoch_utc, nominal_b.epoch_utc)
    ).total_seconds()
    if epoch_gap_s + duration_s > 24 * 3600:
        raise ValueError("Orbit epochs are too far apart for this 24-hour numerical model")

    nominal = _closest_approach(
        nominal_a, nominal_b, start, duration_s, step_seconds
    )
    alternate = _closest_approach(
        alternate_a, nominal_b, start, duration_s, step_seconds
    )

    return {
        "object_a": {"norad_id": object_a.norad_id, "name": object_a.name},
        "object_b": {"norad_id": object_b.norad_id, "name": object_b.name},
        "start_utc": start.isoformat(),
        "duration_minutes": duration_minutes,
        "reference_frame": "GCRS",
        "propagation_model": "two_body_numerical",
        "nominal": nominal,
        "hypothetical_a_offset": alternate,
        "miss_distance_change_km": round(
            alternate["miss_distance_km"] - nominal["miss_distance_km"], 6
        ),
        "perturbation_on_a": {
            "radial_offset_km": radial_offset_km,
            "velocity_offset_km_s": velocity_offset_km_s,
        },
        "same_underlying_catalog": True,
        "note": (
            "Controlled comparison, not two independent providers. "
            "A smaller miss distance is not a collision probability. "
            "One closest approach is returned per scenario within the chosen window; "
            "model and observation uncertainty are not quantified."
        ),
    }
