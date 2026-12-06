"""Reversible one-shot OrbitGuard temporal GP research integration.

Use from the existing ORBITGUARD/backend folder:
  .\\venv\\Scripts\\python.exe ..\\tools\\install_gp_temporal_v1.py

Do not run the previous cross-sectional OrbitAnomalyV1 installer.
"""
from __future__ import annotations

from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
BACKEND=ROOT/'backend'
FRONTEND=ROOT/'frontend'
MAIN=BACKEND/'app'/'main.py'
APP=FRONTEND/'src'/'App.jsx'
BACKUP='.beforeTemporalMLV1'
REQUIRED=[
    BACKEND/'app/services/gp_temporal_consistency.py',
    BACKEND/'app/api/gp_temporal_consistency.py',
    BACKEND/'tests/test_gp_temporal_consistency.py',
    BACKEND/'check_gp_temporal_sgp4.py',
    FRONTEND/'src/GpTemporalPanel.jsx',
    FRONTEND/'src/GpTemporalPanel.css',
    FRONTEND/'src/gpTemporalClient.mjs',
    FRONTEND/'tests/gpTemporalClient.test.mjs',
]


def append_api(s):
    alias='gp_temporal_consistency_router'
    if f'from app.api.gp_temporal_consistency import router as {alias}' not in s:
        s=s.rstrip()+f'\n\n# Research GP update-consistency monitoring, separate from risk decisions.\nfrom app.api.gp_temporal_consistency import router as {alias}\n'
    if not re.search(rf'^\s*app\.include_router\({alias}\)\s*$',s,re.M):
        s=s.rstrip()+f'\napp.include_router({alias})\n'
    return s


def append_frontend(s):
    imp="import GpTemporalPanel from './GpTemporalPanel';"
    if not re.search(r"import\s+GpTemporalPanel\s+from\s+['\"]\./GpTemporalPanel(?:\.jsx)?['\"]",s):
        matches=list(re.finditer(r"^\s*import\s+ResearchCdmPanel\s+from\s+['\"][^'\"]+['\"];?[^\S\n]*$",s,re.M))
        if len(matches)!=1:
            raise RuntimeError('Expected exactly one ResearchCdmPanel import. App.jsx left unchanged.')
        p=matches[0].end()
        s=s[:p]+'\n'+imp+s[p:]
    if not re.search(r'<GpTemporalPanel\b',s):
        items=list(re.finditer(r'<ResearchCdmPanel\b[^>]*?/>',s,re.S))
        if len(items)!=1:
            raise RuntimeError('Expected one ResearchCdmPanel element in App.jsx. No changes made.')
        anchor=items[0]
        key=re.search(r'\bapiKey\s*=\s*\{([^{}]+)\}',anchor.group(0))
        if not key: raise RuntimeError('Cannot find connected operator key on ResearchCdmPanel.')
        start=s.rfind('\n',0,anchor.start())+1
        indent=re.match(r'[ \t]*',s[start:anchor.start()]).group(0)
        s=s[:anchor.end()]+f'\n{indent}<GpTemporalPanel apiKey={{{key.group(1).strip()}}} />'+s[anchor.end():]
    return s


def run(args, cwd):
    print('RUN:', ' '.join(map(str,args)),flush=True)
    subprocess.run(args,cwd=cwd,check=True)


def atomic(path, raw):
    tmp=path.with_name(path.name+'.temporal-install-tmp')
    try:
        tmp.write_bytes(raw)
        os.replace(tmp,path)
    finally:
        if tmp.exists():tmp.unlink()


def main():
    missing=[str(x.relative_to(ROOT)) for x in [MAIN,APP,*REQUIRED] if not x.is_file()]
    if missing:raise RuntimeError('Extract the ZIP into ORBITGUARD root. Missing: '+', '.join(missing))
    try:
        import numpy,scipy,sklearn,sgp4
    except ImportError as exc:
        raise RuntimeError('Required backend dependency missing. Install sgp4 and scikit-learn in your existing backend venv before retrying.') from exc
    previous={MAIN:MAIN.read_bytes(),APP:APP.read_bytes()}
    try:
        updated={MAIN:append_api(previous[MAIN].decode('utf-8')),
                 APP:append_frontend(previous[APP].decode('utf-8'))}
    except UnicodeDecodeError as exc:
        raise RuntimeError('UTF-8 is required for main.py and App.jsx') from exc
    changed=[]
    for path,raw in previous.items():
        backup=path.with_name(path.name+BACKUP)
        if not backup.exists(): backup.write_bytes(raw)
        print('BACKUP:',backup,flush=True)
    try:
        for path,new_content in updated.items():
            new_bytes=new_content.encode('utf-8')
            if new_bytes!=previous[path]:
                atomic(path,new_bytes);changed.append(path)
                print('UPDATED:',path,flush=True)
            else:print('UNCHANGED:',path,flush=True)
        run([sys.executable,'-m','unittest','discover','-s','tests',
             '-p','test_gp_temporal_consistency.py','-v'],BACKEND)
        run([sys.executable,'check_gp_temporal_sgp4.py'],BACKEND)
        run(['node','--test','tests/gpTemporalClient.test.mjs'],FRONTEND)
        run([sys.executable,'-c',
             "from app.main import app; p=app.openapi()['paths']; b='/api/v1/coordination/real-data/stations/update-consistency'; "
             "assert 'post' in p.get(b+'/capture',{}); assert 'get' in p.get(b+'/report',{}); "
             "assert 'get' in p.get(b+'/benchmark',{}); print('Authenticated GP temporal API routes registered')"], BACKEND)
        npm='npm.cmd' if os.name=='nt' else 'npm'
        if shutil.which(npm) and (FRONTEND/'node_modules').is_dir():
            run([npm,'run','build'],FRONTEND)
        else:print('Frontend build skipped because npm/node_modules unavailable; node tests completed.')
    except Exception:
        for path in changed:
            atomic(path,previous[path]);print('ROLLED BACK:',path)
        raise
    print('\nSUCCESS: Temporal GP consistency installed. All installer checks passed.')
    print('Refresh http://localhost:5173 with FastAPI running.')
    print('No screening, collision probability, maneuver or coordination source files modified.')


if __name__=='__main__':main()
