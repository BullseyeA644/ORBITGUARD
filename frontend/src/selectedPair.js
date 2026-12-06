import { SATELLITES, objectCode } from './satelliteIdentity.js';

export const OPERATOR_A_FLEET = Object.freeze([10001, 10003, 10004]);
export const OPERATOR_B_FLEET = Object.freeze([10002, 10005, 10006]);

export function validFleetPair(a, b) {
  return OPERATOR_A_FLEET.includes(Number(a)) && OPERATOR_B_FLEET.includes(Number(b));
}

export function selectedPair(event) {
  const aId = Number(event?.object_a_norad_id ?? 10001);
  const bId = Number(event?.object_b_norad_id ?? 10002);
  if (!validFleetPair(aId, bId)) return null;
  return { aId, bId, aCode: objectCode(aId), bCode: objectCode(bId) };
}

export function pairName(event) {
  const pair = selectedPair(event);
  return pair ? `${pair.aCode} / ${pair.bCode}` : 'Unknown satellite pair';
}

export function operatorSatellite(event, operatorId) {
  const pair = selectedPair(event);
  if (!pair) return null;
  return operatorId === 'operator_a' ? pair.aId : operatorId === 'operator_b' ? pair.bId : null;
}

export function caseTitles(pair) {
  const a = pair?.aCode || 'A';
  const b = pair?.bCode || 'B';
  return [
    { key: 'neither', title: 'Neither maneuvers', subtitle: 'No-burn baseline', marker: '01' },
    { key: 'operator_a_only', title: `${a} only (Operator A)`, subtitle: `${a} maneuver applied`, marker: '02' },
    { key: 'operator_b_only', title: `${b} only (Operator B)`, subtitle: `${b} maneuver applied`, marker: '03' },
    { key: 'both', title: `${a} and ${b} maneuver`, subtitle: 'Both planned burns simulated', marker: '04' },
  ];
}

export function fleetOptions(ids) {
  return ids.map((id) => ({ id, code: SATELLITES[id].code }));
}
