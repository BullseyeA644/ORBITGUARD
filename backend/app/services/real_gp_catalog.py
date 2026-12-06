"""Step 43: provenance-preserving, rate-limited CelesTrak GP station catalogue.

Separate from ORBITGUARD's synthetic DEMO events, GCRS two-body states,
conjunction assessments and operator-submitted maneuver intents.

GP/OMM EPOCH is an orbital element reference epoch, not an observation time.
No covariance, independent provider verification, or collision probability is inferred.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import JSONDecodeError
import json
import os
from pathlib import Path
from threading import Lock
from typing import Callable

import httpx

GROUP = "STATIONS"
SOURCE_ID = "celestrak_gp_stations"
PROVIDER_URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=STATIONS&FORMAT=JSON"
MIN_REFRESH = timedelta(hours=2)
MAX_RESPONSE_BYTES = 3_000_000
_STORE_LOCK = Lock()


class ProviderFetchError(RuntimeError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_time(value: str | None) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def cache_directory() -> Path:
    explicit = os.environ.get("ORBITGUARD_REAL_GP_CACHE_DIR")
    if explicit:
        return Path(explicit).resolve()
    # .../backend/app/services/real_gp_catalog.py -> .../backend/data
    return Path(__file__).resolve().parents[2] / "data" / "real_gp_cache"


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(temp, path)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _atomic_bytes(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_bytes(raw)
        os.replace(temp, path)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _provider_fetch() -> tuple[int, bytes]:
    """Single fixed-provider request. Never follow redirects or retry non-200."""
    try:
        with httpx.Client(timeout=20.0, follow_redirects=False, headers={
            "Accept": "application/json", "User-Agent": "OrbitGuardResearchPrototype/1.0 (GP cache 2h)"
        }) as client:
            with client.stream("GET", PROVIDER_URL) as response:
                if response.status_code != 200:
                    return response.status_code, b""
                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > MAX_RESPONSE_BYTES:
                        raise ProviderFetchError("Provider response exceeded the configured size limit")
                return 200, bytes(content)
    except httpx.RequestError as exc:
        raise ProviderFetchError("CelesTrak request failed; check network access") from exc


def _validated_raw(raw: bytes) -> list[dict]:
    try:
        data = json.loads(raw)
    except (JSONDecodeError, UnicodeDecodeError) as exc:
        raise ProviderFetchError("CelesTrak response was not valid JSON") from exc
    if not isinstance(data, list) or not data:
        raise ProviderFetchError("CelesTrak returned no GP station records")
    accepted = []
    seen = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            norad_id = int(item["NORAD_CAT_ID"])
            mean_motion = float(item["MEAN_MOTION"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        epoch = parse_time(item.get("EPOCH"))
        if not (0 < norad_id < 1_000_000_000 and 0 < mean_motion < 100 and epoch is not None):
            continue
        if norad_id in seen:
            continue
        seen.add(norad_id)
        accepted.append(item)
    if not accepted:
        raise ProviderFetchError("Provider response contained no valid OMM records")
    return accepted


def _record_view(raw: dict, now: datetime) -> dict:
    epoch = parse_time(raw.get("EPOCH"))
    age_h = (now - epoch).total_seconds() / 3600 if epoch else None
    if age_h is None:
        epoch_category = "unknown"
    elif age_h < 0:
        epoch_category = "epoch_in_future"
    elif age_h <= 48:
        epoch_category = "epoch_within_48h"
    else:
        epoch_category = "epoch_older_than_48h"

    def value(key: str):
        try:
            result = float(raw[key])
            return result if -1e12 < result < 1e12 else None
        except (KeyError, ValueError, TypeError, OverflowError):
            return None

    return {
        "norad_id": int(raw["NORAD_CAT_ID"]),
        "name": str(raw.get("OBJECT_NAME") or f"Object {raw['NORAD_CAT_ID']}")[:160],
        "element_epoch_utc": stamp(epoch),
        "element_epoch_age_hours": round(age_h, 3),
        "element_epoch_category": epoch_category,
        "inclination_deg": value("INCLINATION"),
        "eccentricity": value("ECCENTRICITY"),
        "raan_deg": value("RA_OF_ASC_NODE"),
        "argument_of_perigee_deg": value("ARG_OF_PERICENTER"),
        "mean_anomaly_deg": value("MEAN_ANOMALY"),
        "mean_motion_rev_per_day": value("MEAN_MOTION"),
        "bstar": value("BSTAR"),
        "ephemeris_type": "OMM GP elements for SGP4",
        "reported_covariance": None,
        "observation_timestamp_utc": None,
        "independent_source_verified": False,
    }


def _snapshot_response(snapshot: dict, state: dict, now: datetime, cache_state: str) -> dict:
    records = [_record_view(x, now) for x in snapshot["records"]]
    fetched = parse_time(snapshot.get("fetched_at_utc"))
    fetched_age_h = (now - fetched).total_seconds() / 3600 if fetched else None
    return {
        "schema_version": 1,
        "mode": "real_gp_catalog_only",
        "source_id": SOURCE_ID,
        "provider": "CelesTrak",
        "provider_url": PROVIDER_URL,
        "provider_format": "OMM-keyed JSON general perturbations elements",
        "group": GROUP,
        "cache_status": cache_state,
        "fetched_at_utc": snapshot.get("fetched_at_utc"),
        "fetch_age_hours": round(fetched_age_h, 3) if fetched_age_h is not None else None,
        "last_fetch_error": state.get("last_error"),
        "next_provider_request_after_utc": state.get("next_allowed_at_utc"),
        "response_sha256": snapshot.get("response_sha256"),
        "object_count": len(records),
        "rejected_record_count": snapshot.get("rejected_record_count", 0),
        "records": sorted(records, key=lambda x: x["norad_id"]),
        "provenance": {
            "source_independence": "single_aggregator_not_independent_source_verification",
            "element_epoch_is_observation_time": False,
            "retrieval_time_is_observation_time": False,
            "covariance_available": False,
            "collision_probability_available": False,
            "connected_to_synthetic_event": False,
            "representation": "Mean orbital elements for SGP4, not GCRS state vectors",
            "refresh_policy": "At most one provider request per two hours. No retry on HTTP errors.",
            "element_epoch_categories_are_descriptive_not_safety_gates": True,
        },
    }


def get_station_catalog(*, now: datetime | None = None,
                        store_dir: Path | None = None,
                        fetcher: Callable[[], tuple[int, bytes]] | None = None) -> dict:
    """Return cached real GP elements; fetch at most once per 2h.

    Tests inject a fake fetcher. Network access occurs only if cache is absent
    or at least two hours passed since the last attempted provider request.
    """
    now = now or utc_now()
    if now.tzinfo is None:
        raise ValueError("Current time needs timezone information")
    now = now.astimezone(timezone.utc)
    folder = Path(store_dir) if store_dir is not None else cache_directory()
    request_provider = fetcher if fetcher is not None else _provider_fetch
    snapshot_file = folder / "celestrak_gp_stations_snapshot.json"
    state_file = folder / "celestrak_gp_stations_fetch_state.json"
    raw_file = folder / "celestrak_gp_stations_original_response.json"

    with _STORE_LOCK:
        snapshot = _read_json(snapshot_file)
        state = _read_json(state_file) or {}
        # Reject corrupt cached data instead of displaying an invented successful fetch.
        if snapshot is not None:
            if (snapshot.get("source_id") != SOURCE_ID
                or not isinstance(snapshot.get("records"), list)
                or not snapshot["records"]):
                snapshot = None
        if snapshot is not None:
            try:
                original = raw_file.read_bytes()
                if sha256(original).hexdigest() != snapshot.get("response_sha256"):
                    snapshot = None
            except OSError:
                snapshot = None
        last = parse_time(state.get("last_attempt_at_utc"))
        if last is not None and now - last < MIN_REFRESH:
            if snapshot is not None:
                return _snapshot_response(snapshot, state, now,
                                          "stale_after_error" if state.get("last_error") else "cached")
            raise ProviderFetchError("No cached GP data. Provider request already attempted within the two-hour interval.")

        # Record request attempt before issuing network request. Persistent even
        # if HTTP/non-200 or network errors occur. Do not hammer provider.
        state["last_attempt_at_utc"] = stamp(now)
        state["next_allowed_at_utc"] = stamp(now + MIN_REFRESH)
        state["last_error"] = None
        _atomic_json(state_file, state)
        try:
            status, raw = request_provider()
            if status != 200:
                raise ProviderFetchError(f"CelesTrak returned HTTP {status}. Automatic retry disabled.")
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ProviderFetchError("Provider response exceeded the configured size limit")
            records = _validated_raw(raw)
            data = {
                "source_id": SOURCE_ID,
                "fetched_at_utc": stamp(now),
                "response_sha256": sha256(raw).hexdigest(),
                "rejected_record_count": max(0, len(json.loads(raw)) - len(records)),
                "records": records,
            }
            _atomic_bytes(raw_file, raw)
            _atomic_json(snapshot_file, data)
            state["last_success_at_utc"] = stamp(now)
            state["last_error"] = None
            _atomic_json(state_file, state)
            return _snapshot_response(data, state, now, "fetched")
        except (ProviderFetchError, OSError, ValueError) as exc:
            state["last_error"] = str(exc)
            _atomic_json(state_file, state)
            if snapshot is not None:
                return _snapshot_response(snapshot, state, now, "stale_after_error")
            raise ProviderFetchError(str(exc)) from exc
