
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    ConfigDict
)


class OrbitSolution(BaseModel):

    model_config = ConfigDict(extra="forbid")

    solution_id: str
    norad_id: int = Field(gt=0)

    source_id: str
    dependency_group: str

    source_kind: Literal[
        "catalog",
        "operator",
        "simulation"
    ]

    epoch_utc: AwareDatetime

    frame: Literal[
        "TEME",
        "GCRS",
        "ICRF",
        "ITRS"
    ]

    representation: Literal[
        "OMM",
        "TLE",
        "STATE_VECTOR"
    ]

    data: dict[str, Any]

    quality_status: Literal[
        "unverified",
        "accepted",
        "rejected"
    ] = "unverified"

    is_hypothetical: bool = False

    version: int = Field(default=1, ge=1)
