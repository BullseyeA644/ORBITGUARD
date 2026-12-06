"""Controlled two-satellite approach for the ORBITGUARD local demo.

Two physically propagated GCRS state vectors, constructed by defining an
interior closest approach and integrating B's desired state backwards to a
common epoch. This demo contains NO independent measurements, uncertainty,
or operational collision-probability estimate.

Scenario selection is stored per-event in SQLite. Legacy events without a
scenario record continue using the earlier near-coincident initial states.
"""

from datetime import datetime, timedelta, timezone
from functools import lru_cache

import numpy as np
from scipy.integrate import solve_ivp
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base
from app.models.orbit_solution import OrbitSolution


MU_KM3_S2 = 398600.4418
TCA_OFFSET_SECONDS = 600
NOMINAL_MISS_KM = 0.040
RELATIVE_SPEED_KM_S = 0.008
SCENARIO_APPROACH = "converging_pass_v1"
SCENARIO_LEGACY = "legacy_nearby_v1"

# Each preset is a deterministic two-body simulation. Target miss distances are
# geometric point-object separations, NOT confirmed collisions or Pc estimates.
PRESET_DEFINITIONS = (
    {
        "id": "closing_track",
        "scenario_type": "same_track_closing_v1",
        "title": "Same-track closing approach",
        "description": "A1 and B1 begin about 7 km apart in the same orbital plane, then converge to a 6 m near miss.",
        "lesson": "Why satellites that look far apart can approach closely later",
        "target_miss_distance_m": 6.0,
        "relative_encounter_speed_m_s": 12.0,
        "target_tca_offset_seconds": 600,
        "initial_separation_km_approx": 6.9,
    },
    {
        "id": "crossing_orbits",
        "scenario_type": "crossing_orbit_planes_v1",
        "title": "Crossing orbital paths",
        "description": "A1 and B1 start about 1,400 km apart on visibly inclined orbital planes. Their paths meet near the same time, about 25 m apart.",
        "lesson": "Crossing paths are only concerning when the satellites also arrive together",
        "target_miss_distance_m": 25.0,
        "relative_encounter_speed_m_s": 2500.0,
        "target_tca_offset_seconds": 600,
        "initial_separation_km_approx": 1399.7,
    },
    {
        "id": "maneuver_conflict",
        "scenario_type": "coordination_tradeoff_v1",
        "title": "Two-operator maneuver trade-off",
        "description": "A1/B1 approach to 180 m with no burn. A1 radial-out +0.5 m/s near epoch +4 min can create a much closer pass, while B1 radial-out tends to increase separation.",
        "lesson": "A planned maneuver can reduce separation. Compare neither, A only, B only and both before deciding",
        "target_miss_distance_m": 180.0,
        "relative_encounter_speed_m_s": 12.0,
        "target_tca_offset_seconds": 600,
        "initial_separation_km_approx": 6.95,
        "suggested_experiment": "Try 0.5 m/s radial out for A1 or B1 at epoch +4 min. Compare the four cases. Submit each burn as its owning operator.",
    },
)
PRESET_BY_ID = {item["id"]: item for item in PRESET_DEFINITIONS}
PRESET_BY_TYPE = {item["scenario_type"]: item for item in PRESET_DEFINITIONS}



class DemoScenarioConfig(Base):
    __tablename__ = "coord_demo_scenario_configs"
    event_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("coord_events.event_id"), primary_key=True
    )
    scenario_type: Mapped[str] = mapped_column(String(32), nullable=False)


def _ensure_table(db) -> None:
    Base.metadata.create_all(bind=db.get_bind(), tables=[DemoScenarioConfig.__table__])


def scenario_for_event(db, event_id: str) -> str:
    """Return persisted scenario. Missing rows identify untouched legacy demos."""
    _ensure_table(db)
    row = db.get(DemoScenarioConfig, event_id)
    return row.scenario_type if row is not None else SCENARIO_LEGACY


def _derivative(_t: float, state: np.ndarray) -> np.ndarray:
    r = state[:3]
    radius = float(np.linalg.norm(r))
    if radius <= 6371:
        raise ValueError("Synthetic orbit intersects Earth")
    return np.concatenate((state[3:], -MU_KM3_S2 * r / radius**3))


def _integrate(state: np.ndarray, seconds: float) -> np.ndarray:
    if seconds == 0:
        return state
    result = solve_ivp(
        _derivative, (0.0, seconds), state, method="DOP853",
        rtol=1e-11, atol=1e-13, max_step=30.0,
    )
    if not result.success:
        raise RuntimeError("Unable to generate converging demo orbit: " + result.message)
    return result.y[:, -1]


@lru_cache(maxsize=16)
def _initial_vectors() -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Create initial states with a real interior 600s geometric TCA.

    A begins on a roughly circular 7000 km geocentric orbit. At t=600s,
    B's desired position is A's position +40m radial, while B's relative
    velocity is +8m/s along-track. Integrating B backwards under the SAME
    central-gravity model gives compatible initial states separated by km.
    """
    radius = 7000.0
    circular_speed = float(np.sqrt(MU_KM3_S2 / radius))
    initial_a = np.array([radius, 0, 0, 0, circular_speed, 0], dtype=float)
    state_a_tca = _integrate(initial_a, TCA_OFFSET_SECONDS)
    radial = state_a_tca[:3] / np.linalg.norm(state_a_tca[:3])
    along = state_a_tca[3:] / np.linalg.norm(state_a_tca[3:])
    state_b_tca = np.concatenate((
        state_a_tca[:3] + NOMINAL_MISS_KM * radial,
        state_a_tca[3:] + RELATIVE_SPEED_KM_S * along,
    ))
    initial_b = _integrate(state_b_tca, -TCA_OFFSET_SECONDS)
    return tuple(map(float, initial_a)), tuple(map(float, initial_b))


def converging_pair(epoch: datetime) -> tuple[OrbitSolution, OrbitSolution]:
    if epoch.tzinfo is None or epoch.utcoffset() is None:
        raise ValueError("The demo epoch must be timezone-aware")
    epoch = epoch.astimezone(timezone.utc)
    vector_a, vector_b = _initial_vectors()

    def build(norad_id: int, state: tuple[float, ...]) -> OrbitSolution:
        x, y, z, vx, vy, vz = state
        return OrbitSolution(
            solution_id=f"approach-v1-{norad_id}-{epoch.isoformat()}",
            norad_id=norad_id,
            source_id="controlled_converging_synthetic_demo",
            dependency_group="same_synthetic_two_body_scenario",
            source_kind="simulation",
            epoch_utc=epoch,
            frame="GCRS",
            representation="STATE_VECTOR",
            data={
                "position_km": {"x": x, "y": y, "z": z},
                "velocity_km_s": {"vx": vx, "vy": vy, "vz": vz},
            },
            is_hypothetical=True,
        )
    return build(10001, vector_a), build(10002, vector_b)



@lru_cache(maxsize=8)
def _preset_vectors(scenario_type: str) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Set one target close approach then integrate backwards under two-body gravity.

    Choosing different velocity directions makes the scenarios physically
    distinct. This is not a pair of measured or independently sourced states.
    """
    if scenario_type not in PRESET_BY_TYPE:
        raise ValueError(f"Unknown preset scenario: {scenario_type}")
    preset = PRESET_BY_TYPE[scenario_type]
    radius = 7000.0
    speed = float(np.sqrt(MU_KM3_S2 / radius))
    state_a = np.array([radius, 0.0, 0.0, 0.0, speed, 0.0], dtype=float)
    a_tca = _integrate(state_a, TCA_OFFSET_SECONDS)
    radial = a_tca[:3] / np.linalg.norm(a_tca[:3])
    along = a_tca[3:] / np.linalg.norm(a_tca[3:])
    normal = np.cross(radial, along)
    normal = normal / np.linalg.norm(normal)
    direction = normal if scenario_type == "crossing_orbit_planes_v1" else along
    b_tca = np.r_[
        a_tca[:3] + radial * (preset["target_miss_distance_m"] / 1000.0),
        a_tca[3:] + direction * (preset["relative_encounter_speed_m_s"] / 1000.0),
    ]
    state_b = _integrate(b_tca, -TCA_OFFSET_SECONDS)
    return tuple(map(float, state_a)), tuple(map(float, state_b))


def preset_pair(epoch: datetime, scenario_type: str) -> tuple[OrbitSolution, OrbitSolution]:
    """Build synthetic owned A1/B1 states for one named presentation preset."""
    if epoch.tzinfo is None or epoch.utcoffset() is None:
        raise ValueError("Preset orbit epoch must be timezone-aware")
    epoch = epoch.astimezone(timezone.utc)
    vectors = _preset_vectors(scenario_type)
    solutions = []
    for norad, state in zip((10001, 10002), vectors):
        x, y, z, vx, vy, vz = state
        solutions.append(OrbitSolution(
            solution_id=f"{scenario_type}-{norad}-{epoch.isoformat()}",
            norad_id=norad,
            source_id=f"controlled_preset_{scenario_type}",
            dependency_group="same_synthetic_two_body_preset",
            source_kind="simulation", epoch_utc=epoch, frame="GCRS",
            representation="STATE_VECTOR",
            data={
                "position_km": {"x": x, "y": y, "z": z},
                "velocity_km_s": {"vx": vx, "vy": vy, "vz": vz},
            },
            is_hypothetical=True,
        ))
    return solutions[0], solutions[1]

def scenario_summary(epoch: datetime, scenario_type: str) -> dict:
    if scenario_type in PRESET_BY_TYPE:
        spec = PRESET_BY_TYPE[scenario_type]
        return {
            **spec,
            "synthetic_demo": True,
            "target_tca_utc": (epoch + timedelta(seconds=TCA_OFFSET_SECONDS)).isoformat(),
            "note": "Numerically propagated synthetic orbits. Target miss distance is not collision probability or a measured impact.",
        }
    if scenario_type == SCENARIO_APPROACH:
        return {
            "scenario_type": SCENARIO_APPROACH,
            "target_tca_utc": (epoch + timedelta(seconds=TCA_OFFSET_SECONDS)).isoformat(),
            "nominal_target_miss_distance_m": NOMINAL_MISS_KM * 1000,
            "relative_encounter_speed_m_s": RELATIVE_SPEED_KM_S * 1000,
            "note": "Synthetic two-body encounter, not an observed event or risk probability.",
        }
    return {"scenario_type": SCENARIO_LEGACY, "note": "Original near-coincident synthetic demo."}
