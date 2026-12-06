// Step 43: display-only helpers. Never turn GP elements into synthetic encounter states.
export function realGpSummary(data) {
  if (!data || data.mode !== 'real_gp_catalog_only' || !Array.isArray(data.records)) return null;
  const aged = data.records.filter((r) => r.element_epoch_category === 'epoch_older_than_48h').length;
  const future = data.records.filter((r) => r.element_epoch_category === 'epoch_in_future').length;
  return {
    total: data.records.length,
    aged,
    future,
    cacheState: data.cache_status || 'unknown',
    provider: data.provider || 'Unknown provider',
    fetchedAt: data.fetched_at_utc || null,
    isCached: data.cache_status !== 'fetched',
    hasStaleWarning: data.cache_status === 'stale_after_error',
    sha256: data.response_sha256 || null,
  };
}

export function isRealGpRecord(row) {
  return !!row && Number.isInteger(row.norad_id) && row.norad_id > 0
    && typeof row.name === 'string' && typeof row.element_epoch_utc === 'string';
}

export function filteredRealGpRecords(data, query = '') {
  if (!realGpSummary(data)) return [];
  const term = String(query).trim().toLowerCase();
  return data.records.filter((row) => isRealGpRecord(row)
    && (!term || row.name.toLowerCase().includes(term) || String(row.norad_id).includes(term)))
    .slice().sort((a, b) => a.norad_id - b.norad_id);
}

export function epochStatusText(status) {
  if (status === 'epoch_within_48h') return 'Epoch ≤48h old';
  if (status === 'epoch_older_than_48h') return 'Epoch >48h old';
  if (status === 'epoch_in_future') return 'Future element epoch';
  return 'Epoch unknown';
}

export function readableGpTime(utc) {
  const t = new Date(utc || '');
  return Number.isNaN(t.getTime()) ? 'Unknown' : t.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
}
