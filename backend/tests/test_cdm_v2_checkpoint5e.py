"""Checkpoint 5E isolated CDM 2.0 KVN subset regression tests.

The synthetic message is modeled after published 2.0 KVN fields, not a
provider-issued CDM. No network calls or database writes.
"""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.cdm_ingestion import parse_cdm_kvn, CDMValidationError
from test_cdm_ingestion_checkpoint5a import make_message
from audit_external_cdms_checkpoint5d import audit_folder, classify_format
from tempfile import TemporaryDirectory


def v2_message():
    text = make_message().replace('CCSDS_CDM_VERS = 1.0', 'CCSDS_CDM_VERS = 2.0', 1)
    return text.replace('TCA =', '''CONJUNCTION_ID = 3f05e1b3-research-test
MAHALANOBIS_DISTANCE = 8.5
RELATIVE_SPEED = 0 [m/s]
RELATIVE_POSITION_R = 100 [m]
RELATIVE_POSITION_T = 0 [m]
RELATIVE_POSITION_N = 0 [m]
RELATIVE_VELOCITY_R = 0 [m/s]
RELATIVE_VELOCITY_T = 0 [m/s]
RELATIVE_VELOCITY_N = 0 [m/s]
COLLISION_MAX_PROBABILITY = 0.0002
COLLISION_MAX_PC_METHOD = TEST_METHOD
COLLISION_PROBABILITY_METHOD = TEST_METHOD
TCA =''', 1)


class TestCDM2Subset(unittest.TestCase):
    def test_v2_accepted_and_version_preserved(self):
        r = parse_cdm_kvn(v2_message())
        self.assertEqual(r['cdm_version'], '2.0')
        self.assertEqual(r['input_type'], 'CCSDS_CDM_KVN_2.0')
        self.assertEqual(r['conjunction_id'], '3f05e1b3-research-test')
        self.assertEqual(r['provider_reported_max_collision_probability'], 2e-4)
        self.assertEqual(r['provider_reported_mahalanobis_distance'], 8.5)
        self.assertEqual(r['provider_reported_relative_position_rtn_m']['R'], 100.0)
        self.assertTrue(r['geometry_check']['consistent_with_reported_relative_speed'])
        self.assertFalse(r['data_provenance']['provider_signature_verified'])
        self.assertIsNone(r['computed_collision_probability'])
        self.assertEqual(r['status'], 'parsed_unverified')

    def test_v1_contract_still_intact(self):
        r = parse_cdm_kvn(make_message())
        self.assertEqual(r['input_type'], 'CCSDS_CDM_KVN_1.0')
        self.assertEqual(r['schema_version'], 'orbitguard_cdm_intake_v1')
        self.assertIsNone(r['computed_collision_probability'])
        self.assertEqual(r['status'], 'parsed_unverified')

    def test_documented_object_space_spelling_allowed_in_v2(self):
        r = parse_cdm_kvn(v2_message().replace('OBJECT = OBJECT1', 'OBJECT = OBJECT 1')
                          .replace('OBJECT = OBJECT2', 'OBJECT = OBJECT 2'))
        self.assertEqual(len(r['objects']), 2)

    def test_v1_object_space_still_rejected(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(make_message().replace('OBJECT = OBJECT1', 'OBJECT = OBJECT 1'))

    def test_unknown_version_rejected(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(v2_message().replace('CCSDS_CDM_VERS = 2.0', 'CCSDS_CDM_VERS = 3.0'))

    def test_missing_covariance_still_rejected(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(v2_message().replace('CN_N = 25 [m**2]', ''))

    def test_partial_relative_vector_rejected(self):
        with self.assertRaisesRegex(CDMValidationError, 'incomplete RELATIVE_POSITION'):
            parse_cdm_kvn(v2_message().replace('RELATIVE_POSITION_N = 0 [m]', ''))

    def test_invalid_max_collision_probability(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(v2_message().replace('COLLISION_MAX_PROBABILITY = 0.0002', 'COLLISION_MAX_PROBABILITY = 1.5'))

    def test_negative_mahalanobis_rejected(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(v2_message().replace('MAHALANOBIS_DISTANCE = 8.5', 'MAHALANOBIS_DISTANCE = -0.01'))

    def test_alt_covariance_rejected_not_ignored(self):
        with self.assertRaisesRegex(CDMValidationError, 'separate covariance parser'):
            parse_cdm_kvn(v2_message().replace('REF_FRAME = GCRF', 'ALT_COV_TYPE = XYZ\nREF_FRAME = GCRF', 1))

    def test_frame_conflict_still_rejected(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(v2_message().replace('REF_FRAME = GCRF', 'REF_FRAME = ITRF', 1))

    def test_v2_odm_link_required_when_ephemeris_is_odm(self):
        msg = v2_message().replace('EPHEMERIS_NAME = NONE', 'EPHEMERIS_NAME = ODM', 1)
        with self.assertRaisesRegex(CDMValidationError, 'ODM_MSG_LINK'):
            parse_cdm_kvn(msg)
        self.assertEqual(len(parse_cdm_kvn(msg.replace('EPHEMERIS_NAME = ODM', 'EPHEMERIS_NAME = ODM\nODM_MSG_LINK = reference-file', 1))['objects']), 2)

    def test_bad_reported_speed_flagged_not_reinterpreted(self):
        msg = v2_message().replace('RELATIVE_SPEED = 0 [m/s]', 'RELATIVE_SPEED = 100 [m/s]')
        r = parse_cdm_kvn(msg)
        self.assertEqual(r['status'], 'parsed_with_geometry_warning')
        self.assertFalse(r['geometry_check']['consistent_with_reported_relative_speed'])
        self.assertFalse(r['operational_clearance'])

    def test_audit_accepts_v2_and_rejects_incomplete(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / 'test.cdm').write_text(v2_message(), encoding='ascii')
            (root / 'incomplete.kvn').write_text('CCSDS_CDM_VERS = 2.0\n', encoding='ascii')
            self.assertEqual(classify_format(v2_message().encode()), 'CDM_KVN_v2.0')
            r = audit_folder(root)
            self.assertEqual(r['counts']['parsed_unverified'], 1)
            self.assertEqual(r['counts']['rejected_by_strict_parser'], 1)
            self.assertFalse(r['all_sources_authenticated'])

    def test_cannot_use_version_2_only_fields_in_1(self):
        msg = make_message().replace('TCA =', 'MAHALANOBIS_DISTANCE = 4\nTCA =', 1)
        with self.assertRaisesRegex(CDMValidationError, 'Version 2.0-only'):
            parse_cdm_kvn(msg)


if __name__ == '__main__':
    unittest.main()
