"""Step 26 conservative screening tests.

Run from ORBITGUARD/backend:
    .\\venv\\Scripts\\python.exe test_screening_step26.py

No network, database, orbit propagation, or API key is required.
"""

from copy import deepcopy
from math import inf

from app.services.screening_gate import assess_conjunction_screening


def fixture(miss_km, *, boundary=False):
    return {
        "event_id": "DEMO-001",
        "event_version": 3,
        "analysis_type": "synthetic_demo_intent_reanalysis",
        "cases": [
            {
                "case": "neither",
                "available": True,
                "closest_approach": {
                    "miss_distance_km": miss_km,
                    "tca_at_window_boundary": boundary,
                },
            },
            {"case": "operator_a_only", "available": False, "closest_approach": None},
            {"case": "operator_b_only", "available": False, "closest_approach": None},
            {"case": "both", "available": False, "closest_approach": None},
        ],
    }


# A genuinely separated encounter WITH an interior TCA stays under monitoring.
far = assess_conjunction_screening(fixture(5.0))
assert far["status"] == "screening_not_flagged"
assert far["screening_triggered"] is False
assert far["automatic_maneuver_recommendation"] is False
print("Far encounter: continue monitoring, no maneuver recommendation: YES")

# Close interior TCA is flagged for review, not an automatic burn.
near = assess_conjunction_screening(fixture(0.03))
assert near["status"] == "review_required"
assert near["screening_triggered"] is True
assert near["next_action"] == "review_orbit_quality_and_uncertainty"
assert near["automatic_maneuver_recommendation"] is False
print("Close encounter: requires further assessment, not automatic burn: YES")

# A boundary TCA is incomplete even when it looks far away.
far_edge = assess_conjunction_screening(fixture(5.0, boundary=True))
assert far_edge["status"] == "window_incomplete"
assert far_edge["next_action"] == "extend_window_before_clearing"
print("Far boundary TCA: extend window rather than declare safe: YES")

# User's current demo, near and at a boundary.
current = fixture(0.033250, boundary=True)
current["cases"][1] = {
    "case": "operator_a_only",
    "available": True,
    "closest_approach": {
        "miss_distance_km": 0.020972,
        "tca_at_window_boundary": False,
    },
}
result = assess_conjunction_screening(current)
assert result["status"] == "review_required_window_incomplete"
assert result["window_incomplete"] is True
assert result["case_comparisons"][1]["effect"] == "smaller_separation_in_window"
assert result["case_comparisons"][1]["comparison_preliminary"] is True
assert result["automatic_maneuver_recommendation"] is False
print("Current synthetic demo: review and extend window; worse candidate shown: YES")

# Existing what-if results must NOT trigger maneuver recommendations by themselves.
what_if = fixture(5.0)
what_if["cases"][1] = {
    "case": "operator_a_only",
    "available": True,
    "closest_approach": {"miss_distance_km": 0.001, "tca_at_window_boundary": False},
}
what_if_gate = assess_conjunction_screening(what_if)
assert what_if_gate["screening_triggered"] is False
assert what_if_gate["automatic_maneuver_recommendation"] is False
print("What-if scenario never overrides baseline screening gate: YES")

# Missing or corrupt geometry is NOT a 'safe' result.
invalid = fixture(None)
assert assess_conjunction_screening(invalid)["status"] == "insufficient_data"
invalid["cases"][0]["closest_approach"]["miss_distance_km"] = inf
assert assess_conjunction_screening(invalid)["status"] == "insufficient_data"
try:
    assess_conjunction_screening(fixture(5.0), threshold_km=-1)
except ValueError:
    pass
else:
    raise AssertionError("Invalid threshold should have been rejected")
print("Invalid data and thresholds handled conservatively: YES")

print("STEP 26 SCREENING GATE TEST SUCCESSFUL!")
