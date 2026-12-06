from datetime import datetime, timezone

from sgp4.api import Satrec, jday
from sgp4 import omm


def propagate_object(space_object, at_time=None):
    """Propagate an object's OMM orbit to a requested UTC time.

    If at_time is omitted, use the current time to preserve existing API behavior.
    The returned position and velocity are in the TEME reference frame.
    """
    if at_time is None:
        at_time = datetime.now(timezone.utc)
    elif at_time.tzinfo is None or at_time.utcoffset() is None:
        raise ValueError("at_time must include a timezone")

    at_time = at_time.astimezone(timezone.utc)

    satellite = Satrec()
    omm.initialize(satellite, space_object.raw_omm)

    jd, fr = jday(
        at_time.year,
        at_time.month,
        at_time.day,
        at_time.hour,
        at_time.minute,
        at_time.second + at_time.microsecond / 1_000_000,
    )

    error, position, velocity = satellite.sgp4(jd, fr)

    if error != 0:
        return {"error": error}

    return {
        "timestamp": at_time.isoformat(),
        "position_km": {
            "x": position[0],
            "y": position[1],
            "z": position[2],
        },
        "velocity_km_s": {
            "vx": velocity[0],
            "vy": velocity[1],
            "vz": velocity[2],
        },
    }
