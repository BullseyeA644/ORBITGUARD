import csv
import time
from bisect import bisect_left
from datetime import datetime, timedelta, timezone
from pathlib import Path
from math import sqrt
from scipy.optimize import minimize_scalar
from sgp4.api import Satrec, jday

DATA = Path("data/validation/socrates")
START = datetime(2026, 11, 14, 7, 0, tzinfo=timezone.utc)
END = START + timedelta(days=7)
STEP = 10
THRESHOLD_KM = 5.0

def load_satellites():
    lines = (
        DATA / "active_validation_snapshot.tle"
    ).read_text(encoding="utf-8-sig").splitlines()

    satellites = {}
    for i in range(len(lines) - 1):
        a, b = lines[i].strip(), lines[i + 1].strip()
        if a.startswith("1 ") and b.startswith("2 "):
            try:
                sat = Satrec.twoline2rv(a, b)
                satellites[sat.satnum] = sat
            except Exception:
                continue
    return satellites

def distance_sq(s1, s2, seconds):
    t = START + timedelta(seconds=float(seconds))
    jd, fr = jday(
        t.year, t.month, t.day,
        t.hour, t.minute,
        t.second + t.microsecond / 1e6
    )

    e1, p1, _ = s1.sgp4(jd, fr)
    e2, p2, _ = s2.sgp4(jd, fr)

    if e1 or e2:
        raise RuntimeError(f"SGP4 errors: {e1}, {e2}")

    return sum((x-y)**2 for x, y in zip(p1, p2))

satellites = load_satellites()

with (DATA / "first_sgp4_comparison.csv").open(
    newline="", encoding="utf-8"
) as f:
    cases = list(csv.DictReader(f))

pairs = sorted({
    tuple(sorted((
        int(c["norad_a"]),
        int(c["norad_b"])
    )))
    for c in cases
})

with (DATA / "matched_conjunctions.csv").open(
    newline="", encoding="utf-8-sig"
) as f:
    reference_rows = list(csv.DictReader(f))

references = {}
for r in reference_rows:
    try:
        pair = tuple(sorted((
            int(r["NORAD_CAT_ID_1"]),
            int(r["NORAD_CAT_ID_2"])
        )))
        tca = datetime.fromisoformat(
            r["TCA"].replace("Z", "+00:00")
        )
        if tca.tzinfo is None:
            tca = tca.replace(tzinfo=timezone.utc)
        if START <= tca <= END:
            references.setdefault(pair, []).append({
                "tca": tca,
                "distance_m": float(r["TCA_RANGE"]) * 1000
            })
    except (KeyError, ValueError):
        continue

results = []
all_encounters = []
duration_seconds = int((END - START).total_seconds())

print("=== ORBITGUARD TIME-BLIND SCREENING ===")
print("Window:", START.isoformat(), "to", END.isoformat())
print("Search grid:", STEP, "seconds")
print("Refinement threshold:", THRESHOLD_KM, "km")
print("Pairs:", len(pairs))
print()

started = time.perf_counter()

for a, b in pairs:
    s1, s2 = satellites[a], satellites[b]

    samples = list(range(0, duration_seconds + 1, STEP))
    values = [distance_sq(s1, s2, t) for t in samples]

    encounters = []
    for i in range(1, len(samples) - 1):
        if not (
            values[i] <= values[i-1]
            and values[i] <= values[i+1]
        ):
            continue

        left = samples[i-1]
        right = samples[i+1]

        refined = minimize_scalar(
            lambda t: distance_sq(s1, s2, t),
            bounds=(left, right),
            method="bounded",
            options={"xatol": 0.001}
        )

        if not refined.success:
            continue

        separation_km = sqrt(max(refined.fun, 0.0))

        if separation_km > THRESHOLD_KM:
            continue

        detected_tca = START + timedelta(
            seconds=float(refined.x)
        )

        encounters.append({
            "tca": detected_tca,
            "distance_m": separation_km * 1000
        })

    for encounter in encounters:
        all_encounters.append({
            "norad_a": a,
            "norad_b": b,
            "detected_tca": encounter["tca"].isoformat(),
            "detected_distance_m": round(
                encounter["distance_m"], 3
            )
        })

    refs = references.get((a, b), [])
    closest_match = None

    for ref in refs:
        for encounter in encounters:
            dt = (
                encounter["tca"] - ref["tca"]
            ).total_seconds()

            if abs(dt) > 120:
                continue

            distance_error = (
                encounter["distance_m"]
                - ref["distance_m"]
            )

            candidate = (
                abs(dt), abs(distance_error),
                dt, distance_error, ref, encounter
            )

            if (
                closest_match is None
                or candidate[:2] < closest_match[:2]
            ):
                closest_match = candidate

    if closest_match:
        _, _, dt, dd, ref, found = closest_match
        result = {
            "norad_a": a,
            "norad_b": b,
            "reference_tca": ref["tca"].isoformat(),
            "detected_tca": found["tca"].isoformat(),
            "tca_difference_s": round(dt, 3),
            "distance_difference_m": round(dd, 3),
            "detected_encounters": len(encounters),
            "status": "MATCHED_LOCAL_REFERENCE"
        }
    else:
        result = {
            "norad_a": a,
            "norad_b": b,
            "reference_tca": "",
            "detected_tca": "",
            "tca_difference_s": "",
            "distance_difference_m": "",
            "detected_encounters": len(encounters),
            "status": "NO_MATCH_WITHIN_120_S"
        }

    results.append(result)

    print(
        f"{a}/{b} | "
        f"Detected={len(encounters)} | "
        f"{result['status']} | "
        f"TCA error={result['tca_difference_s']} s | "
        f"Distance error={result['distance_difference_m']} m",
        flush=True
    )

elapsed = time.perf_counter() - started

output = DATA / "seven_day_screening_10s.csv"
with output.open("w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(
        f, fieldnames=results[0].keys()
    )
    writer.writeheader()
    writer.writerows(results)

print()
print("=== SUMMARY ===")
print("Pairs:", len(pairs))
print(
    "Pairs with matched reference:",
    sum(r["status"] == "MATCHED_LOCAL_REFERENCE"
        for r in results)
)
print("Runtime:", round(elapsed, 2), "seconds")
print("Saved:", output)
print()
print("LIMITATIONS:")
print("Only 12 SOCRATES-selected pairs were screened.")
print("The search did not use reference TCAs.")
print("A 60-second grid is not completeness-certified.")
print("Full-catalogue discovery remains untested.")


event_file = DATA / "all_detected_encounters_10s.csv"

with event_file.open("w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(
        f,
        fieldnames=[
            "norad_a",
            "norad_b",
            "detected_tca",
            "detected_distance_m"
        ]
    )
    writer.writeheader()
    writer.writerows(all_encounters)

print("Saved all detected events:", event_file)

matched = 0
missed = 0
extra = 0
tca_errors = []
distance_errors = []

for a, b in pairs:
    refs = [
        r for r in references.get((a, b), [])
        if r["distance_m"] <= THRESHOLD_KM * 1000
    ]
    detections = [
        d for d in all_encounters
        if d["norad_a"] == a and d["norad_b"] == b
    ]

    used = set()
    pair_matched = 0

    for ref in sorted(refs, key=lambda r: r["tca"]):
        candidates = []

        for index, detection in enumerate(detections):
            if index in used:
                continue

            detected_tca = datetime.fromisoformat(
                detection["detected_tca"]
            )
            error_s = (
                detected_tca - ref["tca"]
            ).total_seconds()

            if abs(error_s) <= 120:
                candidates.append(
                    (abs(error_s), index, error_s)
                )

        if not candidates:
            missed += 1
            continue

        _, index, error_s = min(candidates)
        used.add(index)
        matched += 1
        pair_matched += 1

        tca_errors.append(abs(error_s))
        distance_errors.append(abs(
            detections[index]["detected_distance_m"]
            - ref["distance_m"]
        ))

    pair_extra = len(detections) - len(used)
    extra += pair_extra

    print(
        f"EVENT CHECK {a}/{b}: "
        f"reference={len(refs)} | "
        f"matched={pair_matched} | "
        f"missed={len(refs)-pair_matched} | "
        f"unmatched_detections={pair_extra}"
    )

print()
print("=== EVENT-LEVEL SUMMARY ===")
print("Matched reference events:", matched)
print("Missed reference events:", missed)
print("Unmatched detections:", extra)

if matched:
    print(
        "Reference event recall:",
        f"{100*matched/(matched+missed):.2f}%"
    )
    print(
        "Median absolute TCA difference:",
        f"{sorted(tca_errors)[len(tca_errors)//2]:.3f} s"
    )
    print(
        "Median absolute separation difference:",
        f"{sorted(distance_errors)[len(distance_errors)//2]:.3f} m"
    )

print()
print("LIMITATIONS:")
print("Only 12 preselected satellite pairs.")
print("Matching tolerance: 120 seconds.")
print("Reference selection uses epoch matching, not exact GP identity.")
print("Unmatched detections are not automatically false positives.")
print("Full-catalogue recall and screening completeness unverified.")
