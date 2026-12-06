r"""Checkpoint 3B: SATCAT refresh and fail-open tests, entirely offline.

Run from ORBITGUARD/backend:
    .\venv\Scripts\python.exe test_satcat_refresh_checkpoint3b.py
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.satcat_association_refresh import refresh_station_associations_if_due
from app.services.station_associations import load_station_associations, pair_association

NOW = datetime(2026, 11, 13, 13, 0, tzinfo=timezone.utc)
ISS, POISK, NAUKA, DRAGON, CSS, WENTIAN = 25544, 36086, 49044, 101031, 48274, 53239


def raw_data():
    return json.dumps([
        {"NORAD_CAT_ID": ISS, "ORBIT_TYPE": "ORB", "ORBIT_CENTER": "EA"},
        {"NORAD_CAT_ID": POISK, "ORBIT_TYPE": "DOC", "ORBIT_CENTER": str(ISS)},
        {"NORAD_CAT_ID": NAUKA, "ORBIT_TYPE": "DOC", "ORBIT_CENTER": ISS},
        {"NORAD_CAT_ID": DRAGON, "ORBIT_TYPE": "ORB", "ORBIT_CENTER": "EA"},
        {"NORAD_CAT_ID": CSS, "ORBIT_TYPE": "ORB", "ORBIT_CENTER": "EA"},
        {"NORAD_CAT_ID": WENTIAN, "ORBIT_TYPE": "DOC", "ORBIT_CENTER": CSS},
    ]).encode("utf-8")


def run():
    with TemporaryDirectory(prefix="orbitguard_checkpoint3b_") as temp:
        base = Path(temp)
        manifest = base / "station_associations_snapshot.json"
        state = base / "station_associations_refresh_state.json"
        raw = base / "station_associations_satcat_source.json"
        calls = [0]
        def fake_fetch():
            calls[0] += 1
            return 200, raw_data()
        def refresh(at=NOW, fetcher=fake_fetch):
            return refresh_station_associations_if_due(
                at, manifest_path=manifest, state_path=state, raw_path=raw,
                fetcher=fetcher)

        assert refresh() == "refreshed_satcat"
        assert calls[0] == 1
        snapshot = load_station_associations(NOW, path=manifest)
        assert snapshot["status"] == "current_provider_snapshot"
        assert pair_association(ISS, POISK, snapshot) == ISS
        assert pair_association(POISK, NAUKA, snapshot) == ISS
        assert pair_association(CSS, WENTIAN, snapshot) == CSS
        print("PASS: DOC metadata groups parent and members")

        assert pair_association(ISS, DRAGON, snapshot) is None
        assert pair_association(POISK, DRAGON, snapshot) is None
        print("PASS: undocked ORB Dragon is never inferred to be docked")

        saved_raw = raw.read_bytes()
        raw.write_bytes(b"modified")
        assert load_station_associations(NOW, path=manifest)["status"] == "invalid"
        raw.write_bytes(saved_raw)
        print("PASS: altered cached provider evidence fails closed to association, open to review")

        assert refresh(NOW + timedelta(hours=1)) == "rate_limited_cached"
        assert calls[0] == 1
        print("PASS: refresh requests are rate limited to 6 hours")

        def invalid_fetch():
            return 200, b'{broken-json'
        before = manifest.read_bytes()
        assert refresh(NOW + timedelta(hours=7), fetcher=invalid_fetch) == "refresh_failed_kept_previous_evidence"
        assert manifest.read_bytes() == before
        assert load_station_associations(NOW + timedelta(hours=7), manifest)["status"] == "current_provider_snapshot"
        print("PASS: invalid response keeps previous evidence until expiry")

        assert load_station_associations(NOW + timedelta(hours=25), manifest)["status"] == "expired_or_future_dated"
        assert not load_station_associations(NOW + timedelta(hours=25), manifest)["groups"]
        print("PASS: expired metadata fails open after 24 hours")

        assert refresh(NOW + timedelta(hours=14)) == "refreshed_satcat"
        assert calls[0] == 2
        refreshed = load_station_associations(NOW + timedelta(hours=14), manifest)
        assert pair_association(ISS, DRAGON, refreshed) is None
        print("PASS: subsequent successful refresh recovers safely")

        def ambiguous_fetch():
            data = json.loads(raw_data())
            data.append({"NORAD_CAT_ID": DRAGON, "ORBIT_TYPE": "DOC", "ORBIT_CENTER": ISS})
            return 200, json.dumps(data).encode("utf-8")
        good = manifest.read_bytes()
        assert refresh(NOW + timedelta(hours=21), fetcher=ambiguous_fetch) == "refresh_failed_kept_previous_evidence"
        assert manifest.read_bytes() == good
        print("PASS: duplicate contradictory SATCAT identities rejected")

        assert refresh(NOW + timedelta(hours=28), fetcher=lambda: (503, b'')) == "refresh_failed_kept_previous_evidence"
        assert load_station_associations(NOW + timedelta(hours=28), manifest)["status"] == "current_provider_snapshot"
        print("PASS: failed provider response retains still-fresh metadata")

        assert load_station_associations(NOW + timedelta(hours=39), manifest)["status"] == "expired_or_future_dated"
        print("PASS: repeated outages cannot extend expired associations")

    print("All 10 checkpoint 3b tests passed.")


if __name__ == "__main__":
    run()
