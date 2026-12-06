"""Checkpoint 4B: offline regression tests; no provider or FastAPI network access.

Run from ORBITGUARD/backend:
    .\\venv\\Scripts\\python.exe test_screening_alert_groups_checkpoint4b.py
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.services.screening_alert_summary import classify_and_summarize_pairs
import app.services.real_sgp4_screening as short
import app.services.real_adaptive_screening as extended

CHINA_A = (48274, 54216)
CHINA_B = (53239, 69049, 69180)
ISS_SHARED = (68837, 100057, 100712, 100882, 101031)
ISS_DOCKED = set(ISS_SHARED[:-1])
ALL_IDS = CHINA_A + CHINA_B + ISS_SHARED
FIXED = datetime(2026, 11, 13, 12, 0, 0, tzinfo=timezone.utc)


def groups(rows):
    membership = {}
    data = []
    for code, members in [('ch-A', CHINA_A), ('ch-B', CHINA_B), ('iss-C', ISS_SHARED)]:
        for norad in members:
            if norad in rows:
                membership[norad] = code
        current = [i for i in members if i in rows]
        if len(current) > 1:
            data.append({'group_id': code, 'norad_ids': current,
                         'object_count': len(current), 'pair_count': len(current) * (len(current) - 1) // 2,
                         'physical_association_verified': False})
    return membership, data


def parent(a, b, snapshot):
    if a in CHINA_A + CHINA_B and b in CHINA_A + CHINA_B:
        return 48274
    if a in ISS_DOCKED and b in ISS_DOCKED:
        return 25544
    return None


def fake_state(norad, when):
    sec = (when - FIXED).total_seconds()
    if norad in CHINA_A:
        return ((7000.0, 7.5 * sec, 0.0), (0.0, 7.5, 0.0))
    if norad in CHINA_B:
        return ((7000.811, 7.501 * sec - 0.3, 0.0), (0.0, 7.501, 0.0))
    if norad in ISS_SHARED:
        return ((15000.0, 7.5 * sec, 0.0), (0.0, 7.5, 0.0))
    raise AssertionError(norad)


class AlertGroupingTests(unittest.TestCase):
    def test_group_only_same_parent_and_gp_pair(self):
        samples = [
            {'object_a_norad_id': 1, 'object_b_norad_id': 2,
             'association_parent_norad_id': 100, 'association_status': 'association_state_mismatch',
             'flagged_for_review': True, 'minimum_separation_m': 800.0},
            {'object_a_norad_id': 3, 'object_b_norad_id': 4,
             'association_parent_norad_id': 100, 'association_status': 'association_state_mismatch',
             'flagged_for_review': True, 'minimum_separation_m': 810.0},
            {'object_a_norad_id': 1, 'object_b_norad_id': 5,
             'association_parent_norad_id': 200, 'association_status': 'association_state_mismatch',
             'flagged_for_review': True, 'minimum_separation_m': 900.0},
            {'object_a_norad_id': 1, 'object_b_norad_id': 6,
             'association_parent_norad_id': None, 'association_status': 'unverified_possible_shared_orbit',
             'flagged_for_review': True, 'minimum_separation_m': 0.0},
            {'object_a_norad_id': 7, 'object_b_norad_id': 8,
             'association_parent_norad_id': None, 'association_status': 'independent_or_unknown',
             'flagged_for_review': True, 'minimum_separation_m': 1.0},
        ]
        before = [p['flagged_for_review'] for p in samples]
        count, incidents = classify_and_summarize_pairs(samples,
                                                         {1: 'x', 3: 'x', 2: 'y', 4: 'y', 5: 'y', 6: 'z'})
        self.assertEqual(before, [p['flagged_for_review'] for p in samples])
        self.assertEqual(count['flagged_pair_count'], 5)
        self.assertEqual(count['association_state_mismatch_pair_count'], 3)
        self.assertEqual(count['association_consistency_incident_count'], 2)
        self.assertEqual(count['unverified_shared_orbit_review_pair_count'], 1)
        self.assertEqual(count['independent_geometric_candidate_pair_count'], 1)
        grouped = next(i for i in incidents if i['pair_count'] == 2)
        self.assertEqual(grouped['association_parent_norad_id'], 100)
        self.assertEqual(grouped['minimum_predicted_separation_m'], 800)
        self.assertEqual(samples[0]['data_consistency_incident_id'], samples[1]['data_consistency_incident_id'])
        self.assertNotEqual(samples[0]['data_consistency_incident_id'], samples[2]['data_consistency_incident_id'])
        print('PASS: group only repeated GP disagreements for the same association parent')

    def test_both_real_screening_services_unchanged_flags(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            rows = [{'NORAD_CAT_ID': i} for i in ALL_IDS]
            raw = json.dumps(rows).encode('utf-8')
            (path / 'celestrak_gp_stations_original_response.json').write_bytes(raw)
            catalog = {
                'source_id': 'test-gp', 'response_sha256': sha256(raw).hexdigest(),
                'cache_status': 'cached', 'fetched_at_utc': FIXED.isoformat(),
                'object_count': len(rows),
                'records': [
                    {'norad_id': i, 'name': f'Sat {i}',
                     'element_epoch_category': 'epoch_within_48h',
                     'element_epoch_utc': FIXED.isoformat(),
                     'element_epoch_age_hours': 0.0} for i in ALL_IDS
                ],
            }
            snapshot = {'status': 'current_provider_snapshot', 'as_of_utc': FIXED.isoformat(),
                        'source_url': 'local-fixture'}
            with ExitStack() as stack:
                for mod in (short, extended):
                    stack.enter_context(patch.object(mod, 'find_shared_gp_groups', side_effect=groups))
                    stack.enter_context(patch.object(mod, 'load_station_associations', return_value=snapshot))
                    stack.enter_context(patch.object(mod, 'pair_association', side_effect=parent))
                kwargs = dict(now=FIXED, store_dir=path, catalog=catalog, association_path=Path(tmp) / 'mock.json',
                              satellite_factory=lambda rec: int(rec['NORAD_CAT_ID']), state_fn=fake_state)
                small = short.screen_real_station_catalog(**kwargs)
                large = extended.screen_real_station_catalog_adaptive(**kwargs)

            for output in (small, large):
                category = output['alert_summary']
                self.assertEqual(category['flagged_pair_count'], 10)
                self.assertEqual(category['association_state_mismatch_pair_count'], 6)
                self.assertEqual(category['association_consistency_incident_count'], 1)
                self.assertEqual(category['unverified_shared_orbit_review_pair_count'], 4)
                self.assertEqual(category['independent_geometric_candidate_pair_count'], 0)
                self.assertEqual(len(output['data_quality_incidents']), 1)
                incident = output['data_quality_incidents'][0]
                self.assertEqual(incident['association_parent_norad_id'], 48274)
                self.assertEqual(incident['pair_count'], 6)
                pair_rows = output['pair_results']
                self.assertEqual(sum(x['flagged_for_review'] for x in pair_rows), 10)
                self.assertTrue(all(x['data_consistency_incident_id'] == incident['incident_id']
                                    for x in pair_rows if x['review_category'] == 'association_data_consistency'))
            self.assertEqual(small['flagged_pair_count'], 10)
            self.assertEqual(large['independent_flagged_pair_count'], 10)
            self.assertEqual(small['data_quality_incidents'][0]['incident_id'],
                             large['data_quality_incidents'][0]['incident_id'])
        print('PASS: both endpoints report one 6-pair CSS incident and preserve all 10 review flags')


if __name__ == '__main__':
    unittest.main(verbosity=0)
