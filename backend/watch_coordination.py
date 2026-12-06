r"""Step 24: live polling client for two independent OrbitGuard demo operators.

Run from the backend folder in a separate PowerShell terminal:

    $env:ORBITGUARD_WATCH_KEY="<your operator API key>"
    .\venv\Scripts\python.exe watch_coordination.py --label A

Run a second copy with Operator B's key and --label B.
This script only READS the event and its analysis. It never changes intents.
No browser, websocket, background server task, or new API route is required.
"""

from __future__ import annotations

import argparse
import os
import time
from urllib.parse import quote

import httpx


class AnalysisVersionChanged(Exception):
    """The event changed between fetching the version and its analysis."""


def check_for_update(
    client: httpx.Client,
    event_id: str,
    last_version: int | None,
) -> tuple[int, dict | None]:
    """Fetch analysis only when the shared event version has changed.

    A version mismatch returns no new cached state. The caller retries on the
    next polling interval. Both requests use the same authenticated client.
    """
    safe_id = quote(event_id, safe="")
    event_url = f"/api/v1/coordination/events/{safe_id}"

    response = client.get(event_url)
    response.raise_for_status()
    event = response.json()
    version = event["version"]
    if not isinstance(version, int) or isinstance(version, bool) or version < 0:
        raise ValueError("Event response contains an invalid version")

    if last_version == version:
        return version, None

    response = client.get(f"{event_url}/analysis")
    response.raise_for_status()
    analysis = response.json()
    if analysis["event_id"] != event_id or analysis["event_version"] != version:
        raise AnalysisVersionChanged(
            "Event changed while analysis was being retrieved; retrying."
        )
    return version, analysis


def show_analysis(label: str, data: dict) -> None:
    version = data["event_version"]
    print(f"\n[{label}] Event {data['event_id']} updated to version {version}", flush=True)
    for item in data["cases"]:
        if not item["available"]:
            print(f"  {item['case']}: unavailable ({item['reason']})", flush=True)
            continue
        closest = item["closest_approach"]
        miss_m = closest["miss_distance_km"] * 1000.0
        boundary = " [window boundary]" if closest["tca_at_window_boundary"] else ""
        print(f"  {item['case']}: {miss_m:.3f} m{boundary}", flush=True)
    print("  Synthetic geometric screening; not collision probability.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Watch shared ORBITGUARD maneuver updates")
    parser.add_argument("--label", required=True, help="Display label, for example A or B")
    parser.add_argument("--event", default="DEMO-001", help="Shared coordination event ID")
    parser.add_argument("--interval", type=float, default=3.0, help="Polling interval in seconds")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Backend URL")
    args = parser.parse_args()
    if not 0.5 <= args.interval <= 60.0:
        parser.error("--interval must be between 0.5 and 60 seconds")
    key = os.environ.get("ORBITGUARD_WATCH_KEY", "")
    if not key:
        parser.error("Set ORBITGUARD_WATCH_KEY in this PowerShell terminal")

    print(f"[{args.label}] Monitoring {args.event} every {args.interval:g} seconds", flush=True)
    print("Press Ctrl+C to stop. This client only reads data.", flush=True)
    last_version: int | None = None
    last_error: str | None = None
    try:
        with httpx.Client(
            base_url=args.base_url.rstrip("/"),
            headers={"X-Operator-Key": key},
            timeout=20,
        ) as client:
            while True:
                try:
                    version, analysis = check_for_update(client, args.event, last_version)
                    if analysis is not None:
                        show_analysis(args.label, analysis)
                        last_version = version
                    if last_error is not None:
                        print(f"[{args.label}] Connection/analysis recovered.", flush=True)
                    last_error = None
                except AnalysisVersionChanged as exc:
                    if last_error != str(exc):
                        print(f"[{args.label}] {exc}", flush=True)
                    last_error = str(exc)
                except httpx.HTTPStatusError as exc:
                    status = exc.response.status_code
                    if status in (401, 403, 503):
                        print(f"[{args.label}] HTTP {status}: check operator key and event access.", flush=True)
                        return 1
                    error = f"HTTP {status} when polling; will retry"
                    if last_error != error:
                        print(f"[{args.label}] {error}", flush=True)
                    last_error = error
                except (httpx.RequestError, ValueError, KeyError, TypeError) as exc:
                    error = f"Refresh failed: {type(exc).__name__}; will retry"
                    if last_error != error:
                        print(f"[{args.label}] {error}", flush=True)
                    last_error = error
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\n[{args.label}] Watcher stopped.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
