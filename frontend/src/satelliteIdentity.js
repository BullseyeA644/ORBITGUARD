// Synthetic catalogue names. Event membership determines maneuver eligibility.
// The backend, never these UI helpers, enforces ownership.
export const SATELLITES = Object.freeze({
  10001: { code: 'A1', operator: 'operator_a', coordinated: true },
  10002: { code: 'B1', operator: 'operator_b', coordinated: true },
  10003: { code: 'A2', operator: 'operator_a', coordinated: false },
  10004: { code: 'A3', operator: 'operator_a', coordinated: false },
  10005: { code: 'B2', operator: 'operator_b', coordinated: false },
  10006: { code: 'B3', operator: 'operator_b', coordinated: false },
  90001: { code: 'D1', operator: null, coordinated: false },
  90002: { code: 'D2', operator: null, coordinated: false },
  90003: { code: 'D3', operator: null, coordinated: false },
  90004: { code: 'D4', operator: null, coordinated: false },
});
export function objectCode(norad) {
  return SATELLITES[Number(norad)]?.code || `NORAD ${norad}`;
}
export function isCoordinatedPair(a,b) {
  return (Number(a)===10001 && Number(b)===10002) || (Number(a)===10002 && Number(b)===10001);
}
export function objectPermission(norad, pair = null) {
  const metadata = SATELLITES[Number(norad)];
  if (!metadata?.operator) return 'Debris is monitoring-only. No owner maneuver controls.';
  if (pair && [pair.aId, pair.bId].includes(Number(norad))) {
    return `Maneuver planning available for ${metadata.code} in the selected event, subject to owner authorization.`;
  }
  if (metadata.coordinated && pair === null) return 'Maneuver planning available for A1/B1 default event.';
  return `Maneuver planning not enabled for ${metadata.code} in the current event. Create an event selecting this satellite.`;
}
