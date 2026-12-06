"""Read-only validator for locally obtained CCSDS CDM 1.0 KVN files.

Run from backend: python verify_cdm_file_checkpoint5b.py path/to/file.cdm
Does not send CDM data over the network, persist it, or compute collision probability.
"""
import argparse
import json
from pathlib import Path
from app.services.cdm_ingestion import parse_cdm_kvn, CDMValidationError


def main():
    parser = argparse.ArgumentParser(description='Offline CDM/KVN validation, no Pc calculation')
    parser.add_argument('file', type=Path)
    args = parser.parse_args()
    try:
        result = parse_cdm_kvn(args.file.read_bytes())
    except (CDMValidationError, OSError) as exc:
        parser.exit(1, f'REJECTED: {exc}\n')
    print(json.dumps({
        'status': result['status'],
        'input_sha256': result['input_sha256'],
        'originator': result['originator'],
        'message_id': result['message_id'],
        'tca_utc': result['tca_utc'],
        'object_designators': [o['object_designator'] for o in result['objects']],
        'geometry_check': result['geometry_check'],
        'provider_reported_collision_probability': result['provider_reported_collision_probability'],
        'computed_collision_probability': None,
        'operational_clearance': False,
    }, indent=2))

if __name__ == '__main__':
    main()
