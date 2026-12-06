export function distanceM(value) {
  return typeof value === 'number' && Number.isFinite(value)
    ? `${value.toFixed(3)} m` : '—';
}
export function gainM(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${value > 0 ? '+' : ''}${value.toFixed(3)} m`;
}
export function statusLabel(response) {
  const statuses = {
    shortlist_ready: 'Physics-verified shortlist ready',
    not_flagged: 'No maneuver needed under the demo threshold',
    incomplete_window: 'Review the encounter window first',
    expired_event: 'Launch a fresh encounter event',
    no_valid_future_burns: 'No future burn time inside this window',
    counterpart_plan_outside_window: 'Other operator plan is outside the encounter window',
    no_verified_improvement: 'No verified primary improvement found',
  };
  return statuses[response?.status] || 'No candidates available';
}
export function freshForEvent(response, eventId, version, ownedId) {
  return response?.event_id === eventId && response?.event_version === version
    && response?.owned_norad_id === ownedId;
}
