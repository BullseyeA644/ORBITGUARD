/** Same-origin authenticated API. Never place operator keys in URLs or bodies. */
export const BASE_URL = '/api/v1/coordination/real-data/stations/update-consistency';
export const VALID_ACTIONS = Object.freeze({
  capture: {method: 'POST', url: `${BASE_URL}/capture`},
  report: {method: 'GET', url: `${BASE_URL}/report`},
  benchmark: {method: 'GET', url: `${BASE_URL}/benchmark`},
});

export async function requestTemporalGp({apiKey, action, signal, fetchImpl = fetch} = {}) {
  const route = VALID_ACTIONS[action];
  if (!route) throw new Error('Unsupported temporal GP action.');
  if (typeof apiKey !== 'string' || !apiKey.trim()) throw new Error('Connect an OrbitGuard operator first.');
  let response;
  try {
    response = await fetchImpl(route.url, {
      method: route.method,
      headers: {'Accept': 'application/json', 'X-Operator-Key': apiKey.trim()},
      cache: 'no-store', credentials: 'same-origin', signal,
    });
  } catch (error) {
    if (error?.name === 'AbortError') throw error;
    throw new Error('OrbitGuard backend unavailable. Check FastAPI and the Vite proxy.');
  }
  if (!(response.headers?.get?.('content-type') || '').includes('application/json')) {
    throw new Error('Expected JSON. Check the backend route and Vite proxy.');
  }
  let data;
  try { data = await response.json(); }
  catch { throw new Error('Could not parse OrbitGuard response.'); }
  if (!response.ok) {
    if ([401, 403].includes(response.status)) throw new Error('Operator key not authorized.');
    const message = typeof data?.detail === 'string' ? data.detail : data?.detail?.message;
    throw new Error((message || `API returned HTTP ${response.status}`).slice(0, 220));
  }
  if (!data || typeof data !== 'object') throw new Error('Unexpected API response.');
  if (action === 'capture' && typeof data.new_element_solutions !== 'number') throw new Error('Invalid capture response.');
  if (action === 'report' && (data.schema_version !== 'orbitguard_gp_temporal_consistency_v1' || !Array.isArray(data.records))) throw new Error('Invalid report response.');
  if (action === 'benchmark' && (data.benchmark !== 'controlled_feature_perturbation_only' || !data.rules || !data.isolation_forest)) throw new Error('Invalid benchmark response.');
  return data;
}

export function metric(value, digits = 2) {
  return typeof value === 'number' && Number.isFinite(value) ? value.toLocaleString('en-US', {maximumFractionDigits: digits}) : 'Unavailable';
}
