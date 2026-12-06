import csv
import gzip
import io
import json
import os

from pathlib import Path
from hashlib import sha256
from datetime import datetime, timezone, timedelta

from urllib.request import (
    Request,
    build_opener,
    HTTPRedirectHandler
)

from urllib.error import HTTPError

from app.services.research_maneuver_dataset import (
    _parse_omm_epoch
)

# ==========================================
# CONFIGURATION
# ==========================================

BASE = Path(__file__).resolve().parents[1]

RESEARCH = (
    BASE / "data"
    / "research_gp_snapshots"
    / "pilot_001"
)

ROOT = (
    BASE / "data"
    / "extended_gp_cache"
)

ROOT.mkdir(parents=True, exist_ok=True)

GROUPS = [

    "active",

    "fengyun-1c-debris",

    "iridium-33-debris",

    "cosmos-2251-debris"
]

MIN_REFRESH = timedelta(hours=2)

MAX_RESPONSE_BYTES = 30 * 1024 * 1024

STATE = ROOT / "refresh_state.json"

LATEST = ROOT / "latest_snapshot.json"

LOCK = ROOT / "refresh.lock"

REQUIRED_FIELDS = {

    "OBJECT_NAME",
    "OBJECT_ID",
    "EPOCH",
    "MEAN_MOTION",
    "ECCENTRICITY",
    "INCLINATION",
    "RA_OF_ASC_NODE",
    "ARG_OF_PERICENTER",
    "MEAN_ANOMALY",
    "EPHEMERIS_TYPE",
    "CLASSIFICATION_TYPE",
    "NORAD_CAT_ID",
    "ELEMENT_SET_NO",
    "REV_AT_EPOCH",
    "BSTAR",
    "MEAN_MOTION_DOT",
    "MEAN_MOTION_DDOT"
}


def now_utc():

    return datetime.now(timezone.utc)


def read_json(path):

    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )


def write_state(path, value):

    temporary = path.with_suffix(".tmp")

    with temporary.open(
        "w", encoding="utf-8"
    ) as file:

        json.dump(
            value,
            file,
            indent=2,
            allow_nan=False
        )

        file.flush()

        os.fsync(file.fileno())

    temporary.replace(path)


# ==========================================
# CSV VALIDATION
# ==========================================

def validate_csv(raw):

    text = raw.decode("utf-8-sig")

    reader = csv.DictReader(
        io.StringIO(text)
    )

    fields = set(reader.fieldnames or [])

    if not REQUIRED_FIELDS.issubset(fields):

        raise ValueError(
            "Invalid or incomplete CSV columns"
        )

    count = 0

    for row in reader:

        if None in row:

            raise ValueError(
                "Malformed CSV row"
            )

        if any(
            row.get(field) is None
            for field in REQUIRED_FIELDS
        ):

            raise ValueError(
                "Incomplete CSV record"
            )

        norad = int(row["NORAD_CAT_ID"])

        if norad <= 0:

            raise ValueError(
                "Invalid NORAD identifier"
            )

        _parse_omm_epoch(row["EPOCH"])

        count += 1

    if count == 0:

        raise ValueError(
            "Empty catalogue response"
        )

    return count


# ==========================================
# VERIFY SNAPSHOT INTEGRITY
# ==========================================

def verify_snapshot(folder):

    metadata = {}

    for group in GROUPS:

        csv_path = folder / f"{group}.csv"

        meta_path = (
            folder / f"{group}.metadata.json"
        )

        raw = csv_path.read_bytes()

        meta = read_json(meta_path)

        if meta["group"] != group:

            raise ValueError(
                f"Group mismatch: {group}"
            )

        if meta["provider"] != "CelesTrak":

            raise ValueError(
                f"Provider mismatch: {group}"
            )

        if sha256(raw).hexdigest() != meta["sha256"]:

            raise ValueError(
                f"Hash mismatch: {group}"
            )

        if validate_csv(raw) != meta["record_count"]:

            raise ValueError(
                f"Record count mismatch: {group}"
            )

        metadata[group] = meta

    return metadata


def show_snapshot(folder):

    metadata = verify_snapshot(folder)

    print("\nVERIFIED SNAPSHOT")

    total = 0

    for group, meta in metadata.items():

        count = meta["record_count"]

        total += count

        print(

            group,

            "| Records:", count,

            "| Retrieved:",
            meta["fetched_at_utc"]
        )

    print("\nTotal raw records:", total)

    print("Snapshot directory:", folder)

    return metadata


# ==========================================
# NETWORK RETRIEVAL
# ==========================================

class NoRedirect(HTTPRedirectHandler):

    def redirect_request(
        self, req, fp, code, msg, headers, newurl
    ):

        return None


opener = build_opener(NoRedirect())


def fetch_group(group):

    url = (
        "https://celestrak.org/NORAD/elements/"
        f"gp.php?GROUP={group}&FORMAT=csv"
    )

    request = Request(

        url,

        headers={

            "User-Agent":
                "ORBITGUARD-Research/1.0",

            "Accept":
                "text/csv",

            "Accept-Encoding":
                "gzip"
        }
    )

    print(
        "Downloading:", group,
        flush=True
    )

    # One request only.
    # No retry or redirect following.

    with opener.open(
        request, timeout=60
    ) as response:

        if response.status != 200:

            raise RuntimeError(
                f"HTTP {response.status}"
            )

        raw = response.read(
            MAX_RESPONSE_BYTES + 1
        )

        if len(raw) > MAX_RESPONSE_BYTES:

            raise ValueError(
                "Response size limit exceeded"
            )

        encoding = response.headers.get(
            "Content-Encoding", "identity"
        ).lower().strip()

        if encoding == "gzip":

            with gzip.GzipFile(
                fileobj=io.BytesIO(raw)
            ) as stream:

                raw = stream.read(
                    MAX_RESPONSE_BYTES + 1
                )

        elif encoding not in ("", "identity"):

            raise ValueError(
                f"Unsupported encoding: {encoding}"
            )

        if len(raw) > MAX_RESPONSE_BYTES:

            raise ValueError(
                "Decompressed response too large"
            )

    fetched_at = now_utc()

    count = validate_csv(raw)

    metadata = {

        "provider": "CelesTrak",

        "group": group,

        "source_url": url,

        "format": "csv",

        "fetched_at_utc":
            fetched_at.isoformat(),

        "sha256":
            sha256(raw).hexdigest(),

        "record_count": count
    }

    return raw, metadata


# ==========================================
# REFRESH WITH PERSISTENT RATE LIMIT
# ==========================================

def refresh():

    state = (
        read_json(STATE)
        if STATE.exists()
        else {}
    )

    if LATEST.exists():

        pointer = read_json(LATEST)

        snapshot_name = pointer["snapshot_name"]

        if Path(snapshot_name).name != snapshot_name:

            raise ValueError(
                "Invalid snapshot directory"
            )

        current = ROOT / snapshot_name

    else:

        current = RESEARCH

    existing = verify_snapshot(current)

    last_times = [

        _parse_omm_epoch(
            meta["fetched_at_utc"]
        )

        for meta in existing.values()
    ]

    if state.get("last_attempt_at_utc"):

        last_times.append(

            _parse_omm_epoch(
                state["last_attempt_at_utc"]
            )
        )

    last_request = max(last_times)

    next_allowed = last_request + MIN_REFRESH

    # Never retry automatically after an error.

    if state.get("blocked_after_error"):

        print("\nREFRESH BLOCKED")

        print(
            "Previous error:",
            state.get("last_error")
        )

        print(
            "Human investigation required."
        )

        show_snapshot(current)

        return

    if now_utc() < next_allowed:

        print("\nUSING EXISTING CACHE")

        print(
            "Next eligible refresh:",
            next_allowed.isoformat()
        )

        show_snapshot(current)

        return

    # Record attempted refresh before networking.

    started = now_utc()

    state.update({

        "last_attempt_at_utc":
            started.isoformat(),

        "next_allowed_at_utc":
            (started + MIN_REFRESH).isoformat(),

        "status": "REFRESH_IN_PROGRESS",

        "blocked_after_error": True,

        "last_error":
            "Refresh did not finish successfully"
    })

    write_state(STATE, state)

    folder = ROOT / started.strftime(
        "snapshot_%Y%m%dT%H%M%S_%fZ"
    )

    folder.mkdir(exist_ok=False)

    try:

        for group in GROUPS:

            raw, meta = fetch_group(group)

            with (
                folder / f"{group}.csv"
            ).open("xb") as file:

                file.write(raw)

            with (
                folder / f"{group}.metadata.json"
            ).open(
                "x", encoding="utf-8"
            ) as file:

                json.dump(
                    meta, file, indent=2
                )

            print(

                "Validated:", group,

                "| Records:", meta["record_count"],

                flush=True
            )

        # Publish only a complete verified snapshot.

        metadata = verify_snapshot(folder)

        newest = max(

            _parse_omm_epoch(
                meta["fetched_at_utc"]
            )

            for meta in metadata.values()
        )

        pointer = {

            "snapshot_name": folder.name,

            "published_at_utc":
                now_utc().isoformat(),

            "sources": metadata
        }

        write_state(LATEST, pointer)

        state.update({

            "status": "REFRESH_COMPLETE",

            "last_success_at_utc":
                now_utc().isoformat(),

            "last_attempt_at_utc":
                newest.isoformat(),

            "next_allowed_at_utc":
                (newest + MIN_REFRESH).isoformat(),

            "last_error": None,

            "blocked_after_error": False
        })

        write_state(STATE, state)

        print("\nREFRESH SUCCESSFUL")

        show_snapshot(folder)

    except Exception as exc:

        state.update({

            "status": "REFRESH_FAILED",

            "last_error":
                f"{type(exc).__name__}: {exc}",

            "blocked_after_error": True,

            "next_allowed_at_utc":
                (now_utc() + MIN_REFRESH).isoformat()
        })

        write_state(STATE, state)

        print("\nREFRESH STOPPED")

        print(state["last_error"])

        print("No further provider requests.")

        print("Previous complete snapshot preserved.")

        show_snapshot(current)

        raise SystemExit(1)


# ==========================================
# SINGLE-PROCESS REFRESH LOCK
# ==========================================

def main():

    print(
        "\nORBITGUARD EXTENDED CATALOGUE REFRESH"
    )

    try:

        with LOCK.open("x") as file:

            file.write(str(os.getpid()))

    except FileExistsError:

        raise SystemExit(
            "Refresh lock exists. "
            "Check for another running refresh."
        )

    try:

        refresh()

    finally:

        LOCK.unlink(missing_ok=True)

    print("\nCATALOGUE REFRESH STEP COMPLETE")


if __name__ == "__main__":

    main()

