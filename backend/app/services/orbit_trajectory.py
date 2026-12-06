"""GCRS 3-D trajectory samples for the controlled ORBITGUARD coordination demo.

The two-body integrator matches the constants and tolerances of the existing
numerical_propagator; solves each pre/post-burn arc once, then samples it.
Only hypothetical STATE_VECTOR GCRS solutions are accepted. Not a ground track,
covariance analysis, collision probability, or operational maneuver command.
"""

from datetime import datetime, timedelta, timezone
from math import isfinite

import numpy as np
from scipy.integrate import solve_ivp

from app.models.orbit_solution import OrbitSolution
from app.services.maneuver_engine import apply_impulsive_maneuver

# Keep consistent with app/services/numerical_propagator.py
MU_EARTH_KM3_S2 = 398600.4418
EARTH_RADIUS_KM = 6371.0
MAX_SECONDS = 24 * 3600


def _initial_state(solution: OrbitSolution) -> np.ndarray:
    if solution.representation != "STATE_VECTOR" or solution.frame != "GCRS":
        raise ValueError("The demo trajectory endpoint requires GCRS state vectors")
    position = solution.data["position_km"]
    velocity = solution.data["velocity_km_s"]
    state = np.array(
        [position[axis] for axis in ("x", "y", "z")]
        + [velocity[axis] for axis in ("vx", "vy", "vz")], dtype=float,
    )
    if not np.all(np.isfinite(state)):
        raise ValueError("Orbit state has nonfinite coordinates")
    if np.linalg.norm(state[:3]) <= EARTH_RADIUS_KM:
        raise ValueError("Orbit state is inside Earth")
    return state


def _gravity(_seconds: float, state: np.ndarray) -> np.ndarray:
    radius = float(np.linalg.norm(state[:3]))
    if radius < EARTH_RADIUS_KM:
        raise ValueError("Propagated trajectory intersects Earth")
    return np.concatenate((state[3:], -MU_EARTH_KM3_S2 * state[:3] / radius**3))


def _batch_states(solution: OrbitSolution, times: list[datetime]) -> dict[datetime, np.ndarray]:
    """Integrate one orbit arc once, then sample all requested nonnegative times."""
    if not times:
        return {}
    if any(t.tzinfo is None or t.utcoffset() is None for t in times):
        raise ValueError("All sample timestamps must include a timezone")
    epoch = solution.epoch_utc.astimezone(timezone.utc)
    elapsed = [(t.astimezone(timezone.utc) - epoch).total_seconds() for t in times]
    if min(elapsed) < -1e-6 or max(elapsed) > MAX_SECONDS:
        raise ValueError("Samples must be within 24 hours after the solution epoch")
    initial = _initial_state(solution)
    final_t = max(elapsed)
    if final_t == 0:
        states = np.tile(initial, (len(times), 1))
    else:
        result = solve_ivp(
            _gravity, (0.0, final_t), initial, method="DOP853",
            rtol=1e-10, atol=1e-12, max_step=60.0, dense_output=True,
        )
        if not result.success:
            raise RuntimeError(f"Numerical trajectory integration failed: {result.message}")
        states = result.sol(np.asarray(elapsed, dtype=float)).T
    if not np.all(np.isfinite(states)):
        raise RuntimeError("Trajectory integration returned nonfinite coordinates")
    return {t: states[i] for i, t in enumerate(times)}


def _with_burn(
    original: OrbitSolution,
    times: list[datetime],
    plan: dict | None,
) -> dict[datetime, np.ndarray]:
    if plan is None:
        return _batch_states(original, times)
    burn = plan["planned_at_utc"]
    if burn.tzinfo is None or burn.utcoffset() is None:
        raise ValueError("Burn timestamp must include a timezone")
    before_times = [t for t in times if t < burn]
    after_times = [t for t in times if t >= burn]
    result = _batch_states(original, before_times)
    if after_times:
        maneuvered = apply_impulsive_maneuver(
            original, burn,
            direction=plan["direction"],
            delta_v_m_s=plan["delta_v_m_s"],
        )
        result.update(_batch_states(maneuvered, after_times))
    return result


def sample_orbit_pair(
    orbit_a: OrbitSolution,
    orbit_b: OrbitSolution,
    start: datetime,
    end: datetime,
    plan_a: dict | None = None,
    plan_b: dict | None = None,
    *,
    samples: int = 72,
    exact_times: list[datetime] | None = None,
) -> dict:
    """Return real two-body GCRS positions and no-burn reference, same UTC times.

    Plans are instantaneous hypothetical burns. The original orbit is used
    strictly BEFORE the burn, and the maneuvered orbit FROM the burn onward.
    """
    if start.tzinfo is None or start.utcoffset() is None:
        raise ValueError("start must be timezone-aware")
    if end.tzinfo is None or end.utcoffset() is None:
        raise ValueError("end must be timezone-aware")
    if end <= start or (end - start).total_seconds() > 3600:
        raise ValueError("Viewer supports a positive window of at most 60 minutes")
    if not isinstance(samples, int) or not 24 <= samples <= 120:
        raise ValueError("samples must be from 24 through 120")
    for plan in (plan_a, plan_b):
        if plan is not None and not start <= plan["planned_at_utc"] < end:
            raise ValueError("Burn is outside the fixed event window")
    duration = (end - start).total_seconds()
    times = [start + timedelta(seconds=duration * i / (samples - 1)) for i in range(samples)]
    for plan in (plan_a, plan_b):
        if plan is not None:
            times.append(plan["planned_at_utc"])
    # Add predicted closest-approach timestamps as genuine solver sample points.
    # Without this, sparse playback frames can skip a metres-wide encounter.
    for t in (exact_times or []):
        if t.tzinfo is None or t.utcoffset() is None:
            raise ValueError("Exact trajectory times must be timezone-aware")
        if not start <= t <= end:
            raise ValueError("Exact trajectory time falls outside the event window")
        times.append(t)
    # Include burn and TCA epochs exactly; never interpolate across burns.
    times = sorted(set(times))

    baseline_a = _batch_states(orbit_a, times)
    baseline_b = _batch_states(orbit_b, times)
    moved_a = _with_burn(orbit_a, times, plan_a) if plan_a else baseline_a
    moved_b = _with_burn(orbit_b, times, plan_b) if plan_b else baseline_b

    def pos(state: np.ndarray) -> list[float]:
        return [round(float(value), 7) for value in state[:3]]

    rows = []
    for t in times:
        a, b = moved_a[t], moved_b[t]
        distance_m = float(np.linalg.norm(a[:3] - b[:3]) * 1000.0)
        if not isfinite(distance_m):
            raise RuntimeError("Nonfinite pair separation")
        rows.append({
            "utc": t.isoformat(),
            "a_km": pos(a),
            "b_km": pos(b),
            "baseline_a_km": pos(baseline_a[t]),
            "baseline_b_km": pos(baseline_b[t]),
            "separation_m": round(distance_m, 4),
        })
    return {
        "reference_frame": "GCRS",
        "units": "km",
        "earth_radius_km": EARTH_RADIUS_KM,
        "sample_count": len(rows),
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "samples": rows,
        "note": (
            "Actual GCRS model coordinates for the controlled synthetic event. "
            "Marker sizes and Earth texture orientation are illustrative. "
            "Visual magnification, if enabled, alters display coordinates only. "
            "No covariance, independent source data, or collision probability."
        ),
    }
