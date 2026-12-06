"""ORBITGUARD covariance research installer. Run with backend venv Python from ORBITGUARD root or backend."""
from __future__ import annotations
import datetime, pathlib, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BACKEND = ROOT / 'backend'
FRONTEND = ROOT / 'frontend'
PAYLOAD = ROOT / 'tools' / 'payload' / 'covariance_v1'
MAIN = BACKEND / 'app' / 'main.py'
RESEARCH = FRONTEND / 'src' / 'ResearchCdmPanel.jsx'
API = BACKEND / 'app' / 'api' / 'cdm_covariance_sensitivity.py'
PANEL = FRONTEND / 'src' / 'CovarianceSensitivityPanel.jsx'
TEST = BACKEND / 'tests' / 'test_covariance_sensitivity_v1.py'
MARK = '# Covariance sensitivity research extension v1'
IMPORT = "import CovarianceSensitivityPanel from './CovarianceSensitivityPanel';"
INSERT = '''      <CovarianceSensitivityPanel
        apiKey={apiKey} cdmKvn={cdmKvn} radius={radius}
        radiusSource={radiusSource} independent={independent}
      />
'''

def run(command, workdir):
    print('RUN:', ' '.join(map(str, command)), flush=True)
    subprocess.run(command, cwd=workdir, check=True)

def main():
    for path in (MAIN, RESEARCH, PAYLOAD/'cdm_covariance_sensitivity.py', PAYLOAD/'CovarianceSensitivityPanel.jsx', PAYLOAD/'test_covariance_sensitivity_v1.py'):
        if not path.is_file(): raise RuntimeError(f'Missing required file: {path}')
    main_txt=MAIN.read_text(encoding='utf-8')
    jsx=RESEARCH.read_text(encoding='utf-8')
    if 'from app.api.cdm_research import router as cdm_research_router' not in main_txt:
        raise RuntimeError('Backend research route signature missing. Refusing to patch.')
    if "import { useEffect, useRef, useState } from 'react';" not in jsx or '{result && (' not in jsx:
        raise RuntimeError('Frontend research panel signature missing. Refusing to patch.')
    if MARK in main_txt or IMPORT in jsx:
        raise RuntimeError('Covariance update appears already installed. Refusing to install twice.')
    name='covariance-v1_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup=FRONTEND/'.orbitguard-backups'/name
    files=[MAIN,RESEARCH,API,PANEL,TEST]
    existing={f: f.exists() for f in files}
    backup.mkdir(parents=True, exist_ok=False)
    for f in files:
        if f.exists():
            dest=backup/f.relative_to(ROOT)
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(f,dest)
    try:
        shutil.copy2(PAYLOAD/'cdm_covariance_sensitivity.py',API)
        shutil.copy2(PAYLOAD/'CovarianceSensitivityPanel.jsx',PANEL)
        shutil.copy2(PAYLOAD/'test_covariance_sensitivity_v1.py',TEST)
        MAIN.write_text(main_txt.rstrip()+'\n\n'+MARK+'\nfrom app.api.cdm_covariance_sensitivity import router as covariance_sensitivity_router\napp.include_router(covariance_sensitivity_router)\n',encoding='utf-8')
        jsx=jsx.replace("import { useEffect, useRef, useState } from 'react';", "import { useEffect, useRef, useState } from 'react';\n"+IMPORT, 1)
        jsx=jsx.replace('      {result && (', INSERT+'      {result && (',1)
        RESEARCH.write_text(jsx,encoding='utf-8')
        run([sys.executable,'-m','pytest','-q','tests'],BACKEND)
        npm='npm.cmd' if sys.platform=='win32' else 'npm'
        run([npm,'run','build'],FRONTEND)
    except BaseException:
        for f in files:
            if existing[f]: shutil.copy2(backup/f.relative_to(ROOT),f)
            elif f.exists(): f.unlink()
        print('FAILED: Previous files restored. Backup:',backup)
        raise
    print('PASS: Covariance sensitivity installed. Backup:',backup)
    print('Restart backend with --reload and refresh frontend. Open Research collision probability.')

if __name__=='__main__':
    try: main()
    except Exception as e:
        print('ERROR:',e)
        sys.exit(1)
