"""Scheduled, read-only-from-provider OrbitGuard GP-history collection.

Run from backend with the project virtualenv. Uses the existing authenticated-source
cache and history append-only capture implementation. No API key is needed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys
from typing import Callable


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_log() -> Path:
    # backend/collect_gp_temporal.py -> backend/data/...
    return Path(__file__).resolve().parent / 'data' / 'gp_temporal_capture_log.jsonl'


def append_log(record: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, separators=(',', ':'), ensure_ascii=True) + '\n')


def capture_once(*, capture_func: Callable | None = None, log_path: Path | None = None) -> int:
    """Log one provider-cache capture, recording failures but never swallowing them."""
    log_path = Path(log_path) if log_path else default_log()
    record = {'timestamp_utc': timestamp(), 'mode': 'scheduled_gp_snapshot_capture'}
    try:
        if capture_func is None:
            from app.services.gp_temporal_consistency import capture_cached_station_snapshot
            capture_func = capture_cached_station_snapshot
        value = capture_func()
        if not isinstance(value, dict):
            raise ValueError('GP collector returned an invalid result')
        record.update({
            'status': 'success',
            'new_element_solutions': value.get('new_element_solutions'),
            'snapshot_already_recorded': value.get('snapshot_already_recorded'),
            'accepted_records': value.get('accepted_records'),
            'cache_status': value.get('cache_status'),
            'snapshot_sha256': value.get('snapshot_sha256'),
        })
        code = 0
    except Exception as exc:  # scheduled execution must record failures
        record.update({
            'status': 'error',
            'error_type': type(exc).__name__,
            'error': str(exc)[:240],
        })
        code = 1
    try:
        append_log(record, log_path)
    except OSError as exc:
        print(f'Cannot append GP capture log: {type(exc).__name__}: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(record, ensure_ascii=True))
    return code


def self_test() -> int:
    missing = [name for name in ('sgp4', 'sklearn', 'numpy', 'httpx')
               if importlib.util.find_spec(name) is None]
    from app.services.gp_temporal_consistency import default_db_path
    from app.services.real_gp_catalog import cache_directory
    result = {
        'status': 'ready' if not missing else 'missing_dependencies',
        'missing_dependencies': missing,
        'history_db_path': str(default_db_path()),
        'cache_path': str(cache_directory()),
        'collection_log_path': str(default_log()),
        'network_requested': False,
    }
    print(json.dumps(result, ensure_ascii=True))
    return 1 if missing else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='OrbitGuard scheduled GP history collector')
    parser.add_argument('--self-test', action='store_true', help='Check imports and paths without fetching data')
    args = parser.parse_args(argv)
    return self_test() if args.self_test else capture_once()


if __name__ == '__main__':
    raise SystemExit(main())
