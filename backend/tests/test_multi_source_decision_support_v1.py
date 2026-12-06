import unittest
import numpy as np
from app.services.orbit_state_consistency import compare_independent_positions
from app.services.multi_source_decision_support import build_decision_support


def case(name, x, y, available=True):
    if not available:
        return {"case": name, "comparison": {"available": False, "reason": "Missing intent"}}
    return {"case": name, "comparison": {"available": True}, "nominal_source": {"closest_approach": {"miss_distance_m": x}}, "alternative_source": {"closest_approach": {"miss_distance_m": y}}}


class ResearchDecisionTests(unittest.TestCase):
    def test_both_sources_improve(self):
        result = build_decision_support({"event_id": "TEST", "event_version": 2,"demo_screening_threshold_m":100,
            "cases": [case("neither",40,285), case("operator_a_only",69,314),case("operator_b_only",0,0,False),case("both",0,0,False)],
            "summary": {"threshold_classification_disagreements":2}})
        a = result['case_assessments'][1]
        self.assertEqual(a['consistency'], 'increases_separation_in_both')
        self.assertEqual(a['geometric_improvement_m'], {'nominal':29.0,'alternate':29.0})
        self.assertTrue(a['still_below_demo_threshold']['nominal'])
        self.assertFalse(result['operational_clearance'])
        self.assertEqual(result['case_assessments'][2]['consistency'], 'not_evaluable')

    def test_mixed_effect(self):
        r=build_decision_support({'event_id':'X','event_version':0,'demo_screening_threshold_m':100,
            'cases':[case('neither',40,285),case('operator_a_only',90,200)],'summary':{'threshold_classification_disagreements':1}})
        self.assertEqual(r['case_assessments'][1]['consistency'],'mixed_effect_or_no_improvement')

    def test_mahalanobis_zero(self):
        r=compare_independent_positions(a_m=[0,0,0],b_m=[0,0,0],covariance_a_m2=np.eye(3),covariance_b_m2=np.eye(3),independent_errors_assumed=True,same_epoch=True,same_frame=True,frame='GCRS',evidence='synthetic fixture')
        self.assertEqual(r['squared_mahalanobis_distance'],0)
        self.assertTrue(r['consistent_at_95_percent'])
        self.assertEqual(r['chi_square_upper_tail_p_value'],1)

    def test_mahalanobis_inconsistent(self):
        r=compare_independent_positions(a_m=[20,0,0],b_m=[0,0,0],covariance_a_m2=np.eye(3),covariance_b_m2=np.eye(3),independent_errors_assumed=True,same_epoch=True,same_frame=True,frame='GCRS',evidence='synthetic fixture')
        self.assertFalse(r['consistent_at_95_percent'])

    def test_rejects_unknown_correlation(self):
        with self.assertRaises(ValueError):
            compare_independent_positions(a_m=[0,0,0],b_m=[0,0,0],covariance_a_m2=np.eye(3),covariance_b_m2=np.eye(3),independent_errors_assumed=False,same_epoch=True,same_frame=True,frame='GCRS',evidence='synthetic fixture')

    def test_rejects_indefinite_covariance(self):
        with self.assertRaises(ValueError):
            compare_independent_positions(a_m=[0,0,0],b_m=[0,0,0],covariance_a_m2=[[1,0,0],[0,-1,0],[0,0,1]],covariance_b_m2=np.eye(3),independent_errors_assumed=True,same_epoch=True,same_frame=True,frame='GCRS',evidence='synthetic fixture')

    def test_rejects_non_synthetic_provenance(self):
        with self.assertRaises(ValueError):
            compare_independent_positions(a_m=[0,0,0],b_m=[0,0,0],covariance_a_m2=np.eye(3),covariance_b_m2=np.eye(3),independent_errors_assumed=True,same_epoch=True,same_frame=True,frame='GCRS',evidence='real CelesTrak')

if __name__ == '__main__': unittest.main()
