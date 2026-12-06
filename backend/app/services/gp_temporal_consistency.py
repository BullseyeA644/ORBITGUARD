"""OrbitGuard temporal GP consistency monitor (research-only, no maneuver authority).

Compares independent *epochs* of SGP4 mean-element solutions for the SAME NORAD
object at a common epoch, in TEME. Does not compare current different satellites.
The update-residual is a consistency signal, not absolute orbit truth or a burn.
Provider snapshot provenance is checked against OrbitGuard's existing GP cache.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Callable
import json
import math
from contextlib import closing
import os
import sqlite3

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler

from app.services.real_gp_catalog import SOURCE_ID, MAX_RESPONSE_BYTES, cache_directory, get_station_catalog, parse_time

SCHEMA = 'orbitguard_gp_temporal_consistency_v1'
MIN_TRAINING_TRANSITIONS = 24  # per satellite, excluding the scored update
MAX_GAP_HOURS = 72.0
MAX_OBJECTS = 2000
MAX_HISTORY_PER_OBJECT = 1000
FEATURES = ('radial', 'along_track', 'cross_track', 'velocity', 'gap')
ORBIT_KEYS = ('NORAD_CAT_ID', 'EPOCH', 'MEAN_MOTION', 'ECCENTRICITY',
              'INCLINATION', 'RA_OF_ASC_NODE', 'ARG_OF_PERICENTER',
              'MEAN_ANOMALY', 'BSTAR', 'MEAN_MOTION_DOT', 'MEAN_MOTION_DDOT')


class TemporalDataError(ValueError):
    pass


def _utc(value):
    dt = parse_time(value) if isinstance(value, str) else value
    if dt is None or dt.tzinfo is None:
        raise TemporalDataError('Missing timezone-aware GP epoch')
    return dt.astimezone(timezone.utc)


def _iso(dt):
    return _utc(dt).isoformat()


def _valid_record(item):
    if not isinstance(item, dict):
        raise TemporalDataError('GP record must be an object')
    try:
        n = int(item['NORAD_CAT_ID'])
        if not 1 <= n < 1_000_000_000:
            raise ValueError('NORAD range')
        _utc(item['EPOCH'])
        numerical = ('MEAN_MOTION', 'ECCENTRICITY', 'INCLINATION',
                     'RA_OF_ASC_NODE', 'ARG_OF_PERICENTER', 'MEAN_ANOMALY',
                     'BSTAR', 'MEAN_MOTION_DOT', 'MEAN_MOTION_DDOT')
        values = {k: float(item[k]) for k in numerical}
        if not all(math.isfinite(v) for v in values.values()):
            raise ValueError('nonfinite')
        if not 0 < values['MEAN_MOTION'] < 100 or not 0 <= values['ECCENTRICITY'] < 1:
            raise ValueError('mean motion or eccentricity outside range')
        if not 0 <= values['INCLINATION'] <= 180:
            raise ValueError('inclination range')
        return n
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise TemporalDataError('Incomplete or invalid GP/OMM orbital elements') from exc


def _signature(item):
    _valid_record(item)
    fields = {}
    for key in ORBIT_KEYS:
        if key == 'EPOCH':
            fields[key] = _iso(item[key])
        elif key == 'NORAD_CAT_ID':
            fields[key] = int(item[key])
        else:
            fields[key] = format(float(item[key]), '.14g')
    return sha256(json.dumps(fields, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def default_db_path():
    explicit = os.environ.get('ORBITGUARD_GP_TEMPORAL_DB')
    return Path(explicit).resolve() if explicit else cache_directory() / 'gp_temporal_history.sqlite3'


def _connect(path):
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(file), timeout=15)
    db.execute('PRAGMA busy_timeout=15000')
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE IF NOT EXISTS snapshots ('
               'sha256 TEXT PRIMARY KEY, fetched_at_utc TEXT NOT NULL, accepted_count INTEGER NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS element_solutions ('
               'norad_id INTEGER NOT NULL, epoch_utc TEXT NOT NULL, signature TEXT NOT NULL UNIQUE, '
               'source_sha256 TEXT NOT NULL, payload TEXT NOT NULL, '
               'FOREIGN KEY(source_sha256) REFERENCES snapshots(sha256))')
    db.execute('CREATE INDEX IF NOT EXISTS epoch_by_object '
               'ON element_solutions(norad_id, epoch_utc)')
    return db


def capture_records(records: list[dict], *, source_sha256: str, fetched_at_utc: str,
                    db_path=None) -> dict:
    """Append deduplicated element solutions; never modify the existing GP cache."""
    if not isinstance(source_sha256, str) or len(source_sha256) != 64 or any(c not in '0123456789abcdef' for c in source_sha256):
        raise TemporalDataError('Invalid source SHA-256')
    if not isinstance(records, list) or not 0 < len(records) <= MAX_OBJECTS:
        raise TemporalDataError('Invalid snapshot size')
    fetched = _iso(fetched_at_utc)
    accepted = []
    for r in records:
        try:
            n = _valid_record(r)
            signature = _signature(r)
        except TemporalDataError:
            continue
        accepted.append((n, _iso(r['EPOCH']), signature, source_sha256,
                         json.dumps(r, separators=(',', ':'), ensure_ascii=True)))
    if not accepted:
        raise TemporalDataError('No complete GP solutions in snapshot')
    with closing(_connect(db_path or default_db_path())) as db, db:
        already = db.execute('SELECT 1 FROM snapshots WHERE sha256=?', (source_sha256,)).fetchone()
        if already:
            return {'snapshot_already_recorded': True, 'new_element_solutions': 0,
                    'accepted_records': len(accepted), 'snapshot_sha256': source_sha256}
        # Limit growth per object without dropping old data, so time history is auditable.
        counts = dict(db.execute('SELECT norad_id, COUNT(*) FROM element_solutions GROUP BY norad_id'))
        db.execute('INSERT INTO snapshots VALUES (?,?,?)', (source_sha256, fetched, len(accepted)))
        new_count = 0
        for n, epoch, signature, source, payload in accepted:
            if counts.get(n, 0) >= MAX_HISTORY_PER_OBJECT:
                continue
            cur = db.execute('INSERT OR IGNORE INTO element_solutions VALUES (?,?,?,?,?)',
                             (n, epoch, signature, source, payload))
            if cur.rowcount:
                new_count += 1
                counts[n] = counts.get(n, 0) + 1
    return {'snapshot_already_recorded': False, 'new_element_solutions': new_count,
            'accepted_records': len(accepted), 'snapshot_sha256': source_sha256}


def capture_cached_station_snapshot(*, db_path=None):
    """Reuse the existing 2-hour provider cache, verify the ORIGINAL response digest."""
    catalog = get_station_catalog()
    folder = cache_directory()
    snap = json.loads((folder / 'celestrak_gp_stations_snapshot.json').read_text(encoding='utf-8'))
    raw = (folder / 'celestrak_gp_stations_original_response.json').read_bytes()
    if len(raw) > MAX_RESPONSE_BYTES or sha256(raw).hexdigest() != snap.get('response_sha256'):
        raise TemporalDataError('GP snapshot provenance mismatch')
    if snap.get('source_id') != SOURCE_ID or snap.get('response_sha256') != catalog.get('response_sha256'):
        raise TemporalDataError('GP snapshot does not match selected catalogue')
    # Do not allow a modified cache's records to masquerade as original provider bytes.
    records = json.loads(raw)
    status = capture_records(records, source_sha256=snap['response_sha256'],
                             fetched_at_utc=snap['fetched_at_utc'], db_path=db_path)
    status.update({'provider': 'CelesTrak GP STATIONS', 'cache_status': catalog['cache_status'],
                   'element_epoch_is_observation_time': False})
    return status


def history_by_satellite(db_path=None):
    dbfile = Path(db_path or default_db_path())
    if not dbfile.exists():
        return {}, 0
    with closing(_connect(dbfile)) as db:
        count = db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0]
        rows = db.execute('SELECT norad_id, epoch_utc, payload FROM element_solutions '
                          'ORDER BY norad_id, epoch_utc, signature').fetchall()
    history = defaultdict(list)
    # Multiple solutions with identical epoch are ambiguous. Do not treat these
    # as time-separated updates or silently choose a winner.
    duplicates = set()
    for norad, epoch, payload in rows:
        key = (norad, epoch)
        if key in duplicates:
            continue
        history[norad].append((epoch, json.loads(payload)))
        duplicates.add(key)
    return dict(history), int(count)


def _sgp4_state(item: dict, when: datetime):
    """SGP4 TEME state in km, km/s at exactly the supplied UTC epoch."""
    from sgp4 import omm
    from sgp4.api import Satrec, jday
    sat = Satrec()
    omm.initialize(sat, item)
    t = when.astimezone(timezone.utc)
    jd, fr = jday(t.year, t.month, t.day, t.hour, t.minute,
                  t.second + t.microsecond / 1e6)
    error, position, velocity = sat.sgp4(jd, fr)
    if error:
        raise TemporalDataError(f'SGP4 propagation failed (code {error})')
    p = np.asarray(position, dtype=float)
    v = np.asarray(velocity, dtype=float)
    if p.shape != (3,) or v.shape != (3,) or not (np.all(np.isfinite(p)) and np.all(np.isfinite(v))):
        raise TemporalDataError('SGP4 returned an invalid TEME state')
    return p, v


def transition(old: dict, new: dict, *, propagator: Callable = _sgp4_state):
    """Compare successive orbital fits at the NEWER element epoch, never fetch time."""
    a, b = _valid_record(old), _valid_record(new)
    if a != b:
        raise TemporalDataError('Cannot compare different NORAD objects')
    before, after = _utc(old['EPOCH']), _utc(new['EPOCH'])
    gap = (after - before).total_seconds() / 3600.0
    if not (0 < gap <= MAX_GAP_HOURS):
        raise TemporalDataError('Nonsequential or too widely separated GP epochs')
    pa, va = propagator(old, after)
    pb, vb = propagator(new, after)
    pa, va, pb, vb = map(lambda x: np.asarray(x, dtype=float), (pa, va, pb, vb))
    if any(x.shape != (3,) or not np.all(np.isfinite(x)) for x in (pa, va, pb, vb)):
        raise TemporalDataError('Nonfinite SGP4 state')
    if float(np.linalg.norm(pb)) < 1.0:
        raise TemporalDataError('Degenerate orbital position')
    r = pb / np.linalg.norm(pb)
    h = np.cross(pb, vb)
    hn = float(np.linalg.norm(h))
    if hn <= 1e-10:
        raise TemporalDataError('Degenerate RTN axes')
    n = h / hn
    t = np.cross(n, r)
    residual = (pb - pa) * 1000.0
    dv = float(np.linalg.norm(vb - va) * 1000.0)
    components = np.array([np.dot(residual, r), np.dot(residual, t), np.dot(residual, n)])
    if not np.all(np.isfinite(components)):
        raise TemporalDataError('Nonfinite residual')
    features = np.log1p([abs(components[0]) / 100, abs(components[1]) / 100,
                         abs(components[2]) / 100, dv / 0.1, gap])
    return {'norad_id': a, 'previous_epoch_utc': _iso(before), 'new_epoch_utc': _iso(after),
            'epoch_gap_hours': round(gap, 3), 'frame': 'TEME',
            'radial_residual_m': float(components[0]),
            'along_track_residual_m': float(components[1]),
            'cross_track_residual_m': float(components[2]),
            'velocity_residual_m_s': dv, 'features': [float(x) for x in features],
            'residual_is_orbit_accuracy': False}


def fit_detectors(training):
    """Fit two review policies on the same historical transitions."""
    X = np.asarray(training, dtype=float)
    if X.ndim != 2 or X.shape[0] < MIN_TRAINING_TRANSITIONS or X.shape[1] != len(FEATURES) or not np.all(np.isfinite(X)):
        raise TemporalDataError('Insufficient or invalid temporal training history')
    med = np.median(X, axis=0)
    spread = np.maximum(1.4826 * np.median(np.abs(X - med), axis=0), 0.25)
    rule_scores = np.max(np.abs((X - med) / spread), axis=1)
    rule_threshold = max(float(np.quantile(rule_scores, 0.95)), 2.5)
    scaler = RobustScaler().fit(X)
    fitted = IsolationForest(n_estimators=160, max_samples=min(128, len(X)),
                             random_state=23, contamination='auto', n_jobs=1).fit(
                                 np.clip(scaler.transform(X), -100, 100))
    ml_scores = -fitted.score_samples(np.clip(scaler.transform(X), -100, 100))
    return (med, spread, rule_threshold, scaler, fitted, float(np.quantile(ml_scores, 0.95)), len(X))


def score_detectors(fitted, query):
    med, spread, rule_threshold, scaler, model, ml_threshold, n = fitted
    q = np.asarray(query, dtype=float)
    if q.shape != (len(FEATURES),) or not np.all(np.isfinite(q)):
        raise TemporalDataError('Invalid temporal features')
    rule_value = float(np.max(np.abs((q - med) / spread)))
    ml_value = float(-model.score_samples(np.clip(scaler.transform(q[None, :]), -100, 100))[0])
    return {'rule_review': rule_value > rule_threshold, 'ml_review': ml_value > ml_threshold,
            'rule_score': round(rule_value, 5), 'rule_threshold': round(rule_threshold, 5),
            'ml_score': round(ml_value, 5), 'ml_threshold': round(ml_threshold, 5),
            'training_transitions': n,
            'threshold_policy': 'empirical_95th_percentile_training_scores',
            'model_status': 'exploratory_temporal_novelty'}


def evaluate_ml_and_rules(training, query):
    return score_detectors(fit_detectors(training), query)


def analyze_history(*, db_path=None, propagator: Callable = _sgp4_state):
    groups, snapshots = history_by_satellite(db_path)
    results = []
    discarded = 0
    valid_updates = 0
    for norad, items in sorted(groups.items()):
        transitions = []
        for (_, a), (_, b) in zip(items[:-1], items[1:]):
            try:
                transitions.append(transition(a, b, propagator=propagator))
            except (TemporalDataError, ValueError, OverflowError):
                discarded += 1
        valid_updates += len(transitions)
        if not transitions:
            continue
        latest = transitions[-1]
        ntrain = len(transitions) - 1
        result = {k: v for k, v in latest.items() if k != 'features'}
        result.update({'unique_solution_epochs': len(items), 'historical_transitions': ntrain,
                       'rule_review': None, 'ml_review': None,
                       'status': 'collecting_temporal_history'})
        if ntrain >= MIN_TRAINING_TRANSITIONS:
            metrics = evaluate_ml_and_rules([x['features'] for x in transitions[:-1]], latest['features'])
            result.update(metrics)
            result['status'] = 'exploratory_scored'
        results.append(result)
    return {'schema_version': SCHEMA, 'mode': 'single_source_gp_update_consistency',
            'provider': 'CelesTrak', 'source_independence_verified': False,
            'snapshot_count': snapshots, 'satellite_count_with_history': len(groups),
            'valid_temporal_transitions': valid_updates, 'discarded_epoch_pairs': discarded,
            'min_prior_transitions_for_ml': MIN_TRAINING_TRANSITIONS,
            'scored_satellites': sum(r['status'] == 'exploratory_scored' for r in results),
            'records': sorted(results, key=lambda r: (r['ml_review'] is True or r['rule_review'] is True,
                                                    abs(r['along_track_residual_m'])), reverse=True),
            'notes': [
                'Each comparison uses two different GP element epochs for the SAME satellite.',
                'Solutions are propagated with SGP4 to the newer epoch in TEME before comparing.',
                'No real anomaly labels exist; Isolation Forest and robust thresholds are exploratory.',
                'A valid GP revision discontinuity may represent a maneuver, routine refit or ingestion issue.',
                'Neither anomalies nor model scores authorize maneuvers or revise conjunction Pc.'
            ], 'operational_clearance': False, 'automatic_maneuver_recommendation': False}


def synthetic_benchmark(seed=21):
    """Controlled feature-level validation only, not accuracy on real orbital data."""
    rng = np.random.default_rng(seed)
    # Correlated normal update patterns mimic covarying radial / along-track errors.
    a = rng.normal(size=(350, 5))
    a[:, 1] = 0.85 * a[:, 0] + 0.3 * a[:, 1]
    a[:, 2] *= 0.5
    a[:, 4] *= 0.3
    a = np.log1p(np.exp(np.clip(a, -20, 20)))  # positive log-residual-like inputs
    train, normal = a[:250], a[250:]
    injected = normal.copy()
    # A mixed perturbation; labels reflect the injection, not confirmed orbit errors.
    injected[:, 0] += 0.8
    injected[:, 1] -= 0.65
    injected[:, 3] += 0.5
    rows = np.vstack((normal, injected))
    fitted = fit_detectors(train)
    predicted = [score_detectors(fitted, x) for x in rows]
    labels = np.array([0] * len(normal) + [1] * len(injected))
    metrics = {}
    for field in ('rule_review', 'ml_review'):
        flagged = np.array([r[field] for r in predicted], dtype=bool)
        tp = int(np.count_nonzero(flagged & (labels == 1)))
        fp = int(np.count_nonzero(flagged & (labels == 0)))
        metrics[field] = {'injected_detected': tp, 'injected_total': int((labels == 1).sum()),
                          'normal_false_alerts': fp, 'normal_total': int((labels == 0).sum()),
                          'recall': round(tp / max(int((labels == 1).sum()), 1), 3),
                          'false_alert_rate': round(fp / max(int((labels == 0).sum()), 1), 3)}
    return {'schema_version': SCHEMA, 'benchmark': 'controlled_feature_perturbation_only',
            'same_training_and_test_examples_for_both_methods': True,
            'real_data_validation': False, 'ml_proven_better': False,
            'rules': metrics['rule_review'], 'isolation_forest': metrics['ml_review'],
            'injections': 'Correlated multivariate changes in synthetic log-residual features',
            'notes': 'Do not cite as real-world accuracy or evidence of satellite malfunction.'}
