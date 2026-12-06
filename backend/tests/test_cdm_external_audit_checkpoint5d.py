"""Offline regression tests for Checkpoint 5D, no provider CDMs required."""
import sys
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audit_external_cdms_checkpoint5d import audit_folder, read_manifest, classify_format

AXES = ['R', 'T', 'N', 'RDOT', 'TDOT', 'NDOT']


def synthetic_message():
    lines = ['CCSDS_CDM_VERS = 1.0', 'CREATION_DATE = 2026-11-13T10:00:00Z',
             'ORIGINATOR = SYNTHETIC_TEST_ONLY', 'MESSAGE_ID = DUMMY-001',
             'TCA = 2026-11-14T10:00:00Z', 'MISS_DISTANCE = 100.0 [m]']
    for i in (1, 2):
        lines += [f'OBJECT = OBJECT{i}', f'OBJECT_DESIGNATOR = {10000+i}',
                  'CATALOG_NAME = SATCAT', f'OBJECT_NAME = DUMMY_OBJECT_{i}',
                  'INTERNATIONAL_DESIGNATOR = 2026-001A', 'EPHEMERIS_NAME = NONE',
                  'COVARIANCE_METHOD = CALCULATED', 'MANEUVERABLE = YES',
                  'REF_FRAME = GCRF', f'X = {7000.0+(i-1)*0.1} [km]',
                  'Y = 0.0 [km]', 'Z = 0.0 [km]', 'X_DOT = 0.0 [km/s]',
                  'Y_DOT = 7.5 [km/s]', 'Z_DOT = 0.0 [km/s]']
        for row, a in enumerate(AXES):
            for col, b in enumerate(AXES[:row+1]):
                unit = 'm**2' if row < 3 else 'm**2/s' if col < 3 else 'm**2/s**2'
                value = 25 if row == col and row < 3 else .0001 if row == col else 0
                lines.append(f'C{a}_{b} = {value} [{unit}]')
    return ('\n'.join(lines) + '\n').encode('ascii')


class TestExternalAudit(unittest.TestCase):
    def test_supported_synthetic_message_is_unverified(self):
        with TemporaryDirectory() as d:
            (Path(d)/'one.cdm').write_bytes(synthetic_message())
            r = audit_folder(Path(d))
        self.assertEqual(r['counts'], {'parsed_unverified': 1})
        self.assertFalse(r['files'][0]['source_authenticated'])
        self.assertIsNone(r['files'][0]['computed_collision_probability'])

    def test_incomplete_cdm_v2_is_rejected(self):
        with TemporaryDirectory() as d:
            (Path(d)/'v2.kvn').write_text('CCSDS_CDM_VERS = 2.0\n', encoding='ascii')
            r = audit_folder(Path(d))
        self.assertEqual(r['files'][0]['format'], 'CDM_KVN_v2.0')
        self.assertEqual(r['counts'], {'rejected_by_strict_parser': 1})

    def test_xml_json_report_unsupported(self):
        self.assertEqual(classify_format(b'  <cdm/>'), 'XML_unsupported')
        self.assertEqual(classify_format(b'{"cdm":1}'), 'JSON_unsupported')

    def test_duplicates_audited_not_inflated(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root/'a.cdm').write_bytes(synthetic_message())
            (root/'b.cdm').write_bytes(synthetic_message())
            r = audit_folder(root)
        self.assertEqual(r['counts'], {'duplicate_bytes': 1, 'parsed_unverified': 1})

    def test_manifest_mismatch_rejected(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root/'a.cdm').write_bytes(synthetic_message())
            with (root/'manifest.csv').open('w', newline='') as out:
                writer = csv.writer(out)
                writer.writerow(['filename','sha256','claimed_source','obtained_at_utc'])
                writer.writerow(['a.cdm','0'*64,'any','2026-11-14T00:00:00Z'])
            r = audit_folder(root, read_manifest(root/'manifest.csv'))
        self.assertEqual(r['counts'], {'manifest_hash_mismatch': 1})

    def test_missing_manifest_entry_rejected(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root/'a.cdm').write_bytes(synthetic_message())
            r = audit_folder(root, {})
        self.assertEqual(r['counts'], {'missing_manifest_entry': 1})

    def test_geometry_warning_preserved(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root/'a.cdm').write_bytes(synthetic_message().replace(b'MISS_DISTANCE = 100.0 [m]', b'MISS_DISTANCE = 1500.0 [m]'))
            r = audit_folder(root)
        self.assertEqual(r['counts'], {'parsed_with_geometry_warning': 1})
        self.assertFalse(r['files'][0]['geometry_consistent'])

    def test_size_limit_and_file_cap(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root/'big.cdm').write_bytes(b'x' * 1_000_001)
            r = audit_folder(root)
            self.assertEqual(r['counts'], {'oversized': 1})
            with self.assertRaises(ValueError):
                audit_folder(root, max_files=0)


if __name__ == '__main__':
    unittest.main()
