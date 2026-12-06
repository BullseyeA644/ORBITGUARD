"""Run from ORBITGUARD root. Adds a read-only API router with backups."""
from pathlib import Path
from datetime import datetime, timezone
import shutil
import sys
import py_compile

root = Path(__file__).resolve().parents[1]
source = root / 'backend/app/api/automatic_maneuver_proposals.py'
main = root / 'backend/app/main.py'
if not source.is_file() or not main.is_file():
    raise SystemExit('Missing API file or backend/app/main.py. Extract ZIP into ORBITGUARD root.')
py_compile.compile(str(source), doraise=True)
content = main.read_text(encoding='utf-8-sig')
addition = ('\n# OrbitGuard synthetic automatic proposal API (read-only).\n'
            'from app.api.automatic_maneuver_proposals import router as automatic_proposal_router\n'
            'app.include_router(automatic_proposal_router)\n')
if 'app.include_router(automatic_proposal_router)' in content:
    print('Router already registered. No changes needed.')
    sys.exit(0)
if 'app = FastAPI(' not in content:
    raise SystemExit('Unexpected main.py structure. Nothing changed.')
backup = main.with_suffix('.py.optimizer_api_backup_' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
shutil.copy2(main, backup)
try:
    main.write_text(content.rstrip() + '\n' + addition, encoding='utf-8')
    py_compile.compile(str(main), doraise=True)
except Exception:
    shutil.copy2(backup, main)
    raise
print('Registered read-only optimizer API.')
print('Backup:', backup)
print('Restart Uvicorn, then inspect /docs for the new GET endpoint.')
