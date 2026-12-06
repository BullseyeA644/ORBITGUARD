from copy import deepcopy
from fastapi import Response
from app.api.cdm_research import CDMResearchPcRequest

def test_three_sigma_scenarios(monkeypatch):
    from app.api import cdm_covariance_sensitivity as module
    sample = {'input_sha256':'abc','message_id':'M','object_states_frame':'GCRF','objects':[{'covariance_rtn_6x6_si': [[1 if i==j else 0 for j in range(6)] for i in range(6)]} for _ in range(2)]}
    monkeypatch.setattr(module,'parse_cdm_kvn',lambda _:deepcopy(sample))
    calls=[]
    def fake_eval(scenario,**kwargs):
        calls.append(scenario['objects'][0]['covariance_rtn_6x6_si'][0][0])
        return {'status':'research_estimate_unverified_input','computed_collision_probability':0.1,'encounter_covariance_2x2_m2':[[1,0],[0,1]],'projected_miss_distance_m':10}
    monkeypatch.setattr(module,'evaluate_cdm_pc_with_tail_diagnostic',fake_eval)
    req = CDMResearchPcRequest(cdm_kvn='dummy',hard_body_radius_m=2,radius_provenance='synthetic',assume_independent_position_errors=True)
    out=module.covariance_sensitivity(req, Response(), operator_id='operator_a')
    assert calls == [0.25,1.0,4.0]
    assert [x['sigma_multiplier'] for x in out['rows']] == [0.5,1.0,2.0]
    assert out['operational_clearance'] is False
    assert out['automatic_maneuver_recommendation'] is False
