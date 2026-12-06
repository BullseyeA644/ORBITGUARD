"""Research adapter tests. Requires Astropy available in the backend venv."""

import copy
from datetime import datetime
import unittest

import numpy as np
from astropy import units as u
from astropy.coordinates import CartesianDifferential, CartesianRepresentation, GCRS, ITRS
from astropy.time import Time

from app.services.cdm_ingestion import parse_cdm_kvn
from app.services.cdm_probability import PcValidationError, evaluate_cdm_pc
from app.services.cdm_itrf_adapter import CDMFrameConversionError, transform_itrf_cdm_to_gcrs
from test_cdm_pc_checkpoint5f import research_message


class TestCDMITRFAdapter(unittest.TestCase):
    def setUp(self):
        message = research_message()
        message = message.replace('REF_FRAME = GCRF', 'REF_FRAME = ITRF')
        message = message.replace(
        'CREATION_DATE = 2026-11-13T10:00:00Z',
        'CREATION_DATE = 2020-03-04T10:00:00Z'
         )
        message = message.replace(
        'TCA = 2026-11-14T10:00:00Z',
        'TCA = 2020-03-05T07:26:54.974Z'
    )
        self.source = parse_cdm_kvn(message)

    def test_input_is_not_mutated(self):
        saved = copy.deepcopy(self.source)
        transform_itrf_cdm_to_gcrs(self.source)
        self.assertEqual(self.source, saved)

    def test_output_frame_and_checksum(self):
        out = transform_itrf_cdm_to_gcrs(self.source)
        self.assertEqual(out['object_states_frame'], 'GCRF')
        self.assertEqual(out['original_object_states_frame'], 'ITRF')
        self.assertEqual(out['input_sha256'], self.source['input_sha256'])
        self.assertEqual(out['data_provenance']['kind'], 'unverified_supplied_CDM')
        self.assertFalse(out['operational_clearance'])
        self.assertIsNone(out['computed_collision_probability'])
        self.assertTrue(out['state_transform']['rtn_covariance_components_unchanged'])
        self.assertIn(out['state_transform']['iers_ut1_source'], ('IERS_A', 'IERS_B'))
        for x in out['objects']:
            self.assertEqual(x['reference_frame'], 'GCRF')
            self.assertEqual(x['source_reference_frame'], 'ITRF')

    def test_separation_is_preserved(self):
        out = transform_itrf_cdm_to_gcrs(self.source)
        p0, p1 = [np.asarray(o['state_at_tca']['position_km']) for o in self.source['objects']]
        q0, q1 = [np.asarray(o['state_at_tca']['position_km']) for o in out['objects']]
        self.assertLess(abs(np.linalg.norm(p1-p0)-np.linalg.norm(q1-q0))*1000, 0.1)
        self.assertTrue(out['geometry_check']['consistent_with_reported_miss_distance'])

    def test_rtn_covariance_is_unchanged(self):
        out = transform_itrf_cdm_to_gcrs(self.source)
        for original, converted in zip(self.source['objects'], out['objects']):
            self.assertEqual(original['covariance_rtn_6x6_si'], converted['covariance_rtn_6x6_si'])

    def test_velocity_has_earth_rotation_term_and_round_trip(self):
        out = transform_itrf_cdm_to_gcrs(self.source)
        dt = Time(datetime.fromisoformat(self.source['tca_utc']), scale='utc')
        for original, transformed in zip(self.source['objects'], out['objects']):
            s = transformed['state_at_tca']
            p = np.asarray(s['position_km'])
            v = np.asarray(s['velocity_km_s'])
            original_v = np.asarray(original['state_at_tca']['velocity_km_s'])
            self.assertGreater(np.linalg.norm(v - original_v), 0.01)
            gcrs = GCRS(CartesianRepresentation(p*u.km,
                        differentials=CartesianDifferential(v*u.km/u.s)), obstime=dt)
            back = gcrs.transform_to(ITRS(obstime=dt))
            old = original['state_at_tca']
            np.testing.assert_allclose(back.cartesian.xyz.to_value(u.km), old['position_km'], atol=1e-5, rtol=0)
            np.testing.assert_allclose(back.cartesian.differentials['s'].d_xyz.to_value(u.km/u.s),
                                       old['velocity_km_s'], atol=1e-5, rtol=0)

    def test_original_itrf_still_refused_by_calculator(self):
        with self.assertRaises(PcValidationError):
            evaluate_cdm_pc(self.source, hard_body_radius_m=2.0,
                            radius_provenance='synthetic_test_only', assume_independent_position_errors=True)

    def test_research_calculator_accepts_explicitly_transformed_fixture(self):
        out = transform_itrf_cdm_to_gcrs(self.source)
        pc = evaluate_cdm_pc(out, hard_body_radius_m=2.0,
                             radius_provenance='synthetic_test_only', assume_independent_position_errors=True)
        self.assertTrue(0 < pc['computed_collision_probability'] < 1)
        self.assertFalse(pc['operational_clearance'])

    def test_rejects_already_inertial_or_bad_status(self):
        original = copy.deepcopy(self.source)
        original['object_states_frame'] = 'GCRF'
        with self.assertRaises(CDMFrameConversionError):
            transform_itrf_cdm_to_gcrs(original)
        original = copy.deepcopy(self.source)
        original['status'] = 'parsed_with_geometry_warning'
        with self.assertRaises(CDMFrameConversionError):
            transform_itrf_cdm_to_gcrs(original)

    def test_rejects_missing_earth_orientation_data(self):
        original = copy.deepcopy(self.source)
        original['tca_utc'] = '2100-01-01T00:00:00+00:00'
        with self.assertRaises(CDMFrameConversionError):
            transform_itrf_cdm_to_gcrs(original)


if __name__ == '__main__':
    unittest.main()
