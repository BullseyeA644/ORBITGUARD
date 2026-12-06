"""Checkpoint 5E: standalone, read-only CCSDS CDM 1.0/2.0 KVN subset intake.

Supported: CCSDS_CDM_VERS=1.0 and 2.0 KVN, exactly two object blocks,
Cartesian states and complete PSD 6x6 RTN covariance matrices.
Optional unknown fields are not certified. Alternate covariance formats are rejected.
This is an intentionally strict subset of the standard, not a full CCSDS
conformance implementation. It does not calculate collision probability,
transform coordinate frames, persist data, or modify synthetic events.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import math
import re

import numpy as np

MAX_BYTES = 1_000_000
ALLOWED_FRAMES = frozenset({'GCRF', 'EME2000', 'ITRF'})
STATES = ('X', 'Y', 'Z', 'X_DOT', 'Y_DOT', 'Z_DOT')
AXES = ('R', 'T', 'N', 'RDOT', 'TDOT', 'NDOT')
SUPPORTED_VERSIONS = frozenset({'1.0', '2.0'})

OBJECT_REQUIRED = (
    'OBJECT_DESIGNATOR', 'CATALOG_NAME', 'OBJECT_NAME',
    'INTERNATIONAL_DESIGNATOR', 'EPHEMERIS_NAME', 'COVARIANCE_METHOD',
    'MANEUVERABLE', 'REF_FRAME',
)


class CDMValidationError(ValueError):
    """Invalid CDM or unsupported mandatory-format feature."""


def _required(mapping: dict, key: str, where: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CDMValidationError(f'{where}: missing {key}')
    return value


def _number(mapping: dict, key: str, unit: str | None, where: str) -> float:
    raw = _required(mapping, key, where)
    match = re.fullmatch(r'([+\-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d+)?)\s*(?:\[([^\]]+)\])?', raw)
    if not match:
        raise CDMValidationError(f'{where}: invalid number {key}')
    suffix = match.group(2)
    if suffix != unit:
        raise CDMValidationError(f'{where}: {key} requires units [{unit}]' if unit else
                                 f'{where}: {key} must be dimensionless')
    result = float(match.group(1))
    if not math.isfinite(result):
        raise CDMValidationError(f'{where}: {key} must be finite')
    return result


def _optional_number(mapping: dict, key: str, unit: str | None,
                     where: str, *, lower: float | None = None,
                     upper: float | None = None) -> float | None:
    if key not in mapping:
        return None
    value = _number(mapping, key, unit, where)
    if lower is not None and value < lower:
        raise CDMValidationError(f'{where}: {key} below allowed minimum')
    if upper is not None and value > upper:
        raise CDMValidationError(f'{where}: {key} above allowed maximum')
    return value


def _optional_complete_vector(mapping: dict, prefix: str, axes: tuple[str, ...],
                              unit: str) -> dict[str, float] | None:
    keys = [f'{prefix}{axis}' for axis in axes]
    present = [key in mapping for key in keys]
    if not any(present):
        return None
    if not all(present):
        raise CDMValidationError(f'relative metadata: incomplete {prefix} vector')
    return {axis: _number(mapping, key, unit, 'relative metadata')
            for axis, key in zip(axes, keys)}


def _time(mapping: dict, key: str, where: str) -> str:
    value = _required(mapping, key, where)
    if not re.fullmatch(r'\d{4}-(?:\d{2}-\d{2}|\d{3})T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?', value):
        raise CDMValidationError(f'{where}: invalid UTC timestamp {key}')
    try:
        if re.match(r'^\d{4}-\d{3}T', value):
            # The optional Z applies to the ordinal date form as well.
            stamp = value.rstrip('Z')
            dt = datetime.strptime(stamp, '%Y-%jT%H:%M:%S.%f' if '.' in stamp else '%Y-%jT%H:%M:%S')
        else:
            dt = datetime.fromisoformat(value.rstrip('Z'))
        return dt.replace(tzinfo=timezone.utc).isoformat()
    except ValueError as exc:
        raise CDMValidationError(f'{where}: invalid UTC timestamp {key}') from exc


def _covariance(mapping: dict, where: str) -> list[list[float]]:
    matrix = np.zeros((6, 6), dtype=np.float64)
    for i, row_axis in enumerate(AXES):
        for j, col_axis in enumerate(AXES[:i+1]):
            key = f'C{row_axis}_{col_axis}'
            unit = 'm**2' if i < 3 else ('m**2/s' if j < 3 else 'm**2/s**2')
            matrix[i, j] = matrix[j, i] = _number(mapping, key, unit, where)

    diag = np.diag(matrix)
    if np.any(diag < 0):
        raise CDMValidationError(f'{where}: negative covariance diagonal')
    for i, d in enumerate(diag):
        if d == 0 and np.any(matrix[i, :] != 0):
            raise CDMValidationError(f'{where}: zero variance with nonzero covariance')

    # Normalize to a dimensionless correlation matrix to avoid mixing metres and
    # m/s in a numerically ill-conditioned eigenvalue check.
    scale = np.sqrt(np.maximum(diag, 0))
    scale = np.where(scale > 0, scale, 1.0)
    corr = matrix / np.outer(scale, scale)
    smallest = float(np.linalg.eigvalsh(corr).min())
    if smallest < -1e-8:
        raise CDMValidationError(f'{where}: covariance is not positive semidefinite')
    return matrix.tolist()


def _object(mapping: dict, expected: str) -> dict:
    where = expected
    for field in OBJECT_REQUIRED:
        _required(mapping, field, where)
    # This subset only handles the mandatory RTN covariance, not alternate
    # covariance representations or cross-object covariance terms.
    for extra in ('ALT_COV_TYPE', 'ALT_COV_REF_FRAME'):
        if extra in mapping:
            raise CDMValidationError(f'{where}: {extra} requires a separate covariance parser')
    if mapping.get('EPHEMERIS_NAME', '').strip() == 'ODM':
        _required(mapping, 'ODM_MSG_LINK', where)
    frame = mapping['REF_FRAME'].strip()
    if frame not in ALLOWED_FRAMES:
        raise CDMValidationError(f'{where}: unsupported REF_FRAME {frame!r}')
    components = [_number(mapping, key, 'km' if i < 3 else 'km/s', where)
                  for i, key in enumerate(STATES)]
    pos = components[:3]
    vel = components[3:]
    if not math.sqrt(sum(p*p for p in pos)) > 0:
        raise CDMValidationError(f'{where}: zero-length state position')
    return {
        'object_label': expected,
        'object_designator': mapping['OBJECT_DESIGNATOR'],
        'catalog_name': mapping['CATALOG_NAME'],
        'object_name': mapping['OBJECT_NAME'],
        'international_designator': mapping['INTERNATIONAL_DESIGNATOR'],
        'ephemeris_name': mapping['EPHEMERIS_NAME'],
        'covariance_method': mapping['COVARIANCE_METHOD'],
        'maneuverable': mapping['MANEUVERABLE'],
        'reference_frame': frame,
        'orbit_center': mapping.get('ORBIT_CENTER'),
        'covariance_source': mapping.get('COVARIANCE_SOURCE'),
        'object_type': mapping.get('OBJECT_TYPE'),
        'state_at_tca': {'position_km': pos, 'velocity_km_s': vel},
        'covariance_rtn_6x6_si': _covariance(mapping, where),
    }


def parse_cdm_kvn(document: str | bytes) -> dict:
    """Parse strictly checked CDM KVN and return in-memory data only.

    No network, database, authentication, API, or operator behavior is changed.
    The CDM's stated collision probability, when present, is NEVER recomputed.
    """
    if isinstance(document, str):
        try:
            raw = document.encode('ascii')
        except UnicodeEncodeError as exc:
            raise CDMValidationError('CDM must be ASCII') from exc
    elif isinstance(document, bytes):
        raw = document
    else:
        raise CDMValidationError('Expected CDM KVN text or bytes')
    if not raw or len(raw) > MAX_BYTES:
        raise CDMValidationError('Empty or oversized CDM')
    try:
        content = raw.decode('ascii')
    except UnicodeDecodeError as exc:
        raise CDMValidationError('CDM must be ASCII') from exc

    head: dict[str, str] = {}
    object_blocks: list[dict[str, str]] = []
    current = head
    first = None
    for line_number, line in enumerate(content.splitlines(), start=1):
        if len(line) > 254 or any((ord(c) < 32 and c != '\r') or ord(c) > 126 for c in line):
            raise CDMValidationError(f'Line {line_number}: invalid CDM characters or length')
        line = line.strip()
        if not line:
            continue
        # CCSDS CDM/KVN comments use "COMMENT free text" without an equals sign.
        # Ignore comments after the version declaration, without treating a
        # different keyword beginning with COMMENT as a comment.
        if line == 'COMMENT' or line.startswith('COMMENT '):
            if first is None:
                raise CDMValidationError('First nonblank keyword must be CCSDS_CDM_VERS')
            continue
        if '=' not in line:
            raise CDMValidationError(f'Line {line_number}: expected KEY = VALUE')
        key, value = (v.strip() for v in line.split('=', 1))
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*', key):
            raise CDMValidationError(f'Line {line_number}: invalid keyword')
        if first is None:
            first = key
            if first != 'CCSDS_CDM_VERS':
                raise CDMValidationError('First nonblank keyword must be CCSDS_CDM_VERS')
        if key == 'COMMENT':
            continue
        if key == 'OBJECT':
            # CCSDS uses OBJECT1/OBJECT2. TraCSS documentation also displays
            # OBJECT 1 / OBJECT 2 in its KVN examples. Accept those only for v2.
            version = head.get('CCSDS_CDM_VERS')
            marker_value = value.replace(' ', '') if version == '2.0' else value
            if marker_value not in ('OBJECT1', 'OBJECT2') or marker_value != f'OBJECT{len(object_blocks)+1}':
                raise CDMValidationError('Expected exactly OBJECT1 followed by OBJECT2')
            if len(object_blocks) == 2:
                raise CDMValidationError('More than two object blocks')
            current = {'OBJECT': value}
            object_blocks.append(current)
            continue
        if key in current:
            raise CDMValidationError(f'Line {line_number}: duplicate keyword {key}')
        current[key] = value

    version = _required(head, 'CCSDS_CDM_VERS', 'header')
    if version not in SUPPORTED_VERSIONS:
        raise CDMValidationError('Only CCSDS CDM KVN versions 1.0 and 2.0 are supported')
    if len(object_blocks) != 2:
        raise CDMValidationError('Exactly two OBJECT blocks are required')
    creation = _time(head, 'CREATION_DATE', 'header')
    tca = _time(head, 'TCA', 'relative metadata')
    originator = _required(head, 'ORIGINATOR', 'header')
    message_id = _required(head, 'MESSAGE_ID', 'header')
    miss_m = _number(head, 'MISS_DISTANCE', 'm', 'relative metadata')
    if miss_m < 0:
        raise CDMValidationError('MISS_DISTANCE cannot be negative')
    
    # Treat blank optional Pc fields as absent.
    # Preserve validation for nonempty values.
    for key in ('COLLISION_PROBABILITY', 'COLLISION_PROBABILITY_METHOD'):
        if key in head and not head[key].strip():
            del head[key]

    supplied_pc = _optional_number(head, 'COLLISION_PROBABILITY', None,
                                   'relative metadata', lower=0, upper=1)
    max_pc = _optional_number(head, 'COLLISION_MAX_PROBABILITY', None,
                              'relative metadata', lower=0, upper=1)
    mahalanobis = _optional_number(head, 'MAHALANOBIS_DISTANCE', None,
                                   'relative metadata', lower=0)
    supplied_speed = _optional_number(head, 'RELATIVE_SPEED', 'm/s',
                                      'relative metadata', lower=0)
    relative_pos = _optional_complete_vector(head, 'RELATIVE_POSITION_',
                                              ('R', 'T', 'N'), 'm')
    relative_vel = _optional_complete_vector(head, 'RELATIVE_VELOCITY_',
                                              ('R', 'T', 'N'), 'm/s')
    # Preserve v1's accepted subset. Newer fields are not silently accepted in v1.
    if version == '1.0' and any(x is not None for x in (max_pc, mahalanobis)):
        raise CDMValidationError('Version 2.0-only fields supplied in CDM 1.0')
    if 'COLLISION_MAX_PC_METHOD' in head and max_pc is None:
        raise CDMValidationError('COLLISION_MAX_PC_METHOD without maximum probability')
    if 'COLLISION_PROBABILITY_METHOD' in head and supplied_pc is None:
        raise CDMValidationError('COLLISION_PROBABILITY_METHOD without probability')
    if 'CONJUNCTION_ID' in head and not head['CONJUNCTION_ID'].strip():
        raise CDMValidationError('Empty CONJUNCTION_ID')

    objs = [_object(x, f'OBJECT{i}') for i, x in enumerate(object_blocks, start=1)]
    if objs[0]['reference_frame'] != objs[1]['reference_frame']:
        raise CDMValidationError('Object state-vector reference frames differ')
    if objs[0]['object_designator'] == objs[1]['object_designator']:
        raise CDMValidationError('Both object designators are identical')
    # Verify the reported relative speed against the two Cartesian velocities
    # without attempting any reference-frame transformation.
    derived_speed = math.sqrt(sum((a-b)**2 for a, b in zip(
        objs[0]['state_at_tca']['velocity_km_s'],
        objs[1]['state_at_tca']['velocity_km_s']))) * 1000.0
    speed_consistency = (supplied_speed is None or
                         abs(derived_speed - supplied_speed) <= max(1.0, supplied_speed * 0.01))
    relative_m = math.sqrt(sum((a-b)**2 for a, b in zip(
        objs[0]['state_at_tca']['position_km'], objs[1]['state_at_tca']['position_km']))) * 1000.0
    difference = abs(relative_m - miss_m)
    # Disagreement is a review signal. Do not discard a potentially important CDM.
    consistency = difference <= max(10.0, miss_m * 0.01)

    return {
        'schema_version': 'orbitguard_cdm_intake_v1',
        'input_type': f'CCSDS_CDM_KVN_{version}',
        'cdm_version': version,
        'conjunction_id': head.get('CONJUNCTION_ID'),
        'input_sha256': sha256(raw).hexdigest(),
        'message_id': message_id,
        'originator': originator,
        'creation_date_utc': creation,
        'tca_utc': tca,
        'miss_distance_m': miss_m,
        'provider_reported_collision_probability': supplied_pc,
        'provider_reported_collision_probability_method': head.get('COLLISION_PROBABILITY_METHOD'),
        'provider_reported_max_collision_probability': max_pc,
        'provider_reported_max_pc_method': head.get('COLLISION_MAX_PC_METHOD'),
        'provider_reported_mahalanobis_distance': mahalanobis,
        'provider_reported_relative_speed_m_s': supplied_speed,
        'provider_reported_relative_position_rtn_m': relative_pos,
        'provider_reported_relative_velocity_rtn_m_s': relative_vel,
        'computed_collision_probability': None,
        'object_states_frame': objs[0]['reference_frame'],
        'objects': objs,
        'geometry_check': {
            'relative_position_norm_m': relative_m,
            'difference_from_reported_m': difference,
            'consistent_with_reported_miss_distance': consistency,
            'derived_relative_speed_m_s': derived_speed,
            'consistent_with_reported_relative_speed': speed_consistency,
        },
        'data_provenance': {
            'kind': 'unverified_supplied_CDM',
            'independent_source_verified': False,
            'provider_signature_verified': False,
            'raw_sha256_recorded': True,
        },
        'status': 'parsed_with_geometry_warning' if not (consistency and speed_consistency) else 'parsed_unverified',
        'operational_clearance': False,
        'maneuver_recommendation': False,
        'notes': [
            'Experimental CDM 1.0/2.0 KVN subset only; no persistence, provider authentication, frame conversion, or collision probability computation.',
            'RTN covariance is per object. It has not been transformed or combined into encounter-plane covariance.',
            'Provider-reported Pc and relative fields, when present, are unverified and not recomputed.',
            'This is not full CCSDS CDM 2.0 conformance; alternate covariance and XML/JSON are unsupported.',
        ],
    }
