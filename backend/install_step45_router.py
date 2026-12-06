"""Idempotently register the Step 45 read-only router in the existing FastAPI app."""
from pathlib import Path
p = Path(__file__).resolve().parent / 'app' / 'main.py'
s = p.read_text(encoding='utf-8')
imports = 'from app.api.ml_maneuver_ranker import router as ml_maneuver_ranker_router'
register = 'app.include_router(ml_maneuver_ranker_router)'
if imports not in s:
    s = imports + '\n' + s
if register not in s:
    anchor = 'app = FastAPI('
    if anchor not in s and 'app = FastAPI()' not in s:
        raise SystemExit('Cannot find FastAPI instance in main.py; no changes written.')
    s = s.rstrip() + '\n\n' + register + '\n'
p.write_text(s, encoding='utf-8')
print('Step 45 ML maneuver ranking endpoint registered in', p)
