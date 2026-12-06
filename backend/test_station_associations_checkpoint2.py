"""Checkpoint 2: provider-reported station associations, without network access.

Run from ORBITGUARD/backend:
  .\\venv\\Scripts\\python.exe test_station_associations_checkpoint2.py
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.real_sgp4_screening import screen_real_station_catalog
from app.services.station_associations import load_station_associations

NOW = datetime(2026, 11, 13, 10, 0, tzinfo=timezone.utc)
ISS, POISK, UNKNOWN = 25544, 36086, 90001


def fake_state(satellite_id, instant):
    # Intentional duplicate orbital state for a documented docked component.
    x = 7000. if satellite_id in (ISS, POISK) else 7000.02
    return (x, 0., 0.), (0., 0., 0.)


def run():
    with TemporaryDirectory(prefix="orbitguard_association_test_") as td:
        folder = Path(td)
        rows = [{"NORAD_CAT_ID": n} for n in [ISS, POISK, UNKNOWN]]
        raw = json.dumps(rows).encode("utf-8")
        (folder / "celestrak_gp_stations_original_response.json").write_bytes(raw)
        catalog = {
            "response_sha256": sha256(raw).hexdigest(),
            "records": [{
                "norad_id": n, "name": f"Test {n}",
                "element_epoch_category": "epoch_within_48h",
                "element_epoch_utc": NOW.isoformat(),
                "element_epoch_age_hours": 0,
            } for n in [ISS, POISK, UNKNOWN]],
            "source_id": "test", "cache_status": "mock",
            "fetched_at_utc": NOW.isoformat(), "object_count": 3,
        }
        manifest = folder / "associations.json"
        def write_manifest(as_of, memberships=True):
            data = {
                "schema_version": 1,
                "provider": "CelesTrak",
                "evidence_type": "station_table_latest_data_association",
                "source_url": "https://celestrak.org/NORAD/elements/table.php?GROUP=stations&FORMAT=JSON",
                "as_of_utc": as_of.isoformat(),
                "assemblies": [
                    {"root_norad_id": ISS, "member_norad_ids": [POISK]}
                ] if memberships else [],
            }
            manifest.write_text(json.dumps(data), encoding="utf-8")
        def screen():
            return screen_real_station_catalog(
                now=NOW, store_dir=folder, catalog=catalog,
                satellite_factory=lambda row: int(row["NORAD_CAT_ID"]),
                state_fn=fake_state, association_path=manifest,
            )

        write_manifest(NOW - timedelta(hours=3))
        result = screen()
        pairs = {frozenset((p["object_a_norad_id"],p["object_b_norad_id"])): p
                 for p in result["pair_results"]}
        linked = pairs[frozenset((ISS,POISK))]
        unrelated = pairs[frozenset((ISS,UNKNOWN))]
        assert result["pairs_screened"] == 3
        assert linked["association_status"] == "provider_reported_associated"
        assert linked["excluded_from_independent_review"] is True
        assert linked["flagged_for_review"] is False
        assert linked["tca_status"] == "no_unique_tca_shared_trajectory"
        assert linked["needs_window_extension"] is False
        assert unrelated["association_status"] == "unverified_possible_shared_orbit"
        assert unrelated["flagged_for_review"] is True
        assert result["raw_distance_threshold_pair_count"] == 3
        assert result["flagged_pair_count"] == 2
        assert result["provider_associated_pair_count"] == 1
        print("PASS: fresh documented association excluded only from independent count")
        print("PASS: unverified co-moving objects remain flagged")
        print("PASS: identical propagated states have no unique TCA")

        write_manifest(NOW - timedelta(hours=26))
        expired = screen()
        assert expired["association_snapshot_status"] == "expired_or_future_dated"
        assert expired["flagged_pair_count"] == 3
        assert expired["provider_associated_pair_count"] == 0
        print("PASS: expired metadata fails open, restoring all review flags")

        manifest.write_text("{bad JSON",encoding="utf-8")
        invalid = screen()
        assert invalid["association_snapshot_status"] == "invalid"
        assert invalid["flagged_pair_count"] == 3
        print("PASS: invalid metadata fails open")

        write_manifest(NOW - timedelta(hours=3))
        def mismatched_state(sat_id, instant):
            if sat_id == POISK:
                return (7010.,0.,0.), (0.,0.,0.)
            return fake_state(sat_id,instant)
        mismatch = screen_real_station_catalog(
            now=NOW,store_dir=folder,catalog=catalog,
            satellite_factory=lambda row: int(row["NORAD_CAT_ID"]),
            state_fn=mismatched_state,association_path=manifest,
        )
        affected = next(p for p in mismatch["pair_results"]
                        if {p["object_a_norad_id"],p["object_b_norad_id"]}=={ISS,POISK})
        assert affected["association_status"] == "association_state_mismatch"
        assert affected["flagged_for_review"] is True
        print("PASS: provider association inconsistent with propagation triggers review")
        print("All 6 checkpoint 2 tests passed.")


if __name__ == "__main__":
    run()
