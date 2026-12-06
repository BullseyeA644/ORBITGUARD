"""Synthetic multi-object space traffic screening, independent of maneuver planning.

Ten deterministic GCRS two-body trajectories in one shared encounter window.
Two catalogue entries reuse the actual selected event's baseline solutions;
other entries occupy diverse synthetic circular orbits, including retrograde.

This is *geometric screening*, not operational collision risk. The additional
catalogue entries are read-only and are not yet writable maneuver targets.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from itertools import combinations
from math import cos, radians, sin, sqrt, isfinite

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import minimize_scalar

from app.models.orbit_solution import OrbitSolution
# Keep constants and equations consistent with orbit_trajectory.py, without
# importing maneuver dependencies for a read-only no-burn traffic screen.
EARTH_RADIUS_KM = 6371.0


def _initial_state(solution: OrbitSolution) -> np.ndarray:
    if solution.frame != "GCRS" or solution.representation != "STATE_VECTOR":
        raise ValueError("Traffic overview requires synthetic GCRS state vectors")
    p = solution.data["position_km"]
    v = solution.data["velocity_km_s"]
    state = np.array([p[axis] for axis in ("x", "y", "z")] +
                     [v[axis] for axis in ("vx", "vy", "vz")], dtype=float)
    if not np.all(np.isfinite(state)) or np.linalg.norm(state[:3]) <= EARTH_RADIUS_KM:
        raise ValueError("Invalid orbit state")
    return state


def _gravity(_t, state):
    radius = np.linalg.norm(state[:3])
    if radius <= EARTH_RADIUS_KM:
        raise ValueError("Orbit intersects Earth")
    return np.concatenate((state[3:], -MU * state[:3] / radius**3))


MU = 398600.4418
DEMO_SCREENING_THRESHOLD_KM = 0.100
MAX_WINDOW_SECONDS = 3600

# IDs for operator-owned catalogue objects other than the coordinated pair
# are display-only for now. Their ownership/intent authorization is NOT seeded
# into the coordination tables in this step.
CATALOGUE = (
    (10001, "A1", "Operator A · coordinated satellite", "operator_a", "satellite", None),
    (10002, "B1", "Operator B · coordinated satellite", "operator_b", "satellite", None),
    (10003, "A2", "Operator A · satellite 2", "operator_a", "satellite", (6950, 52, 70, 110)),
    (10004, "A3", "Operator A · satellite 3", "operator_a", "satellite", (7200, 97, 200, 250)),
    (10005, "B2", "Operator B · satellite 2", "operator_b", "satellite", (7100, 68, 140, 40)),
    (10006, "B3", "Operator B · satellite 3", "operator_b", "satellite", (7500, 120, 280, 80)),
    (90001, "D1", "Synthetic debris 1", None, "debris", (7050, 33, 310, 190)),
    (90002, "D2", "Synthetic debris 2", None, "debris", (7350, 86, 155, 320)),
    (90003, "D3", "Synthetic debris 3 · retrograde", None, "debris", (6800, 162, 20, 70)),
    (90004, "D4", "Synthetic debris 4 · retrograde", None, "debris", (7650, 105, 265, 145)),
)


def _circular_state(radius_km: float, inclination_deg: float,
                    raan_deg: float, anomaly_deg: float) -> np.ndarray:
    """Circular two-body GCRS state at a chosen orbital plane and anomaly."""
    inc, raan, u = map(radians, (inclination_deg, raan_deg, anomaly_deg))
    # PQW orbital basis transformed by Rz(raan) Rx(inclination).
    p = np.array([cos(raan), sin(raan), 0.0])
    q = np.array([-sin(raan) * cos(inc), cos(raan) * cos(inc), sin(inc)])
    pos = radius_km * (cos(u) * p + sin(u) * q)
    vel = sqrt(MU / radius_km) * (-sin(u) * p + cos(u) * q)
    return np.r_[pos, vel]


def _solution(norad_id: int, state: np.ndarray, epoch: datetime) -> OrbitSolution:
    return OrbitSolution(
        solution_id=f"traffic-demo-{norad_id}-{epoch.isoformat()}",
        norad_id=norad_id,
        source_id="controlled_ten_object_synthetic_catalogue",
        dependency_group="same_synthetic_two_body_scenario",
        source_kind="simulation",
        epoch_utc=epoch,
        frame="GCRS",
        representation="STATE_VECTOR",
        data={
            "position_km": dict(zip(("x", "y", "z"), (float(v) for v in state[:3]))),
            "velocity_km_s": dict(zip(("vx", "vy", "vz"), (float(v) for v in state[3:]))),
        },
        is_hypothetical=True,
    )


def _orbit_solutions(epoch: datetime,
                     pair: tuple[OrbitSolution, OrbitSolution],
                     selected_pair: tuple[int, int] = (10001, 10002)) -> list[tuple[dict, OrbitSolution]]:
    result = []
    for norad_id, code, name, owner, kind, elements in CATALOGUE:
        if norad_id == 10001:
            solution = pair[0]
        elif norad_id == 10002:
            solution = pair[1]
        else:
            solution = _solution(norad_id, _circular_state(*elements), epoch)
        metadata = {
            "norad_id": norad_id, "code": code, "name": name,
            "operator_id": owner, "kind": kind,
            "orbit_direction": "retrograde" if elements and elements[1] > 90 else "prograde_or_near_equatorial",
            "maneuver_control_enabled": norad_id in selected_pair,
        }
        result.append((metadata, solution))
    return result


def _propagators(items: list[tuple[dict, OrbitSolution]],
                 elapsed: float):
    arcs = []
    for _, solution in items:
        state = _initial_state(solution)
        if elapsed == 0:
            arcs.append(lambda t, state=state: state)
            continue
        response = solve_ivp(
            _gravity, (0.0, elapsed), state, method="DOP853",
            rtol=1e-10, atol=1e-12, max_step=45, dense_output=True,
        )
        if not response.success:
            raise RuntimeError("Traffic propagation failed: " + response.message)
        arcs.append(response.sol)
    return arcs


def _closest_pair(arc_a, arc_b, sample_seconds: np.ndarray, a: np.ndarray,
                  b: np.ndarray, duration: float) -> dict:
    distances2 = np.sum((a[:3] - b[:3]) ** 2, axis=0)
    candidates = [(float(distances2[0]), 0.0), (float(distances2[-1]), duration)]
    for j in range(1, len(sample_seconds) - 1):
        if distances2[j] <= distances2[j - 1] and distances2[j] <= distances2[j + 1]:
            left, right = float(sample_seconds[j - 1]), float(sample_seconds[j + 1])
            result = minimize_scalar(
                lambda t: float(np.sum((arc_a(t)[:3] - arc_b(t)[:3]) ** 2)),
                bounds=(left, right), method="bounded", options={"xatol": 0.01},
            )
            if result.success:
                candidates.append((float(result.fun), float(result.x)))
    _, seconds = min(candidates)
    state_a, state_b = arc_a(seconds), arc_b(seconds)
    relative_velocity = float(np.linalg.norm(state_a[3:] - state_b[3:]))
    miss_km = float(np.linalg.norm(state_a[:3] - state_b[:3]))
    if not all(isfinite(v) for v in (miss_km, relative_velocity)):
        raise ValueError("Nonfinite closest-approach prediction")
    return {
        "seconds_from_start": round(seconds, 3),
        "miss_distance_m": round(miss_km * 1000, 3),
        "relative_speed_m_s": round(relative_velocity * 1000, 3),
        "at_window_boundary": seconds < 0.05 or duration - seconds < 0.05,
        "screening_flagged": miss_km <= DEMO_SCREENING_THRESHOLD_KM,
    }


def build_traffic_overview(*, event_id: str, event_version: int,
                           epoch: datetime, end: datetime,
                           pair: tuple[OrbitSolution, OrbitSolution],
                           samples: int = 91,
                           selected_pair: tuple[int, int] = (10001, 10002)) -> dict:
    if epoch.tzinfo is None or end.tzinfo is None:
        raise ValueError("A timezone-aware UTC event window is required")
    epoch, end = epoch.astimezone(timezone.utc), end.astimezone(timezone.utc)
    seconds = (end - epoch).total_seconds()
    if not 1 <= seconds <= MAX_WINDOW_SECONDS:
        raise ValueError("Traffic overview supports windows up to 60 minutes")
    if not 24 <= samples <= 180:
        raise ValueError("Traffic samples must be between 24 and 180")
    items = _orbit_solutions(epoch, pair, selected_pair)
    arcs = _propagators(items, seconds)
    ticks = np.linspace(0, seconds, samples)
    states = [np.asarray(arc(ticks)) for arc in arcs]
    objects = []
    for (metadata, _), state in zip(items, states):
        objects.append({
            **metadata,
            "positions_km": [[round(float(v), 6) for v in state[:3, i]] for i in range(samples)],
        })
    events = []
    for i, j in combinations(range(len(items)), 2):
        result = _closest_pair(arcs[i], arcs[j], ticks, states[i], states[j], seconds)
        events.append({
            "object_a": items[i][0]["norad_id"],
            "object_b": items[j][0]["norad_id"],
            "label": f'{items[i][0]["code"]} / {items[j][0]["code"]}',
            **result,
            "tca_utc": (epoch + timedelta(seconds=result["seconds_from_start"])).isoformat(),
        })
    events.sort(key=lambda event: event["miss_distance_m"])
    return {
        "event_id": event_id,
        "event_version": event_version,
        "reference_frame": "GCRS",
        "propagation_model": "synthetic_two_body_numerical",
        "start_utc": epoch.isoformat(),
        "end_utc": end.isoformat(),
        "samples_utc": [(epoch + timedelta(seconds=float(sec))).isoformat() for sec in ticks],
        "screening_threshold_m": DEMO_SCREENING_THRESHOLD_KM * 1000,
        "tracked_objects": len(objects),
        "screened_pairs": len(events),
        "flagged_pairs": sum(event["screening_flagged"] for event in events),
        "objects": objects,
        "encounters": events,
        "selected_pair": list(selected_pair),
        "notes": [
            "Ten controlled synthetic GCRS orbital states, not observed satellite traffic.",
            "All 45 pairs use the same comparison window and two-body gravity model.",
            "The first two catalogue objects share the coordination event's no-burn orbit states.",
            "Screening threshold is an illustrative geometric flag, not collision probability.",
            "Only the selected event pair has maneuver support; all other objects are monitoring-only for this event.",
            "Secondary close approaches from proposed maneuvers are not yet assessed.",
            "Dense numerical interpolation refines each identified interior sampled minimum; unobserved short encounters may be missed.",
        ],
    }
