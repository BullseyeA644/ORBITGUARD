"""Step 43 offline tests. No internet, user DB or DEMO event writes."""
import json
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.real_gp_catalog import (
    ProviderFetchError, get_station_catalog, parse_time, PROVIDER_URL,
)

NOW = datetime(2026, 11, 12, 10, 0, tzinfo=timezone.utc)
SAMPLE = [
    {
        "OBJECT_NAME": "DEMO FIXTURE STATION ALPHA",
        "NORAD_CAT_ID": 25544,
        "EPOCH": "2026-11-12T07:30:00.000Z",
        "MEAN_MOTION": 15.5,
        "INCLINATION": 51.6,
        "ECCENTRICITY": 0.0005,
        "RA_OF_ASC_NODE": 34.5,
        "ARG_OF_PERICENTER": 50.0,
        "MEAN_ANOMALY": 22.3,
    },
    {
        "OBJECT_NAME": "DEMO FIXTURE STATION BETA",
        "NORAD_CAT_ID": 48274,
        "EPOCH": "2026-11-08T09:00:00Z",
        "MEAN_MOTION": 15.6,
        "INCLINATION": 41.0,
    },
    {"OBJECT_NAME": "BROKEN", "NORAD_CAT_ID": "abc", "MEAN_MOTION": 0},
]
RAW = json.dumps(SAMPLE).encode("utf-8")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def main():
    require(PROVIDER_URL == "https://celestrak.org/NORAD/elements/gp.php?GROUP=STATIONS&FORMAT=JSON", "Fixed provider URL")
    require(parse_time("2026-11-12T07:30:00.000Z").tzinfo is not None, "UTC epoch parser")
    with TemporaryDirectory(prefix="orbitguard-step43-") as temp:
        root = Path(temp)
        calls = []
        def ok():
            calls.append("fetch")
            return 200, RAW
        first = get_station_catalog(now=NOW, store_dir=root, fetcher=ok)
        require(first["cache_status"] == "fetched", "First fetch must be labelled fetched")
        require(first["object_count"] == 2 and first["rejected_record_count"] == 1, "Only valid records accepted")
        require(first["response_sha256"] == sha256(RAW).hexdigest(), "Raw response fingerprint")
        require((root / "celestrak_gp_stations_original_response.json").read_bytes() == RAW,
                "Exact provider bytes saved for checksum verification")
        require(first["records"][0]["norad_id"] == 25544, "NORAD preserved")
        require(first["records"][0]["element_epoch_age_hours"] == 2.5, "Element age accurate")
        require(first["records"][1]["element_epoch_category"] == "epoch_older_than_48h", "Old epoch labelled")
        require(first["records"][0]["observation_timestamp_utc"] is None, "No fake observation time")
        require(first["provenance"]["covariance_available"] is False, "No fabricated covariance")
        require(first["provenance"]["connected_to_synthetic_event"] is False, "No synthetic mixing")
        cached = get_station_catalog(now=NOW+timedelta(minutes=20), store_dir=root, fetcher=ok)
        require(cached["cache_status"] == "cached", "Cache status")
        require(len(calls) == 1, "No second request within two hours")
        def failure():
            calls.append("failed_fetch")
            return 503, b""
        stale = get_station_catalog(now=NOW+timedelta(hours=2, seconds=1), store_dir=root, fetcher=failure)
        require(stale["cache_status"] == "stale_after_error", "On provider error use clearly marked stale data")
        require(stale["last_fetch_error"] and "503" in stale["last_fetch_error"], "Provider failure visible")
        _ = get_station_catalog(now=NOW+timedelta(hours=2, minutes=2), store_dir=root, fetcher=failure)
        require(calls.count("failed_fetch") == 1, "Do not retry provider failure")
        recovered = get_station_catalog(now=NOW+timedelta(hours=4, seconds=2), store_dir=root, fetcher=ok)
        require(recovered["cache_status"] == "fetched", "Recovery after two hours")
    with TemporaryDirectory(prefix="orbitguard-step43-error-") as temp:
        calls = []
        def no_data():
            calls.append(1)
            return 403, b""
        try:
            get_station_catalog(now=NOW, store_dir=Path(temp), fetcher=no_data)
        except ProviderFetchError:
            pass
        else:
            raise AssertionError("No cache plus HTTP 403 must fail")
        try:
            get_station_catalog(now=NOW+timedelta(minutes=10), store_dir=Path(temp), fetcher=no_data)
        except ProviderFetchError:
            pass
        else:
            raise AssertionError("No cache after failed fetch must still fail")
        require(len(calls) == 1, "No requests within two hours after error")
    with TemporaryDirectory(prefix="orbitguard-step43-bad-") as temp:
        try:
            get_station_catalog(now=NOW, store_dir=Path(temp), fetcher=lambda: (200, b'{"not": "array"}'))
        except ProviderFetchError:
            pass
        else:
            raise AssertionError("Malformed provider response must fail")
    print("STEP 43 REAL GP SOURCE, CACHE, PROVENANCE AND ERROR HANDLING SUCCESSFUL!")


if __name__ == '__main__':
    main()
