"""Checkpoint 5L: API boundary tests for numerical-underflow diagnostics.

All fixture CDMs are synthetic. Nothing in this suite certifies real Pc risk.
"""
from __future__ import annotations

import hashlib
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.coordination import _authenticated_operator
from app.api.cdm_research import router
from app.services.cdm_probability import PcValidationError
from app.services.cdm_tail_diagnostic import UNDERFLOW_ERROR
from test_cdm_pc_checkpoint5f import research_message

PATH = '/api/v1/cdm/research/pc'


class TestCDMTailResearchAPI(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.dependency_overrides[_authenticated_operator] = lambda: 'TEST_OPERATOR'
        self.client = TestClient(self.app)
        self.normal = research_message()
        self.tail = self.normal.replace(
            'MISS_DISTANCE = 10.0 [m]', 'MISS_DISTANCE = 2000.0 [m]'
        ).replace('X = 7000.01 [km]', 'X = 7002.0 [km]')

    def tearDown(self):
        self.client.close()
        self.app.dependency_overrides.clear()

    def payload(self, message=None, **changes):
        data = {
            'cdm_kvn': self.normal if message is None else message,
            'hard_body_radius_m': 2.0,
            'radius_provenance': 'synthetic_test_radius_only',
            'assume_independent_position_errors': True,
        }
        data.update(changes)
        return data

    def test_normal_pc_contract_unchanged(self):
        response = self.client.post(PATH, json=self.payload())
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body['status'], 'research_estimate_unverified_input')
        self.assertAlmostEqual(body['computed_collision_probability'], .014713241588258485, places=9)
        self.assertEqual(body['provider_reported_collision_probability'], 1e-6)
        self.assertNotIn('log10_probability_upper_bound', body)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertFalse(body['operational_clearance'])
        self.assertFalse(body['automatic_maneuver_recommendation'])

    def test_extreme_tail_returns_bound_not_zero_probability(self):
        response = self.client.post(PATH, json=self.payload(self.tail))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body['status'], 'numerically_unresolvable')
        self.assertIsNone(body['computed_collision_probability'])
        self.assertLess(body['log10_probability_upper_bound'], -325)
        self.assertFalse(body['bound_is_probability_estimate'])
        self.assertFalse(body['operational_clearance'])
        self.assertFalse(body['automatic_maneuver_recommendation'])
        self.assertEqual(body['provider_reported_collision_probability'], 1e-6)
        self.assertEqual(body['cdm_validation']['reported_miss_distance_m'], 2000)
        self.assertEqual(body['input_sha256'], hashlib.sha256(self.tail.encode('ascii')).hexdigest())
        self.assertEqual(body['cdm_validation']['input_sha256'], body['input_sha256'])
        self.assertNotIn('cdm_kvn', body)
        self.assertNotIn('objects', body)
        self.assertEqual(response.headers['cache-control'], 'no-store')

    def test_missing_auth_blocks_calculation(self):
        def deny():
            raise HTTPException(status_code=401, detail='Authentication required')
        self.app.dependency_overrides[_authenticated_operator] = deny
        with patch('app.api.cdm_research.evaluate_cdm_pc') as compute:
            response = self.client.post(PATH, json=self.payload(self.tail))
        self.assertEqual(response.status_code, 401)
        compute.assert_not_called()

    def test_invalid_cdm_keeps_validation_code(self):
        response = self.client.post(PATH, json=self.payload('bad input'))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'CDM_VALIDATION_FAILED')
        self.assertEqual(response.headers['cache-control'], 'no-store')

    def test_invalid_geometry_does_not_become_tail(self):
        message = self.normal.replace(
            'MISS_DISTANCE = 10.0 [m]', 'MISS_DISTANCE = 2000.0 [m]'
        )
        response = self.client.post(PATH, json=self.payload(message))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'RESEARCH_PC_NOT_COMPUTABLE')

    def test_itrf_is_not_auto_transformed(self):
        message = self.normal.replace('REF_FRAME = GCRF', 'REF_FRAME = ITRF')
        response = self.client.post(PATH, json=self.payload(message))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'RESEARCH_PC_NOT_COMPUTABLE')

    def test_independence_assumption_still_required(self):
        response = self.client.post(PATH, json=self.payload(
            self.tail, assume_independent_position_errors=False))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'RESEARCH_PC_NOT_COMPUTABLE')

    def test_nonunderflow_numerical_failure_does_not_become_tail(self):
        with patch('app.services.cdm_tail_diagnostic.evaluate_cdm_pc',
                   side_effect=PcValidationError('Numerical collision probability integration failed')):
            response = self.client.post(PATH, json=self.payload(self.tail))
        self.assertEqual(response.status_code, 422)
        self.assertIn('integration failed', response.json()['detail']['message'])

    def test_weak_bound_does_not_mask_solver_failure(self):
        # A simulated spurious zero on an ordinary encounter must remain an error.
        with patch('app.services.cdm_tail_diagnostic.evaluate_cdm_pc',
                   side_effect=PcValidationError(UNDERFLOW_ERROR)):
            response = self.client.post(PATH, json=self.payload())
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['detail']['code'], 'RESEARCH_PC_NOT_COMPUTABLE')


if __name__ == '__main__':
    unittest.main()
