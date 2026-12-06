"""Offline verification: python -m unittest discover -s tests -p test_cdm_ingestion_checkpoint5a.py"""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.cdm_ingestion import parse_cdm_kvn, CDMValidationError

AXES = ['R', 'T', 'N', 'RDOT', 'TDOT', 'NDOT']

def make_message():
    lines = [
        'CCSDS_CDM_VERS = 1.0',
        'CREATION_DATE = 2026-11-13T10:00:00Z',
        'ORIGINATOR = TEST_PROVIDER',
        'MESSAGE_ID = SYNTHETIC-TEST-001',
        'TCA = 2026-11-14T10:00:00Z',
        'MISS_DISTANCE = 100.0 [m]',
        'COLLISION_PROBABILITY = 1.0E-06',
    ]
    for i in (1, 2):
        lines.extend([
            f'OBJECT = OBJECT{i}',
            f'OBJECT_DESIGNATOR = {10000 + i}',
            'CATALOG_NAME = SATCAT',
            f'OBJECT_NAME = TEST_OBJECT_{i}',
            f'INTERNATIONAL_DESIGNATOR = 2026-001{i}',
            'EPHEMERIS_NAME = NONE',
            'COVARIANCE_METHOD = CALCULATED',
            'MANEUVERABLE = YES',
            'REF_FRAME = GCRF',
            f'X = {7000.0 + (i-1)*0.1} [km]',
            'Y = 0.0 [km]',
            'Z = 0.0 [km]',
            'X_DOT = 0.0 [km/s]',
            'Y_DOT = 7.5 [km/s]',
            'Z_DOT = 0.0 [km/s]',
        ])
        for row, r in enumerate(AXES):
            for col, c in enumerate(AXES[:row+1]):
                name = f'C{r}_{c}'
                unit = 'm**2' if row < 3 else 'm**2/s' if col < 3 else 'm**2/s**2'
                val = 25 if row == col and row < 3 else 0.0001 if row == col else 0
                lines.append(f'{name} = {val} [{unit}]')
    return '\n'.join(lines) + '\n'

class TestCDM(unittest.TestCase):
    def test_parse_good_and_pc_is_provider_only(self):
        result = parse_cdm_kvn(make_message())
        self.assertEqual(len(result['objects']), 2)
        self.assertTrue(result['geometry_check']['consistent_with_reported_miss_distance'])
        self.assertEqual(result['provider_reported_collision_probability'], 1e-6)
        self.assertIsNone(result['computed_collision_probability'])
        self.assertEqual(len(result['objects'][0]['covariance_rtn_6x6_si']), 6)
        print('PASS: complete CDM parsed; reported Pc not mistaken for computed Pc')

    def test_missing_covariance(self):
        msg = make_message().replace('CN_N = 25 [m**2]', '')
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(msg)
        print('PASS: incomplete covariance rejected')

    def test_bad_units(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(make_message().replace('MISS_DISTANCE = 100.0 [m]', 'MISS_DISTANCE = 100.0 [km]'))
        print('PASS: incorrect units rejected')

    def test_conflicting_frame(self):
        msg = make_message().replace('REF_FRAME = GCRF', 'REF_FRAME = EME2000', 1)
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(msg)
        print('PASS: incompatible frames rejected')

    def test_bad_covariance(self):
        msg = make_message().replace('CT_R = 0 [m**2]', 'CT_R = 100 [m**2]', 1)
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(msg)
        print('PASS: non-PSD covariance rejected')

    def test_duplicate_keyword(self):
        msg = make_message().replace('MISS_DISTANCE = 100.0 [m]', 'MISS_DISTANCE = 100.0 [m]\nMISS_DISTANCE = 1 [m]')
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(msg)
        print('PASS: duplicate keys rejected')

    def test_inconsistent_geometry_warning(self):
        msg = make_message().replace('MISS_DISTANCE = 100.0 [m]', 'MISS_DISTANCE = 1000.0 [m]')
        result = parse_cdm_kvn(msg)
        self.assertEqual(result['status'], 'parsed_with_geometry_warning')
        print('PASS: state-vector / miss-distance mismatch flagged without inventing risk')

    def test_invalid_pc(self):
        msg = make_message().replace('1.0E-06', '1.1')
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(msg)
        print('PASS: out-of-range reported collision probability rejected')

if __name__ == '__main__':
    unittest.main()
