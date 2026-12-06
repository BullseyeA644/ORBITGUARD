r"""Step 24 test: no live server or orbital libraries needed.

Run in ORBITGUARD/backend:
    .\venv\Scripts\python.exe test_watch_step24.py

This tests version-triggered polling with two mock HTTP clients. It does not
claim to exercise the real orbital propagator or running FastAPI server.
"""

import httpx

from watch_coordination import AnalysisVersionChanged, check_for_update


state = {"version": 2, "event_id": "DEMO-001", "force_race": False}
requests = {"event": 0, "analysis": 0}


def server(request: httpx.Request) -> httpx.Response:
    key = request.headers.get("X-Operator-Key")
    if key not in ("test-operator-a", "test-operator-b"):
        return httpx.Response(401, json={"detail": "Unauthorized"})
    path = request.url.path
    if path == "/api/v1/coordination/events/DEMO-001":
        requests["event"] += 1
        return httpx.Response(200, json={"event_id": state["event_id"], "version": state["version"]})
    if path == "/api/v1/coordination/events/DEMO-001/analysis":
        requests["analysis"] += 1
        if state["force_race"]:
            state["version"] += 1
            state["force_race"] = False
        return httpx.Response(200, json={
            "event_id": state["event_id"],
            "event_version": state["version"],
            "cases": [],
        })
    return httpx.Response(404)


transport = httpx.MockTransport(server)
with (
    httpx.Client(base_url="http://localhost:8000", transport=transport,
                 headers={"X-Operator-Key": "test-operator-a"}) as a,
    httpx.Client(base_url="http://localhost:8000", transport=transport,
                 headers={"X-Operator-Key": "test-operator-b"}) as b,
):
    version_a, analysis_a = check_for_update(a, "DEMO-001", None)
    version_b, analysis_b = check_for_update(b, "DEMO-001", None)
    assert version_a == version_b == 2
    assert analysis_a == analysis_b
    print("Both operator clients loaded the same initial version: YES")

    first_count = requests["analysis"]
    version_a, analysis_a = check_for_update(a, "DEMO-001", version_a)
    version_b, analysis_b = check_for_update(b, "DEMO-001", version_b)
    assert analysis_a is None and analysis_b is None
    assert requests["analysis"] == first_count
    print("No change: expensive reanalysis request skipped: YES")

    # Simulate Operator A modifying an intent in the shared backend.
    state["version"] += 1
    version_a, analysis_a = check_for_update(a, "DEMO-001", version_a)
    version_b, analysis_b = check_for_update(b, "DEMO-001", version_b)
    assert version_a == version_b == 3
    assert analysis_a == analysis_b
    print("A's change detected by both operator clients: YES")

    # Event changes during analysis. Reject inconsistent snapshots and retry.
    state["version"] += 1
    state["force_race"] = True
    try:
        check_for_update(a, "DEMO-001", version_a)
        raise AssertionError("Expected version mismatch")
    except AnalysisVersionChanged:
        print("Concurrent version change detected: YES")
    version_a, analysis_a = check_for_update(a, "DEMO-001", version_a)
    version_b, analysis_b = check_for_update(b, "DEMO-001", version_b)
    assert version_a == version_b == state["version"] == 5
    assert analysis_a == analysis_b
    print("Both clients recovered with the latest consistent version: YES")

    bad = httpx.Client(base_url="http://localhost:8000", transport=transport)
    try:
        check_for_update(bad, "DEMO-001", None)
        raise AssertionError("Expected authentication failure")
    except httpx.HTTPStatusError as exc:
        assert exc.response.status_code == 401
        print("Missing API key rejected: 401")
    finally:
        bad.close()

print("STEP 24 POLLING TEST SUCCESSFUL!")
