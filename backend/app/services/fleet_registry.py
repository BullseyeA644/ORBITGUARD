"""Step 35A: ownership inventory for the synthetic ten-object catalogue.

Only A1/B1 support existing maneuver coordination endpoints. Registering an
owner here does not enable maneuvers for an unrelated event pair. This file
contains no real space-object catalogue data or operational authorization.
"""

FLEET = (
    {"norad_id": 10001, "code": "A1", "operator_id": "operator_a", "kind": "satellite"},
    {"norad_id": 10002, "code": "B1", "operator_id": "operator_b", "kind": "satellite"},
    {"norad_id": 10003, "code": "A2", "operator_id": "operator_a", "kind": "satellite"},
    {"norad_id": 10004, "code": "A3", "operator_id": "operator_a", "kind": "satellite"},
    {"norad_id": 10005, "code": "B2", "operator_id": "operator_b", "kind": "satellite"},
    {"norad_id": 10006, "code": "B3", "operator_id": "operator_b", "kind": "satellite"},
    {"norad_id": 90001, "code": "D1", "operator_id": None, "kind": "debris"},
    {"norad_id": 90002, "code": "D2", "operator_id": None, "kind": "debris"},
    {"norad_id": 90003, "code": "D3", "operator_id": None, "kind": "debris"},
    {"norad_id": 90004, "code": "D4", "operator_id": None, "kind": "debris"},
)

OWNED_SATELLITES = {
    entry["norad_id"]: entry["operator_id"]
    for entry in FLEET if entry["operator_id"] is not None
}
