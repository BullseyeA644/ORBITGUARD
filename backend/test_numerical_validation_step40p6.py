"""Step 40.6: read-only numerical sanity checks for the ORBITGUARD demo.

Run from ORBITGUARD/backend:
    .\\venv\\Scripts\\python.exe test_numerical_validation_step40p6.py

Checks the installed project's propagator and maneuver implementation, compares
against analytical circular-orbit motion and a tighter independent integration
of the same two-body equations, and checks exact-TCA playback sampling.

This is NOT independent orbital-data validation, real-world ephemeris accuracy,
spacecraft collision probability, or an operational maneuver approval.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import pi, sqrt

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import minimize_scalar

from app.models.orbit_solution import OrbitSolution
from app.services.maneuver_engine import apply_impulsive_maneuver
from app.services.numerical_propagator import propagate_state_vector
from app.services.orbit_trajectory import sample_orbit_pair
from app.services.pair_scenario_comparison import _closest_approach
from app.services.synthetic_approach import PRESET_DEFINITIONS, preset_pair

MU_KM3_S2 = 398600.4418
EPOCH = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)


def state_vector(solution: OrbitSolution) -> np.ndarray:
    p = solution.data["position_km"]
    v = solution.data["velocity_km_s"]
    return np.array([p[k] for k in ("x", "y", "z")] +
                    [v[k] for k in ("vx", "vy", "vz")], dtype=float)


def propagated_state(solution: OrbitSolution, when: datetime) -> np.ndarray:
    result = propagate_state_vector(solution, when)
    assert result["reference_frame"] == "GCRS", "Incorrect propagation frame"
    p, v = result["position_km"], result["velocity_km_s"]
    return np.array([p[k] for k in ("x", "y", "z")] +
                    [v[k] for k in ("vx", "vy", "vz")], dtype=float)


def circular_solution() -> OrbitSolution:
    radius_km = 7000.0
    speed_km_s = sqrt(MU_KM3_S2 / radius_km)
    return OrbitSolution(
        solution_id="validation-circular-orbit", norad_id=99001,
        source_id="read_only_validation", dependency_group="validation",
        source_kind="simulation", epoch_utc=EPOCH, frame="GCRS",
        representation="STATE_VECTOR", is_hypothetical=True,
        data={
            "position_km": {"x": radius_km, "y": 0.0, "z": 0.0},
            "velocity_km_s": {"vx": 0.0, "vy": speed_km_s, "vz": 0.0},
        },
    )


def validate_analytic_circular_orbit() -> None:
    sol = circular_solution()
    radius_km = 7000.0
    omega = sqrt(MU_KM3_S2 / radius_km**3)
    period_s = 2 * pi / omega
    maximum_position_error_m = 0.0
    maximum_velocity_error_mm_s = 0.0
    for angle_fraction in (0.0, 0.125, 0.25, 0.5, 0.75, 1.0):
        t = period_s * angle_fraction
        state = propagated_state(sol, EPOCH + timedelta(seconds=t))
        theta = omega * t
        expected_p = radius_km * np.array([np.cos(theta), np.sin(theta), 0.0])
        expected_v = radius_km * omega * np.array([-np.sin(theta), np.cos(theta), 0.0])
        maximum_position_error_m = max(
            maximum_position_error_m, 1000 * float(np.linalg.norm(state[:3] - expected_p))
        )
        maximum_velocity_error_mm_s = max(
            maximum_velocity_error_mm_s, 1e6 * float(np.linalg.norm(state[3:] - expected_v))
        )
    # Much smaller than the demo's smallest 6 m miss distance.
    assert maximum_position_error_m < 0.5, f"Circular-orbit position error: {maximum_position_error_m:.4f} m"
    assert maximum_velocity_error_mm_s < 0.5, f"Circular-orbit velocity error: {maximum_velocity_error_mm_s:.4f} mm/s"
    print(f"PASS 1 | Analytical circular orbit: max position error {maximum_position_error_m:.5f} m; "
          f"velocity error {maximum_velocity_error_mm_s:.5f} mm/s")


def validate_invariants_and_time_reversal() -> None:
    sol = circular_solution()
    initial = state_vector(sol)

    def energy(s):
        return np.dot(s[3:], s[3:]) / 2 - MU_KM3_S2 / np.linalg.norm(s[:3])

    def angular_momentum(s):
        return np.linalg.norm(np.cross(s[:3], s[3:]))

    e0, h0 = energy(initial), angular_momentum(initial)
    max_energy_drift = 0.0
    max_momentum_drift = 0.0
    for seconds in (60, 600, 1800, 5400, 10800):
        final = propagated_state(sol, EPOCH + timedelta(seconds=seconds))
        max_energy_drift = max(max_energy_drift, abs((energy(final) - e0) / e0))
        max_momentum_drift = max(max_momentum_drift, abs((angular_momentum(final) - h0) / h0))
    assert max_energy_drift < 5e-9, f"Energy drift too high: {max_energy_drift}"
    assert max_momentum_drift < 5e-9, f"Angular-momentum drift too high: {max_momentum_drift}"

    t = EPOCH + timedelta(seconds=1800)
    forward = propagated_state(sol, t)
    reverse_sol = OrbitSolution(
        solution_id="validation-reverse", norad_id=99002,
        source_id="read_only_validation", dependency_group="validation",
        source_kind="simulation", epoch_utc=t, frame="GCRS",
        representation="STATE_VECTOR", is_hypothetical=True,
        data={
            "position_km": dict(zip(("x", "y", "z"), forward[:3].tolist())),
            "velocity_km_s": dict(zip(("vx", "vy", "vz"), forward[3:].tolist())),
        },
    )
    back = propagated_state(reverse_sol, EPOCH)
    reverse_error_m = float(np.linalg.norm(back[:3] - initial[:3]) * 1000)
    assert reverse_error_m < 0.5, f"Forward/backward position mismatch: {reverse_error_m} m"
    print(f"PASS 2 | Energy drift {max_energy_drift:.3g}; angular-momentum drift "
          f"{max_momentum_drift:.3g}; reverse error {reverse_error_m:.5f} m")


def high_accuracy_pair(s_a: OrbitSolution, s_b: OrbitSolution):
    """Reference integration independent of the project's propagation routines."""
    def derivative(_, y):
        r = y[:3]
        return np.r_[y[3:], -MU_KM3_S2 * r / np.linalg.norm(r)**3]

    def reference(solution):
        ans = solve_ivp(
            derivative, (0.0, 900.0), state_vector(solution), method="DOP853",
            rtol=3e-13, atol=1e-15, max_step=5.0, dense_output=True,
        )
        assert ans.success, ans.message
        return ans.sol

    return reference(s_a), reference(s_b)


def validate_presentation_presets() -> None:
    for preset in PRESET_DEFINITIONS:
        a, b = preset_pair(EPOCH, preset["scenario_type"])
        assert a.frame == b.frame == "GCRS"
        assert a.epoch_utc == b.epoch_utc == EPOCH
        pa, pb = high_accuracy_pair(a, b)
        def separation_m(seconds):
            return float(np.linalg.norm(pa(seconds)[:3] - pb(seconds)[:3]) * 1000.0)
        reference = minimize_scalar(
            separation_m, bounds=(540.0, 660.0), method="bounded",
            options={"xatol": 0.000001},
        )
        assert reference.success
        target = float(preset["target_miss_distance_m"])
        assert abs(reference.x - 600.0) < 1.0, (preset["id"], "unexpected TCA", reference.x)
        assert abs(reference.fun - target) < 0.5, (preset["id"], "reference miss differs from target", reference.fun)
        original_separation_km = float(np.linalg.norm(state_vector(a)[:3] - state_vector(b)[:3]))
        assert original_separation_km * 1000 > 10 * target, "Preset must start distinctly separated"

        official = _closest_approach(a, b, EPOCH, 900, 60)
        official_m = official["miss_distance_km"] * 1000
        assert abs(official_m - reference.fun) < 1.0, (
            preset["id"], "project TCA finder differs from reference", official_m, reference.fun
        )
        official_t = datetime.fromisoformat(official["tca_utc"])
        exact_rows = sample_orbit_pair(
            a, b, EPOCH, EPOCH + timedelta(minutes=15),
            samples=72, exact_times=[official_t],
        )["samples"]
        matching = [row for row in exact_rows if datetime.fromisoformat(row["utc"]) == official_t]
        assert len(matching) == 1, f"Missing exact TCA playback row for {preset['id']}"
        playback_m = matching[0]["separation_m"]
        assert abs(playback_m - official_m) < 1.0, (
            preset["id"], "playback/analysis mismatch", playback_m, official_m
        )
        # Compare a second algorithm (tighter solve_ivp) at exactly the project-reported TCA.
        seconds = (official_t - EPOCH).total_seconds()
        independent_at_tca = separation_m(seconds)
        assert abs(playback_m - independent_at_tca) < 1.0, (
            preset["id"], "playback/reference mismatch", playback_m, independent_at_tca
        )
        print(f"PASS 3 | {preset['title']}: start {original_separation_km:.3f} km; "
              f"reference TCA {reference.x:.6f} s; reference {reference.fun:.3f} m; "
              f"official {official_m:.3f} m; exact playback {playback_m:.3f} m")


def validate_maneuver_units_and_causality() -> None:
    a, b = preset_pair(EPOCH, "coordination_tradeoff_v1")
    burn = EPOCH + timedelta(seconds=240)
    before = propagated_state(a, burn)
    delta_v_m_s = 0.5
    moved = apply_impulsive_maneuver(a, burn, direction="prograde", delta_v_m_s=delta_v_m_s)
    moved_state = state_vector(moved)
    position_jump_m = float(np.linalg.norm(moved_state[:3] - before[:3]) * 1000)
    velocity_jump_m_s = float(np.linalg.norm(moved_state[3:] - before[3:]) * 1000)
    assert position_jump_m < 1e-5, f"Instant impulse incorrectly jumped position by {position_jump_m} m"
    assert abs(velocity_jump_m_s - delta_v_m_s) < 1e-8, "m/s to km/s conversion incorrect"
    assert np.dot(moved_state[3:] - before[3:], before[3:]) > 0, "Prograde impulse has wrong sign"

    backward = apply_impulsive_maneuver(a, burn, direction="retrograde", delta_v_m_s=delta_v_m_s)
    retro_diff = state_vector(backward)[3:] - before[3:]
    pro_diff = moved_state[3:] - before[3:]
    assert np.linalg.norm(pro_diff + retro_diff) < 1e-11, "Opposite burn directions disagree"

    end = EPOCH + timedelta(minutes=15)
    no_burn = sample_orbit_pair(a, b, EPOCH, end, samples=72,
                                exact_times=[burn, EPOCH + timedelta(seconds=600)])
    only_a = sample_orbit_pair(
        a, b, EPOCH, end,
        plan_a={"planned_at_utc": burn, "direction": "prograde",
                "delta_v_m_s": delta_v_m_s},
        samples=72, exact_times=[EPOCH + timedelta(seconds=600)],
    )
    baseline_by_time = {row["utc"]: row for row in no_burn["samples"]}
    for row in only_a["samples"]:
        ts = datetime.fromisoformat(row["utc"])
        if ts < burn:
            old = baseline_by_time[row["utc"]]
            assert row["a_km"] == old["a_km"] and row["b_km"] == old["b_km"], (
                "Maneuver changed orbit before the burn", ts
            )
        # B is never maneuvered in this case and must remain unchanged.
        old = baseline_by_time[row["utc"]]
        assert row["b_km"] == old["b_km"], "A-only maneuver changed B trajectory"
    tca_key = (EPOCH + timedelta(seconds=600)).isoformat()
    after_a = next(row for row in only_a["samples"] if row["utc"] == tca_key)
    before_a = baseline_by_time[tca_key]
    a_change_m = float(np.linalg.norm(
        np.asarray(after_a["a_km"]) - np.asarray(before_a["a_km"])) * 1000.0)
    assert a_change_m > 0.01, "Impulse did not influence future A position"
    print(f"PASS 4 | Impulsive burn: delta-v {velocity_jump_m_s:.9f} m/s; "
          f"instant position jump {position_jump_m:.7f} m; "
          f"future A deviation {a_change_m:.3f} m; B unchanged")


def main() -> None:
    print("ORBITGUARD STEP 40.6 | NUMERICAL CONSISTENCY VALIDATION")
    print("Synthetic two-body GCRS scenarios; no real-world ephemeris or Pc validation.\n")
    validate_analytic_circular_orbit()
    validate_invariants_and_time_reversal()
    validate_presentation_presets()
    validate_maneuver_units_and_causality()
    print("\nSTEP 40.6 NUMERICAL VALIDATION SUCCESSFUL!")


if __name__ == "__main__":
    main()
