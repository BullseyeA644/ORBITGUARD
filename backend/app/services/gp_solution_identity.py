"""Detect shared GP/OMM orbital solutions without inferring physical attachment.

An identical GP input signature is evidence of a repeated *orbital solution*,
not evidence that two separately catalogued objects share a physical location.
Satellite identifiers and display metadata are intentionally excluded.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation

# Inputs that establish the propagated mean orbit in the current OMM workflow.
# Mean motion derivatives are retained for audit consistency even if an SGP4
# implementation does not use them during the actual propagation.
NUMERIC_FIELDS = (
    "MEAN_MOTION", "ECCENTRICITY", "INCLINATION", "RA_OF_ASC_NODE",
    "ARG_OF_PERICENTER", "MEAN_ANOMALY", "BSTAR",
    "MEAN_MOTION_DOT", "MEAN_MOTION_DDOT",
)
# Conservatively require agreement on any contextual fields present as well.
CONTEXT_FIELDS = (
    "EPOCH", "CENTER_NAME", "REF_FRAME", "TIME_SYSTEM",
    "MEAN_ELEMENT_THEORY", "EPHEMERIS_TYPE",
)


def gp_input_signature(row: dict) -> tuple | None:
    """Return exact, normalized GP input signature or None if incomplete.

    Do not fill missing values with zero or call incomplete records equivalent.
    Exclude NORAD_CAT_ID and names, since independent catalogue identities may
    legitimately share a provider's orbital solution.
    """
    try:
        epoch = row.get("EPOCH")
        if not isinstance(epoch, str) or not epoch.strip():
            return None
        numeric = []
        for field in NUMERIC_FIELDS:
            raw = row.get(field)
            if raw is None or isinstance(raw, bool):
                return None
            value = Decimal(str(raw))
            if not value.is_finite():
                return None
            numeric.append(value.normalize())
        context = tuple(
            None if row.get(field) is None else str(row[field]).strip().upper()
            for field in CONTEXT_FIELDS
        )
        if any(v == "" for v in context if v is not None):
            return None
        return (context, tuple(numeric))
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return None


def find_shared_gp_groups(rows_by_id: dict[int, dict]) -> tuple[dict[int, str], list[dict]]:
    """Return group lookup and summary for matching, complete input signatures.

    Two records with the same signature are grouped only for data provenance.
    This does not remove either object from screening or suppress alerts.
    """
    signatures: dict[tuple, list[int]] = defaultdict(list)
    for norad_id, row in rows_by_id.items():
        signature = gp_input_signature(row)
        if signature is not None:
            signatures[signature].append(norad_id)
    groups = []
    by_id = {}
    for ids in signatures.values():
        if len(ids) < 2:
            continue
        ids = sorted(ids)
        group_id = f"shared-gp-{ids[0]}"
        for norad_id in ids:
            by_id[norad_id] = group_id
        groups.append({
            "group_id": group_id,
            "norad_ids": ids,
            "object_count": len(ids),
            "pair_count": len(ids) * (len(ids) - 1) // 2,
            "physical_association_verified": False,
        })
    groups.sort(key=lambda g: g["norad_ids"][0])
    return by_id, groups
