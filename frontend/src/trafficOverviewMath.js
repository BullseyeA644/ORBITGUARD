// Small pure helpers, kept independent from React and WebGL for testing.
export const GROUPS = ['all', 'operator_a', 'operator_b', 'debris'];

export function trafficGroup(object) {
  return object?.kind === 'debris' ? 'debris' : object?.operator_id || 'unknown';
}

export function visibleTraffic(objects, group = 'all') {
  const list = Array.isArray(objects) ? objects : [];
  if (group === 'all') return list;
  return list.filter((object) => trafficGroup(object) === group);
}

export function samplePosition(object, cursor) {
  const samples = object?.positions_km;
  if (!Array.isArray(samples) || !samples.length) return null;
  const at = Math.max(0, Math.min(samples.length - 1, Math.floor(cursor)));
  const point = samples[at];
  return Array.isArray(point) && point.length === 3 && point.every(Number.isFinite) ? point : null;
}

export function trafficSummary(report) {
  if (!report || !Array.isArray(report.objects) || !Array.isArray(report.encounters)) return null;
  return {
    objects: report.objects.length,
    pairs: report.encounters.length,
    flagged: report.encounters.filter((event) => event.screening_flagged).length,
  };
}

export function trafficLocalTime(timestamp) {
  const date = new Date(timestamp);
  return Number.isFinite(date.getTime())
    ? date.toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit' })
    : '—';
}
