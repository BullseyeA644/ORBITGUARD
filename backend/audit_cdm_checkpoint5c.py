"""Read-only inspection of a locally obtained CCSDS 1.0 KVN CDM file.

This tool does NOT claim independent provider authentication, compute Pc,
connect to an API, update a database, or modify OrbitGuard event states.
"""
import argparse
import json
from pathlib import Path

from app.services.cdm_ingestion import CDMValidationError, parse_cdm_kvn


def main():
    parser = argparse.ArgumentParser(description='Offline CCSDS 1.0 KVN CDM audit')
    parser.add_argument('file', type=Path)
    args = parser.parse_args()
    try:
        document = args.file.read_bytes()
        result = parse_cdm_kvn(document)
    except (OSError, CDMValidationError) as exc:
        parser.exit(1, f'REJECTED: {exc}\n')
    print(json.dumps({
        'status': result['status'],
        'input_sha256': result['input_sha256'],
        'message_id': result['message_id'],
        'originator_unverified': result['originator'],
        'reference_frame': result['object_states_frame'],
        'tca_utc': result['tca_utc'],
        'miss_distance_m': result['miss_distance_m'],
        'geometry_check': result['geometry_check'],
        'object_designators': [v['object_designator'] for v in result['objects']],
        'provider_reported_collision_probability': result['provider_reported_collision_probability'],
        'computed_collision_probability': None,
        'source_independence_verified': False,
        'operational_clearance': False,
    }, indent=2))


if __name__ == '__main__':
    main()
