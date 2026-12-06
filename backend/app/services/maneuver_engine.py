"""Hypothetical impulsive maneuvers for OrbitGuard V1.

All burns are applied in GCRS after propagating the pre-burn state to the
requested burn time. This module never sends spacecraft commands.
"""

from datetime import datetime, timezone
from math import isfinite
from uuid import uuid4

import numpy as np

from app.models.orbit_solution import OrbitSolution
from app.services.numerical_propagator import propagate_state_vector


DIRECTIONS = (
    "prograde", "retrograde", "radial_out", "radial_in",
    "normal_plus", "normal_minus",
)


def _unit(vector: np.ndarray) -> np.ndarray:
    magnitude = float(np.linalg.norm(vector))
    if not isfinite(magnitude) or magnitude < 1e-12:
        raise ValueError("Cannot determine a maneuver direction from this state")
    return vector / magnitude


def apply_impulsive_maneuver(
    solution: OrbitSolution,
    burn_time: datetime,
    direction: str = "prograde",
    delta_v_m_s: float = 0.1,
) -> OrbitSolution:
    """Return a NEW hypothetical state-vector solution after an instant burn.

    The original solution remains unchanged. Burn directions are defined from
    the pre-burn GCRS position and velocity. delta_v_m_s is in meters/second.
    """
    if solution.representation != "STATE_VECTOR":
        raise ValueError("Maneuver V1 requires a STATE_VECTOR orbit solution")
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of: {', '.join(DIRECTIONS)}")
    if not isfinite(delta_v_m_s) or not 0 < delta_v_m_s <= 10:
        raise ValueError("delta_v_m_s must be finite and between 0 and 10 m/s")
    if burn_time.tzinfo is None or burn_time.utcoffset() is None:
        raise ValueError("burn_time must include a timezone")
    burn_time = burn_time.astimezone(timezone.utc)
    if burn_time < solution.epoch_utc.astimezone(timezone.utc):
        raise ValueError("The burn must not precede the orbit solution epoch")

    before = propagate_state_vector(solution, burn_time)
    if before["reference_frame"] != "GCRS":
        raise ValueError("Maneuver calculation requires a GCRS state")

    position = np.array(
        [before["position_km"][axis] for axis in ("x", "y", "z")], dtype=float
    )
    velocity = np.array(
        [before["velocity_km_s"][axis] for axis in ("vx", "vy", "vz")], dtype=float
    )

    prograde = _unit(velocity)
    radial = _unit(position)
    normal = _unit(np.cross(position, velocity))
    axes = {
        "prograde": prograde,
        "retrograde": -prograde,
        "radial_out": radial,
        "radial_in": -radial,
        "normal_plus": normal,
        "normal_minus": -normal,
    }
    # Numerical propagator uses km/s. Convert the requested m/s first.
    delta_v_vector = axes[direction] * (delta_v_m_s / 1000.0)
    new_velocity = velocity + delta_v_vector

    return OrbitSolution(
        solution_id=f"maneuver-{uuid4().hex}",
        norad_id=solution.norad_id,
        source_id="controlled_maneuver",
        dependency_group=solution.dependency_group,
        source_kind="simulation",
        epoch_utc=burn_time,
        frame="GCRS",
        representation="STATE_VECTOR",
        data={
            "position_km": dict(zip(("x", "y", "z"), position.tolist())),
            "velocity_km_s": dict(zip(("vx", "vy", "vz"), new_velocity.tolist())),
            "parent_solution_id": solution.solution_id,
            "maneuver": {
                "burn_time_utc": burn_time.isoformat(),
                "direction": direction,
                "delta_v_m_s": float(delta_v_m_s),
                "delta_v_gcrs_km_s": dict(
                    zip(("vx", "vy", "vz"), delta_v_vector.tolist())
                ),
                "model": "instantaneous_impulse_two_body",
            },
        },
        quality_status="unverified",
        is_hypothetical=True,
        version=1,
    )
