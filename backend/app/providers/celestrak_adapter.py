
import hashlib
import json
from datetime import datetime, timezone

from app.models.space_object import SpaceObject
from app.models.orbit_solution import OrbitSolution


def celestrak_to_solution(obj: SpaceObject) -> OrbitSolution:

    # Convert CelesTrak's epoch into a UTC datetime
    epoch = datetime.fromisoformat(
        obj.epoch.replace("Z", "+00:00")
    )

    if epoch.tzinfo is None:
        epoch = epoch.replace(tzinfo=timezone.utc)

    # Generate a repeatable ID from the orbital data
    raw_data = json.dumps(
        obj.raw_omm,
        sort_keys=True,
        default=str
    )

    fingerprint = hashlib.sha256(
        raw_data.encode("utf-8")
    ).hexdigest()[:16]

    # Convert our existing SpaceObject into OrbitSolution
    return OrbitSolution(
        solution_id=f"celestrak-{obj.norad_id}-{fingerprint}",
        norad_id=obj.norad_id,
        source_id="celestrak",
        dependency_group="public_gp_catalog",
        source_kind="catalog",
        epoch_utc=epoch,
        frame="TEME",
        representation="OMM",
        data=obj.raw_omm.copy(),
        quality_status="unverified",
        is_hypothetical=False,
        version=1
    )
