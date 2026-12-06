"""Install isolated LOF experiment, preserving working OrbitGuard integrations."""
from __future__ import annotations
from datetime import datetime
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parent.parent
backend = root / 'backend'
if not (backend / 'app' / 'api' / 'gp_temporal_consistency.py').is_file():
    raise SystemExit('ERROR: Extract ZIP into ORBITGUARD project root first.')

api = backend / 'app' / 'api' / 'gp_temporal_consistency.py'
service = backend / 'app' / 'services' / 'gp_temporal_lof_comparison.py'
test = backend / 'tests' / 'test_gp_temporal_lof_comparison.py'
source_service = root / 'tools' / 'lof_comparison_v1' / 'gp_temporal_lof_comparison.py'
source_test = root / 'tools' / 'lof_comparison_v1' / 'test_gp_temporal_lof_comparison.py'
if not source_service.is_file() or not source_test.is_file():
    raise SystemExit('ERROR: Package files missing. Re-extract the ZIP into ORBITGUARD root.')
marker = '/update-consistency/benchmark/compare'
extra = '''\n\n@router.get('/update-consistency/benchmark/compare')\nasync def compare_gp_revision_detector_benchmarks(response: Response,\n                                                   operator_id: str = Depends(_authenticated_operator)):\n    """Research-only identical synthetic examples for rules, Isolation Forest, and LOF."""\n    from app.services.gp_temporal_lof_comparison import synthetic_three_method_comparison\n    response.headers['Cache-Control'] = 'no-store'\n    return await run_in_threadpool(synthetic_three_method_comparison)\n'''
original = api.read_text(encoding='utf-8')
if marker in original:
    print('Already installed. No source changes made.')
    sys.exit(0)
if "@router.get('/update-consistency/benchmark')" not in original:
    raise SystemExit('ERROR: Existing benchmark endpoint differs from the reviewed source; no modifications made.')
backup_root = backend / '.orbitguard-backups' / ('lof-comparison-v1_' + datetime.now().strftime('%Y%m%d_%H%M%S'))
backup_root.mkdir(parents=True, exist_ok=False)
prior = {path: path.read_bytes() if path.is_file() else None for path in (api, service, test)}
shutil.copy2(api, backup_root / 'gp_temporal_consistency_api.py')
try:
    service.write_bytes(source_service.read_bytes())
    test.write_bytes(source_test.read_bytes())
    api.write_text(original.rstrip() + extra, encoding='utf-8')
    print('Running the focused comparison tests...')
    cmd = [sys.executable, '-m', 'pytest', '-q', 'tests/test_gp_temporal_lof_comparison.py']
    subprocess.run(cmd, cwd=backend, check=True)
    print('Running the complete dedicated backend test suite...')
    subprocess.run([sys.executable, '-m', 'pytest', '-q', 'tests'], cwd=backend, check=True)
except Exception as exc:
    for path, bytes_before in prior.items():
        if bytes_before is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(bytes_before)
    raise SystemExit(f'FAILED: Changes restored. Cause: {exc}') from exc
print('PASS: Three-method synthetic comparison installed. Backup:', backup_root)
print('New authenticated read-only endpoint:')
print('  /api/v1/coordination/real-data/stations/update-consistency/benchmark/compare')
print('Restart backend server if not using --reload.')
