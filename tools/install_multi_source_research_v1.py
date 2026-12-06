"""Safe, reversible OrbitGuard research extension installation."""
import datetime
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
BACK = ROOT / 'backend'
FRONT = ROOT / 'frontend'
PKG = ROOT / 'tools' / 'multi_source_research_files_v1'
MAIN_MARKER = 'from app.api.multi_source_decision_support import router as multi_source_decision_support_router'
FRONT_MARKER = "import MultiSourceDecisionHelp from './MultiSourceDecisionHelp';"


def install():
    if not (BACK / 'app/main.py').is_file() or not (FRONT / 'src/MultiSourceAssessmentPanel.jsx').is_file():
        raise RuntimeError('Expected ORBITGUARD backend and frontend sources not found')
    source_front = (FRONT / 'src/MultiSourceAssessmentPanel.jsx').read_text(encoding='utf-8')
    if 'export default function MultiSourceAssessmentPanel' not in source_front or '</section>' not in source_front:
        raise RuntimeError('Unknown MultiSourceAssessmentPanel format; no changes made')
    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup = BACK / '.orbitguard-backups' / f'multi-source-research-v1_{timestamp}'
    backup.mkdir(parents=True, exist_ok=True)
    touched = [(BACK / 'app/main.py'), (FRONT / 'src/MultiSourceAssessmentPanel.jsx')]
    added = [BACK / 'app/api/multi_source_decision_support.py', BACK / 'app/services/multi_source_decision_support.py', BACK / 'app/services/orbit_state_consistency.py', BACK / 'tests/test_multi_source_decision_support_v1.py', FRONT / 'src/MultiSourceDecisionHelp.jsx']
    existed = {str(p): p.exists() for p in added}
    for path in touched + [p for p in added if p.exists()]:
        target = backup / ('frontend' if path.is_relative_to(FRONT) else 'backend') / path.relative_to(FRONT if path.is_relative_to(FRONT) else BACK)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    def restore():
        for path in touched + added:
            old = backup / ('frontend' if path.is_relative_to(FRONT) else 'backend') / path.relative_to(FRONT if path.is_relative_to(FRONT) else BACK)
            if old.exists():
                shutil.copy2(old, path)
            elif path in added and not existed[str(path)]:
                path.unlink(missing_ok=True)
    try:
        for path in added:
            kind = 'frontend' if path.is_relative_to(FRONT) else 'backend'
            rel = path.relative_to(FRONT if kind == 'frontend' else BACK)
            src = PKG / kind / rel
            if not src.is_file(): raise RuntimeError(f'Missing package component: {src}')
            path.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(src,path)
        main = touched[0].read_text(encoding='utf-8')
        if MAIN_MARKER not in main:
            main += f'\n# Synthetic multi-source decision-support research v1\n{MAIN_MARKER}\napp.include_router(multi_source_decision_support_router)\n'
            touched[0].write_text(main,encoding='utf-8')
        jsx = touched[1].read_text(encoding='utf-8')
        if FRONT_MARKER not in jsx:
            jsx = FRONT_MARKER + '\n' + jsx
        if '<MultiSourceDecisionHelp' not in jsx:
            idx = jsx.rfind('</section>')
            if idx < 0: raise RuntimeError('Missing JSX insertion point')
            jsx = jsx[:idx] + '      <MultiSourceDecisionHelp eventId={eventId} eventVersion={eventVersion} apiKey={apiKey} />\n    ' + jsx[idx:]
        touched[1].write_text(jsx,encoding='utf-8')
        print('Running focused backend tests...')
        subprocess.run([sys.executable,'-m','pytest','-q','tests/test_multi_source_decision_support_v1.py'],cwd=BACK,check=True)
        print('Running dedicated backend regression tests...')
        subprocess.run([sys.executable,'-m','pytest','-q','tests'],cwd=BACK,check=True)
        print('Building frontend...')
        subprocess.run('npm run build', cwd=FRONT, shell=True, check=True)
    except Exception:
        restore()
        print('Installation failed; changed files restored from backup.')
        raise
    print('PASS: Research-only decision support installed.')
    print('Backup:',backup)
    print('Restart backend if not running with --reload. Refresh frontend page.')
    print('New API: /api/v1/coordination/events/{event_id}/multi-source/decision-support')
    print('Synthetic covariance test: POST /api/v1/coordination/multi-source/research/synthetic-position-consistency')

if __name__ == '__main__':
    install()
