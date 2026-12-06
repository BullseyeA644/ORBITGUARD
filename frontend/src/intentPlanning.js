// Pure helpers for the local research demo. Never infer permission from the UI;
// the FastAPI coordination routes enforce ownership and optimistic locking.
export const MANEUVER_DIRECTIONS = [
  { value: 'prograde', label: 'Prograde' },
  { value: 'retrograde', label: 'Retrograde' },
  { value: 'radial_out', label: 'Radial outward' },
  { value: 'radial_in', label: 'Radial inward' },
  { value: 'normal_plus', label: 'Normal +' },
  { value: 'normal_minus', label: 'Normal −' },
];

export function ownedActiveIntents(intents, operatorId, noradId) {
  return (Array.isArray(intents) ? intents : []).filter(
    (intent) => intent.operator_id === operatorId &&
      intent.norad_id === noradId && !['withdrawn', 'archived'].includes(intent.status),
  );
}

export function toLocalInput(isoString) {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return '';
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function suggestedBurnLocal(analysis, now = new Date()) {
  // Suggest a future burn only when the backend's fixed window supports it.
  // Falls back from 10 min lead to 2 min lead for closing windows, or '' if unusable.
  const nowMs = now instanceof Date ? now.getTime() : Number(now);
  const start = Date.parse(analysis?.evaluation_start_utc || '');
  const end = Date.parse(analysis?.evaluation_end_utc || '');
  if (!Number.isFinite(nowMs) || !Number.isFinite(start) || !Number.isFinite(end) || start >= end) {
    return '';
  }
  const earliest = Math.ceil(Math.max(nowMs + 120_000, start + 60_000) / 60_000) * 60_000;
  const preferred = Math.ceil(Math.max(nowMs + 600_000, start + 60_000) / 60_000) * 60_000;
  const chosen = preferred < end - 60_000 ? preferred : earliest;
  if (chosen >= end - 60_000) return '';
  return toLocalInput(new Date(chosen).toISOString());
}

export function getWindowStatus(analysis, now = new Date()) {
  const nowMs = now instanceof Date ? now.getTime() : Number(now);
  const start = Date.parse(analysis?.evaluation_start_utc || '');
  const end = Date.parse(analysis?.evaluation_end_utc || '');
  const windowKnown = Number.isFinite(start) && Number.isFinite(end) && start < end;
  const expired = windowKnown && Number.isFinite(nowMs) && end <= nowMs;
  const recommendedBurnLocal = suggestedBurnLocal(analysis, now);
  return {
    windowKnown,
    expired,
    hasValidFutureBurn: Boolean(recommendedBurnLocal),
    recommendedBurnLocal,
  };
}

export function validatePlan({ direction, deltaV, plannedLocal }, analysis, now = new Date()) {
  const numericDeltaV = Number(deltaV);
  if (!MANEUVER_DIRECTIONS.some((item) => item.value === direction)) {
    return { valid: false, error: 'Choose a maneuver direction.' };
  }
  if (!String(deltaV).trim() || !Number.isFinite(numericDeltaV) || numericDeltaV <= 0 || numericDeltaV > 10) {
    return { valid: false, error: 'Delta-v must be greater than 0 and no more than 10 m/s.' };
  }
  if (!plannedLocal) return { valid: false, error: 'Choose a maneuver date and time.' };
  // datetime-local represents the user's local time. JavaScript converts it
  // to UTC for the backend's AwareDatetime validation.
  const plannedAt = new Date(plannedLocal);
  if (Number.isNaN(plannedAt.getTime())) {
    return { valid: false, error: 'Enter a valid maneuver date and time.' };
  }
  if (plannedAt.getTime() <= now.getTime()) {
    return { valid: false, error: 'Choose a maneuver time in the future.' };
  }
  const start = Date.parse(analysis?.evaluation_start_utc || '');
  const end = Date.parse(analysis?.evaluation_end_utc || '');
  const windowKnown = Number.isFinite(start) && Number.isFinite(end);
  const withinWindow = windowKnown && plannedAt.getTime() >= start && plannedAt.getTime() < end;
  return {
    valid: true,
    plannedAtUTC: plannedAt.toISOString(),
    deltaVMps: numericDeltaV,
    withinWindow,
    windowKnown,
  };
}

export function hasMeaningfulChange(draft, activeIntent, validated) {
  if (!activeIntent) return true;
  return draft.direction !== activeIntent.direction ||
    validated.deltaVMps !== activeIntent.delta_v_m_s ||
    // A datetime-local control uses minute precision. Compare to the minute to
    // avoid treating the backend's fractional seconds as a user edit.
    Math.floor(Date.parse(validated.plannedAtUTC) / 60000) !==
      Math.floor(Date.parse(activeIntent.planned_at_utc) / 60000);
}

export function versionConflictMessage(error) {
  if (error?.status === 409) {
    return 'Another intent change was saved first. The event has advanced. Check the latest version and retry.';
  }
  if (error?.status === 401 || error?.status === 403) {
    return 'Access denied. Connect with the API key for the satellite owner.';
  }
  return error?.message || 'Request failed. Check the server and retry.';
}
