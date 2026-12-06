"""Idempotently add Step 44 router to backend/app/main.py, keeping a backup."""
from pathlib import Path
from shutil import copy2
import ast

path = Path(__file__).resolve().parent / 'app' / 'main.py'
source = path.read_text(encoding='utf-8')
ast.parse(source)
import_line = 'from app.api.real_sgp4_screening import router as real_sgp4_router'
register_line = 'app.include_router(real_sgp4_router)'
if not any(isinstance(item, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'app' for t in item.targets)
           for item in ast.parse(source).body):
    raise SystemExit('FastAPI app assignment missing; no edits made.')
if import_line in source and register_line in source:
    print('STEP 44 API ROUTER: already registered')
else:
    if not path.with_name('main.py.pre_step44_backup').exists():
        copy2(path, path.with_name('main.py.pre_step44_backup'))
    if import_line not in source:
        # Append to end: Python resolves imports before registration at module load.
        source += '\n' + import_line + '\n'
    if register_line not in source:
        source += '\n' + register_line + '\n'
    ast.parse(source)
    path.write_text(source, encoding='utf-8')
    print('STEP 44 API ROUTER: registered')
