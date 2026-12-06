"""Two-object conjunction screening using the existing SGP4 propagator.

A threshold crossing means 'review this encounter', not 'collision will happen'.
No covariance or collision probability is computed by this module.
"""

from datetime import datetime, timedelta, timezone
from math import dist

from scipy.optimize import brentq

from app.services.orbit_propagator import propagate_object


def find_closest_approach(
    object_a,
    object_b,
    start_time: datetime,
    duration_minutes: int = 90,
    step_seconds: int = 60,
    screening_threshold_km: float = 10.0,
) -> dict:
    """Find the closest predicted approach for two objects over a time window.

    Sample relative motion, then locate minima where objects switch from
    approaching to separating. Distances use TEME km and velocities use km/s.
    """
    if start_time.tzinfo is None or start_time.utcoffset() is None:
        raise ValueError("start_time must include a timezone")
    if object_a.norad_id == object_b.norad_id:
        raise ValueError("Choose two different space objects")
    if duration_minutes <= 0 or step_seconds <= 0:
        raise ValueError("duration_minutes and step_seconds must be positive")
    if screening_threshold_km <= 0:
        raise ValueError("screening_threshold_km must be positive")

    start_time = start_time.astimezone(timezone.utc)
    duration_s = duration_minutes * 60

    def relative_motion(offset_s: float):
        when = start_time + timedelta(seconds=offset_s)
        a = propagate_object(object_a, at_time=when)
        b = propagate_object(object_b, at_time=when)
        for obj, result in ((object_a, a), (object_b, b)):
            if "error" in result:
                raise ValueError(
                    f"SGP4 error {result['error']} for NORAD {obj.norad_id}"
                )

        pa, pb = a["position_km"], b["position_km"]
        va, vb = a["velocity_km_s"], b["velocity_km_s"]
        dr = tuple(pa[k] - pb[k] for k in ("x", "y", "z"))
        dv = tuple(va[k] - vb[k] for k in ("vx", "vy", "vz"))
        distance_km = dist(dr, (0.0, 0.0, 0.0))
        approach_indicator = sum(x * v for x, v in zip(dr, dv))
        speed_km_s = dist(dv, (0.0, 0.0, 0.0))
        return distance_km, approach_indicator, speed_km_s

    # Sample the requested period, including the final endpoint.
    offsets = [float(t) for t in range(0, duration_s, step_seconds)]
    offsets.append(float(duration_s))
    sampled = [relative_motion(t) for t in offsets]
    candidates = [offsets[0], offsets[-1]]

    # dr·dv changes from negative to positive at a closest approach.
    # Root-finding locates the time more accurately than the sample interval.
    for i in range(len(offsets) - 1):
        left = sampled[i][1]
        right = sampled[i + 1][1]
        if left == 0:
            candidates.append(offsets[i])
        if left < 0 < right:
            tca_offset = brentq(
                lambda seconds: relative_motion(seconds)[1],
                offsets[i],
                offsets[i + 1],
                xtol=0.01,
            )
            candidates.append(tca_offset)
    if sampled[-1][1] == 0:
        candidates.append(offsets[-1])

    tca_offset = min(candidates, key=lambda t: relative_motion(t)[0])
    miss_km, _, speed_km_s = relative_motion(tca_offset)

    return {
        "object_a": {"norad_id": object_a.norad_id, "name": object_a.name},
        "object_b": {"norad_id": object_b.norad_id, "name": object_b.name},
        "tca_utc": (start_time + timedelta(seconds=tca_offset)).isoformat(),
        "miss_distance_km": round(miss_km, 6),
        "relative_speed_km_s": round(speed_km_s, 6),
        "screening_threshold_km": screening_threshold_km,
        "screening_triggered": miss_km <= screening_threshold_km,
        "reference_frame": "TEME",
        "method": "sampled_radial_velocity_with_root_refinement",
        "note": "Screening only, not a collision probability or safety determination.",
    }
