"""Synthetic fleet-pair orbits for Step 35B.

A new pair event references any one A-owned and any one B-owned satellite.
All synthetic states match the ten-object traffic catalogue. The existing
A1/B1 converging demo and older events remain unchanged. A fleet pair is NOT
necessarily a conjunction; no operational maneuvers are authorized.
"""
from datetime import datetime

from app.services.fleet_registry import OWNED_SATELLITES
from app.services.synthetic_approach import converging_pair, scenario_summary
from app.services.traffic_overview import CATALOGUE, _circular_state, _solution

FLEET_PAIR_SCENARIO = "fleet_catalog_pair_v1"


def valid_pair(a_id: int, b_id: int) -> bool:
    return (OWNED_SATELLITES.get(a_id) == "operator_a"
            and OWNED_SATELLITES.get(b_id) == "operator_b")


def get_pair_orbits(epoch: datetime, scenario_type: str,
                    a_id: int = 10001, b_id: int = 10002):
    """Return two matching GCRS solutions for a chosen pair."""
    if not valid_pair(a_id, b_id):
        raise ValueError("Choose one Operator A satellite and one Operator B satellite")
    if scenario_type != FLEET_PAIR_SCENARIO:
        if (a_id, b_id) != (10001, 10002):
            raise ValueError("Legacy and converging scenarios support only A1/B1")
        return None  # caller retains the original A1/B1 scenario factory
    base_a, base_b = converging_pair(epoch)
    states = {10001: base_a, 10002: base_b}
    for norad_id, _code, _name, _owner, _kind, elements in CATALOGUE:
        if elements is not None:
            states[norad_id] = _solution(norad_id, _circular_state(*elements), epoch)
    return states[a_id], states[b_id]


def pair_summary(epoch: datetime, scenario_type: str, a_id: int, b_id: int):
    if scenario_type == FLEET_PAIR_SCENARIO:
        return {
            "scenario_type": scenario_type,
            "pair": [a_id, b_id],
            "synthetic_demo": True,
            "note": (
                "Selected A/B fleet objects use the ten-object catalogue orbital states. "
                "A chosen pair need not be a flagged conjunction. Geometric what-if only."
            ),
        }
    return scenario_summary(epoch, scenario_type)
