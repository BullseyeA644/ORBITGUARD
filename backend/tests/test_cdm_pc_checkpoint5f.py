"""Checkpoint 5F: independent numerical regression and CDM integration gates.

Uses nine published numeric expected values from Orekit Alfano2005Test;
one separate extreme-tail Orekit case (CDM 2) is explicitly NOT asserted
as matching because direct scipy.dblquad differs ~5.3%. No operational CDMs.
"""
import copy
import math
import sys
import unittest
from pathlib import Path

import numpy as np
from scipy.integrate import dblquad
from scipy.stats import ncx2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.cdm_ingestion import parse_cdm_kvn
from app.services.cdm_probability import (
    PcValidationError, evaluate_cdm_pc, gaussian_disk_probability,
)
from test_cdm_ingestion_checkpoint5a import make_message


# Public Orekit test data, not empirical observations or provider CDMs:
# https://test.orekit.org/site-orekit-12.0.1/xref-test/org/orekit/ssa/collision/shorttermencounter/probability/twod/Alfano2005Test.html
REFERENCE = [
    ('Chan 01', 0, 10, 25, 50, 5, 9.742e-3),
    ('Chan 02', 10, 0, 25, 50, 5, 9.181e-3),
    ('Chan 08', 10000, 0, 1000, 3000, 10, 3.219e-27),
    ('CSM 01', 84.875546, 60.583685, 57.918666, 152.8814468, 10.3, 1.9002e-3),
    ('CSM 02', -81.618369, 115.055899, 15.988242, 5756.840725, 1.3, 2.0553e-11),
    ('CSM 03', 102.177247, 693.405893, 94.230921, 643.409272, 5.3, 7.2004e-5),
    ('CDM 01', -752.672701, 644.939441, 445.859950, 6095.858688, 3.5, 5.3904e-7),
    ('Alfano 03', -3.8872073, 0.1591646, 1.4101830, 114.2585190, 15, 1.0038e-1),
    ('Alfano 05', -1.2217895, 2.1230067, 0.0373279, 177.8109003, 10, 4.4510e-2),
]


def research_message(version='1.0'):
    msg = make_message().replace('CCSDS_CDM_VERS = 1.0', f'CCSDS_CDM_VERS = {version}', 1)
    msg = msg.replace('MISS_DISTANCE = 100.0 [m]', 'MISS_DISTANCE = 10.0 [m]', 1)
    msg = msg.replace('X = 7000.1 [km]', 'X = 7000.01 [km]', 1)
    head, sep, tail = msg.partition('OBJECT = OBJECT2')
    assert sep
    tail = tail.replace('Y_DOT = 7.5 [km/s]', 'Y_DOT = 6.5 [km/s]', 1)
    return head + sep + tail


def estimate(parsed, **overrides):
    settings = dict(hard_body_radius_m=2.0, radius_provenance='synthetic_test_size',
                    assume_independent_position_errors=True)
    settings.update(overrides)
    return evaluate_cdm_pc(parsed, **settings)


class TestPublishedNumericalBenchmarks(unittest.TestCase):
    def test_nine_published_orekit_benchmarks(self):
        # 0.025% relative tolerance accounts for rounding of published values.
        for name, mx, my, sx, sy, radius, expected in REFERENCE:
            with self.subTest(name=name):
                result = gaussian_disk_probability([mx, my], [[sx*sx, 0], [0, sy*sy]], radius)
                self.assertLessEqual(abs(result['probability'] - expected) / expected, 2.5e-4)
                self.assertGreater(result['probability'], 0)

    def test_isotropic_closed_form(self):
        for separation, std, radius in [(0, 10, 5), (10, 20, 10), (50, 8, 3), (3, 1, 10)]:
            with self.subTest(separation=separation):
                pc = gaussian_disk_probability([separation, 0], [[std**2, 0], [0, std**2]], radius)['probability']
                expected = ncx2.cdf((radius/std)**2, 2, (separation/std)**2)
                self.assertAlmostEqual(pc, expected, delta=2e-9 * max(expected, 1e-16))

    def test_general_anisotropic_against_separate_double_integral(self):
        mu = np.array([12., -7.])
        cov = np.array([[900., 150.], [150., 400.]])
        R = 3.0
        result = gaussian_disk_probability(mu, cov, R)['probability']
        inv = np.linalg.inv(cov)
        norm = 1.0 / (2 * math.pi * math.sqrt(np.linalg.det(cov)))

        def density(y, x):
            d = np.array([x, y]) - mu
            return norm * math.exp(-0.5 * float(d @ inv @ d))

        expected, _ = dblquad(density, -R, R,
                              lambda x: -math.sqrt(max(0., R*R - x*x)),
                              lambda x: math.sqrt(max(0., R*R - x*x)),
                              epsabs=1e-14, epsrel=1e-10)
        self.assertAlmostEqual(result, expected, delta=expected*1e-8)

    def test_extreme_tail_dblquad_not_orekit_equivalence(self):
        # Published Orekit CDM2 ~=2.1652e-20. Exact disk integral via two
        # separate scipy methods ~=2.279577e-20. Record mismatch honestly.
        mx, my, sx, sy, R = -692.362272, 4475.456261, 193.454603, 562.027293, 13.2
        our = gaussian_disk_probability([mx, my], [[sx*sx, 0], [0, sy*sy]], R)['probability']

        def density(y, x):
            return math.exp(-0.5 * (((x-mx)/sx)**2 + ((y-my)/sy)**2)) / (2 * math.pi * sx * sy)

        direct, _ = dblquad(density, -R, R,
                            lambda x: -math.sqrt(max(0., R*R-x*x)),
                            lambda x: math.sqrt(max(0., R*R-x*x)),
                            epsabs=1e-35, epsrel=1e-10)
        self.assertAlmostEqual(our, direct, delta=direct*1e-8)
        self.assertGreater(abs(our-2.1652e-20)/2.1652e-20, 0.05)

    def test_rotational_invariance_of_circle(self):
        theta = 0.71
        Q = np.array([[math.cos(theta), -math.sin(theta)],
                      [math.sin(theta), math.cos(theta)]])
        m = np.array([8., -4.])
        C = np.array([[50., 17.], [17., 70.]])
        before = gaussian_disk_probability(m, C, 2.)['probability']
        after = gaussian_disk_probability(Q @ m, Q @ C @ Q.T, 2.)['probability']
        self.assertAlmostEqual(before, after, delta=before*1e-9)

    def test_high_probability_finite(self):
        result = gaussian_disk_probability([0, 0], [[1., 0], [0, 1.]], 10.)
        self.assertGreater(result['probability'], 0.99999999)
        self.assertLessEqual(result['probability'], 1.)

    def test_invalid_covariance_rejected(self):
        for matrix in ([[1, 2], [2, 1]], [[1, 2], [0, 1]], [[0, 0], [0, 1]],
                       [[float('nan'), 0], [0, 1]]):
            with self.subTest(matrix=matrix):
                with self.assertRaises(PcValidationError):
                    gaussian_disk_probability([1, 0], matrix, 2.)

    def test_zero_and_negative_radius_rejected(self):
        for r in (0, -1, float('inf'), float('nan')):
            with self.subTest(radius=r):
                with self.assertRaises(PcValidationError):
                    gaussian_disk_probability([1, 0], [[1, 0], [0, 1]], r)

    def test_underflow_not_reported_as_safe_zero(self):
        with self.assertRaisesRegex(PcValidationError, 'underflow|zero'):
            gaussian_disk_probability([1e6, 0], [[1, 0], [0, 1]], 1.)


class TestCDMIntegration(unittest.TestCase):
    def setUp(self):
        self.parsed = parse_cdm_kvn(research_message())

    def test_v1_computed_pc_kept_separate_from_reported_pc(self):
        before = copy.deepcopy(self.parsed)
        out = estimate(self.parsed)
        self.assertGreater(out['computed_collision_probability'], 0.)
        self.assertLess(out['computed_collision_probability'], 1.)
        self.assertEqual(out['provider_reported_collision_probability'], 1e-6)
        self.assertNotAlmostEqual(out['computed_collision_probability'], 1e-6, places=6)
        self.assertEqual(out['status'], 'research_estimate_unverified_input')
        self.assertFalse(out['operational_clearance'])
        self.assertFalse(out['automatic_maneuver_recommendation'])
        self.assertEqual(self.parsed, before)
        self.assertIsNone(self.parsed['computed_collision_probability'])

    def test_v2_supported(self):
        parsed = parse_cdm_kvn(research_message('2.0'))
        out = estimate(parsed)
        self.assertEqual(out['cdm_version'], '2.0')
        self.assertAlmostEqual(out['computed_collision_probability'], estimate(self.parsed)['computed_collision_probability'], places=12)

    def test_hbr_explicit_required(self):
        for value in (0, -3, float('nan')):
            with self.subTest(value=value):
                with self.assertRaises(PcValidationError):
                    estimate(self.parsed, hard_body_radius_m=value)
        with self.assertRaisesRegex(PcValidationError, 'provenance'):
            estimate(self.parsed, radius_provenance='')

    def test_independence_assumption_opt_in_required(self):
        with self.assertRaisesRegex(PcValidationError, 'independent'):
            estimate(self.parsed, assume_independent_position_errors=False)

    def test_miss_distance_warning_rejected(self):
        parsed = parse_cdm_kvn(research_message().replace('MISS_DISTANCE = 10.0 [m]', 'MISS_DISTANCE = 1000.0 [m]'))
        with self.assertRaises(PcValidationError):
            estimate(parsed)

    def test_relative_speed_warning_rejected(self):
        text = research_message().replace('TCA =', 'RELATIVE_SPEED = 2000 [m/s]\nTCA =', 1)
        parsed = parse_cdm_kvn(text)
        with self.assertRaises(PcValidationError):
            estimate(parsed)

    def test_earth_fixed_frame_rejected(self):
        parsed = parse_cdm_kvn(research_message().replace('REF_FRAME = GCRF', 'REF_FRAME = ITRF'))
        with self.assertRaisesRegex(PcValidationError, 'inertial'):
            estimate(parsed)

    def test_slow_relative_velocity_rejected(self):
        text = research_message().replace('Y_DOT = 6.5 [km/s]', 'Y_DOT = 7.49 [km/s]')
        with self.assertRaisesRegex(PcValidationError, 'too low'):
            estimate(parse_cdm_kvn(text))

    def test_non_tca_alignment_rejected(self):
        parsed = copy.deepcopy(self.parsed)
        parsed['objects'][1]['state_at_tca']['position_km'][1] = 0.01
        parsed['miss_distance_m'] = math.sqrt(200.)
        with self.assertRaisesRegex(PcValidationError, 'perpendicular'):
            estimate(parsed)

    def test_degenerate_rtn_rejected(self):
        parsed = copy.deepcopy(self.parsed)
        parsed['objects'][0]['state_at_tca']['velocity_km_s'] = [7.5, 0., 0.]
        with self.assertRaisesRegex(PcValidationError, 'degenerate RTN'):
            estimate(parsed)

    def test_symmetric_pair_reordering(self):
        rev = copy.deepcopy(self.parsed)
        rev['objects'].reverse()
        self.assertAlmostEqual(estimate(self.parsed)['computed_collision_probability'],
                               estimate(rev)['computed_collision_probability'], delta=1e-11)

    def test_rtn_to_inertial_rotation(self):
        rotated = copy.deepcopy(self.parsed)
        Q = np.array([[0., -1., 0.], [1., 0., 0.], [0., 0., 1.]])
        for obj in rotated['objects']:
            state = obj['state_at_tca']
            state['position_km'] = (Q @ state['position_km']).tolist()
            state['velocity_km_s'] = (Q @ state['velocity_km_s']).tolist()
        before = estimate(self.parsed)['computed_collision_probability']
        after = estimate(rotated)['computed_collision_probability']
        self.assertAlmostEqual(before, after, delta=before*1e-9)

    def test_missing_covariance_rejected(self):
        parsed = copy.deepcopy(self.parsed)
        parsed['objects'][0]['covariance_rtn_6x6_si'] = [[0]]
        with self.assertRaises(PcValidationError):
            estimate(parsed)

    def test_covariance_indefinite_rejected(self):
        parsed = copy.deepcopy(self.parsed)
        parsed['objects'][0]['covariance_rtn_6x6_si'][0][0] = -5
        with self.assertRaises(PcValidationError):
            estimate(parsed)

    def test_reject_unrecognized_source_format(self):
        parsed = copy.deepcopy(self.parsed)
        parsed['input_type'] = 'UNVERIFIED_SGP4'
        with self.assertRaises(PcValidationError):
            estimate(parsed)


if __name__ == '__main__':
    unittest.main()
