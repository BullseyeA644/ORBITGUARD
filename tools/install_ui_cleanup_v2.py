"""Safely collapse legacy two-method benchmark controls in current GP temporal panel."""
from pathlib import Path
import re, shutil, subprocess, datetime, sys

root = Path(__file__).resolve().parent.parent
frontend = root / 'frontend'
src = frontend / 'src'
panel_path = src / 'GpTemporalPanel.jsx'
css_path = src / 'GpTemporalPanel.css'
if not panel_path.is_file() or not css_path.is_file():
    sys.exit('STOP: Required frontend component missing. No changes made.')
panel = panel_path.read_text(encoding='utf-8')
css = css_path.read_text(encoding='utf-8')
if 'ogtm-legacy-benchmark' in panel:
    print('Already installed. No changes needed.')
    sys.exit(0)
# Match only a button with a direct run('benchmark') callback. The tempered lookahead
# prevents matching across other buttons and accidentally replacing controls.
button = re.compile(r'<button\b(?:(?!</button>).)*?onClick\s*=\s*\{\s*\(\s*\)\s*=>\s*run\(\s*[\'\"]benchmark[\'\"]\s*\)\s*\}(?:(?!</button>).)*?</button>',re.S)
matches = list(button.finditer(panel))
if len(matches) != 1:
    print(f'STOP: Expected exactly one legacy benchmark button; found {len(matches)}. No changes made.')
    print('Please send these lines for a precise update:')
    print('Select-String -Path .\\src\\GpTemporalPanel.jsx -Pattern "benchmark" -Context 2,2')
    sys.exit(1)
original = matches[0].group(0)
new = ("<details className=\"ogtm-legacy-benchmark\">\n"
       "  <summary>Older two-method experiment (optional)</summary>\n"
       "  <p>The main three-method comparison below includes LOF. Open this section for the earlier experiment.</p>\n"
       f"  {original}\n"
       "</details>")
modified_panel = panel[:matches[0].start()] + new + panel[matches[0].end():]
modified_css = css
if '.ogtm-legacy-benchmark' not in css:
    modified_css += ('\n/* Optional legacy experiment, collapsed by default */\n'
                     '.ogtm-legacy-benchmark { width: 100%; border: 1px solid rgba(149,181,205,.25); border-radius: 9px; padding: 10px 12px; }\n'
                     '.ogtm-legacy-benchmark summary { cursor: pointer; font-weight: 600; }\n'
                     '.ogtm-legacy-benchmark p { font-size: .88rem; line-height: 1.5; margin: 10px 0; opacity: .85; }\n'
                     '.ogtm-legacy-benchmark button { margin-top: 4px; }\n')
backup = frontend / '.orbitguard-backups' / ('ui-cleanup-v2_' + datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
backup.mkdir(parents=True, exist_ok=False)
shutil.copy2(panel_path,backup/panel_path.name)
shutil.copy2(css_path,backup/css_path.name)
try:
    panel_path.write_text(modified_panel,encoding='utf-8')
    css_path.write_text(modified_css,encoding='utf-8')
    npm = 'npm.cmd' if sys.platform == 'win32' else 'npm'
    outcome = subprocess.run([npm,'run','build'],cwd=frontend,check=False)
    if outcome.returncode:
        raise RuntimeError(f'Frontend build failed with exit code {outcome.returncode}')
except Exception as ex:
    shutil.copy2(backup/panel_path.name,panel_path)
    shutil.copy2(backup/css_path.name,css_path)
    sys.exit(f'ROLLED BACK: {ex}')
print('PASS: Legacy benchmark button collapsed. The LOF panel and other UI remain unchanged.')
print('Backup:',backup)
