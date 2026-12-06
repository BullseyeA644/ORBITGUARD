"""5N: API integration gates, synthetic inputs only. No live-provider assurance."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.coordination import _authenticated_operator
from app.api.cdm_research import router
from app.services.cdm_ingestion import parse_cdm_kvn
from app.services.cdm_itrf_adapter import CDMFrameConversionError
from test_cdm_pc_checkpoint5f import research_message

PATH = '/api/v1/cdm/research/pc'


class TestCDMFrameAPI5N(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.dependency_overrides[_authenticated_operator] = lambda: 'TEST_OPERATOR'
        self.client = TestClient(self.app)
        self.normal = research_message()
        self.itrf = self.normal.replace('REF_FRAME = GCRF', 'REF_FRAME = ITRF')
        self.tail = (self.itrf.replace('MISS_DISTANCE = 10.0 [m]', 'MISS_DISTANCE = 2000.0 [m]')
                        .replace('X = 7000.01 [km]', 'X = 7002.0 [km]'))

    def tearDown(self):
        self.client.close()
        self.app.dependency_overrides.clear()

    def payload(self, message=None, **other):
        body = {
            'cdm_kvn': self.normal if message is None else message,
            'hard_body_radius_m': 2.0,
            'radius_provenance': 'synthetic_input_for_test_only',
            'assume_independent_position_errors': True,
        }
        body.update(other)
        return body

    @staticmethod
    def simulated_adapter(parsed):
        """Only for API contract tests. Real transforms tested in 5J on Astropy."""
        assert parsed['object_states_frame'] == 'ITRF'
        out = deepcopy(parsed)
        out['object_states_frame'] = 'GCRF'
        out['original_object_states_frame'] = 'ITRF'
        for item in out['objects']:
            item['reference_frame'] = 'GCRF'
            item['source_reference_frame'] = 'ITRF'
        out['state_transform'] = {
            'source_frame': 'ITRF', 'target_frame': 'GCRF',
            'iers_ut1_source': 'IERS_B', 'iers_polar_motion_source': 'IERS_B',
            'original_input_sha256_preserved': True,
        }
        return out

    def test_inertial_existing_pc_unchanged(self):
        with patch('app.api.cdm_research.transform_itrf_cdm_to_gcrs') as trans:
            response = self.client.post(PATH, json=self.payload())
        trans.assert_not_called()
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertAlmostEqual(body['computed_collision_probability'], .014713241588258485, places=9)
        self.assertEqual(body['cdm_validation']['input_sha256'], hashlib.sha256(self.normal.encode()).hexdigest())
        self.assertNotIn('state_transform', body['cdm_validation'])
        self.assertFalse(body['operational_clearance'])

    def test_itrf_adapter_invoked_and_original_hash_preserved(self):
        with patch('app.api.cdm_research.transform_itrf_cdm_to_gcrs', side_effect=self.simulated_adapter) as trans:
            response = self.client.post(PATH, json=self.payload(self.itrf))
        self.assertEqual(response.status_code, 200, response.text)
        trans.assert_called_once()
        body = response.json()
        self.assertEqual(body['reference_frame'], 'GCRF')
        self.assertEqual(body['cdm_validation']['source_reference_frame'], 'ITRF')
        self.assertEqual(body['cdm_validation']['calculation_reference_frame'], 'GCRF')
        self.assertEqual(body['cdm_validation']['state_transform']['iers_ut1_source'], 'IERS_B')
        self.assertEqual(body['input_sha256'], hashlib.sha256(self.itrf.encode('ascii')).hexdigest())
        self.assertEqual(body['cdm_validation']['input_sha256'], body['input_sha256'])
        self.assertNotIn('objects', body)
        self.assertNotIn('cdm_kvn', body)
        self.assertFalse(body['automatic_maneuver_recommendation'])
        self.assertEqual(response.headers['cache-control'], 'no-store')

    def test_itrf_extreme_tail_retains_bound_not_zero_and_relative_speed(self):
        with patch('app.api.cdm_research.transform_itrf_cdm_to_gcrs', side_effect=self.simulated_adapter):
            response = self.client.post(PATH, json=self.payload(self.tail))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body['status'], 'numerically_unresolvable')
        self.assertIsNone(body['computed_collision_probability'])
        self.assertLess(body['log10_probability_upper_bound'], -325)
        self.assertGreater(body['relative_speed_m_s'], 100)
        self.assertFalse(body['bound_is_probability_estimate'])
        self.assertFalse(body['operational_clearance'])

    def test_itrf_no_final_eop_is_rejected_not_silently_allowed(self):
        with patch('app.api.cdm_research.transform_itrf_cdm_to_gcrs', side_effect=CDMFrameConversionError('Final IERS EOP missing')):
            response = self.client.post(PATH, json=self.payload(self.itrf))
        self.assertEqual(response.status_code, 422)
        detail = response.json()['detail']
        self.assertEqual(detail['code'], 'RESEARCH_PC_NOT_COMPUTABLE')
        self.assertIn('ITRF frame conversion unavailable', detail['message'])
        self.assertNotIn('computed_collision_probability', response.json())

    def test_input_without_auth_does_not_start_transform(self):
        def deny():
            raise HTTPException(status_code=401, detail='Denied')
        self.app.dependency_overrides[_authenticated_operator] = deny
        with patch('app.api.cdm_research.transform_itrf_cdm_to_gcrs') as trans:
            response = self.client.post(PATH, json=self.payload(self.itrf))
        self.assertEqual(response.status_code, 401)
        trans.assert_not_called()

    def test_malformed_cdm_never_reaches_transform(self):
        with patch('app.api.cdm_research.transform_itrf_cdm_to_gcrs') as trans:
            response = self.client.post(PATH, json=self.payload('garbage'))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'CDM_VALIDATION_FAILED')
        trans.assert_not_called()

    def test_research_independence_and_radius_requirements_hold_after_conversion(self):
        with patch('app.api.cdm_research.transform_itrf_cdm_to_gcrs', side_effect=self.simulated_adapter):
            response = self.client.post(PATH, json=self.payload(self.itrf, assume_independent_position_errors=False))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'RESEARCH_PC_NOT_COMPUTABLE')
        no_radius = self.client.post(PATH, json=self.payload(self.itrf, hard_body_radius_m=0))
        self.assertEqual(no_radius.status_code, 422)

    @unittest.skipUnless(importlib.util.find_spec('astropy') is not None,
                         'Astropy unavailable in isolated build environment')
    def test_real_astropy_transformation_2020_reaches_api(self):
        message = (self.itrf
                   .replace('CREATION_DATE = 2026-11-13T10:00:00Z',
                            'CREATION_DATE = 2020-03-04T10:00:00Z')
                   .replace('TCA = 2026-11-14T10:00:00Z',
                            'TCA = 2020-03-05T07:26:54.974Z'))
        response = self.client.post(PATH, json=self.payload(message))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body['reference_frame'], 'GCRF')
        self.assertEqual(body['cdm_validation']['state_transform']['source_frame'], 'ITRF')
        self.assertFalse(body['operational_clearance'])

    @unittest.skipUnless(importlib.util.find_spec('astropy') is not None,
                         'Astropy unavailable in isolated build environment')
    def test_both_published_local_cdm_examples_reach_api(self):
        folder = Path('data/cdm_reference_samples')
        if not all((folder / name).exists() for name in ('near_earth.txt', 'deep_space.txt')):
            self.skipTest('Published Space-Track example files not found locally')
        for filename in ('near_earth.txt', 'deep_space.txt'):
            with self.subTest(filename=filename):
                message = (folder / filename).read_text(encoding='ascii')
                response = self.client.post(PATH, json=self.payload(message))
                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                self.assertEqual(body['cdm_validation']['source_reference_frame'], 'ITRF')
                self.assertEqual(body['reference_frame'], 'GCRF')
                self.assertFalse(body['operational_clearance'])
                self.assertIn(body['status'], ('research_estimate_unverified_input', 'numerically_unresolvable'))
                if body['status'] == 'numerically_unresolvable':
                    self.assertIsNone(body['computed_collision_probability'])
                    self.assertFalse(body['bound_is_probability_estimate'])
                else:
                    self.assertGreater(body['computed_collision_probability'], 0)

    def test_optional_fields_not_added_to_normal_inertial(self):
        response = self.client.post(PATH, json=self.payload())
        body = response.json()
        self.assertFalse(body['automatic_maneuver_recommendation'])
        self.assertFalse(body['operational_clearance'])
        self.assertIsNone(body.get('log10_probability_upper_bound'))


if __name__ == '__main__':
    unittest.main()
