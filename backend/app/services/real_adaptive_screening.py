"""Checkpoint 4: conservative extended-horizon geometric follow-up for real station GP.

Independent add-on: the existing 15-minute endpoint stays unchanged.
This does NOT compute collision probability or certify that unflagged pairs are safe.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json
import math

from app.services.real_gp_catalog import cache_directory, utc_now
from app.services.real_sgp4_screening import (
    RealSgp4ScreeningError, _build_satellite, _state, _distance_km,
    _finite_triplet, screen_real_station_catalog, REVIEW_DISTANCE_M,
    POSSIBLE_ASSOCIATION_MAX_DISTANCE_M, POSSIBLE_ASSOCIATION_MAX_RELATIVE_SPEED_M_S,
)
from app.services.station_associations import load_station_associations, pair_association
from app.services.gp_solution_identity import find_shared_gp_groups
from app.services.screening_alert_summary import classify_and_summarize_pairs

EXTENDED_MINUTES = 60
STEP_SECONDS = 10
# Broad-phase radius is illustrative and specifically NOT a physical assurance.
REFINE_GATE_KM = 200.0
MAX_LOCAL_MINIMA_TO_REFINE = 8
ALLOWED_HORIZONS_MINUTES = (60, 90, 180)


def _valid_states(states):
    return all(_finite_triplet(p) and _finite_triplet(v) for p, v in states)


def _candidate_minimum(sat_a, sat_b, states_a, states_b, times, compute_state):
    """Use 10 s samples; refine up to 8 lowest sampled local minima.

    The 200 km gate improves efficiency and includes fast flybys under the
    demonstration assumptions, but is NOT a verified no-miss guarantee.
    """
    distances = [_distance_km(x[0], y[0]) for x, y in zip(states_a, states_b)]
    sampled_best = min(range(len(distances)), key=lambda i: distances[i])
    best_d = distances[sampled_best]
    best_time = times[sampled_best]
    pa, va = states_a[sampled_best]
    pb, vb = states_b[sampled_best]
    refined = False
    candidates = []
    if min(distances) <= REFINE_GATE_KM:
        local = [i for i in range(1, len(distances) - 1)
                 if distances[i] <= distances[i - 1] and distances[i] <= distances[i + 1]]
        local.sort(key=lambda i: distances[i])
        picks = sorted(set([sampled_best] + local[:MAX_LOCAL_MINIMA_TO_REFINE]))
        segments = set()
        for idx in picks:
            if idx > 0:
                segments.add(idx - 1)
            if idx < len(times) - 1:
                segments.add(idx)
        from scipy.optimize import minimize_scalar
        for i in sorted(segments):
            start = times[i]
            span = (times[i + 1] - start).total_seconds()
            def sq(t):
                instant = start + timedelta(seconds=float(t))
                a_pos, _ = compute_state(sat_a, instant)
                b_pos, _ = compute_state(sat_b, instant)
                return sum((float(x) - float(y)) ** 2 for x, y in zip(a_pos, b_pos))
            try:
                opt = minimize_scalar(sq, bounds=(0., span), method='bounded',
                                      options={'xatol': 0.001, 'maxiter': 80})
                if not opt.success:
                    continue
                instant = start + timedelta(seconds=float(opt.x))
                ra, rv_a = compute_state(sat_a, instant)
                rb, rv_b = compute_state(sat_b, instant)
                d = _distance_km(ra, rb)
                if math.isfinite(d) and d < best_d:
                    best_d, best_time = d, instant
                    pa, va, pb, vb = ra, rv_a, rb, rv_b
                    refined = True
            except (RealSgp4ScreeningError, ValueError, TypeError, ArithmeticError):
                continue
    near_start = abs((best_time - times[0]).total_seconds()) < 0.005
    near_end = abs((best_time - times[-1]).total_seconds()) < 0.005
    return {
        'distance_m': best_d * 1000,
        'at_start': near_start,
        'at_end': near_end,
        'when': best_time.isoformat(),
        'relative_speed_m_s': _distance_km(va, vb) * 1000,
        'refined': refined,
        'distances_km': distances,
        'refinement_gate_applied': min(distances) <= REFINE_GATE_KM,
    }


def screen_real_station_catalog_adaptive(*, now: datetime | None = None,
                                         store_dir: Path | None = None,
                                         catalog=None, fetcher=None,
                                         association_path: Path | None = None,
                                         satellite_factory=None, state_fn=None,
                                         horizon_minutes: int = EXTENDED_MINUTES):
    """Screen a selected bounded horizon in a separate, read-only API response.

    Uses a complete 10-second grid for every accepted object, then selectively
    refines relevant pair minima. It does not claim exhaustive collision search.
    """
    if type(horizon_minutes) is not int or horizon_minutes not in ALLOWED_HORIZONS_MINUTES:
        raise ValueError("horizon_minutes must be one of 60, 90, 180")
    now = now or utc_now()
    if now.tzinfo is None:
        raise ValueError('Screening time must be timezone-aware')
    now = now.astimezone(timezone.utc)
    folder = Path(store_dir) if store_dir is not None else cache_directory()
    baseline = screen_real_station_catalog(
        now=now, store_dir=folder, catalog=catalog, fetcher=fetcher,
        association_path=association_path,
        satellite_factory=satellite_factory, state_fn=state_fn,
    )
    ids = {int(row['norad_id']) for row in baseline['position_states']}
    source_file = folder / 'celestrak_gp_stations_original_response.json'
    try:
        raw = source_file.read_bytes()
        if sha256(raw).hexdigest() != baseline['input_snapshot_sha256']:
            raise RealSgp4ScreeningError('Orbital snapshot changed during extended screening')
        rows = json.loads(raw)
        if not isinstance(rows, list):
            raise RealSgp4ScreeningError('Original GP snapshot is not a list')
    except (OSError, ValueError) as exc:
        raise RealSgp4ScreeningError('Verified GP snapshot unavailable for extended screening') from exc

    raw_by_id = {}
    for row in rows:
        if isinstance(row, dict):
            try:
                norad = int(row['NORAD_CAT_ID'])
            except (KeyError, TypeError, ValueError):
                continue
            if norad in ids and norad not in raw_by_id:
                raw_by_id[norad] = row
    times = [now + timedelta(seconds=i * STEP_SECONDS)
             for i in range(horizon_minutes * 60 // STEP_SECONDS + 1)]
    make_sat = satellite_factory or _build_satellite
    compute_state = state_fn or _state
    trajectories = {}
    skipped = []
    for norad in sorted(ids):
        try:
            sat = make_sat(raw_by_id[norad])
            states = [compute_state(sat, instant) for instant in times]
            if not _valid_states(states):
                raise RealSgp4ScreeningError('Nonfinite propagation state')
            trajectories[norad] = (sat, states)
        except (RealSgp4ScreeningError, ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
            skipped.append({'norad_id': norad, 'reason': str(exc)[:160]})
    snapshot = load_station_associations(now, path=association_path)
    groups_by_id, gp_groups = find_shared_gp_groups({n: raw_by_id[n] for n in trajectories})
    names = {int(row['norad_id']): row['name'] for row in baseline['position_states']}
    results = []
    candidates_refined = 0
    sorted_ids = sorted(trajectories)
    for i, a in enumerate(sorted_ids):
        sat_a, states_a = trajectories[a]
        for b in sorted_ids[i + 1:]:
            sat_b, states_b = trajectories[b]
            minimum = _candidate_minimum(sat_a, sat_b, states_a, states_b, times, compute_state)
            candidates_refined += bool(minimum['refinement_gate_applied'])
            distances_m = [d * 1000 for d in minimum['distances_km']]
            max_rel_speed_m_s = max(_distance_km(u[1], v[1]) * 1000
                                    for u, v in zip(states_a, states_b))
            possible_association = (max(distances_m) <= POSSIBLE_ASSOCIATION_MAX_DISTANCE_M
                                    and max_rel_speed_m_s <= POSSIBLE_ASSOCIATION_MAX_RELATIVE_SPEED_M_S)
            parent_id = pair_association(a, b, snapshot)
            associated = parent_id is not None and possible_association
            discrepancy = parent_id is not None and not possible_association
            shared_gp = a in groups_by_id and groups_by_id[a] == groups_by_id.get(b)
            same_trajectory = max(distances_m) <= 0.001 and max_rel_speed_m_s <= 0.000001
            at_edge = minimum['at_start'] or minimum['at_end']
            if same_trajectory:
                tca_status = 'no_unique_tca_shared_trajectory'
            elif minimum['at_start']:
                tca_status = 'window_start_unresolved'
            elif minimum['at_end']:
                tca_status = 'window_end_unresolved'
            elif minimum['refined']:
                tca_status = 'interior_refined_candidate'
            else:
                tca_status = 'interior_sample_only'
            threshold = minimum['distance_m'] <= REVIEW_DISTANCE_M
            reasons = []
            if threshold and not associated:
                reasons.append('below_illustrative_distance_threshold')
            if at_edge and not same_trajectory and not associated:
                reasons.append('extended_window_boundary_unresolved')
            if possible_association and not associated:
                reasons.append('possible_association_requires_verification')
            if discrepancy:
                reasons.append('association_conflicts_with_propagated_states')
            if shared_gp and not associated:
                reasons.append('shared_gp_solution_not_independent_positions')
            results.append({
                'object_a_norad_id': a, 'object_a_name': names[a],
                'object_b_norad_id': b, 'object_b_name': names[b],
                'minimum_separation_m': round(minimum['distance_m'], 3),
                'relative_speed_m_s': round(minimum['relative_speed_m_s'], 3),
                'closest_sample_or_refined_time_utc': minimum['when'],
                'tca_status': tca_status,
                'window_edge_minimum': at_edge,
                'needs_further_window_extension': at_edge and not same_trajectory and not associated,
                'exact_shared_gp_solution': shared_gp,
                'no_unique_tca': same_trajectory,
                'association_parent_norad_id': parent_id,
                'association_status': ('provider_reported_associated' if associated else
                                       'association_state_mismatch' if discrepancy else
                                       'unverified_possible_shared_orbit' if possible_association else
                                       'independent_or_unknown'),
                'excluded_from_independent_review': associated,
                'review_reasons': reasons,
                'flagged_for_review': (threshold and not associated) or discrepancy,
            })
    alert_counts, data_quality_incidents = classify_and_summarize_pairs(results, groups_by_id)
    results.sort(key=lambda item: item['minimum_separation_m'])
    independent = [x for x in results if not x['excluded_from_independent_review']]
    flags = [x for x in results if x['flagged_for_review']]
    presented = (flags + [x for x in independent if not x['flagged_for_review']][:35]
                 + [x for x in results if x['excluded_from_independent_review']][:15])[:70]
    return {
        'mode': 'real_gp_sgp4_extended_followup',
        'baseline_mode': baseline['mode'],
        'source_id': baseline['source_id'],
        'input_snapshot_sha256': baseline['input_snapshot_sha256'],
        'association_snapshot_status': snapshot['status'],
        'reference_frame': 'TEME',
        'propagation_model': 'SGP4 (OMM)',
        'baseline_duration_minutes': baseline['duration_minutes'],
        'duration_minutes': horizon_minutes,
        'sample_step_seconds': STEP_SECONDS,
        'analysis_start_utc': times[0].isoformat(),
        'analysis_end_utc': times[-1].isoformat(),
        'baseline_independent_window_edge_pair_count': baseline['independent_window_edge_pair_count'],
        'objects_propagated': len(trajectories),
        'skipped_extended_objects': skipped,
        'pairs_screened': len(results),
        'independent_pairs_screened': len(independent),
        'independent_window_edge_pair_count': sum(x['window_edge_minimum'] for x in independent),
        'independent_flagged_pair_count': len(flags),  # Legacy: includes data-consistency review flags.
        'alert_summary': alert_counts,
        'data_quality_incidents': data_quality_incidents,
        'potential_close_pairs_refined': candidates_refined,
        'shared_gp_solution_group_count': len(gp_groups),
        'results_returned': len(presented),
        'pair_results': presented,
        'limits': [
            'Demonstration geometric screening only: no covariance, Pc, or operational safety clearance.',
            'All accepted objects sampled every 10 seconds for the selected horizon; only nearby sampled minima refined.',
            'Sub-sample conjunctions can be missed; 200 km broad-phase threshold is heuristic, not a completeness proof.',
            'A minimum at either analysis boundary is unresolved, not a verified TCA.',
            'Provider associations require contemporaneous geometry and do not independently verify physical docking.',
            'Unverified identical GP inputs do not establish independent spacecraft positions.',
            'Legacy independent_flagged_pair_count includes data-quality review flags; use alert_summary for category-specific counts.',
            'Grouped data-quality incidents do not suppress or alter pair-level review flags.',
            'Reports a limited selection of pair results; counts cover every evaluated pair.',
        ],
    }
