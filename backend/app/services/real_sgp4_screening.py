"""Step 44: finite-window SGP4/TEME screening of authentic cached CelesTrak OMM.

Read-only, deliberately separate from synthetic GCRS demonstration events.
The computed distances are geometric, NOT collision probabilities or validated CDMs.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path

from app.services.real_gp_catalog import (
    ProviderFetchError, cache_directory, get_station_catalog, utc_now,
)
from app.services.station_associations import load_station_associations, pair_association
from app.services.satcat_association_refresh import refresh_station_associations_if_due
from app.services.gp_solution_identity import find_shared_gp_groups
from app.services.screening_alert_summary import classify_and_summarize_pairs

EVALUATION_MINUTES = 15
SAMPLE_SECONDS = 10
# Avoid accidental O(N^2) requests if the catalogue group changes.
MAX_OBJECTS = 40
REVIEW_DISTANCE_M = 100.0  # Illustrative, NOT an operational collision threshold.
# Heuristic indicators only. Never auto-exclude pairs based on these values.
POSSIBLE_ASSOCIATION_MAX_DISTANCE_M = 200.0
POSSIBLE_ASSOCIATION_MAX_RELATIVE_SPEED_M_S = 0.5


class RealSgp4ScreeningError(RuntimeError):
    pass


def _finite_triplet(vector):
    return len(vector) == 3 and all(math.isfinite(float(v)) for v in vector)


def _distance_km(a, b):
    return math.sqrt(sum((float(x) - float(y))**2 for x, y in zip(a, b)))


def _jday_args(dt):
    """For sgp4.api.jday; use fractional seconds to preserve time precision."""
    return (dt.year, dt.month, dt.day, dt.hour, dt.minute,
            dt.second + dt.microsecond / 1_000_000)


def _snapshot_records(catalog: dict, folder: Path) -> list[dict]:
    """Use original OMM (not stripped display records), checked against Step 43 SHA."""
    path = folder / 'celestrak_gp_stations_original_response.json'
    try:
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != catalog.get('response_sha256'):
            raise RealSgp4ScreeningError('Cached orbital snapshot changed during analysis. Retry the read-only screening.')
        rows = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise RealSgp4ScreeningError('Verified original CelesTrak snapshot unavailable.') from exc
    if not isinstance(rows, list):
        raise RealSgp4ScreeningError('Original orbital snapshot has the wrong format.')
    allowed = {x['norad_id'] for x in catalog.get('records', [])}
    valid = [r for r in rows if isinstance(r, dict) and str(r.get('NORAD_CAT_ID', '')).isdigit()
             and int(r['NORAD_CAT_ID']) in allowed]
    valid.sort(key=lambda x: int(x['NORAD_CAT_ID']))
    return valid


def _build_satellite(omm_fields: dict):
    """No Keplerian shortcut: initialize the documented SGP4 OMM propagator."""
    from sgp4 import omm
    from sgp4.api import Satrec
    # Supplier OMM is preserved; only copy to avoid changing cached bytes.
    fields = dict(omm_fields)
    if fields.get('OBJECT_ID') is None:
        fields['OBJECT_ID'] = ''
    satellite = Satrec()
    omm.initialize(satellite, fields)
    return satellite


def _state(satellite, instant: datetime):
    from sgp4.api import jday
    jd, fraction = jday(*_jday_args(instant))
    error, position, velocity = satellite.sgp4(jd, fraction)
    if error != 0 or not _finite_triplet(position) or not _finite_triplet(velocity):
        raise RealSgp4ScreeningError(f'SGP4 returned error code {error}')
    return tuple(position), tuple(velocity)


def screen_real_station_catalog(*, now: datetime | None = None, store_dir: Path | None = None,
                                fetcher=None, catalog=None, satellite_factory=None,
                                state_fn=None, association_path: Path | None = None):
    """Read existing CelesTrak snapshot and propagate all selected station pairs.

    Injectable propagator is solely for deterministic offline tests. The API uses
    the sgp4.omm.initialize / satellite.sgp4() implementation.
    """
    now = now or utc_now()
    if now.tzinfo is None:
        raise ValueError('Screening time must have a timezone')
    now = now.astimezone(timezone.utc)
    folder = Path(store_dir) if store_dir is not None else cache_directory()
    # Refresh only in the live API path. Offline/injected tests never call the provider.
    # Missing/failed refresh never affects availability of physics screening.
    association_refresh = None
    if association_path is None and catalog is None:
        association_refresh = refresh_station_associations_if_due(now)
    association_snapshot = load_station_associations(now, path=association_path)
    if catalog is None:
        catalog = get_station_catalog(now=now, store_dir=folder, fetcher=fetcher)
    rows = _snapshot_records(catalog, folder)
    selected = rows[:MAX_OBJECTS]
    skipped = []
    accepted = []
    view_by_id = {item['norad_id']: item for item in catalog['records']}
    if satellite_factory is None or state_fn is None:
        try:
            from sgp4 import omm as _  # real OMM initialization required
            from sgp4.api import Satrec as _Satrec, jday as _jday
        except ImportError as exc:
            raise RealSgp4ScreeningError('Missing sgp4 dependency. Install using python -m pip install sgp4') from exc
    make_sat = satellite_factory or _build_satellite
    compute_state = state_fn or _state
    # Build and test all satellite states for a common UTC window. Do not
    # treat unlike frames or unrelated element epochs as directly comparable.
    times = [now + timedelta(seconds=k*SAMPLE_SECONDS)
             for k in range(EVALUATION_MINUTES*60//SAMPLE_SECONDS+1)]
    trajectory = {}
    seen_ids = set()
    accepted_raw_rows = {}
    for row in selected:
        norad = int(row['NORAD_CAT_ID'])
        # A repeated catalogue row must not become a spurious self-pair.
        if norad in seen_ids:
            skipped.append({'norad_id': norad, 'reason': 'Duplicate NORAD ID in snapshot'})
            continue
        seen_ids.add(norad)
        try:
            sat = make_sat(row)
            points = [compute_state(sat, t) for t in times]
            if any(not _finite_triplet(p) or not _finite_triplet(v) for p,v in points):
                raise RealSgp4ScreeningError('Nonfinite SGP4 vector')
            trajectory[norad] = (sat, points)
            accepted.append(norad)
            accepted_raw_rows[norad] = row
        except (RealSgp4ScreeningError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
            skipped.append({'norad_id': norad, 'reason': str(exc)[:160]})
    # Exact shared GP inputs establish a repeated provider orbital *solution*.
    # They never verify docking and never suppress a collision/data-quality alert.
    gp_group_by_id, gp_groups = find_shared_gp_groups(accepted_raw_rows)
    # Make helper _nearby_minimum use injected propagation on test harness.
    values = []
    for k, a in enumerate(accepted):
        for b in accepted[k+1:]:
            ta, da = trajectory[a]
            tb, db = trajectory[b]
            sample_d = [_distance_km(x[0], y[0]) for x, y in zip(da, db)]
            relative_speeds_m_s = [
                _distance_km(x[1], y[1]) * 1000 for x, y in zip(da, db)
            ]
            best = min(range(len(sample_d)), key=lambda idx: sample_d[idx])
            refinement_status = 'not_attempted_boundary'
            if best in (0, len(times)-1):
                when, (pa, va), (pb, vb) = times[best], da[best], db[best]
            else:
                from scipy.optimize import minimize_scalar
                low = times[best-1]
                span = (times[best+1]-low).total_seconds()
                def distance_squared(t):
                    instant = low + timedelta(seconds=float(t))
                    pos_a, _ = compute_state(ta, instant)
                    pos_b, _ = compute_state(tb, instant)
                    return sum((x-y)**2 for x,y in zip(pos_a,pos_b))
                # If SGP4 fails between samples, keep the sampled result and
                # label the refinement limitation instead of dropping all pairs.
                try:
                    opt = minimize_scalar(distance_squared, bounds=(0.0, span), method='bounded',
                                          options={'xatol': 0.001, 'maxiter': 80})
                    opt_time = low + timedelta(seconds=float(opt.x))
                    opt_pa,opt_va=compute_state(ta,opt_time)
                    opt_pb,opt_vb=compute_state(tb,opt_time)
                    if opt.success and _distance_km(opt_pa, opt_pb) <= sample_d[best] + 1e-10:
                        refinement_status = 'refined'
                        when,(pa,va),(pb,vb)=opt_time,(opt_pa,opt_va),(opt_pb,opt_vb)
                    else:
                        refinement_status = 'sample_only'
                        when,(pa,va),(pb,vb)=times[best],da[best],db[best]
                except (RealSgp4ScreeningError, ValueError, TypeError, ArithmeticError):
                    refinement_status = 'sample_only'
                    when,(pa,va),(pb,vb)=times[best],da[best],db[best]
            d_m = _distance_km(pa,pb)*1000
            at_edge = abs((when-times[0]).total_seconds()) < .005 or abs((when-times[-1]).total_seconds()) < .005
            # This pattern is consistent with shared/co-orbital trajectories,
            # but geometric similarity alone NEVER verifies docking.
            possible_association = (
                max(sample_d) * 1000 <= POSSIBLE_ASSOCIATION_MAX_DISTANCE_M
                and max(relative_speeds_m_s) <= POSSIBLE_ASSOCIATION_MAX_RELATIVE_SPEED_M_S
            )
            # If two trajectories coincide for the *entire* window there is no
            # unique TCA to refine or extend. This is not evidence of docking.
            same_trajectory = (max(sample_d) * 1000 <= 0.001 and
                               max(relative_speeds_m_s) <= 0.000001)
            tca_status = ('no_unique_tca_shared_trajectory' if same_trajectory else
                          'window_boundary_unresolved' if at_edge else
                          'interior_refined' if refinement_status == 'refined' else
                          'interior_sample_only')
            # Only a current provider-reported relationship corroborated by
            # co-moving geometry is taken out of ordinary independent-pair
            # alert counts. All pairs are retained in auditable results.
            parent_id = pair_association(a, b, association_snapshot)
            associated = parent_id is not None and possible_association
            discrepancy = parent_id is not None and not possible_association
            distance_flag = d_m <= REVIEW_DISTANCE_M
            same_gp_inputs = (a in gp_group_by_id and
                              gp_group_by_id.get(a) == gp_group_by_id.get(b))
            review_reasons = []
            if distance_flag and not associated:
                review_reasons.append('below_illustrative_distance_threshold')
            if at_edge and not same_trajectory and not associated:
                review_reasons.append('window_boundary_requires_extension')
            if possible_association and not associated:
                review_reasons.append('possible_association_requires_verification')
            if discrepancy:
                review_reasons.append('provider_association_conflicts_with_propagated_states')
            if same_gp_inputs and not associated:
                review_reasons.append('same_provider_gp_solution_not_independent_positions')
            values.append({
                'object_a_norad_id': a, 'object_a_name': view_by_id[a]['name'],
                'object_b_norad_id': b, 'object_b_name': view_by_id[b]['name'],
                'minimum_sampled_separation_m': round(d_m, 3),
                'relative_speed_m_s': round(_distance_km(va,vb)*1000, 3),
                'tca_within_window_utc': when.isoformat(),
                'window_edge_minimum': at_edge,
                'tca_status': tca_status,
                # Null on edges: the reported UTC instant is only an interval minimum.
                'interior_tca_candidate_utc': None if at_edge else when.isoformat(),
                'needs_window_extension': at_edge and not same_trajectory and not associated,
                'possible_common_orbit_unverified': possible_association and not associated,
                'shared_trajectory_no_unique_tca': same_trajectory,
                'shared_gp_solution': same_gp_inputs,
                'shared_gp_solution_group_id': gp_group_by_id.get(a) if same_gp_inputs else None,
                'gp_solution_status': ('identical_gp_inputs' if same_gp_inputs else
                                       'different_or_unavailable_gp_inputs'),
                'association_status': ('provider_reported_associated' if associated else
                                       'association_state_mismatch' if discrepancy else
                                       'unverified_possible_shared_orbit' if possible_association else
                                       'independent_or_unknown'),
                'association_parent_norad_id': parent_id,
                'excluded_from_independent_review': associated,
                'below_illustrative_distance_threshold': distance_flag,
                'review_reasons': review_reasons,
                # Existing React field now means *independent* geometric review.
                'flagged_for_review': (distance_flag and not associated) or discrepancy,
            })
    alert_counts, data_quality_incidents = classify_and_summarize_pairs(values, gp_group_by_id)
    values.sort(key=lambda row: row['minimum_sampled_separation_m'])
    flags = [x for x in values if x['flagged_for_review']]
    associated_pairs = [x for x in values if x['excluded_from_independent_review']]
    independent_pairs = [x for x in values if not x['excluded_from_independent_review']]
    # Prioritize actual review candidates and unrelated pairs in the response,
    # but preserve associated examples for audit instead of hiding them.
    shown = (flags +
             [x for x in independent_pairs if not x['flagged_for_review']][:30] +
             associated_pairs[:20])[:60]
    aged = [id_ for id_ in accepted if view_by_id[id_]['element_epoch_category'] == 'epoch_older_than_48h']
    positions = []
    for norad in accepted:
        _, states = trajectory[norad]
        pos, vel = states[0]
        positions.append({
            'norad_id': norad, 'name': view_by_id[norad]['name'],
            'position_teme_km': [round(v, 6) for v in pos],
            'velocity_teme_km_s': [round(v, 8) for v in vel],
            'element_epoch_utc': view_by_id[norad]['element_epoch_utc'],
            'element_epoch_age_hours': view_by_id[norad]['element_epoch_age_hours'],
        })
    from app.services.satellite_priority_screening import priorities_from_screening
    priority_assessment = priorities_from_screening(
        positions, values,
        times[0].isoformat(), times[-1].isoformat()
    )
    return {
        'mode': 'real_gp_sgp4_screening', 'source_id': catalog['source_id'],
        'provider': 'CelesTrak', 'input_snapshot_sha256': catalog['response_sha256'],
        'cache_status': catalog['cache_status'], 'fetched_at_utc': catalog['fetched_at_utc'],
        'reference_frame': 'TEME', 'propagation_model': 'SGP4 (OMM)',
        'analysis_start_utc': times[0].isoformat(), 'analysis_end_utc': times[-1].isoformat(),
        'duration_minutes': EVALUATION_MINUTES, 'sample_step_seconds': SAMPLE_SECONDS,
        'objects_in_source': catalog['object_count'], 'objects_propagated': len(accepted),
        'objects_omitted_due_to_cap': max(0, len(rows) - len(selected)),
        'skipped_objects': skipped, 'pairs_screened': len(values),
        'illustrative_review_distance_m': REVIEW_DISTANCE_M,
        'flagged_pair_count': len(flags),
        'alert_summary': alert_counts,
        'data_quality_incidents': data_quality_incidents,
        'raw_distance_threshold_pair_count': sum(x['below_illustrative_distance_threshold'] for x in values),
        'provider_associated_pair_count': len(associated_pairs),
        'independent_pairs_screened': len(independent_pairs),
        'independent_window_edge_pair_count': sum(x['window_edge_minimum'] for x in independent_pairs),
        'association_snapshot_status': association_snapshot['status'],
        'association_refresh_status': association_refresh,
        'association_snapshot_as_of_utc': association_snapshot['as_of_utc'],
        'association_evidence_url': association_snapshot['source_url'],
        'window_edge_pair_count': sum(x['window_edge_minimum'] for x in values),
        'possible_common_orbit_pair_count': sum(x['possible_common_orbit_unverified'] for x in values),
        'shared_gp_solution_group_count': len(gp_groups),
        'shared_gp_solution_pair_count': sum(x['shared_gp_solution'] for x in values),
        'unverified_shared_gp_solution_pair_count': sum(
            x['shared_gp_solution'] and not x['excluded_from_independent_review'] for x in values
        ),
        'shared_gp_solution_groups': gp_groups,
        'interior_refined_pair_count': sum(x['tca_status'] == 'interior_refined' for x in values),
        'old_element_epoch_objects': len(aged),
        'assessment': ('review_candidates_present' if flags else
                       'no_threshold_crossing_in_evaluated_window' if values else 'not_enough_valid_objects'),
        'pair_results': shown,
        'satellite_priority_assessment': priority_assessment,
        'position_states': positions,
        'limits': [
            'Real CelesTrak mean elements propagated with SGP4 in TEME. Not synthetic GCRS trajectories.',
            'This is finite-window sampled geometric screening with local minimum refinement; brief close approaches may be missed.',
            'A window-edge minimum is incomplete; further time coverage is required.',
            'Element epochs and fetch times are not measurement timestamps; stale elements reduce confidence.',
            'Only current provider-reported station associations corroborated by co-moving states are excluded from independent-pair review counts.',
            'SATCAT metadata refresh is rate limited; cached association evidence expires after 24 hours and missing or expired data fail open.',
            'Provider association labels are not independently verified docking telemetry.',
            'All screened pairs are counted, but pair_results is a limited audit sample.',
            'Possible common-orbit pairs without current evidence remain under review.',
            'Matching GP/OMM inputs identify shared provider orbit solutions, not physical docking or independently measured separation.',
            'Unverified identical-GP pairs remain in review counts; GP groups are an additional data-quality classification.',
            'Association-data incidents group repeated GP disagreements for display; all existing pair-level review flags remain unchanged.',
            'Window-edge minima are interval extrema, not validated conjunction TCAs.',
            'Station components may be docked or co-orbiting. Do not treat each close pair as a collision without verified association metadata.',
            '100 m is a demonstration review threshold, not an operational collision criterion.',
            'No orbit covariance, probability of collision, independent-source validation, maneuvers, or safety clearance.',
        ],
    }
