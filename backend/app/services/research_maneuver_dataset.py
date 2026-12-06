"""Research-only preparation of real CelesTrak OMM orbital states."""

from datetime import datetime, timezone
from hashlib import sha256
from json import dumps
from math import isfinite
from typing import Any

from sgp4 import omm
from sgp4.api import Satrec, jday

from app.models.orbit_solution import OrbitSolution


def _parse_omm_epoch(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("OMM record has no valid EPOCH")

    epoch = datetime.fromisoformat(value.replace("Z", "+00:00"))

    if epoch.tzinfo is None:
        epoch = epoch.replace(tzinfo=timezone.utc)

    return epoch.astimezone(timezone.utc)


def _build_satrec(record: dict) -> tuple[int, datetime, Satrec]:
    """Validate and initialise SGP4 directly from an OMM record."""

    if not isinstance(record, dict):
        raise ValueError("Expected an OMM dictionary")

    try:
        norad_id = int(record["NORAD_CAT_ID"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid NORAD_CAT_ID") from exc

    if norad_id <= 0:
        raise ValueError("NORAD_CAT_ID must be positive")

    epoch = _parse_omm_epoch(record.get("EPOCH"))

    expected_metadata = {
        "REF_FRAME": "TEME",
        "TIME_SYSTEM": "UTC",
        "MEAN_ELEMENT_THEORY": "SGP4",
    }

    for field, expected in expected_metadata.items():
        value = record.get(field)
        if value is not None and str(value).upper() != expected:
            raise ValueError(
                f"Unsupported OMM {field}: {value}"
            )

    fields = dict(record)

    if fields.get("OBJECT_ID") is None:
        fields["OBJECT_ID"] = ""

    satellite = Satrec()

    try:
        omm.initialize(satellite, fields)
    except Exception as exc:
        raise ValueError(
            f"SGP4 initialisation failed for NORAD {norad_id}: {exc}"
        ) from exc

    return norad_id, epoch, satellite


def omm_to_teme_state_vector(
    record: dict,
    at_time: datetime,
    *,
    max_element_age_hours: float = 48.0,
) -> OrbitSolution:
    """Propagate a real OMM record to a common UTC epoch using SGP4.

    Output:
        TEME position in km.
        TEME velocity in km/s.

    The output is compatible with ORBITGUARD's numerical propagator.
    """

    if at_time.tzinfo is None or at_time.utcoffset() is None:
        raise ValueError("Analysis time must be timezone-aware")

    if (
        isinstance(max_element_age_hours, bool)
        or not isfinite(float(max_element_age_hours))
        or max_element_age_hours <= 0
    ):
        raise ValueError("Invalid maximum element age")

    target = at_time.astimezone(timezone.utc)

    norad_id, element_epoch, satellite = _build_satrec(record)

    age_hours = (
        target - element_epoch
    ).total_seconds() / 3600.0

    if age_hours < 0:
        raise ValueError(
            f"Analysis epoch precedes OMM epoch for NORAD {norad_id}"
        )

    if age_hours > max_element_age_hours:
        raise ValueError(
            f"OMM elements exceed the age limit for NORAD {norad_id}"
        )

    jd, fraction = jday(
        target.year,
        target.month,
        target.day,
        target.hour,
        target.minute,
        target.second + target.microsecond / 1_000_000.0,
    )

    error, position, velocity = satellite.sgp4(jd, fraction)

    if error != 0:
        raise ValueError(
            f"SGP4 propagation failed for NORAD {norad_id}, error {error}"
        )

    if not all(isfinite(float(v)) for v in (*position, *velocity)):
        raise ValueError("SGP4 returned non-finite orbital state")

    fingerprint = sha256(
        dumps(record, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()

    timestamp_key = target.strftime("%Y%m%dT%H%M%S%fZ")

    return OrbitSolution(
        solution_id=f"celestrak-sgp4-{norad_id}-{fingerprint[:12]}-{timestamp_key}",
        norad_id=norad_id,
        source_id="celestrak",
        dependency_group="public_gp_catalog",
        source_kind="catalog",
        epoch_utc=target,
        frame="TEME",
        representation="STATE_VECTOR",
        data={
            "position_km": {
                "x": float(position[0]),
                "y": float(position[1]),
                "z": float(position[2]),
            },
            "velocity_km_s": {
                "vx": float(velocity[0]),
                "vy": float(velocity[1]),
                "vz": float(velocity[2]),
            },
            "omm_epoch_utc": element_epoch.isoformat(),
            "propagated_at_utc": target.isoformat(),
            "element_age_hours": round(age_hours, 6),
            "propagation_model": "SGP4_OMM",
            "raw_omm_sha256": fingerprint,
        },
        quality_status="unverified",
        is_hypothetical=False,
        version=1,
    )
