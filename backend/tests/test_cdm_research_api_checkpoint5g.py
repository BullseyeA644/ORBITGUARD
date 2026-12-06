"""Checkpoint 5G: API boundary tests; no real operator keys or network I/O."""
from __future__ import annotations

import hashlib
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.coordination import _authenticated_operator
from app.api.cdm_research import router
from test_cdm_pc_checkpoint5f import research_message


PATH = '/api/v1/cdm/research/pc'


class TestCDMResearchAPI(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.dependency_overrides[_authenticated_operator] = lambda: 'TEST_OPERATOR'
        self.client = TestClient(self.app)
        self.message = research_message()

    def tearDown(self):
        self.client.close()
        self.app.dependency_overrides.clear()

    def payload(self, **changes):
        data = {
            'cdm_kvn': self.message,
            'hard_body_radius_m': 2.0,
            'radius_provenance': 'synthetic_test_radius_only',
            'assume_independent_position_errors': True,
        }
        data.update(changes)
        return data

    def test_auth_required_before_processing(self):
        def deny():
            raise HTTPException(status_code=401, detail='Authentication required')
        self.app.dependency_overrides[_authenticated_operator] = deny
        with patch('app.api.cdm_research.evaluate_cdm_pc') as compute:
            response = self.client.post(PATH, json=self.payload())
        self.assertEqual(response.status_code, 401)
        compute.assert_not_called()

    def test_v1_valid_research_pc_and_provenance(self):
        response = self.client.post(PATH, json=self.payload())
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(response.headers.get('cache-control'), 'no-store')
        self.assertEqual(body['input_sha256'], hashlib.sha256(self.message.encode('ascii')).hexdigest())
        self.assertEqual(body['cdm_validation']['input_type'], 'CCSDS_CDM_KVN_1.0')
        self.assertEqual(body['status'], 'research_estimate_unverified_input')
        self.assertFalse(body['operational_clearance'])
        self.assertFalse(body['automatic_maneuver_recommendation'])
        self.assertTrue(body['assumed_independent_position_errors'])
        self.assertGreater(body['computed_collision_probability'], 0)
        self.assertLessEqual(body['computed_collision_probability'], 1)
        self.assertEqual(body['provider_reported_collision_probability'], 1e-6)
        self.assertNotEqual(body['computed_collision_probability'], 1e-6)
        self.assertNotIn('cdm_kvn', body)
        self.assertNotIn('objects', body)
        self.assertEqual(body['data_provenance']['provider_signature_verified'], False)

    def test_v2_supported_without_changing_v1(self):
        msg = research_message('2.0')
        response = self.client.post(PATH, json=self.payload(cdm_kvn=msg))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['cdm_validation']['input_type'], 'CCSDS_CDM_KVN_2.0')
        self.assertEqual(response.json()['cdm_version'], '2.0')

    def test_rejected_cdm_reports_specific_validation_stage(self):
        response = self.client.post(PATH, json=self.payload(cdm_kvn='invalid cdm data'))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'CDM_VALIDATION_FAILED')
        self.assertEqual(response.headers['cache-control'], 'no-store')

    def test_bad_geometry_rejects_pc_instead_of_reporting_risk(self):
        bad = self.message.replace('MISS_DISTANCE = 10.0 [m]', 'MISS_DISTANCE = 2000.0 [m]')
        response = self.client.post(PATH, json=self.payload(cdm_kvn=bad))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'RESEARCH_PC_NOT_COMPUTABLE')
        self.assertNotIn('computed_collision_probability', response.json())

    def test_independence_opt_in_mandatory(self):
        response = self.client.post(PATH, json=self.payload(assume_independent_position_errors=False))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'RESEARCH_PC_NOT_COMPUTABLE')
        data = self.payload()
        del data['assume_independent_position_errors']
        response = self.client.post(PATH, json=data)
        self.assertEqual(response.status_code, 422)

    def test_radius_and_source_required(self):
        for changes in (
            {'hard_body_radius_m': 0},
            {'hard_body_radius_m': -2},
            {'radius_provenance': ' '},
            {'hard_body_radius_m': 'nonnumeric'},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.client.post(PATH, json=self.payload(**changes)).status_code, 422)

    def test_unknown_body_fields_rejected(self):
        response = self.client.post(PATH, json=self.payload(verified_provider=True))
        self.assertEqual(response.status_code, 422)

    def test_xml_is_not_kvn(self):
        response = self.client.post(PATH, json=self.payload(cdm_kvn='<cdm>test</cdm>'))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'CDM_VALIDATION_FAILED')

    def test_input_size_bound(self):
        large = 'X' * 1_000_001
        response = self.client.post(PATH, json=self.payload(cdm_kvn=large))
        self.assertEqual(response.status_code, 422)

    def test_openapi_exposes_only_post(self):
        paths = self.client.get('/openapi.json').json()['paths']
        self.assertIn(PATH, paths)
        self.assertIn('post', paths[PATH])
        self.assertNotIn('get', paths[PATH])


if __name__ == '__main__':
    unittest.main()
