// Step 44. Display real CelesTrak SGP4/TEME results. Never merge with DEMO events.
export function realSgp4Summary(data) {
  if (!data || data.mode !== 'real_gp_sgp4_screening' || !Array.isArray(data.pair_results)) return null;
  return {
    objects: Number(data.objects_propagated || 0),
    pairs: Number(data.pairs_screened || 0),
    flags: Number(data.flagged_pair_count || 0),
    edge: Number(data.window_edge_pair_count || 0),
    aged: Number(data.old_element_epoch_objects || 0),
    skipped: Array.isArray(data.skipped_objects) ? data.skipped_objects.length : 0,
    time: data.analysis_start_utc || null,
    cache: data.cache_status || 'unknown',
    states: Array.isArray(data.position_states) ? data.position_states : [],
  };
}
export function realSgp4Pairs(data, choice = 'nearest') {
  if (!realSgp4Summary(data)) return [];
  const rows = data.pair_results.filter((row) => Number.isFinite(row.minimum_sampled_separation_m));
  const filtered = choice === 'flagged' ? rows.filter((row) => row.flagged_for_review)
    : choice === 'edge' ? rows.filter((row) => row.window_edge_minimum) : rows;
  return filtered.slice().sort((a,b) => a.minimum_sampled_separation_m - b.minimum_sampled_separation_m);
}
export function readableRealSgp4Distance(m) {
  if (typeof m !== 'number' || !Number.isFinite(m) || m < 0) return '—';
  return m < 1000 ? `${m.toFixed(2)} m` : `${(m/1000).toFixed(3)} km`;
}
export function readableRealSgp4Time(value) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '—';
}
