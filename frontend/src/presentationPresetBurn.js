// Optional prefill for the coordination demonstration. Does not submit an intent.
export const TRADEOFF_SCENARIO = 'coordination_tradeoff_v1';

export function suggestedPresetBurn(analysis, nowMs = Date.now()) {
  if (analysis?.scenario?.scenario_type !== TRADEOFF_SCENARIO) return null;
  const start = Date.parse(analysis?.evaluation_start_utc || '');
  const end = Date.parse(analysis?.evaluation_end_utc || '');
  const burn = start + 4 * 60 * 1000;
  if (!Number.isFinite(start) || !Number.isFinite(end) ||
      burn <= nowMs + 60 * 1000 || burn >= end - 60 * 1000) return null;
  return { direction: 'radial_out', deltaV: '0.5', plannedUtc: new Date(burn).toISOString() };
}
