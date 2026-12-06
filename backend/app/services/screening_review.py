"""Read-only audience-facing classification of a real GP screening response.

All original reviewed and associated pairs remain auditable. Unverified
shared-GP orbits must not be called independent conjunction threats.
"""
from __future__ import annotations


def summarize_screening(response: dict) -> dict:
    """Summarize only returned rows; global counts come from full screening.

Do not silently imply an incomplete pair_results sample is exhaustive.
"""
    rows = response.get("pair_results", [])
    verified = []
    unverified = []
    independent = []
    boundary = []
    for row in rows:
        if row.get("excluded_from_independent_review"):
            verified.append(row)
        elif (row.get("association_status") in ("unverified_possible_shared_orbit", "association_state_mismatch")
              or row.get("exact_shared_gp_solution") or row.get("shared_gp_solution")):
            unverified.append(row)
        else:
            independent.append(row)
        if row.get("needs_further_window_extension") or row.get("needs_window_extension"):
            boundary.append(row)
    relevant = [r for r in independent if r.get("flagged_for_review")]
    return {
        "schema_version": 1,
        "mode": "screening_review_view",
        "source_mode": response.get("mode"),
        "duration_minutes": response.get("duration_minutes"),
        "input_snapshot_sha256": response.get("input_snapshot_sha256"),
        "pairs_screened_total": response.get("pairs_screened"),
        "pairs_returned_for_audit": len(rows),
        "pair_results_are_truncated": (response.get("pairs_screened") or 0) > len(rows),
        "provider_association_evidence_status": response.get("association_snapshot_status"),
        "independent_geometric_candidates_in_returned_sample": relevant,
        "unverified_shared_orbit_or_discrepancy_in_returned_sample": unverified,
        "excluded_provider_associated_in_returned_sample": verified,
        "unresolved_window_boundary_in_returned_sample": boundary,
        "global_alert_summary": response.get("alert_summary", {}),
        "independent_window_edge_pair_count": response.get("independent_window_edge_pair_count", 0),
        "interpretation": [
            "Confirmed collision risks are NOT established by geometric GP screening.",
            "Only provider-associated pairs corroborated by co-moving geometry are excluded from independent alerts.",
            "Identical GP inputs or near-identical trajectories do not prove docking; such pairs remain visible for audit.",
            "Returned pair details are a limited sample. Global counts refer to all screened pairs.",
            "Boundary minima need extended coverage; time sampling has no formal no-miss guarantee.",
        ],
    }
