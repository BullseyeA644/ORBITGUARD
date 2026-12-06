import { useEffect, useState } from 'react';
import { AlertTriangle, Database, RefreshCw, Satellite } from 'lucide-react';
import { getJson } from './api';
import { epochStatusText, filteredRealGpRecords, readableGpTime, realGpSummary } from './realGpCatalogView';
import './realGpCatalog.css';
import RealSgp4ScreeningPanel from './RealSgp4ScreeningPanel';

export default function RealGpCatalogPanel({ apiKey }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [query, setQuery] = useState('');

  useEffect(() => {
    setData(null);
    setError('');
    if (!apiKey) return undefined;
    let disposed = false;
    const abort = new AbortController();
    setLoading(true);
    getJson('/real-data/stations', apiKey, abort.signal)
      .then((payload) => {
        if (disposed) return;
        if (!realGpSummary(payload)) throw new Error('Unsupported real orbital catalogue response.');
        setData(payload);
      })
      .catch((err) => {
        if (!disposed && err?.name !== 'AbortError') setError(err.message || 'Provider data unavailable.');
      })
      .finally(() => { if (!disposed) setLoading(false); });
    return () => { disposed = true; abort.abort(); };
  }, [apiKey, revision]);

  const summary = realGpSummary(data);
  const filtered = filteredRealGpRecords(data, query);

  return (
    <section id="real-gp" className="panel rgp-panel" aria-label="Real GP orbital catalogue">
      <div className="panel-heading rgp-heading">
        <div>
          <span className="eyebrow eyebrow-small">STEP 43 · REAL ORBITAL INPUTS</span>
          <h2>Real orbital catalogue</h2>
          <p>CelesTrak GP station elements, separate from the synthetic A/B demonstration encounters.</p>
        </div>
        <button className="rgp-refresh" type="button" disabled={loading} onClick={() => setRevision((x) => x + 1)}>
          <RefreshCw size={15} /> {loading ? 'Loading…' : 'Refresh catalogue'}
        </button>
      </div>

      <div className="rgp-boundary" role="note">
        <Database size={18}/>
        <div><strong>Real orbital input, not a real conjunction assessment</strong>
          <p>The elements below came from one public data aggregator. They do not replace the synthetic 3D presentation trajectories or validate the 25 m and 296 m demo predictions. No covariance or independent provider is available here.</p>
        </div>
      </div>

      {loading && <p className="rgp-message" role="status">Checking the two-hour local data cache…</p>}
      {!loading && error && <div className="rgp-error" role="alert"><AlertTriangle size={17}/><span>{error}. FastAPI needs internet access for the first fetch. Repeated provider calls are disabled for two hours after an attempt.</span></div>}
      {!loading && summary && <>
        {summary.hasStaleWarning && <div className="rgp-error" role="status"><AlertTriangle size={17}/>Provider error. Displaying an older cached snapshot.</div>}
        <div className="rgp-metrics">
          <div><small>REAL OBJECTS</small><strong>{summary.total}</strong></div>
          <div><small>ELEMENT EPOCH &gt;48H OLD</small><strong>{summary.aged}</strong></div>
          <div><small>DATA PROVIDER</small><strong>CelesTrak</strong></div>
          <div><small>FETCH STATUS</small><strong>{summary.cacheState.replaceAll('_', ' ')}</strong></div>
        </div>
        <div className="rgp-meta">
          <span>Last retrieved: {readableGpTime(summary.fetchedAt)}</span>
          <span>Provider requests capped at one per 2 hours</span>
        </div>
        <div className="rgp-filter">
          <label htmlFor="real-gp-search">Station catalogue ({filtered.length} shown)</label>
          <input id="real-gp-search" type="search" placeholder="Search satellite name or NORAD ID" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <div className="rgp-table-wrap"><table>
          <thead><tr><th>OBJECT</th><th>NORAD</th><th>ELEMENT EPOCH</th><th>EPOCH AGE</th><th>INCLINATION</th><th>MEAN MOTION</th></tr></thead>
          <tbody>{filtered.map((row) => <tr key={row.norad_id}>
            <td className="rgp-name"><Satellite size={13}/>{row.name}</td>
            <td>{row.norad_id}</td>
            <td>{readableGpTime(row.element_epoch_utc)}</td>
            <td><span className={row.element_epoch_category === 'epoch_older_than_48h' ? 'rgp-aged' : 'rgp-age'}>{epochStatusText(row.element_epoch_category)}</span></td>
            <td>{typeof row.inclination_deg === 'number' ? `${row.inclination_deg.toFixed(3)}°` : '—'}</td>
            <td>{typeof row.mean_motion_rev_per_day === 'number' ? `${row.mean_motion_rev_per_day.toFixed(5)} rev/day` : '—'}</td>
          </tr>)}</tbody>
        </table></div>
        {filtered.length === 0 && <p className="rgp-message">No station matches your search.</p>}
        <RealSgp4ScreeningPanel apiKey={apiKey} snapshotSha={summary.sha256} />
        <p className="rgp-note">
          GP orbital element EPOCH is not an observation timestamp. Retrieval time is a local fetch time, not a tracking time. Epoch age is descriptive, not an operational freshness clearance. These SGP4 mean elements must not be treated as synthetic GCRS state vectors. Provider snapshot SHA-256: <code>{summary.sha256 || 'Unavailable'}</code>.
        </p>
      </>}
    </section>
  );
}
