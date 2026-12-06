"""Time-limited CelesTrak station-association snapshots.

This module is deliberately independent of GP/OMM orbital ingestion.
The station table's 'Latest Data' ISS/CSS marker is provider-reported
association evidence, not independently verified docking telemetry.
Missing, malformed, or expired snapshots never suppress review.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import json
from hashlib import sha256
from pathlib import Path

MAX_ASSOCIATION_AGE_HOURS = 24
DEFAULT_MANIFEST = Path(__file__).resolve().parents[2] / "data" / "station_associations_snapshot.json"


def _parse_utc(value):
    if not isinstance(value, str):
        raise ValueError("Missing UTC timestamp")
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("Association timestamp must have timezone")
    return instant.astimezone(timezone.utc)


def load_station_associations(now: datetime, path: Path | None = None) -> dict:
    """Return a mapping of documented parent assembly per NORAD ID.

    Returns an empty mapping on any metadata problem. A missing/malformed
    reference must NOT suppress independent-pair alerting.
    """
    path = Path(path) if path is not None else DEFAULT_MANIFEST
    result = {
        "status": "missing",
        "groups": {},
        "source_url": None,
        "as_of_utc": None,
        "provider": None,
    }
    if not path.is_file():
        return result
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema_version") != 1:
            raise ValueError("Unsupported association snapshot schema")
        if data.get("provider") != "CelesTrak" or data.get("evidence_type") not in (
            "station_table_latest_data_association", "satcat_orbit_type_and_center"
        ):
            raise ValueError("Unrecognized association evidence")
        source_url = data.get("source_url")
        if not isinstance(source_url, str) or not source_url.startswith("https://celestrak.org/"):
            raise ValueError("Association evidence source missing")
        if data["evidence_type"] == "satcat_orbit_type_and_center":
            expected_source = "https://celestrak.org/satcat/records.php?GROUP=STATIONS&FORMAT=JSON"
            if source_url != expected_source:
                raise ValueError("Unexpected SATCAT endpoint")
            evidence_raw = path.with_name("station_associations_satcat_source.json").read_bytes()
            if sha256(evidence_raw).hexdigest() != data.get("source_response_sha256"):
                raise ValueError("Association evidence integrity check failed")
        as_of = _parse_utc(data["as_of_utc"])
        now = now.astimezone(timezone.utc)
        age = now - as_of
        if age < timedelta(0) or age > timedelta(hours=MAX_ASSOCIATION_AGE_HOURS):
            result["status"] = "expired_or_future_dated"
            result["as_of_utc"] = as_of.isoformat()
            result["source_url"] = source_url
            return result

        groups: dict[int, int] = {}
        for assembly in data["assemblies"]:
            root = int(assembly["root_norad_id"])
            members = assembly["member_norad_ids"]
            if not isinstance(members, list) or not members or root <= 0:
                raise ValueError("Invalid assembly")
            ids = [root] + [int(item) for item in members]
            if len(ids) != len(set(ids)) or any(item <= 0 for item in ids):
                raise ValueError("Repeated or invalid assembly member")
            if any(item in groups for item in ids):
                raise ValueError("Satellite assigned to two assemblies")
            for item in ids:
                groups[item] = root
        result.update(
            status="current_provider_snapshot",
            groups=groups,
            source_url=source_url,
            as_of_utc=as_of.isoformat(),
            provider="CelesTrak",
        )
        return result
    except (OSError, ValueError, TypeError, KeyError, OverflowError, AttributeError):
        result["status"] = "invalid"
        return result


def pair_association(a: int, b: int, snapshot: dict) -> int | None:
    """Return parent NORAD ID only when the dated evidence links both."""
    groups = snapshot.get("groups", {})
    return groups.get(a) if a != b and a in groups and groups.get(a) == groups.get(b) else None
