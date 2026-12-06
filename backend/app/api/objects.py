from fastapi import APIRouter, HTTPException

from app.api._celestrak import load_space_objects
from app.providers.celestrak import fetch_space_objects
from app.services.orbit_propagator import propagate_object


router = APIRouter(
    prefix="/api/v1/objects",
    tags=["Space Objects"]
)


@router.get("/")
async def get_space_objects():
    objects = await load_space_objects(fetch_space_objects)

    return {
        "count": len(objects),
        "objects": objects
    }


@router.get("/{norad_id}/position")
async def get_object_position(norad_id: int):

    objects = await load_space_objects(fetch_space_objects)

    for obj in objects:

        if obj.norad_id == norad_id:

            position = propagate_object(obj)

            return {
                "object": obj.name,
                "norad_id": obj.norad_id,
                **position
            }

    raise HTTPException(
        status_code=404,
        detail="Space object not found"
    )