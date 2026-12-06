/** Explicit, research-only radius sweep. Reuses the existing authenticated API. */
import { requestResearchCdmPc } from './researchCdmClient.mjs';

export const HYPOTHETICAL_RADII_M = Object.freeze([1, 2, 5]);
export const HYPOTHETICAL_RADIUS_PROVENANCE = 'hypothetical_radius_sensitivity_only_not_verified';

export async function runResearchRadiusSensitivity({
  apiKey,
  cdmKvn,
  assumeIndependentPositionErrors,
  endpoint,
  signal,
  requestFn = requestResearchCdmPc,
}) {
  if (assumeIndependentPositionErrors !== true) {
    throw new Error('Confirm the independent-position-error assumption before comparing radii.');
  }
  const rows = [];
  for (const radiusM of HYPOTHETICAL_RADII_M) {
    if (signal?.aborted) {
      const error = new Error('Radius sensitivity request cancelled.');
      error.name = 'AbortError';
      throw error;
    }
    const result = await requestFn({
      apiKey,
      cdmKvn,
      hardBodyRadiusM: radiusM,
      radiusProvenance: HYPOTHETICAL_RADIUS_PROVENANCE,
      assumeIndependentPositionErrors: true,
      endpoint,
      signal,
    });
    if (result?.operational_clearance !== false || result?.automatic_maneuver_recommendation !== false) {
      throw new Error('Research radius comparison returned unsafe decision flags.');
    }
    rows.push({ radiusM, result });
  }
  return rows;
}
