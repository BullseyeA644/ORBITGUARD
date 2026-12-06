/** Checkpoint 5H. Browser-only client for the existing 5G research endpoint. */
export const DEFAULT_RESEARCH_CDM_ENDPOINT = '/api/v1/cdm/research/pc';

export class ResearchCdmError extends Error {
  constructor(message, status = null, stage = null) {
    super(message);
    this.name = 'ResearchCdmError';
    this.status = status;
    this.stage = stage;
  }
}

export function buildResearchCdmPayload({
  cdmKvn,
  hardBodyRadiusM,
  radiusProvenance,
  assumeIndependentPositionErrors,
}) {
  if (typeof cdmKvn !== 'string' || !cdmKvn.trim()) {
    throw new ResearchCdmError('Paste or load a CDM KVN message first.');
  }
  if (new TextEncoder().encode(cdmKvn).length > 1_000_000) {
    throw new ResearchCdmError('CDM exceeds the 1 MB intake limit.');
  }
  const radius = Number(hardBodyRadiusM);
  if (typeof hardBodyRadiusM === 'string' && !hardBodyRadiusM.trim()) {
    throw new ResearchCdmError('Enter the combined hard-body radius.');
  }
  if (!Number.isFinite(radius) || radius <= 0 || radius > 1_000_000) {
    throw new ResearchCdmError('Combined hard-body radius must be greater than zero and no more than 1,000,000 m.');
  }
  const source = typeof radiusProvenance === 'string' ? radiusProvenance.trim() : '';
  if (!source || source.length > 256) {
    throw new ResearchCdmError('Enter the source of the combined hard-body radius (1–256 characters).');
  }
  if (assumeIndependentPositionErrors !== true) {
    throw new ResearchCdmError('Confirm the independent-position-error assumption before calculating.');
  }
  return {
    cdm_kvn: cdmKvn,
    hard_body_radius_m: radius,
    radius_provenance: source,
    assume_independent_position_errors: true,
  };
}

function errorDetail(body) {
  const detail = body?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail.message === 'string') return detail.message;
  if (Array.isArray(detail)) return detail.slice(0, 3).map((item) => item.msg || 'Invalid request field').join('. ');
  return null;
}

export async function requestResearchCdmPc({
  apiKey,
  cdmKvn,
  hardBodyRadiusM,
  radiusProvenance,
  assumeIndependentPositionErrors,
  endpoint = DEFAULT_RESEARCH_CDM_ENDPOINT,
  signal,
  fetchFn = fetch,
}) {
  if (typeof apiKey !== 'string' || !apiKey.trim()) {
    throw new ResearchCdmError('Connect Operator A or Operator B before using research Pc.', 401);
  }
  // Only the fixed same-origin research route may receive operator credentials.
  if (endpoint !== DEFAULT_RESEARCH_CDM_ENDPOINT) {
    throw new ResearchCdmError('Research endpoint must be the approved same-origin path.');
  }
  const body = buildResearchCdmPayload({
    cdmKvn,
    hardBodyRadiusM,
    radiusProvenance,
    assumeIndependentPositionErrors,
  });

  let response;
  try {
    response = await fetchFn(endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        'X-Operator-Key': apiKey.trim(),
      },
      body: JSON.stringify(body),
      signal,
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
    });
  } catch (error) {
    if (error?.name === 'AbortError') throw error;
    throw new ResearchCdmError('Unable to reach the CDM API. Check the FastAPI server and Vite proxy.');
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    // A Vite HTML 404 should not appear to the operator as malformed CDM.
    if (!response.ok) {
      throw new ResearchCdmError(`CDM API returned HTTP ${response.status}. Check the frontend proxy route.`, response.status);
    }
    throw new ResearchCdmError('CDM API returned a non-JSON response.', response.status);
  }
  if (!response.ok) {
    const stage = typeof data?.detail?.code === 'string' ? data.detail.code : null;
    const message = errorDetail(data)
      || (response.status === 401 || response.status === 403
        ? 'Operator authorization failed. Reconnect with your existing API key.'
        : `CDM research assessment failed (HTTP ${response.status}).`);
    throw new ResearchCdmError(message, response.status, stage);
  }
  // Checkpoint 5L returns a normal numeric Pc OR a strictly identified
  // extreme-tail bound. A logarithmic bound is never a computed Pc.
  const normalPc = typeof data?.computed_collision_probability === 'number'
    && Number.isFinite(data.computed_collision_probability)
    && data.computed_collision_probability > 0
    && data.computed_collision_probability <= 1
    && data.status !== 'numerically_unresolvable';
  const tailBound = data?.status === 'numerically_unresolvable'
    && data.computed_collision_probability === null
    && typeof data.log10_probability_upper_bound === 'number'
    && Number.isFinite(data.log10_probability_upper_bound)
    && data.log10_probability_upper_bound < 0
    && data.bound_method === 'gaussian_projection_halfspace_logcdf'
    && data.bound_is_probability_estimate === false
    && data.operational_clearance === false
    && data.automatic_maneuver_recommendation === false;
  if (!data || data.analysis_type !== 'research_short_encounter_2d_pc'
      || (!normalPc && !tailBound)) {
    throw new ResearchCdmError('Unexpected research Pc response from the server.');
  }
  return data;
}

export function formatProbabilityFraction(value) {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0 || value > 1) return 'Unavailable';
  if (value === 0) return '0 (numerical result)';
  const percent = value * 100;
  if (percent < 0.0001) return `${value.toExponential(5)} (${percent.toExponential(4)}%)`;
  return `${percent.toFixed(6)}%`;
}

export function formatMetric(value, digits = 3) {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString(undefined, { maximumFractionDigits: digits })
    : 'Unavailable';
}
