"""Step 45: a reproducible ML *shortlisting* model for hypothetical maneuvers.

Training labels use a fast, straight-line relative-motion simulator with one
impulsive velocity change. Those labels are NOT numerical two-body truth.
After inference, every reported candidate is re-evaluated by the existing
GCRS numerical two-body piecewise solver, including a counterpart's saved plan.
This is not collision probability, maneuver authority, or an operational model.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from math import isfinite

import numpy as np

DIRECTIONS = ('prograde', 'retrograde', 'radial_out', 'radial_in', 'normal_plus', 'normal_minus')
MAGNITUDES_M_S = (0.10, 0.25, 0.50, 1.0)
LEAD_MINUTES = (2, 4, 6)
TARGET_TCA_SECONDS = 600.0
AFTER_TCA_SECONDS = 300.0
TRAIN_SEED = 45126


def _unit(x):
    x = np.asarray(x, dtype=float)
    return x / np.maximum(1e-12, np.linalg.norm(x, axis=-1, keepdims=True))


def _features(r, v, signed_burn, lead):
    """Data in local R/T/N coordinates, in metres and metres/second."""
    r, v, dv = np.broadcast_arrays(np.asarray(r, float), np.asarray(v, float), np.asarray(signed_burn, float))
    lead = np.broadcast_to(np.asarray(lead, float), r.shape[:-1])
    shifted = r + dv * lead[..., None]
    vunit = _unit(v)
    return np.column_stack([
        r.reshape(-1, 3), v.reshape(-1, 3), dv.reshape(-1, 3),
        lead.reshape(-1),
        np.linalg.norm(r, axis=-1).reshape(-1),
        np.linalg.norm(v, axis=-1).reshape(-1),
        np.linalg.norm(shifted, axis=-1).reshape(-1),
        np.sum(r * dv, axis=-1).reshape(-1),
        np.sum(dv * vunit, axis=-1).reshape(-1),
    ])


def _linear_teacher(r, v, signed_burn, lead):
    """Shortest point-object distance in a 15-minute linear relative scenario.

    Keep the preburn section unchanged, then apply ONE relative velocity impulse.
    This is a training proxy, not the ORBITGUARD GCRS physics verification.
    """
    r, v, dv = np.broadcast_arrays(np.asarray(r, float), np.asarray(v, float), np.asarray(signed_burn, float))
    lead = np.broadcast_to(np.asarray(lead, float), r.shape[:-1])
    burn_start = TARGET_TCA_SECONDS - lead
    start_r = r - v * TARGET_TCA_SECONDS
    speed2 = np.maximum(1e-18, np.sum(v * v, axis=-1))
    before_t = np.clip(-np.sum(start_r * v, axis=-1) / speed2, 0., burn_start)
    before = np.linalg.norm(start_r + v * before_t[..., None], axis=-1)
    burn_r = r - v * lead[..., None]
    post_v = v + dv
    post_speed2 = np.maximum(1e-18, np.sum(post_v * post_v, axis=-1))
    after_t = np.clip(-np.sum(burn_r * post_v, axis=-1) / post_speed2,
                      0., lead + AFTER_TCA_SECONDS)
    after = np.linalg.norm(burn_r + post_v * after_t[..., None], axis=-1)
    return np.minimum(before, after)


def _training_examples(seed=TRAIN_SEED, encounter_count=240, burns_per_encounter=24):
    rng = np.random.default_rng(seed)
    n = encounter_count
    unit_v = _unit(rng.normal(size=(n, 3)))
    speed = np.where(rng.random(n) < 0.5, rng.uniform(6, 25, n),
                     rng.uniform(350, 3100, n))
    v = unit_v * speed[:, None]
    raw = rng.normal(size=(n, 3))
    r_perp = _unit(raw - np.sum(raw * unit_v, axis=1)[:, None] * unit_v)
    misses = np.exp(rng.uniform(np.log(5.0), np.log(250.0), n))
    r = r_perp * misses[:, None]
    group = np.repeat(np.arange(n), burns_per_encounter)
    r, v = r[group], v[group]
    axes = rng.integers(0, 3, len(group))
    signs = rng.choice([-1., 1.], len(group))
    sizes = np.exp(rng.uniform(np.log(0.04), np.log(1.5), len(group)))
    dv = np.eye(3)[axes] * (signs * sizes)[:, None]
    lead = rng.uniform(110, 460, len(group))
    return _features(r, v, dv, lead), np.log1p(_linear_teacher(r, v, dv, lead)), group


@lru_cache(maxsize=1)
def trained_model():
    """Train once on demand. Hold out entire encounter geometries, not rows."""
    try:
        from sklearn.ensemble import ExtraTreesRegressor
        from sklearn.metrics import mean_absolute_error, r2_score
    except ImportError as exc:
        raise RuntimeError('Install scikit-learn in the backend venv: python -m pip install scikit-learn') from exc
    x, y, groups = _training_examples()
    train = groups % 5 != 0
    model = ExtraTreesRegressor(n_estimators=80, min_samples_leaf=2,
                                max_features=1.0, n_jobs=1,
                                random_state=TRAIN_SEED)
    model.fit(x[train], y[train])
    predicted = model.predict(x[~train])
    actual_m = np.expm1(y[~train])
    predicted_m = np.expm1(predicted)
    metrics = {
        'algorithm': 'ExtraTreesRegressor', 'random_seed': TRAIN_SEED,
        'training_examples': int(train.sum()),
        'heldout_examples': int((~train).sum()),
        'train_encounters': int(len(set(groups[train]))),
        'test_encounters': int(len(set(groups[~train]))),
        'heldout_mae_m': round(float(mean_absolute_error(actual_m, predicted_m)), 3),
        'heldout_r2_log_distance': round(float(r2_score(y[~train], predicted)), 4),
        'teacher': 'synthetic_straight_line_impulse_model',
    }
    return model, metrics


def predict_miss_distances(r_rtn_m, v_rtn_m_s, relative_burn_rtn_m_s, lead_seconds):
    model, _ = trained_model()
    x = _features(r_rtn_m, v_rtn_m_s, relative_burn_rtn_m_s, lead_seconds)
    values = np.expm1(model.predict(x))
    return np.maximum(0., values)


def _axes_for(solution, burn_time):
    from app.services.numerical_propagator import propagate_state_vector
    state = propagate_state_vector(solution, burn_time)
    r = np.array([state['position_km'][k] for k in ('x','y','z')], dtype=float)
    v = np.array([state['velocity_km_s'][k] for k in ('vx','vy','vz')], dtype=float)
    prograde = _unit(v)
    radial = _unit(r)
    normal = _unit(np.cross(r, v))
    return {
        'prograde': prograde, 'retrograde': -prograde,
        'radial_out': radial, 'radial_in': -radial,
        'normal_plus': normal, 'normal_minus': -normal,
    }


def _rtn_basis(orbit, tca):
    from app.services.numerical_propagator import propagate_state_vector
    state = propagate_state_vector(orbit, tca)
    r = np.array([state['position_km'][k] for k in ('x','y','z')], float)
    v = np.array([state['velocity_km_s'][k] for k in ('vx','vy','vz')], float)
    radial = _unit(r)
    normal = _unit(np.cross(r,v))
    tangential = _unit(np.cross(normal, radial))
    return np.stack([radial, tangential, normal]), r, v


def _state_at(solution, time):
    from app.services.numerical_propagator import propagate_state_vector
    state = propagate_state_vector(solution, time)
    p = np.array([state['position_km'][k] for k in ('x','y','z')], float)
    v = np.array([state['velocity_km_s'][k] for k in ('vx','vy','vz')], float)
    return p, v


def rank_candidates(*, primary, pair_states, active, owner_id, now=None, verifier=None):
    """Return ML-ranked, physics-verified PRIMARY encounter previews.

    No intent is written. No secondary screening, covariance, or Pc is implied.
    """
    from app.services.fixed_window_evaluation import evaluate_piecewise_encounter
    verify = verifier or evaluate_piecewise_encounter
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('now must be timezone aware')
    a, b = pair_states
    if owner_id not in (a.norad_id, b.norad_id):
        raise ValueError('Operator does not own an event satellite')
    start = datetime.fromisoformat(primary['evaluation_start_utc'])
    end = datetime.fromisoformat(primary['evaluation_end_utc'])
    baseline = primary['cases'][0]['closest_approach']
    baseline_m = float(baseline['miss_distance_km']) * 1000.
    result = {
        'ml_model': 'ExtraTreesRegressor',
        'training': trained_model()[1],
        'event_id': primary['event_id'], 'event_version': primary['event_version'],
        'owned_norad_id': owner_id, 'pair_norad_ids': [a.norad_id, b.norad_id],
        'baseline_miss_distance_m': round(baseline_m, 3),
        'screening_threshold_m': 100.,
        'candidate_count': 0, 'physics_verified_count': 0,
        'candidates': [], 'status': 'no_candidates',
        'notes': [
            'ML learns from synthetic linear-relative-motion maneuver examples, not real flight records.',
            'Shortlisted candidates are separately verified with existing numerical two-body physics.',
            'This checks the primary pair only. Run secondary screening before any maneuver decision.',
            'No intent submission, autonomous spacecraft control, collision probability or operational clearance.',
        ],
    }
    if baseline_m > 100.:
        result['status'] = 'not_flagged'
        result['reason'] = 'No candidate needed: original encounter exceeds the 100 m demo threshold.'
        return result
    if baseline.get('tca_at_window_boundary'):
        result['status'] = 'incomplete_window'
        result['reason'] = 'Baseline TCA is at the window edge. Widen the encounter window before ranking.'
        return result
    tca = datetime.fromisoformat(baseline['tca_utc'])
    if tca <= now:
        result['status'] = 'expired_event'
        result['reason'] = 'Encounter is in the past. Launch a new presentation preset.'
        return result

    owned = a if owner_id == a.norad_id else b
    counterpart = b if owner_id == a.norad_id else a
    counterpart_plan = active.get(counterpart.norad_id)
    if counterpart_plan and not start <= counterpart_plan['planned_at_utc'] < end:
        result['status'] = 'counterpart_plan_outside_window'
        result['reason'] = 'Other operator burn is outside the event window.'
        return result
    basis, pa, va = _rtn_basis(a, tca)
    pb, vb = _state_at(b, tca)
    relative_r = basis @ ((pb - pa) * 1000.)
    relative_v = basis @ ((vb - va) * 1000.)
    sign = -1. if owner_id == a.norad_id else 1.
    generated = []
    for lead_minutes in LEAD_MINUTES:
        burn_at = tca - timedelta(minutes=lead_minutes)
        if burn_at <= now + timedelta(seconds=15) or burn_at < start + timedelta(seconds=10) or burn_at >= end:
            continue
        axes = _axes_for(owned, burn_at)
        for direction in DIRECTIONS:
            for magnitude in MAGNITUDES_M_S:
                relative_dv = sign * magnitude * (basis @ axes[direction])
                estimate = float(predict_miss_distances(relative_r, relative_v, relative_dv,
                                                        (tca - burn_at).total_seconds())[0])
                generated.append({
                    'direction': direction, 'delta_v_m_s': magnitude,
                    'planned_at_utc': burn_at.isoformat(),
                    'ml_predicted_miss_distance_m': round(estimate, 3),
                    'relative_ml_score': estimate - magnitude * 20.0,
                })
    result['candidate_count'] = len(generated)
    if not generated:
        result['status'] = 'no_valid_future_burns'
        result['reason'] = 'No proposed burn is both future-dated and inside the event window.'
        return result
    generated.sort(key=lambda item: item['relative_ml_score'], reverse=True)
    shortlist = generated[:12]
    # Preserve any counterpart maneuver for verification and for the comparison baseline.
    reference_a = counterpart_plan if owner_id == b.norad_id else None
    reference_b = counterpart_plan if owner_id == a.norad_id else None
    context = verify(a, b, reference_a, reference_b, start, end)
    context_m = float(context['miss_distance_km']) * 1000.
    result['context_baseline_miss_distance_m'] = round(context_m, 3)
    result['includes_counterpart_intent'] = counterpart_plan is not None
    verified = []
    for item in shortlist:
        plan = {
            'intent_id': 'ml-preview-not-submitted',
            'operator_id': 'candidate_owner', 'norad_id': owner_id,
            'planned_at_utc': datetime.fromisoformat(item['planned_at_utc']),
            'direction': item['direction'], 'delta_v_m_s': item['delta_v_m_s'],
        }
        plan_a = plan if owner_id == a.norad_id else counterpart_plan
        plan_b = plan if owner_id == b.norad_id else counterpart_plan
        closest = verify(a, b, plan_a, plan_b, start, end)
        distance_m = float(closest['miss_distance_km']) * 1000.
        if not isfinite(distance_m):
            continue
        item = {k: v for k, v in item.items() if k != 'relative_ml_score'}
        item.update({
            'verified_miss_distance_m': round(distance_m, 3),
            'gain_vs_current_plans_m': round(distance_m - context_m, 3),
            'tca_utc': closest['tca_utc'],
            'tca_at_window_boundary': bool(closest['tca_at_window_boundary']),
            'tca_at_burn_boundary': bool(closest.get('tca_at_burn_boundary')),
            'crosses_demo_threshold': distance_m <= 100.,
            'primary_physics_verified': True,
            'secondary_checked': False,
        })
        if distance_m > context_m and not (item['tca_at_window_boundary'] or item['tca_at_burn_boundary']):
            verified.append(item)
    result['physics_verified_count'] = len(shortlist)
    verified.sort(key=lambda x: (-x['verified_miss_distance_m'], x['delta_v_m_s']))
    result['candidates'] = verified[:4]
    result['status'] = 'shortlist_ready' if verified else 'no_verified_improvement'
    if not verified:
        result['reason'] = 'None of the ML-shortlisted burns improved the primary distance after physics verification.'
    return result
