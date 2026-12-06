"""OrbitGuard Checkpoint 5D: offline, read-only multi-file CDM compatibility audit.

No network requests, no credentials, no DB writes, no production API changes.
Never treats a claimed originator, file hash, or provider label as authenticated.
Usage (from backend):
    python audit_external_cdms_checkpoint5d.py --folder data/cdm_samples
    python audit_external_cdms_checkpoint5d.py --folder data/cdm_samples --manifest data/cdm_manifest.csv --report data/cdm_audit.json
Manifest columns: filename,sha256,claimed_source,obtained_at_utc
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re

from app.services.cdm_ingestion import parse_cdm_kvn, CDMValidationError, MAX_BYTES

SUFFIXES = frozenset({'.cdm', '.kvn', '.txt', '.xml', '.json'})
MAX_FILES = 100


def classify_format(raw: bytes) -> str:
    """Distinguish CDM KVN 1.0/2.0 from unsupported XML/JSON without parsing content."""
    prefix = raw[:8192].lstrip(b'\xef\xbb\xbf \t\r\n')
    if prefix.startswith(b'<'):
        return 'XML_unsupported'
    if prefix.startswith((b'{', b'[')):
        return 'JSON_unsupported'
    for line in prefix.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        m = re.fullmatch(rb'CCSDS_CDM_VERS\s*=\s*(\d+\.\d+)', stripped)
        if not m:
            return 'unknown_or_invalid_KVN'
        ver = m.group(1).decode('ascii')
        return f'CDM_KVN_v{ver}' if ver in ('1.0', '2.0') else f'CDM_KVN_v{ver}_unsupported'
    return 'empty_or_unrecognized'


def read_manifest(path: Path | None) -> dict[str, dict] | None:
    if path is None:
        return None
    result = {}
    with path.open('r', newline='', encoding='utf-8-sig') as src:
        reader = csv.DictReader(src)
        required = {'filename', 'sha256', 'claimed_source', 'obtained_at_utc'}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError('Manifest requires filename,sha256,claimed_source,obtained_at_utc')
        for row in reader:
            name = (row.get('filename') or '').strip()
            expected = (row.get('sha256') or '').strip().lower()
            if not name or Path(name).name != name or name in result:
                raise ValueError('Manifest has duplicate, missing or unsafe filename')
            if not re.fullmatch(r'[0-9a-f]{64}', expected):
                raise ValueError(f'Invalid SHA256 for manifest entry {name}')
            result[name] = dict(row, sha256=expected)
    return result


def audit_folder(folder: Path, manifest: dict[str, dict] | None = None, max_files: int = MAX_FILES) -> dict:
    if not folder.is_dir():
        raise ValueError(f'Not a directory: {folder}')
    if not 1 <= max_files <= 1000:
        raise ValueError('max_files must be between 1 and 1000')
    candidates = sorted(p for p in folder.iterdir() if p.is_file() and not p.is_symlink() and p.suffix.lower() in SUFFIXES)
    if len(candidates) > max_files:
        raise ValueError(f'{len(candidates)} candidate files exceeds --max-files={max_files}')
    seen = {}
    results = []
    for path in candidates:
        entry = {'filename': path.name, 'format': None, 'sha256': None,
                 'manifest_hash_matches': None, 'status': None,
                 'geometry_consistent': None, 'source_authenticated': False,
                 'computed_collision_probability': None}
        try:
            if path.stat().st_size > MAX_BYTES:
                entry['status'] = 'oversized'
                results.append(entry)
                continue
            raw = path.read_bytes()
        except OSError:
            entry['status'] = 'read_error'
            results.append(entry)
            continue
        digest = hashlib.sha256(raw).hexdigest()
        entry['sha256'] = digest
        entry['format'] = classify_format(raw)
        if manifest is not None:
            expected = manifest.get(path.name)
            entry['manifest_hash_matches'] = expected is not None and expected['sha256'] == digest
            if expected is None:
                entry['status'] = 'missing_manifest_entry'
                results.append(entry)
                continue
            if not entry['manifest_hash_matches']:
                entry['status'] = 'manifest_hash_mismatch'
                results.append(entry)
                continue
            # A matching manifest proves byte-level correspondence ONLY,
            # not the identity of the CDM originator or independence of sources.
        if digest in seen:
            entry['status'] = 'duplicate_bytes'
            entry['first_occurrence'] = seen[digest]
            results.append(entry)
            continue
        seen[digest] = path.name
        if entry['format'] not in ('CDM_KVN_v1.0', 'CDM_KVN_v2.0'):
            entry['status'] = 'unsupported_format_or_version'
            results.append(entry)
            continue
        try:
            parsed = parse_cdm_kvn(raw)
            entry['status'] = parsed['status']
            entry['geometry_consistent'] = parsed['geometry_check']['consistent_with_reported_miss_distance']
            entry['reported_pc_present'] = parsed['provider_reported_collision_probability'] is not None
            # Do not copy raw CDM, operator contact, message, or object fields into report.
        except CDMValidationError as exc:
            entry['status'] = 'rejected_by_strict_parser'
            entry['reason'] = str(exc)[:180]
        results.append(entry)
    counts = dict(sorted(Counter(item['status'] for item in results).items()))
    return {
        'audit_version': 'orbitguard_5d_offline_v1',
        'file_count': len(results), 'counts': counts,
        'all_sources_authenticated': False,
        'independent_provider_verification_completed': False,
        'collision_probability_computed': False,
        'notes': [
            'CDM 1.0 and CDM 2.0 KVN are supported as strict subsets. XML/JSON and other versions are unsupported.',
            'A SHA256 match proves a file matches a manifest entry, not that a provider issued it.',
            'Provider-reported Pc is not recomputed. The report omits confidential CDM contents.',
            'Published screening answer-key CSV files are NOT raw CDM KVN documents.',
        ],
        'files': results,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description='Read-only offline audit of locally obtained CDM files')
    ap.add_argument('--folder', required=True, type=Path)
    ap.add_argument('--manifest', type=Path)
    ap.add_argument('--report', type=Path, help='Optional JSON report path (avoid syncing confidential metadata)')
    ap.add_argument('--max-files', type=int, default=MAX_FILES)
    args = ap.parse_args()
    try:
        manifest = read_manifest(args.manifest)
        report = audit_folder(args.folder, manifest, args.max_files)
    except (ValueError, OSError, csv.Error) as exc:
        ap.exit(2, f'AUDIT ERROR: {exc}\n')
    print(f"Audited {report['file_count']} file(s)")
    for status, n in report['counts'].items():
        print(f'  {status}: {n}')
    if args.report:
        try:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, indent=2), encoding='utf-8')
        except OSError as exc:
            ap.exit(2, f'Could not write report: {exc}\n')
        print(f'Report saved locally: {args.report}')


if __name__ == '__main__':
    main()
