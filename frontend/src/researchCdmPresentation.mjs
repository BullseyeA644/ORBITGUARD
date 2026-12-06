/** Checkpoint 5M: explicit distinction between estimated Pc and tail bounds. */
import { formatProbabilityFraction } from './researchCdmClient.mjs';
import { SYNTHETIC_RESEARCH_CDM } from './researchCdmSample.mjs';

export const SYNTHETIC_EXTREME_TAIL_CDM = SYNTHETIC_RESEARCH_CDM
  .replace('MISS_DISTANCE = 10.0 [m]', 'MISS_DISTANCE = 10000.0 [m]')
  .replace('X = 7000.01 [km]', 'X = 7010.0 [km]');

export function presentResearchPc(result) {
  const tail = result?.status === 'numerically_unresolvable'
    && result?.computed_collision_probability === null
    && result?.bound_is_probability_estimate === false;
  if (tail) {
    const log = result.log10_probability_upper_bound;
    return {
      isTail: true,
      displayedPc: 'Numerically unresolvable',
      subtitle: 'No computed Pc. An upper bound is not zero risk.',
      log10UpperBound: typeof log === 'number' && Number.isFinite(log)
        ? log.toFixed(4) : 'Unavailable',
    };
  }
  const pc = result?.computed_collision_probability;
  const valid = typeof pc === 'number' && Number.isFinite(pc) && pc > 0 && pc <= 1;
  return {
    isTail: false,
    displayedPc: valid ? formatProbabilityFraction(pc) : 'Not calculated',
    subtitle: valid ? 'OrbitGuard 2D Gaussian research estimate' : 'No valid computed probability supplied',
    log10UpperBound: null,
  };
}
