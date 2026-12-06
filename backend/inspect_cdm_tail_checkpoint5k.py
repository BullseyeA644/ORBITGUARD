r"""Offline 5K research inspection of local CDM KVN examples.

Example (from backend):
  .\venv\Scripts\python.exe .\inspect_cdm_tail_checkpoint5k.py \
    --folder .\data\cdm_reference_samples --radius-m 1 5 \
    --assume-independent-position-errors

No HTTP requests, persistence, API registration or maneuver updates.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.services.cdm_ingestion import CDMValidationError, parse_cdm_kvn
from app.services.cdm_probability import PcValidationError
from app.services.cdm_tail_diagnostic import evaluate_cdm_pc_with_tail_diagnostic


def main() -> int:
    parser = argparse.ArgumentParser(description='Offline CDM research Pc and extreme-tail diagnostics')
    parser.add_argument('--folder', type=Path, required=True, help='Directory of .txt CDM/KVN files')
    parser.add_argument('--radius-m', type=float, nargs='+', required=True,
                        help='Hypothetical combined hard-body radius values in metres')
    parser.add_argument('--assume-independent-position-errors', action='store_true',
                        help='Explicit opt-in; not evidence the errors are independent')
    args = parser.parse_args()
    if not args.assume_independent_position_errors:
        parser.error('Explicit --assume-independent-position-errors opt-in required')
    if not args.folder.is_dir():
        parser.error('Folder does not exist')

    files = sorted(args.folder.glob('*.txt'))
    if not files:
        parser.error('No .txt files found')
    for path in files:
        print(f'\nFILE: {path.name}')
        try:
            source = parse_cdm_kvn(path.read_bytes())
            if source['object_states_frame'] == 'ITRF':
                from app.services.cdm_itrf_adapter import transform_itrf_cdm_to_gcrs
                source = transform_itrf_cdm_to_gcrs(source)
            print('Frame:', source['object_states_frame'])
            print('Provider-reported Pc:', source['provider_reported_collision_probability'])
        except (CDMValidationError, ValueError, OSError) as exc:
            print('Input/transform rejected:', type(exc).__name__, str(exc))
            continue

        for radius in args.radius_m:
            print(f'  Hypothetical radius: {radius:g} m')
            try:
                outcome = evaluate_cdm_pc_with_tail_diagnostic(
                    source,
                    hard_body_radius_m=radius,
                    radius_provenance='hypothetical_external_example_sensitivity_only',
                    assume_independent_position_errors=True,
                )
                print('  Status:', outcome['status'])
                if outcome['computed_collision_probability'] is None:
                    print('  Computed Pc: unavailable, NOT zero')
                    print('  log10 Pc upper bound:', outcome['log10_probability_upper_bound'])
                else:
                    print('  Computed research Pc:', f"{outcome['computed_collision_probability']:.10e}")
                print('  Operational clearance:', outcome['operational_clearance'])
            except PcValidationError as exc:
                print('  Pc rejected:', str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
