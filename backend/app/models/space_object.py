from pydantic import BaseModel


class SpaceObject(BaseModel):
    name: str
    norad_id: int
    inclination: float
    eccentricity: float
    raan: float
    argument_of_perigee: float
    mean_anomaly: float
    mean_motion: float
    epoch: str
    source: str = "celestrak"

    raw_omm: dict