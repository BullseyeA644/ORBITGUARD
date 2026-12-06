from app.services.multi_source_decision_support import build_decision_support

def test_baseline_values_are_absolute_not_zero_deltas():
    def case(name, a, b, available=True):
        if not available:
            return {"case":name, "comparison":{"available":False, "reason":"Missing intent"}}
        return {"case":name, "comparison":{"available":True}, "nominal_source":{"closest_approach":{"miss_distance_m":a}}, "alternative_source":{"closest_approach":{"miss_distance_m":b}}}
    data={"event_id":"DEMO-TEST", "event_version":2, "demo_screening_threshold_m":100,
          "cases":[case("neither",32.660,203.961),case("operator_a_only",69.065,314.019),case("operator_b_only",0,0,False),case("both",0,0,False)],
          "summary":{"threshold_classification_disagreements":1}}
    result=build_decision_support(data)
    base,only_a,only_b,_=result['case_assessments']
    assert base['absolute_miss_distance_m']=={'nominal':32.660,'alternate':203.961}
    assert base['geometric_improvement_m'] is None
    assert round(only_a['geometric_improvement_m']['nominal'],3)==36.405
    assert only_b['available'] is False
    assert only_b['geometric_improvement_m'] is None
