"""Checkpoint 5K: ensure extreme-tail handling never weakens the Pc gates."""
from __future__ import annotations

import copy
import math
import unittest
from unittest.mock import patch

from app.services.cdm_ingestion import parse_cdm_kvn
from app.services.cdm_probability import PcValidationError, evaluate_cdm_pc
from app.services.cdm_tail_diagnostic import (
    UNDERFLOW_ERROR,
    evaluate_cdm_pc_with_tail_diagnostic,
    gaussian_disk_log10_upper_bound,
)
from test_cdm_pc_checkpoint5f import research_message


class TestGaussianTailBound(unittest.TestCase):
    def test_far_tail_bound_stays_finite(self):
        result = gaussian_disk_log10_upper_bound([2000, 0], [[50, 0], [0, 50]], 1)
        self.assertTrue(math.isfinite(result['log10_probability_upper_bound']))
        self.assertLess(result['log10_probability_upper_bound'], -10000)
        self.assertFalse(result['bound_is_probability_estimate'])

    def test_halfplane_is_true_upper_bound_on_known_disk_probability(self):
        # A centered isotropic Gaussian has analytic disk probability.
        r, var = 2.0, 50.0
        expected = -math.expm1(-r*r / (2*var))
        bound = gaussian_disk_log10_upper_bound([0, 0], [[var, 0], [0, var]], r)
        self.assertGreaterEqual(10**bound['log10_probability_upper_bound'], expected)

    def test_invalid_radius_and_covariance_rejected(self):
        cases = [
            ([10, 0], [[50, 0], [0, 50]], 0),
            ([10, 0], [[1, 2], [2, 1]], 1),
            ([10, 0], [[1, 0], [0, 0]], 1),
            ([10, 0], [[1, 1e20], [1e20, 1]], 1),
        ]
        for mean, cov, radius in cases:
            with self.subTest(cov=cov, radius=radius):
                with self.assertRaises(PcValidationError):
                    gaussian_disk_log10_upper_bound(mean, cov, radius)

    def test_strong_anisotropy_bound_stays_finite(self):
        result = gaussian_disk_log10_upper_bound(
            [1780, 0], [[20000, 0], [0, 100]], 1
        )
        self.assertTrue(math.isfinite(result['log10_probability_upper_bound']))
        self.assertLessEqual(result['log10_probability_upper_bound'], 0)


class TestIntegration(unittest.TestCase):
    def setUp(self):
        self.normal = parse_cdm_kvn(research_message())
        far = research_message()
        far = far.replace('MISS_DISTANCE = 10.0 [m]', 'MISS_DISTANCE = 2000.0 [m]')
        far = far.replace('X = 7000.01 [km]', 'X = 7002.0 [km]')
        self.far = parse_cdm_kvn(far)
        self.settings = dict(
            hard_body_radius_m=2.0,
            radius_provenance='synthetic_test_only',
            assume_independent_position_errors=True,
        )

    def test_normal_pc_is_bitwise_unchanged(self):
        old = evaluate_cdm_pc(self.normal, **self.settings)
        new = evaluate_cdm_pc_with_tail_diagnostic(self.normal, **self.settings)
        self.assertEqual(old, new)
        self.assertGreater(new['computed_collision_probability'], 0)

    def test_extreme_tail_reports_only_upper_bound(self):
        with self.assertRaisesRegex(PcValidationError, 'underflow'):
            evaluate_cdm_pc(self.far, **self.settings)
        result = evaluate_cdm_pc_with_tail_diagnostic(self.far, **self.settings)
        self.assertEqual(result['status'], 'numerically_unresolvable')
        self.assertIsNone(result['computed_collision_probability'])
        self.assertLess(result['log10_probability_upper_bound'], -325)
        self.assertFalse(result['operational_clearance'])
        self.assertFalse(result['automatic_maneuver_recommendation'])
        self.assertEqual(result['input_sha256'], self.far['input_sha256'])

    def test_input_not_mutated(self):
        before = copy.deepcopy(self.far)
        evaluate_cdm_pc_with_tail_diagnostic(self.far, **self.settings)
        self.assertEqual(self.far, before)

    def test_geometry_warning_is_not_hidden(self):
        bad = copy.deepcopy(self.far)
        bad['status'] = 'parsed_with_geometry_warning'
        with self.assertRaisesRegex(PcValidationError, 'quality'):
            evaluate_cdm_pc_with_tail_diagnostic(bad, **self.settings)

    def test_opt_in_and_radius_preconditions_remain_required(self):
        for kwargs in (
            {'assume_independent_position_errors': False},
            {'hard_body_radius_m': 0},
            {'radius_provenance': ''},
        ):
            with self.subTest(kwargs=kwargs):
                merged = self.settings | kwargs
                with self.assertRaises(PcValidationError):
                    evaluate_cdm_pc_with_tail_diagnostic(self.far, **merged)

    def test_itrf_still_refused_without_adapter(self):
        raw = research_message().replace('REF_FRAME = GCRF', 'REF_FRAME = ITRF')
        fixed = parse_cdm_kvn(raw)
        with self.assertRaisesRegex(PcValidationError, 'inertial frame'):
            evaluate_cdm_pc_with_tail_diagnostic(fixed, **self.settings)

    def test_non_underflow_integration_error_not_hidden(self):
        with patch('app.services.cdm_tail_diagnostic.evaluate_cdm_pc',
                   side_effect=PcValidationError('Numerical collision probability integration failed')):
            with self.assertRaisesRegex(PcValidationError, 'integration failed'):
                evaluate_cdm_pc_with_tail_diagnostic(self.far, **self.settings)

    def test_underflow_with_weak_bound_stays_error(self):
        # Simulate an erroneous zero from a solver where a non-negligible
        # probability was expected: this is NOT classified as tiny Pc.
        with patch('app.services.cdm_tail_diagnostic.evaluate_cdm_pc',
                   side_effect=PcValidationError(UNDERFLOW_ERROR)):
            with self.assertRaisesRegex(PcValidationError, 'underflow'):
                evaluate_cdm_pc_with_tail_diagnostic(self.normal, **self.settings)


if __name__ == '__main__':
    unittest.main()
