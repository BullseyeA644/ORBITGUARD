"""Offline smoke check using OrbitGuard's existing cached provider GP JSON.

No network, no database writes, and no claimed accuracy validation.
"""
import json
from hashlib import sha256

from app.services.real_gp_catalog import cache_directory
from app.services.gp_temporal_consistency import _sgp4_state, _utc, _valid_record

folder=cache_directory()
raw_path=folder/'celestrak_gp_stations_original_response.json'
snap_path=folder/'celestrak_gp_stations_snapshot.json'
if not (raw_path.is_file() and snap_path.is_file()):
    print('Offline real-OMM SGP4 smoke: skipped (no existing GP cache)')
else:
    raw=raw_path.read_bytes()
    snap=json.loads(snap_path.read_text(encoding='utf-8'))
    if sha256(raw).hexdigest()!=snap.get('response_sha256'):
        raise SystemExit('Offline real-OMM smoke failed: existing provider cache checksum mismatch')
    records=json.loads(raw)
    tested=0
    problems=[]
    for rec in records:
        try:
            _valid_record(rec)
            pos,vel=_sgp4_state(rec,_utc(rec['EPOCH']))
            tested+=1
            if tested>=3:break
        except (ValueError,TypeError,KeyError) as exc:
            problems.append(str(exc))
    if not tested:
        raise SystemExit('Offline real-OMM smoke failed. No valid state propagated. '+str(problems[:2]))
    print(f'Offline real-OMM SGP4 smoke: {tested} CelesTrak cached records propagated at their own epochs in TEME')
    print('No real anomaly labels or orbit-accuracy claims inferred')
