import { useEffect, useState } from 'react';
import { buildResearchCdmPayload, formatProbabilityFraction } from './researchCdmClient.mjs';

// Research-only addition. Calls a fixed same-origin endpoint with existing credentials.
export default function CovarianceSensitivityPanel({ apiKey, cdmKvn, radius, radiusSource, independent }) {
  const [pending, setPending] = useState(false);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => { setData(null); setError(''); }, [apiKey, cdmKvn, radius, radiusSource, independent]);

  async function run() {
    setData(null); setError('');
    let body;
    try {
      body = buildResearchCdmPayload({ cdmKvn, hardBodyRadiusM: radius, radiusProvenance: radiusSource, assumeIndependentPositionErrors: independent });
    } catch (err) { setError(err.message); return; }
    if (!apiKey) { setError('Connect an operator first.'); return; }
    setPending(true);
    try {
      const res = await fetch('/api/v1/cdm/research/covariance-sensitivity', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Operator-Key': apiKey.trim() },
        body: JSON.stringify(body), cache: 'no-store', credentials: 'omit', redirect: 'error',
      });
      const json = await res.json().catch(() => null);
      if (!res.ok) throw new Error(json?.detail?.message || `Research API error (${res.status})`);
      if (json?.analysis_type !== 'research_hypothetical_covariance_sensitivity' || !Array.isArray(json.rows)) throw new Error('Unexpected covariance response.');
      setData(json);
    } catch (err) { setError(err?.message || 'Covariance comparison failed.'); }
    finally { setPending(false); }
  }
  return (
    <div className="cdmr-results" aria-label="Covariance sensitivity experiment">
      <div className="cdmr-results-heading"><div>
        <span className="cdmr-eyebrow">RESEARCH ONLY · HYPOTHETICAL</span>
        <h3>How does position uncertainty change collision probability?</h3>
      </div></div>
      <div className="cdmr-info" role="note">
        Try half, baseline and double the assumed 1-sigma uncertainty for both objects. The supplied CDM is unchanged.
        This does not estimate missing covariance from real CelesTrak GP data.
      </div>
      <button type="button" className="cdmr-submit" disabled={pending || !apiKey} onClick={run}>
        {pending ? 'Comparing uncertainty…' : 'Compare covariance uncertainty: 0.5× / 1× / 2×'}
      </button>
      {error && <div className="cdmr-error" role="alert">{error}</div>}
      {data && <>
        <div className="cdmr-metrics">
          {data.rows.map(row => {
            const p = row.computed_collision_probability;
            const upper = row.log10_probability_upper_bound;
            return <div className="cdmr-metric" key={row.sigma_multiplier}>
              <span className="cdmr-metric-label">Assumed uncertainty {row.sigma_multiplier}×</span>
              <strong>{typeof p === 'number' && p > 0 ? formatProbabilityFraction(p) : 'Not numerically resolved'}</strong>
              <small>{typeof p !== 'number' && typeof upper === 'number' ? `log10(Pc) upper bound: ${upper.toFixed(3)} (not an estimate)` : `Covariance variance factor: ${row.covariance_variance_multiplier}×`}</small>
            </div>;
          })}
        </div>
        <p className="cdmr-provenance">Hypothetical comparison only. Increased uncertainty does not always increase Pc. No maneuver recommendation or verified collision risk.</p>
      </>}
    </div>
  );
}
