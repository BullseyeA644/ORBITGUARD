"""Checkpoint 5B: checks CDM 1.0 KVN syntax with original synthetic fixture from 5A.

These are NOT operational CDMs. The COMMENT syntax follows CCSDS 508.0-B-1.
Run from backend: python -m unittest discover -s tests -p test_cdm_standard_syntax_checkpoint5b.py -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.cdm_ingestion import parse_cdm_kvn, CDMValidationError

# Reuse previous test fixture without altering production services.
from test_cdm_ingestion_checkpoint5a import make_message


class TestCDMStandardSyntax(unittest.TestCase):
    def test_comment_line_without_equals_accepted_in_header(self):
        msg = make_message().replace(
            'CREATION_DATE =', 'COMMENT Header remarks permitted by CCSDS\nCREATION_DATE =', 1
        )
        result = parse_cdm_kvn(msg)
        self.assertEqual(result['status'], 'parsed_unverified')

    def test_comment_line_without_equals_accepted_in_object_data(self):
        msg = make_message().replace(
            'X = 7000.0 [km]', 'COMMENT Object state vector\nX = 7000.0 [km]', 1
        )
        result = parse_cdm_kvn(msg)
        self.assertEqual(len(result['objects']), 2)

    def test_comment_with_equals_still_backward_compatible(self):
        msg = make_message().replace('CREATION_DATE =', 'COMMENT = synthetic testing\nCREATION_DATE =', 1)
        self.assertEqual(len(parse_cdm_kvn(msg)['objects']), 2)

    def test_comment_containing_equal_sign_remains_comment(self):
        msg = make_message().replace('CREATION_DATE =', 'COMMENT x = y is explanatory text\nCREATION_DATE =', 1)
        self.assertEqual(len(parse_cdm_kvn(msg)['objects']), 2)

    def test_malformed_non_comment_line_is_rejected(self):
        msg = make_message().replace('CREATION_DATE =', 'UNRECOGNIZED TEXT\nCREATION_DATE =', 1)
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(msg)

    def test_comment_before_version_is_rejected(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn('COMMENT prior header\n' + make_message())

    def test_ordinal_utc_date_supported(self):
        msg = make_message().replace('2026-11-13T10:00:00Z', '2026-317T10:00:00Z')
        result = parse_cdm_kvn(msg)
        self.assertEqual(result['creation_date_utc'], '2026-11-13T10:00:00+00:00')

    def test_optional_metadata_not_mistaken_for_second_source(self):
        msg = make_message().replace('TCA =', 'MESSAGE_FOR = RESEARCH_OBJECT\nTCA =', 1)
        result = parse_cdm_kvn(msg)
        self.assertFalse(result['data_provenance']['independent_source_verified'])
        self.assertIsNone(result['computed_collision_probability'])

    def test_negative_covariance_still_rejected(self):
        msg = make_message().replace('CR_R = 25 [m**2]', 'CR_R = -1 [m**2]', 1)
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(msg)

    def test_geometry_warning_remains_non_operational(self):
        msg = make_message().replace('MISS_DISTANCE = 100.0 [m]', 'MISS_DISTANCE = 750.0 [m]', 1)
        result = parse_cdm_kvn(msg)
        self.assertEqual(result['status'], 'parsed_with_geometry_warning')
        self.assertFalse(result['operational_clearance'])


if __name__ == '__main__':
    unittest.main()
