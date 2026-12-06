"""No network, Windows scheduler, or external provider needed for these tests."""
from __future__ import annotations

import contextlib
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collect_gp_temporal import capture_once, append_log


class ScheduledCaptureTests(unittest.TestCase):
    def test_success_records_only_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'log.jsonl'
            out = StringIO()
            with contextlib.redirect_stdout(out):
                code = capture_once(log_path=path, capture_func=lambda: {
                    'new_element_solutions': 8,
                    'snapshot_already_recorded': False,
                    'accepted_records': 18,
                    'snapshot_sha256': 'a' * 64,
                    'cache_status': 'fetched',
                    'secret_api_key': 'NEVER_WRITE_THIS',
                })
            self.assertEqual(code, 0)
            row = json.loads(path.read_text().strip())
            self.assertEqual(row['new_element_solutions'], 8)
            self.assertEqual(row['status'], 'success')
            self.assertNotIn('secret_api_key', row)
            self.assertNotIn('NEVER_WRITE_THIS', out.getvalue())

    def test_duplicate_capture_is_not_new_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'nested' / 'log.jsonl'
            with contextlib.redirect_stdout(StringIO()):
                code = capture_once(log_path=path, capture_func=lambda: {
                    'new_element_solutions': 0,
                    'snapshot_already_recorded': True,
                    'accepted_records': 18,
                    'cache_status': 'cached',
                })
            self.assertEqual(code, 0)
            row = json.loads(path.read_text().strip())
            self.assertTrue(row['snapshot_already_recorded'])
            self.assertEqual(row['new_element_solutions'], 0)

    def test_errors_are_logged_and_return_nonzero(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'log.jsonl'
            def failure():
                raise RuntimeError('CelesTrak unavailable')
            with contextlib.redirect_stdout(StringIO()):
                code = capture_once(log_path=path, capture_func=failure)
            self.assertEqual(code, 1)
            row = json.loads(path.read_text().strip())
            self.assertEqual(row['status'], 'error')
            self.assertEqual(row['error_type'], 'RuntimeError')

    def test_append_is_jsonlines(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'log.jsonl'
            append_log({'a': 1}, path)
            append_log({'a': 2}, path)
            self.assertEqual([json.loads(x)['a'] for x in path.read_text().splitlines()], [1, 2])

    def test_invalid_capture_result_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'log.jsonl'
            with contextlib.redirect_stdout(StringIO()):
                code = capture_once(log_path=path, capture_func=lambda: None)
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(path.read_text())['status'], 'error')


if __name__ == '__main__':
    unittest.main()
