"""Conservative OrbitGuard React integration; backup, idempotence, exact anchor."""
from pathlib import Path
from datetime import datetime
import shutil
import sys

root = Path(__file__).resolve().parents[1]
app = root / 'frontend' / 'src' / 'App.jsx'
component = root / 'frontend' / 'src' / 'AutomaticManeuverPanel.jsx'
if not app.exists() or not component.exists():
    sys.exit('Missing frontend/src/App.jsx or AutomaticManeuverPanel.jsx. No changes made.')
source = app.read_text(encoding='utf-8-sig')
if 'import AutomaticManeuverPanel from' in source:
    print('Already integrated. No changes made.')
    sys.exit(0)
required = ['<ManeuverPlanner', '<OrbitViewer', 'selectedEventId', 'activeKeys[selected]', 'event?.version']
missing = [x for x in required if x not in source]
if missing:
    sys.exit('Current App.jsx has a different structure: ' + ', '.join(missing) + '. No changes made.')
anchor = '            <OrbitViewer'
if source.count(anchor) != 1:
    sys.exit('Expected exactly one OrbitViewer panel anchor. No changes made.')
import_anchor = "import ManeuverPlanner from './ManeuverPlanner';"
if source.count(import_anchor) != 1:
    sys.exit('Expected exactly one ManeuverPlanner import. No changes made.')
source = source.replace(import_anchor, import_anchor + "\nimport AutomaticManeuverPanel from './AutomaticManeuverPanel';", 1)
insertion = '''            <AutomaticManeuverPanel
              key={`auto:${selected}:${selectedEventId}:${event?.version}`}
              eventId={selectedEventId}
              eventVersion={event?.version}
              operatorId={selected}
              apiKey={activeKeys[selected]}
            />
'''
source = source.replace(anchor, insertion + anchor, 1)
backup = app.with_name('App.jsx.optimizer_react_backup_' + datetime.now().strftime('%Y%m%d%H%M%S'))
shutil.copy2(app, backup)
app.write_text(source, encoding='utf-8')
print('Installed read-only AutomaticManeuverPanel into App.jsx')
print('Backup:', backup)
print('Next: cd frontend; npm run build')
