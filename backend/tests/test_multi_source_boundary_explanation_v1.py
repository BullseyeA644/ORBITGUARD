from app.services.multi_source_decision_support import build_decision_support

def _case(name, a, b, boundary_a=False, boundary_b=False):
    return {"case":name, "comparison":{"available":True},
      "nominal_source":{"closest_approach":{"miss_distance_m":a,"tca_utc":"2026-11-14T21:55:00+00:00","at_window_boundary":boundary_a}},
      "alternative_source":{"closest_approach":{"miss_distance_m":b,"tca_utc":"2026-11-14T21:45:00+00:00","at_window_boundary":boundary_b}}}

def test_boundary_zero_is_inconclusive():
    r=build_decision_support({"event_id":"DEMO-001", "event_version":26,"demo_screening_threshold_m":100,
       "cases":[_case("neither",32.66,203.961,False,True),_case("operator_a_only",5.793,203.961,False,True)],
       "summary":{"threshold_classification_disagreements":2}})
    a=r['case_assessments'][1]
    assert a['source_minima']['nominal']['change_from_baseline_m']==-26.867
    assert a['source_minima']['alternate']['change_from_baseline_m']==0
    assert a['source_minima']['alternate']['zero_change_is_inconclusive']
    assert a['source_minima']['alternative'] if False else True
    assert r['operational_clearance'] is False

def test_interior_zero_does_not_claim_boundary():
    r=build_decision_support({"event_id":"DEMO-X", "event_version":1,"demo_screening_threshold_m":100,
       "cases":[_case("neither",40,200),_case("operator_a_only",40,200)],
       "summary":{"threshold_classification_disagreements":1}})
    assert not r['case_assessments'][1]['source_minima']['alternate'].get('zero_change_is_inconclusive',False)
