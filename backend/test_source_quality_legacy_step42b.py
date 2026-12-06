"""Regression: Step 42 accepts both old and new OrbitSolution metadata shapes."""
from datetime import datetime, timezone
from types import SimpleNamespace

from app.models.orbit_solution import OrbitSolution
from app.services.source_quality import build_source_quality

EPOCH = datetime(2026, 11, 12, 17, 0, tzinfo=timezone.utc)


def orbit(norad: int, source_id: str):
    return OrbitSolution(
        solution_id=f"{source_id}-{norad}", norad_id=norad,
        source_id=source_id, source_kind="simulation", dependency_group="shared_demo",
        epoch_utc=EPOCH, frame="GCRS", representation="STATE_VECTOR",
        data={"position_km": {"x": 7000, "y": 0, "z": 0},
              "velocity_km_s": {"vx": 0, "vy": 7.5, "vz": 0}},
        is_hypothetical=True,
    )


def without_optional_fields(source):
    """Mimic an older installed Pydantic model without received_at_utc."""
    values = source.model_dump(exclude={"received_at_utc", "quality_status"})
    return SimpleNamespace(**values)


comparisons = [
    {"case": "neither", "comparison": {"available": True, "needs_review": True,
        "threshold_classification_disagreement": True,
        "miss_distance_disagreement": True, "tca_disagreement": False,
        "window_limited": False}},
    *[{"case": case, "comparison": {"available": False, "needs_review": False}}
      for case in ("operator_a_only", "operator_b_only", "both")],
]

for older_model in (False, True):
    a, b, b_alt = orbit(10001, "nominal"), orbit(10002, "nominal"), orbit(10002, "controlled")
    if older_model:
        a, b, b_alt = map(without_optional_fields, (a, b, b_alt))
    result = build_source_quality(
        primary={"scenario": {"scenario_type": "crossing_orbit_planes_v1"}},
        orbit_a=a, orbit_b=b, alternative_b=b_alt, comparison_rows=comparisons,
    )
    records = [r for solution in result["solutions"] for r in solution["records"]]
    assert all(r["received_at_utc"] is None for r in records)
    assert all(r["observation_timestamp_utc"] is None for r in records)
    assert result["data_freshness"]["status"] == "not_verifiable_synthetic"
    assert result["uncertainty"]["collision_probability"] is None
    assert result["reconciliation"]["can_issue_operational_clearance"] is False
    if older_model:
        assert all(r["quality_status"] is None for r in records)

print("STEP 42B LEGACY ORBIT MODEL COMPATIBILITY SUCCESSFUL!")
