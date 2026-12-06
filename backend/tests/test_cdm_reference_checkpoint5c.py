"""Checkpoint 5C: external CCSDS 508.0-B-1 exemplar-derived checks.

The numerical values below are limited excerpts of the informative example
from CCSDS 508.0-B-1 section 3.6.2 (pages 3-11 to 3-12). This test is NOT
an authentic operational CDM, nor a reproduction of the full published CDM.
The complete parser is tested with an original synthetic fixture from 5A.

Run from backend:
python -m unittest discover -s tests -p test_cdm_reference_checkpoint5c.py -v
"""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.cdm_ingestion import CDMValidationError, parse_cdm_kvn
from test_cdm_ingestion_checkpoint5a import make_message


class TestCDMReference(unittest.TestCase):
    def test_ccsds_exemplar_states_match_illustrative_miss_distance(self):
        # Published example 3.6.2: state positions in km, stated miss 715 m.
        primary = (2570.097065, 2244.654904, 6281.497978)
        secondary = (2569.540800, 2245.093614, 6281.599946)
        distance_m = math.dist(primary, secondary) * 1000
        self.assertAlmostEqual(distance_m, 715.747642223557, places=6)
        self.assertLess(abs(distance_m - 715.0), 10.0)

    def test_ccsds_exemplar_covariance_submatrix_is_inconsistent(self):
        # Exact numeric values from published *illustrative* Object 1 example.
        # Any physical covariance satisfies |cov(A,B)|^2 <= var(A)*var(B).
        var_t_m2 = 2.533e3        # CT_T
        var_rdot_m2_s2 = 5.744e-3  # CRDOT_RDOT
        cov_rdot_t_m2_s = -5.476  # CRDOT_T
        self.assertGreater(cov_rdot_t_m2_s ** 2, var_t_m2 * var_rdot_m2_s2)

    def test_strict_parser_does_not_accept_inconsistent_example_covariance(self):
        # We inject only three published values into an original synthetic
        # fixture rather than reproducing the copyrighted full example.
        message = make_message()
        message = message.replace('CT_T = 25 [m**2]', 'CT_T = 2.533E+03 [m**2]', 1)
        message = message.replace('CRDOT_T = 0 [m**2/s]', 'CRDOT_T = -5.476E+00 [m**2/s]', 1)
        message = message.replace('CRDOT_RDOT = 0.0001 [m**2/s**2]',
                                  'CRDOT_RDOT = 5.744E-03 [m**2/s**2]', 1)
        with self.assertRaisesRegex(CDMValidationError, 'positive semidefinite'):
            parse_cdm_kvn(message)

    def test_emE2000_from_standard_is_supported(self):
        message = make_message().replace('REF_FRAME = GCRF', 'REF_FRAME = EME2000')
        parsed = parse_cdm_kvn(message)
        self.assertEqual(parsed['object_states_frame'], 'EME2000')
        self.assertFalse(parsed['operational_clearance'])

    def test_reference_geometry_injected_into_synthetic_fixture(self):
        # Adapted test with exemplar positions but ORIGINAL synthetic covariance.
        # It is intentionally NOT a copy of the full published message.
        message = make_message().replace('MISS_DISTANCE = 100.0 [m]',
                                         'MISS_DISTANCE = 715 [m]')
        for old, new in (
            ('X = 7000.0 [km]', 'X = 2570.097065 [km]'),
            ('X = 7000.1 [km]', 'X = 2569.540800 [km]'),
        ):
            self.assertIn(old, message)
            message = message.replace(old, new)
        message = message.replace('Y = 0.0 [km]', 'Y = 2244.654904 [km]', 1)
        message = message.replace('Z = 0.0 [km]', 'Z = 6281.497978 [km]', 1)
        marker = 'OBJECT = OBJECT2'
        before, after = message.split(marker, 1)
        after = after.replace('Y = 0.0 [km]', 'Y = 2245.093614 [km]', 1)
        after = after.replace('Z = 0.0 [km]', 'Z = 6281.599946 [km]', 1)
        message = before + marker + after
        result = parse_cdm_kvn(message)
        self.assertTrue(result['geometry_check']['consistent_with_reported_miss_distance'])
        self.assertAlmostEqual(result['geometry_check']['relative_position_norm_m'],
                               715.747642223557, places=6)
        self.assertIsNone(result['computed_collision_probability'])

    def test_unverified_originator_stays_unverified(self):
        message = make_message().replace('ORIGINATOR = TEST_PROVIDER', 'ORIGINATOR = JSPOC')
        result = parse_cdm_kvn(message)
        self.assertFalse(result['data_provenance']['provider_signature_verified'])
        self.assertFalse(result['data_provenance']['independent_source_verified'])

    def test_future_v3_format_still_rejected(self):
        message = make_message().replace('CCSDS_CDM_VERS = 1.0', 'CCSDS_CDM_VERS = 3.0')
        with self.assertRaisesRegex(CDMValidationError, 'versions 1.0 and 2.0'):
            parse_cdm_kvn(message)

    def test_xml_not_accepted_as_kvn(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn('<cdm id="CCSDS_CDM_VERS" version="1.0"></cdm>')


if __name__ == '__main__':
    unittest.main()
