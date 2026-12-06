"""Create a clearly labeled hypothetical orbit from an existing CelesTrak OMM.

This is a test scenario, not an independent orbital measurement.
"""

import hashlib
import math
from datetime import timezone

from sgp4 import omm
from sgp4.api import Satrec, jday

from app.models.orbit_solution import OrbitSolution
from app.models.space_object import SpaceObject
from app.providers.celestrak_adapter import celestrak_to_solution


def create_simulated_solution(
    obj: SpaceObject,
    radial_offset_km: float = 0.1,
    velocity_offset_km_s: float = 0.00001,
) -> OrbitSolution:
    """Perturb position radially and velocity along its current direction."""
    if not all(map(math.isfinite, (radial_offset_km, velocity_offset_km_s))):
        raise ValueError("Offsets must be finite numbers")

    base = celestrak_to_solution(obj)
    epoch = base.epoch_utc.astimezone(timezone.utc)

    satellite = Satrec()
    omm.initialize(satellite, obj.raw_omm)
    jd, fr = jday(
        epoch.year, epoch.month, epoch.day,
        epoch.hour, epoch.minute,
        epoch.second + epoch.microsecond / 1_000_000,
    )
    error, position, velocity = satellite.sgp4(jd, fr)
    if error != 0:
        raise ValueError(f"SGP4 error {error} for NORAD {obj.norad_id}")

    radius = math.sqrt(sum(value * value for value in position))
    speed = math.sqrt(sum(value * value for value in velocity))
    if radius == 0 or speed == 0:
        raise ValueError("Invalid state vector")

    new_position = [
        value + radial_offset_km * value / radius for value in position
    ]
    new_velocity = [
        value + velocity_offset_km_s * value / speed for value in velocity
    ]

    fingerprint = hashlib.sha256(
        f"{base.solution_id}|{radial_offset_km}|{velocity_offset_km_s}".encode()
    ).hexdigest()[:16]

    return OrbitSolution(
        solution_id=f"sim-{obj.norad_id}-{fingerprint}",
        norad_id=obj.norad_id,
        source_id="controlled_simulation",
        dependency_group=base.dependency_group,
        source_kind="simulation",
        epoch_utc=epoch,
        frame="TEME",
        representation="STATE_VECTOR",
        data={
            "position_km": dict(zip(("x", "y", "z"), new_position)),
            "velocity_km_s": dict(zip(("vx", "vy", "vz"), new_velocity)),
            "parent_solution_id": base.solution_id,
            "perturbation": {
                "radial_offset_km": radial_offset_km,
                "velocity_offset_km_s": velocity_offset_km_s,
            },
        },
        quality_status="unverified",
        is_hypothetical=True,
        version=1,
    )
