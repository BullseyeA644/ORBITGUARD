export const BASE = '/api/v1/coordination';

function formatError(data, fallback) {
  if (typeof data?.detail === 'string') return data.detail;
  if (Array.isArray(data?.detail)) {
    return data.detail.map((item) => item?.msg || 'Invalid request').join(', ');
  }
  if (typeof data?.detail?.message === 'string') return data.detail.message;
  return fallback;
}

export async function requestJson(path, key, { method = 'GET', body, ifMatch, signal } = {}) {
  const headers = { 'X-Operator-Key': key, Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (ifMatch !== undefined) {
    if (!Number.isInteger(ifMatch) || ifMatch < 0) throw new Error('Invalid event version.');
    headers['If-Match'] = String(ifMatch);
  }
  const response = await fetch(`${BASE}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
    cache: 'no-store',
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(formatError(data, `Request failed (HTTP ${response.status})`));
    error.status = response.status;
    error.currentVersion = data?.detail?.current_version;
    throw error;
  }
  return data;
}

export function getJson(path, key, signal) {
  return requestJson(path, key, { signal });
}

export function submitIntent(eventId, key, body) {
  return requestJson(`/events/${encodeURIComponent(eventId)}/intents`, key, {
    method: 'POST', body,
  });
}

export function reviseIntent(eventId, intentId, key, version, body) {
  return requestJson(`/events/${encodeURIComponent(eventId)}/intents/${encodeURIComponent(intentId)}`, key, {
    method: 'PATCH', body, ifMatch: version,
  });
}

export function withdrawIntent(eventId, intentId, key, version) {
  return requestJson(`/events/${encodeURIComponent(eventId)}/intents/${encodeURIComponent(intentId)}`, key, {
    method: 'DELETE', ifMatch: version,
  });
}


// Create a specific A-owned / B-owned pair, with a future synthetic epoch.
export function createPairEvent(key, aId, bId, leadMinutes = 30) {
  return requestJson('/events/pairs', key, {
    method: 'POST',
    body: {
      object_a_norad_id: Number(aId),
      object_b_norad_id: Number(bId),
      epoch_lead_minutes: Number(leadMinutes),
    },
  });
}

// New shared demo events are created by the server, not by the browser clock.
export function createDemoEvent(key) {
  return requestJson('/events', key, { method: 'POST' });
}

// Restart one synthetic event as a new run. Old run and its intents are archived.
export function rerunDemoEvent(eventId, key, eventVersion, leadMinutes = 60) {
  return requestJson(`/events/${encodeURIComponent(eventId)}/rerun`, key, {
    method: 'POST',
    ifMatch: eventVersion,
    body: { lead_minutes: leadMinutes },
  });
}

export function getDemoRuns(eventId, key) {
  return getJson(`/events/${encodeURIComponent(eventId)}/runs`, key);
}


// Creates a fully propagated, named A1/B1 presentation event, not a canned animation.
export function createPresetEvent(key, presetId, leadMinutes = 30) {
  if (!/^[a-z0-9_]+$/.test(presetId)) throw new Error('Invalid preset ID.');
  return requestJson(`/events/presets/${encodeURIComponent(presetId)}`, key, {
    method: 'POST', body: { epoch_lead_minutes: Number(leadMinutes) },
  });
}
