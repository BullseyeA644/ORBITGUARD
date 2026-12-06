"""Offline, non-operational end-to-end reference audit for user-supplied CDMs.

Uses the existing parser, ITRF adapter, and validated 5K tail diagnostic.
Does not authenticate the file origin or infer real spacecraft dimensions.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from app.services.cdm_ingestion import CDMValidationError, parse_cdm_kvn
from app.services.cdm_itrf_adapter import CDMFrameConversionError, transform_itrf_cdm_to_gcrs
from app.services.cdm_probability import PcValidationError
from app.services.cdm_tail_diagnostic import evaluate_cdm_pc_with_tail_diagnostic


def main() -> int:
    parser = argparse.ArgumentParser(description='Offline CDM research comparison, no operational clearance')
    parser.add_argument('--folder', default='data/cdm_reference_samples')
    parser.add_argument('--radii', type=float, nargs='+', default=[1., 2., 5.])
    parser.add_argument('--assume-independent-position-errors', action='store_true')
    args = parser.parse_args()
    if not args.assume_independent_position_errors:
        parser.error('Explicit --assume-independent-position-errors required for research calculations')
    if len(args.radii) > 5 or any(r <= 0 or r > 1000000 for r in args.radii):
        parser.error('Choose between one and five positive radii <= 1,000,000 m')
    files = sorted(Path(args.folder).glob('*.txt'))
    if not files:
        print(f'No .txt CDM files found in {args.folder}')
        return 2
    for path in files:
        print(f'\nFILE: {path.name} (published examples are not authenticated operational reports)')
        try:
            parsed = parse_cdm_kvn(path.read_bytes())
            original_frame = parsed['object_states_frame']
            if original_frame == 'ITRF':
                parsed = transform_itrf_cdm_to_gcrs(parsed)
            print(f"State frame: {original_frame} -> {parsed['object_states_frame']}")
            print(f"SHA-256: {parsed['input_sha256']}")
            print(f"Provider-reported Pc: {parsed['provider_reported_collision_probability']!r}")
            for radius in args.radii:
                try:
                    result = evaluate_cdm_pc_with_tail_diagnostic(
                        parsed,
                        hard_body_radius_m=radius,
                        radius_provenance='hypothetical_radius_sensitivity_only_not_verified',
                        assume_independent_position_errors=True,
                    )
                except PcValidationError as exc:
                    print(f'  Radius {radius:g} m: not computable: {exc}')
                    continue
                if result['status'] == 'numerically_unresolvable':
                    print(f"  Radius {radius:g} m: Pc unavailable; log10 upper bound = {result['log10_probability_upper_bound']:.6f}; zero risk NOT claimed")
                else:
                    print(f"  Radius {radius:g} m: research Pc = {result['computed_collision_probability']:.10e}")
                print(f"    Operational clearance: {result['operational_clearance']}")
        except (CDMValidationError, CDMFrameConversionError, OSError) as exc:
            print(f'  REJECTED: {type(exc).__name__}: {exc}')
    print('\nResearch diagnostics only. Covariance independence, object sizes, and CDM provenance are unverified.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
