"""Step 40.5D: exact-TCA playback-frame integration check.

Run from ORBITGUARD/backend:
    .\\venv\\Scripts\\python.exe test_exact_tca_step40p5d.py

Uses the real numerical propagation services, no API keys or database writes.
"""
from datetime import datetime, timedelta, timezone

from app.api.orbit_viewer import _make_trajectory
from app.services.synthetic_approach import PRESET_DEFINITIONS

# Use a future-independent test epoch. No event is created or modified.
epoch = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)

for preset in PRESET_DEFINITIONS:
    result = _make_trajectory(
        'TEST-EXACT-TCA', 0, epoch, {}, 'neither', 72,
        preset['scenario_type'], (10001, 10002),
    )
    target = datetime.fromisoformat(result['exact_tca_sample_utc'])
    samples = result['samples']
    exact = [row for row in samples if datetime.fromisoformat(row['utc']) == target]
    assert len(exact) == 1, 'Missing exact TCA frame: ' + preset['id']
    actual_m = exact[0]['separation_m']
    expected_m = preset['target_miss_distance_m']
    assert abs(actual_m - expected_m) < 1.0, (preset['id'], actual_m, expected_m)
    assert len(samples) >= 72
    assert all(samples[i]['utc'] < samples[i+1]['utc'] for i in range(len(samples) - 1))
    print(f'{preset["title"]}: exact TCA frame {actual_m:.3f} m (expected {expected_m:.3f} m)')

print('STEP 40.5D EXACT TCA PLAYBACK SUCCESSFUL!')
