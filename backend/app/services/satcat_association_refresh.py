"""Rate-limited, fail-open SATCAT station-association metadata refresh.

CelesTrak SATCAT ORBIT_TYPE=DOC + numeric ORBIT_CENTER is provider evidence
of docking to the catalogued parent; it is not independently confirmed
physical docking telemetry. Other objects never become members by geometry.

A failed refresh preserves the previous snapshot. Once aged beyond 24 hours,
station_associations.load_station_associations() stops accepting the snapshot.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import Lock

from app.services.station_associations import DEFAULT_MANIFEST, _parse_utc

SOURCE_URL = "https://celestrak.org/satcat/records.php?GROUP=STATIONS&FORMAT=JSON"
REFRESH_INTERVAL = timedelta(hours=6)
MAX_RESPONSE_BYTES = 3_000_000
_STATE_PATH = DEFAULT_MANIFEST.with_name("station_associations_refresh_state.json")
_RAW_PATH = DEFAULT_MANIFEST.with_name("station_associations_satcat_source.json")
_REFRESH_LOCK = Lock()


class StationAssociationRefreshError(RuntimeError):
    pass


def _atomic_bytes(path: Path, body: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_bytes(body)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _atomic_json(path: Path, value: dict):
    _atomic_bytes(path, json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (ValueError, OSError):
        return {}


def _fetch_satcat() -> tuple[int, bytes]:
    import httpx
    try:
        with httpx.Client(timeout=20, follow_redirects=False,
                          headers={"Accept": "application/json",
                                   "User-Agent": "OrbitGuardResearchPrototype/1.0 (SATCAT association cache 6h)"}) as client:
            with client.stream("GET", SOURCE_URL) as response:
                if response.status_code != 200:
                    return response.status_code, b""
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise StationAssociationRefreshError("SATCAT response size limit exceeded")
                return 200, bytes(body)
    except httpx.RequestError as exc:
        raise StationAssociationRefreshError("SATCAT request failed") from exc


def _positive_id(value):
    if isinstance(value, bool):
        raise ValueError("Boolean catalogue ID")
    if isinstance(value, str) and not value.isdecimal():
        raise ValueError("Invalid catalogue ID")
    value = int(value)
    if value <= 0 or value >= 1_000_000_000:
        raise ValueError("Catalogue ID out of range")
    return value


def _parse_satcat(raw: bytes, as_of: datetime) -> dict:
    """Require an internally consistent parent relation from authoritative fields."""
    if len(raw) > MAX_RESPONSE_BYTES:
        raise StationAssociationRefreshError("SATCAT response size limit exceeded")
    try:
        records = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise StationAssociationRefreshError("Invalid SATCAT JSON") from exc
    if not isinstance(records, list) or len(records) < 2:
        raise StationAssociationRefreshError("SATCAT station list empty or invalid")
    indexed = {}
    try:
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("Invalid SATCAT row")
            norad_id = _positive_id(record["NORAD_CAT_ID"])
            if norad_id in indexed:
                raise ValueError("Duplicate SATCAT identity")
            typ = record.get("ORBIT_TYPE")
            center = record.get("ORBIT_CENTER")
            if typ not in ("DOC", "ORB", "LAN", "IMP", "R/T"):
                raise ValueError("Unknown orbit type")
            indexed[norad_id] = (typ, center)
        members_by_root = {}
        for norad_id, (typ, center) in indexed.items():
            if typ != "DOC":
                continue
            root = _positive_id(center)
            if root == norad_id:
                raise ValueError("Self docking relation")
            # A parent must be present in the same SATCAT response and be
            # reported as an Earth-orbiting assembly, not a docking chain.
            if indexed.get(root) != ("ORB", "EA"):
                continue  # unresolved association, do not suppress alerts
            members_by_root.setdefault(root, []).append(norad_id)
        if not members_by_root:
            raise ValueError("No usable SATCAT docking relationships")
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        raise StationAssociationRefreshError("Invalid or unsupported SATCAT association fields") from exc
    return {
        "schema_version": 1,
        "provider": "CelesTrak",
        "evidence_type": "satcat_orbit_type_and_center",
        "source_url": SOURCE_URL,
        "as_of_utc": as_of.astimezone(timezone.utc).isoformat(),
        "source_response_sha256": sha256(raw).hexdigest(),
        "note": "Provider-reported SATCAT docking metadata at retrieval time, not independently verified attachment or measurement timestamps.",
        "assemblies": [
            {"root_norad_id": root, "member_norad_ids": sorted(members), "assembly_name": "SATCAT parent"}
            for root, members in sorted(members_by_root.items())
        ],
    }


def refresh_station_associations_if_due(
    now: datetime,
    *,
    manifest_path: Path | None = None,
    state_path: Path | None = None,
    raw_path: Path | None = None,
    fetcher=None,
) -> str:
    """Refresh at most every 6h. Never break real-data screening on failure.

    This function is sync because the FastAPI endpoint already invokes the
    screening service inside run_in_threadpool.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone aware")
    now = now.astimezone(timezone.utc)
    manifest = Path(manifest_path) if manifest_path is not None else DEFAULT_MANIFEST
    state_file = Path(state_path) if state_path is not None else _STATE_PATH
    raw_file = Path(raw_path) if raw_path is not None else _RAW_PATH
    with _REFRESH_LOCK:
        state = _read_json(state_file)
        try:
            attempted = _parse_utc(state.get("last_attempt_at_utc"))
        except (ValueError, TypeError):
            attempted = None
        if attempted is not None and timedelta(0) <= now - attempted < REFRESH_INTERVAL:
            return "rate_limited_cached"
        state["last_attempt_at_utc"] = now.isoformat()
        state["next_allowed_at_utc"] = (now + REFRESH_INTERVAL).isoformat()
        # Keep a persisted attempt even on network failure.
        try:
            _atomic_json(state_file, state)
        except OSError:
            return "refresh_state_write_failed"
        try:
            status, raw = (fetcher or _fetch_satcat)()
            if status != 200:
                raise StationAssociationRefreshError(f"SATCAT HTTP {status}")
            snapshot = _parse_satcat(raw, now)
            # Only replace the manifest after parsing and checking consistency.
            # Save raw evidence first, then atomic snapshot. A write failure
            # leaves the previous manifest, which later expires fail-open.
            _atomic_bytes(raw_file, raw)
            _atomic_json(manifest, snapshot)
            state["last_success_at_utc"] = now.isoformat()
            state["last_error"] = None
            _atomic_json(state_file, state)
            return "refreshed_satcat"
        except (StationAssociationRefreshError, OSError, ValueError, TypeError) as exc:
            state["last_error"] = str(exc)[:160]
            try:
                _atomic_json(state_file, state)
            except OSError:
                pass
            return "refresh_failed_kept_previous_evidence"
