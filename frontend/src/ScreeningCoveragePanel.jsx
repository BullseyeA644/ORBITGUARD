import { useEffect, useState } from 'react';
import { getJson } from './api';
import './screeningCoverage.css';

const HORIZONS = [15, 60, 90, 180];
const GROUPS = [
  ['independent_geometric_candidates_in_returned_sample', 'Independent geometric candidates', 'Independent pairs requiring a geometric review'],
  ['unverified_shared_orbit_or_discrepancy_in_returned_sample', 'Unverified shared-orbit pairs', 'Identical GP inputs do not prove docking. These remain auditable, not independent collision warnings.'],
  ['excluded_provider_associated_in_returned_sample', 'Provider-associated pairs excluded', 'Corroborated associations excluded from independent alerts; original rows retained for audit.'],
  ['unresolved_window_boundary_in_returned_sample', 'Unresolved boundary pairs', 'A minimum at the window edge is not a verified closest approach.'],
];

export function coverageSummary(review) {
  if (!review || review.mode !== 'screening_review_view') return null;
  const alerts = review.global_alert_summary || {};
  return {
    horizon: review.duration_minutes,
    total: review.pairs_screened_total ?? null,
    sample: review.pairs_returned_for_audit ?? null,
    truncated: Boolean(review.pair_results_are_truncated),
    boundary: review.independent_window_edge_pair_count ?? null,
    independent: alerts.independent_geometric_candidate_pair_count ?? null,
    shared: alerts.unverified_shared_orbit_review_pair_count ?? null,
    excluded: (review.excluded_provider_associated_in_returned_sample || []).length,
  };
}

function formatMetres(value) {
  if (!Number.isFinite(value)) return 'Unknown';
  if (value >= 1000) return `${(value / 1000).toFixed(2)} km`;
  if (value === 0) return '0.00 m (shared trajectory possible)';
  return `${value.toFixed(2)} m`;
}

function PairGroup({ name, description, rows, truncated }) {
  return <details className="ogcv-group">
    <summary>{name} <span>{rows.length} returned</span></summary>
    <p>{description}{truncated ? ' Shown records are a limited sample of all screened pairs.' : ''}</p>
    {rows.length ? <div className="ogcv-scroll"><table><thead><tr><th>Pair / NORAD IDs</th><th>Minimum separation</th><th>Status</th></tr></thead><tbody>
      {rows.slice(0, 25).map((pair, i) => <tr key={`${pair.object_a_norad_id}-${pair.object_b_norad_id}-${i}`}>
        <td><strong>{pair.object_a_name} / {pair.object_b_name}</strong><small>{pair.object_a_norad_id} / {pair.object_b_norad_id}</small></td>
        <td>{formatMetres(pair.minimum_sampled_separation_m ?? pair.minimum_separation_m)}</td>
        <td>{pair.tca_status || pair.review_category || 'Review'}</td>
      </tr>)}
    </tbody></table></div> : <p>No entries in returned sample.</p>}
  </details>;
}

export default function ScreeningCoveragePanel({ apiKey, snapshotSha }) {
  const [minutes, setMinutes] = useState(90);
  const [baseline, setBaseline] = useState(null);
  const [extended, setExtended] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => { setBaseline(null); setExtended(null); setError(''); }, [apiKey, snapshotSha]);

  async function run() {
    if (!apiKey || busy) return;
    const abort = new AbortController();
    setBusy(true);
    setError('');
    setBaseline(null);
    setExtended(null);
    try {
      const first = await getJson('/real-data/stations/screening/review?horizon_minutes=15', apiKey, abort.signal);
      if (!coverageSummary(first)) throw new Error('Unexpected 15-minute review response');
      const second = minutes === 15 ? first : await getJson(`/real-data/stations/screening/review?horizon_minutes=${minutes}`, apiKey, abort.signal);
      if (!coverageSummary(second)) throw new Error('Unexpected extended review response');
      setBaseline(first);
      setExtended(second);
    } catch (exc) {
      setError(exc.message || 'Could not compare screening windows');
    } finally { setBusy(false); }
  }
  const a = coverageSummary(baseline);
  const b = coverageSummary(extended);
  const difference = a && b && a.boundary != null && b.boundary != null ? a.boundary - b.boundary : null;
  return <div className="ogcv-card" aria-label="Extended real satellite screening comparison">
    <h4>Screening coverage and station-association review</h4>
    <p className="ogcv-intro">Choose how far into the future to examine real orbital trajectories. Provider-associated spacecraft are kept in an audit group, not counted as independent collision alerts.</p>
    <div className="ogcv-controls">
      <label>Screening window <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} disabled={busy}>
        {HORIZONS.map((m) => <option key={m} value={m}>{m} minutes</option>)}
      </select></label>
      <button type="button" onClick={run} disabled={!apiKey || busy}>{busy ? 'Comparing windows…' : 'Compare screening windows'}</button>
    </div>
    {error && <p role="alert" className="ogcv-error">{error}</p>}
    {a && b && <>
      <div className="ogcv-metrics">
        <div><small>15-minute boundary minima</small><strong>{a.boundary ?? 'N/A'}</strong></div>
        <div><small>{minutes}-minute boundary minima</small><strong>{b.boundary ?? 'N/A'}</strong></div>
        <div><small>Change in boundary minima</small><strong>{difference == null ? 'N/A' : difference > 0 ? `−${difference}` : difference === 0 ? '0' : `+${-difference}`}</strong></div>
        <div><small>Independent candidates (global)</small><strong>{b.independent ?? 'N/A'}</strong></div>
      </div>
      <p className="ogcv-intro">Compared {a.total ?? '?'} pairs in the short window and {b.total ?? '?'} in the selected window. The analysis start times might differ. Lower boundary counts improve temporal resolution, but do not establish complete collision detection.</p>
      <div className="ogcv-metrics ogcv-metrics-small">
        <div><small>Unverified shared-orbit reviews (global)</small><strong>{b.shared ?? 'N/A'}</strong></div>
        <div><small>Provider-associated rows in returned sample</small><strong>{b.excluded}</strong></div>
        <div><small>Audit rows returned</small><strong>{b.sample ?? 'N/A'}</strong></div>
      </div>
      {b.truncated && <p className="ogcv-caution">Audit records are truncated. Category table counts describe only the returned sample, not all {b.total} screened pairs.</p>}
      {GROUPS.map(([field, name, description]) => <PairGroup key={field} name={name} description={description} rows={extended?.[field] || []} truncated={b.truncated}/>)}
    </>}
    <p className="ogcv-footnote">Research screening only. No verified collision probability, covariance, or operational safety clearance. A 10-second sampling grid and local refinement can miss brief encounters.</p>
  </div>;
}
