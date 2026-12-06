"""No operational alerts. Physics tests inject a deterministic fake propagator;
real SGP4 execution is checked separately on the user's installed environment."""
import copy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

import numpy as np
from app.services import gp_temporal_consistency as g

BASE = {
    'NORAD_CAT_ID': 25544, 'OBJECT_NAME': 'TEST ISS',
    'EPOCH': '2026-11-01T00:00:00Z', 'MEAN_MOTION': 15.5,
    'ECCENTRICITY': 0.0005, 'INCLINATION': 51.6,
    'RA_OF_ASC_NODE': 30.0, 'ARG_OF_PERICENTER': 24.0,
    'MEAN_ANOMALY': 20.0, 'BSTAR': 0.0001,
    'MEAN_MOTION_DOT': 0.0001, 'MEAN_MOTION_DDOT': 0,
}


def sample(n, *, sat=25544, delta=0.0):
    r=copy.deepcopy(BASE)
    r['NORAD_CAT_ID']=sat
    r['EPOCH']=(datetime(2026,11,1,tzinfo=timezone.utc)+timedelta(hours=2*n)).isoformat()
    r['MEAN_ANOMALY']=20.0+0.001*n+delta
    r['BSTAR']=0.0001+0.0000001*n
    return r


def fake_prop(rec, when):
    """Deterministic fake TEME states for interface testing only."""
    x=float(rec['MEAN_ANOMALY'])
    return np.array([7000.0+x*0.0001, x*0.001, x*0.00001]), np.array([-x*1e-6,7.5,0.001])


class TemporalGPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.db=Path(self.tmp.name)/'data.sqlite3'
    def tearDown(self): self.tmp.cleanup()

    def save(self, index, records=None):
        recs=records or [sample(index)]
        sha=sha256(f'snapshot-{index}'.encode()).hexdigest()
        return g.capture_records(recs,source_sha256=sha,
                                 fetched_at_utc=f'2026-11-05T{index%24:02}:00:00Z',db_path=self.db)

    def test_deduplicates_snapshots_and_orbits(self):
        first=self.save(0)
        second=self.save(0)
        self.assertEqual(first['new_element_solutions'],1)
        self.assertEqual(second['new_element_solutions'],0)
        self.assertTrue(second['snapshot_already_recorded'])
        hist,snaps=g.history_by_satellite(self.db)
        self.assertEqual(len(hist[25544]),1); self.assertEqual(snaps,1)

    def test_repeated_solution_not_new_training_case(self):
        self.save(0)
        second=g.capture_records([sample(0)],source_sha256='a'*64,
                                 fetched_at_utc='2026-11-07T12:00:00Z',db_path=self.db)
        self.assertEqual(second['new_element_solutions'],0)
        h,s=g.history_by_satellite(self.db);self.assertEqual(len(h[25544]),1);self.assertEqual(s,2)

    def test_rejects_bad_gp_or_source_hash(self):
        with self.assertRaises(g.TemporalDataError):
            g.capture_records([sample(0)],source_sha256='notahash',fetched_at_utc='2026-11-01T00:00:00Z',db_path=self.db)
        bad=sample(0);bad['MEAN_MOTION']=-1
        with self.assertRaises(g.TemporalDataError):
            g.capture_records([bad],source_sha256='a'*64,fetched_at_utc='2026-11-01T00:00:00Z',db_path=self.db)

    def test_comparison_matches_same_object_and_common_epoch(self):
        calls=[]
        def captured(rec,when):
            calls.append((rec['EPOCH'],when))
            return fake_prop(rec,when)
        row=g.transition(sample(0),sample(1),propagator=captured)
        self.assertEqual(row['frame'],'TEME')
        self.assertEqual(row['epoch_gap_hours'],2)
        self.assertEqual(calls[0][1],calls[1][1])
        self.assertGreater(row['along_track_residual_m'],0)
        self.assertFalse(row['residual_is_orbit_accuracy'])

    def test_different_satellite_and_nonforward_epoch_rejected(self):
        with self.assertRaises(g.TemporalDataError):g.transition(sample(0),sample(1,sat=42),propagator=fake_prop)
        with self.assertRaises(g.TemporalDataError):g.transition(sample(0),sample(0),propagator=fake_prop)
        with self.assertRaises(g.TemporalDataError):g.transition(sample(0),sample(50),propagator=fake_prop)

    def test_requires_temporal_history_before_ml(self):
        for index in range(6):self.save(index)
        out=g.analyze_history(db_path=self.db,propagator=fake_prop)
        self.assertEqual(out['scored_satellites'],0)
        self.assertEqual(out['valid_temporal_transitions'],5)
        self.assertIsNone(out['records'][0]['ml_review'])
        self.assertFalse(out['operational_clearance'])

    def test_enough_history_scores_latest_not_training_it(self):
        for index in range(27):self.save(index)
        out=g.analyze_history(db_path=self.db,propagator=fake_prop)
        self.assertEqual(out['scored_satellites'],1)
        result=out['records'][0]
        self.assertEqual(result['training_transitions'],25)
        self.assertIsInstance(result['ml_review'],bool)
        self.assertIsInstance(result['rule_review'],bool)
        self.assertEqual(result['status'],'exploratory_scored')

    def test_ml_uses_individual_object_history(self):
        for i in range(28):self.save(i,[sample(i),sample(i,sat=30000,delta=1.0)])
        out=g.analyze_history(db_path=self.db,propagator=fake_prop)
        self.assertEqual(out['scored_satellites'],2)
        self.assertEqual(len(out['records']),2)

    def test_invalid_fake_propagation_is_not_decision(self):
        for index in range(3):self.save(index)
        def broken(*_):raise g.TemporalDataError('propagation failure')
        out=g.analyze_history(db_path=self.db,propagator=broken)
        self.assertEqual(out['valid_temporal_transitions'],0)
        self.assertEqual(out['discarded_epoch_pairs'],2)
        self.assertFalse(out['automatic_maneuver_recommendation'])

    def test_benchmark_not_claimed_real_world(self):
        benchmark=g.synthetic_benchmark()
        self.assertFalse(benchmark['real_data_validation'])
        self.assertFalse(benchmark['ml_proven_better'])
        self.assertEqual(benchmark['isolation_forest']['injected_total'],100)
        self.assertEqual(benchmark,g.synthetic_benchmark())

    def test_original_snapshot_hash_enforced(self):
        from app.services.real_gp_catalog import SOURCE_ID
        folder=Path(self.tmp.name)
        raw=json.dumps([sample(0)]).encode()
        snapshot={'source_id':SOURCE_ID,'response_sha256':sha256(raw).hexdigest(),'fetched_at_utc':'2026-11-01T01:00:00Z'}
        (folder/'celestrak_gp_stations_snapshot.json').write_text(json.dumps(snapshot),encoding='utf8')
        (folder/'celestrak_gp_stations_original_response.json').write_bytes(raw)
        catalog={'response_sha256':snapshot['response_sha256'],'cache_status':'cached'}
        with patch.object(g,'get_station_catalog',return_value=catalog), patch.object(g,'cache_directory',return_value=folder):
            self.assertEqual(g.capture_cached_station_snapshot(db_path=self.db)['new_element_solutions'],1)
            (folder/'celestrak_gp_stations_original_response.json').write_bytes(b'tampered')
            with self.assertRaises(g.TemporalDataError):g.capture_cached_station_snapshot(db_path=self.db)


if __name__=='__main__':unittest.main()
