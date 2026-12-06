"""Presentation-only grouping of real-GP screening review results.

This module does NOT change physics, detection thresholds, provider associations,
or whether a pair is flagged for review. A grouped incident is an audit summary
of several pair-level data-consistency warnings, not a collision assessment.
"""
from __future__ import annotations

from collections import defaultdict
from hashlib import sha256
import json


def _source_group_token(norad_id: int, group_by_id: dict) -> str:
    """Keep different GP solutions separate; treat ungrouped objects individually."""
    group_id = group_by_id.get(norad_id)
    return f"gp:{group_id}" if group_id is not None else f"norad:{norad_id}"


def _mismatch_key(pair: dict, group_by_id: dict) -> tuple:
    a, b = int(pair['object_a_norad_id']), int(pair['object_b_norad_id'])
    parent = pair.get('association_parent_norad_id')
    # Even malformed/incomplete metadata must never merge unrelated pairs.
    if parent is None:
        return ('unknown_parent', f'norad:{min(a, b)}', f'norad:{max(a, b)}')
    x, y = sorted((_source_group_token(a, group_by_id),
                   _source_group_token(b, group_by_id)))
    return (str(parent), x, y)


def _incident_id(key: tuple) -> str:
    payload = json.dumps(key, ensure_ascii=True, separators=(',', ':'))
    return 'assoc-gp-' + sha256(payload.encode('utf-8')).hexdigest()[:14]


def classify_and_summarize_pairs(pairs: list[dict], group_by_id: dict) -> tuple[dict, list[dict]]:
    """Annotate existing pair dictionaries and return counters and grouped incidents.

    Pairs stay in their original order. The pre-existing ``flagged_for_review`` and
    ``excluded_from_independent_review`` fields are deliberately left untouched.
    """
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for pair in pairs:
        category = 'none'
        if pair.get('flagged_for_review'):
            association = pair.get('association_status')
            if association == 'association_state_mismatch':
                category = 'association_data_consistency'
            elif association == 'unverified_possible_shared_orbit':
                category = 'unverified_shared_orbit'
            elif association == 'independent_or_unknown':
                category = 'independent_geometric_candidate'
            else:
                category = 'other_review'
        pair['review_category'] = category
        pair['data_consistency_incident_id'] = None
        if category == 'association_data_consistency':
            key = _mismatch_key(pair, group_by_id)
            groups[key].append(pair)

    incidents = []
    for key, members in sorted(groups.items()):
        incident_id = _incident_id(key)
        for pair in members:
            pair['data_consistency_incident_id'] = incident_id
        separations = []
        for pair in members:
            distance = pair.get('minimum_separation_m', pair.get('minimum_sampled_separation_m'))
            if isinstance(distance, (float, int)):
                separations.append(float(distance))
        parent = members[0].get('association_parent_norad_id')
        pair_ids = [[int(pair['object_a_norad_id']), int(pair['object_b_norad_id'])]
                    for pair in members]
        incidents.append({
            'incident_id': incident_id,
            'incident_type': 'provider_association_vs_propagated_state_disagreement',
            'status': 'review_required',
            'association_parent_norad_id': parent,
            'pair_count': len(members),
            'pair_norad_ids': pair_ids,
            'minimum_predicted_separation_m': min(separations) if separations else None,
            'maximum_predicted_separation_m': max(separations) if separations else None,
            'interpretation': 'Grouped GP-solution inconsistency, not proven physical separation or collision.',
        })

    counts = {
        'flagged_pair_count': sum(bool(p.get('flagged_for_review')) for p in pairs),
        'association_state_mismatch_pair_count': sum(p['review_category'] == 'association_data_consistency' for p in pairs),
        'association_consistency_incident_count': len(incidents),
        'unverified_shared_orbit_review_pair_count': sum(p['review_category'] == 'unverified_shared_orbit' for p in pairs),
        'independent_geometric_candidate_pair_count': sum(p['review_category'] == 'independent_geometric_candidate' for p in pairs),
        'other_review_pair_count': sum(p['review_category'] == 'other_review' for p in pairs),
    }
    return counts, incidents
