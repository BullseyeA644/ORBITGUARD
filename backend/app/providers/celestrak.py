import httpx

from app.models.space_object import SpaceObject


CELESTRAK_URL = (
    "https://celestrak.org/NORAD/elements/gp.php"
    "?GROUP=STATIONS&FORMAT=JSON"
)


async def fetch_space_objects():
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(CELESTRAK_URL)
        response.raise_for_status()

        raw_objects = response.json()

        cleaned_objects = []

        for obj in raw_objects:
            space_object = SpaceObject(
                name=obj["OBJECT_NAME"],
                norad_id=int(obj["NORAD_CAT_ID"]),
                inclination=float(obj["INCLINATION"]),
                eccentricity=float(obj["ECCENTRICITY"]),
                raan=float(obj["RA_OF_ASC_NODE"]),
                argument_of_perigee=float(obj["ARG_OF_PERICENTER"]),
                mean_anomaly=float(obj["MEAN_ANOMALY"]),
                mean_motion=float(obj["MEAN_MOTION"]),
                epoch=obj["EPOCH"],
                raw_omm=obj
            )

            cleaned_objects.append(space_object)

        return cleaned_objects