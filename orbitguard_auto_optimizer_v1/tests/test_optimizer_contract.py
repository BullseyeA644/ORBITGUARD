"""Run with: python -m unittest discover -s tests -p test_optimizer_contract.py"""
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(ROOT))
from app.services.automatic_maneuver_optimizer import optimize_maneuvers

class FakeOrbit:
    def __init__(self, norad_id, epoch):
        self.norad_id = norad_id
        self.epoch_utc = epoch
        self.representation = "STATE_VECTOR"

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 11, 15, tzinfo=timezone.utc)
        self.end = self.start + timedelta(minutes=15)
        self.a, self.b = FakeOrbit(1, self.start), FakeOrbit(2, self.start)

    def test_no_burn_meets_target_without_optimizer(self):
        def evaluation(a, b, plan_a, plan_b, start, end):
            self.assertEqual((start, end), (self.start, self.end))
            return {"miss_distance_km": 0.2, "tca_utc": self.end.isoformat()}
        outcome = optimize_maneuvers(self.a, self.b, start=self.start, end=self.end,
                                    evaluator=evaluation)
        self.assertEqual(outcome["status"], "NO_BURN_MEETS_GEOMETRIC_TARGET")
        self.assertEqual(outcome["proposals"], [])

    def test_optimizer_finds_candidate_and_keeps_window(self):
        def evaluation(a, b, plan_a, plan_b, start, end):
            self.assertEqual((start, end), (self.start, self.end))
            if plan_a is None:
                separation = 0.04
            else:
                separation = 0.04 + 0.15 * plan_a["delta_v_m_s"]
            return {"miss_distance_km": separation, "tca_utc": self.end.isoformat()}
        outcome = optimize_maneuvers(self.a, self.b, start=self.start, end=self.end,
                                    directions=("prograde",), evaluator=evaluation,
                                    seed=2, maxiter=4, popsize=4)
        self.assertEqual(outcome["status"], "FEASIBLE_RESEARCH_PROPOSALS")
        self.assertGreaterEqual(outcome["proposals"][0]["post_miss_distance_m"], 100)
        self.assertTrue(outcome["proposals"][0]["operator_approval_required"])

    def test_rejects_invalid_window(self):
        with self.assertRaises(ValueError):
            optimize_maneuvers(self.a, self.b, start=self.end, end=self.start,
                               evaluator=lambda *args: {"miss_distance_km": .2})

if __name__ == "__main__":
    unittest.main()
