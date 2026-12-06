from dataclasses import dataclass
from datetime import timedelta

import numpy as np

from app.services.research_maneuver_dataset import (
    omm_to_teme_state_vector
)

from scripts.generate_maneuver_dataset_v4 import (
    DIRECTIONS,
    build_j2_trajectory,
    make_state_solution,
    apply_impulsive_maneuver,
    approach
)


@dataclass(frozen=True, order=True)
class Candidate:

    norad_id: int
    direction: str = "none"
    dv_mm_s: int = 0
    burn_s: int = 0

    @property
    def delta_v_m_s(self):

        return self.dv_mm_s / 1000


@dataclass
class Arc:

    trajectory: object
    offset: float

    def sol(self, times):

        return self.trajectory.sol(
            np.asarray(times) - self.offset
        )


@dataclass
class PiecewiseTrajectory:

    before: Arc
    after: Arc | None
    burn: float

    def arc_at(self, instant):

        if self.after is not None and instant >= self.burn:

            return self.after

        return self.before


class TrajectoryBank:

    def __init__(
        self,
        records,
        epoch,
        duration_seconds
    ):

        self.records = records
        self.epoch = epoch

        self.duration = float(duration_seconds)

        if not 0 < self.duration <= 86400:

            raise ValueError("Invalid duration")

        self.solutions = {}
        self.trajectories = {}
        self.pair_cache = {}

        self.stats = {

            "baseline_propagations": 0,

            "maneuver_propagations": 0,

            "trajectory_cache_hits": 0,

            "pair_evaluations": 0,

            "pair_cache_hits": 0,

            "segment_evaluations": 0
        }

    def validate_candidate(self, candidate):

        if candidate.norad_id not in self.records:

            raise ValueError("Unknown object")

        if not isinstance(candidate.dv_mm_s, int):

            raise ValueError("Delta-v must use integer mm/s")

        if not isinstance(candidate.burn_s, int):

            raise ValueError("Burn time must use integer seconds")

        if candidate.dv_mm_s == 0:

            if (
                candidate.direction != "none"
                or candidate.burn_s != 0
            ):

                raise ValueError("Invalid no-burn candidate")

        else:

            if candidate.direction not in DIRECTIONS:

                raise ValueError("Unknown direction")

            if not 0 < candidate.dv_mm_s <= 2000:

                raise ValueError("Delta-v outside research grid")

            if not 0 <= candidate.burn_s < self.duration:

                raise ValueError("Burn outside analysis window")

    def get(self, candidate):

        self.validate_candidate(candidate)

        if candidate in self.trajectories:

            self.stats["trajectory_cache_hits"] += 1

            return self.trajectories[candidate]

        norad = candidate.norad_id

        # Baseline orbit: propagate once per object.

        if candidate.dv_mm_s == 0:

            solution = omm_to_teme_state_vector(

                self.records[norad]["raw_omm"],

                self.epoch
            )

            trajectory = build_j2_trajectory(

                solution,

                self.duration,

                max_step=30.0
            )

            self.solutions[norad] = solution

            result = PiecewiseTrajectory(

                before=Arc(trajectory, 0),

                after=None,

                burn=0
            )

            self.stats["baseline_propagations"] += 1

        else:

            baseline = self.get(
                Candidate(norad)
            )

            burn = candidate.burn_s

            burn_time = self.epoch + timedelta(
                seconds=burn
            )

            state = baseline.before.sol(burn)

            initial = make_state_solution(

                self.solutions[norad],

                state,

                burn_time,

                "hierarchical",

                len(self.trajectories)
            )

            maneuvered = apply_impulsive_maneuver(

                initial,

                burn_time,

                direction=candidate.direction,

                delta_v_m_s=candidate.delta_v_m_s
            )

            post = build_j2_trajectory(

                maneuvered,

                self.duration-burn,

                max_step=30.0
            )

            result = PiecewiseTrajectory(

                before=baseline.before,

                after=Arc(post, burn),

                burn=burn
            )

            # Validate position continuity at burn.

            before_state = result.before.sol(burn)

            after_state = result.after.sol(burn)

            position_jump = np.linalg.norm(

                after_state[:3] - before_state[:3]
            )

            velocity_jump = np.linalg.norm(

                after_state[3:] - before_state[3:]

            ) * 1000

            if position_jump > 1e-6:

                raise ValueError("Position discontinuity")

            if abs(
                velocity_jump-candidate.delta_v_m_s
            ) > 1e-6:

                raise ValueError("Unexpected impulse magnitude")

            self.stats["maneuver_propagations"] += 1

        self.trajectories[candidate] = result

        return result

    def state(self, candidate, instant):

        instant = float(instant)

        if not 0 <= instant <= self.duration:

            raise ValueError("Time outside trajectory")

        trajectory = self.get(candidate)

        return trajectory.arc_at(instant).sol(instant)

    def compare(self, a, b, start=0, end=None):

        if a.norad_id == b.norad_id:

            raise ValueError("Cannot screen object against itself")

        start = float(start)

        end = self.duration if end is None else float(end)

        if not 0 <= start < end <= self.duration:

            raise ValueError("Invalid screening window")

        # Symmetric pair key.
        # A-B and B-A reuse the same result.

        a, b = sorted((a, b))

        key = (a, b, start, end)

        if key in self.pair_cache:

            self.stats["pair_cache_hits"] += 1

            return dict(self.pair_cache[key])

        ta = self.get(a)
        tb = self.get(b)

        # Split at every maneuver time so the
        # closest-approach refinement never crosses
        # an impulsive velocity discontinuity.

        boundaries = {start, end}

        for trajectory in (ta, tb):

            if (

                trajectory.after is not None

                and start < trajectory.burn < end

            ):

                boundaries.add(trajectory.burn)

        boundaries = sorted(boundaries)

        results = []

        for left, right in zip(

            boundaries, boundaries[1:]
        ):

            midpoint = (left + right) / 2

            arc_a = ta.arc_at(midpoint)

            arc_b = tb.arc_at(midpoint)

            result = approach(

                arc_a,

                0,

                arc_b,

                left,

                right
            )

            results.append(result)

            self.stats["segment_evaluations"] += 1

        best = min(

            results,

            key=lambda r: (
                r["distance"], r["tca"]
            )
        )

        # Internal burn boundaries are valid minima.
        # Flag only the outer screening window edges.

        result = {

            "distance": best["distance"],

            "tca": best["tca"],

            "edge": (

                abs(best["tca"]-start) <= 0.05

                or abs(best["tca"]-end) <= 0.05
            ),

            "segments": len(results)
        }

        self.pair_cache[key] = result

        self.stats["pair_evaluations"] += 1

        return dict(result)

