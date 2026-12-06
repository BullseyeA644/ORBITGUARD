// Station priority display temporarily hidden.
// ExtendedPriorityPanel provides the main priority dashboard.
// Original component and backend remain preserved.
const SatellitePriorityPanel = () => null;
import ScreeningCoveragePanel from './ScreeningCoveragePanel';
import { useEffect, useState } from 'react';
import { AlertTriangle, Radar, RefreshCw } from 'lucide-react';
import { getJson } from './api';
import {
  realSgp4Summary, realSgp4Pairs, readableRealSgp4Distance, readableRealSgp4Time
} from './realSgp4View';
import './realSgp4Screening.css';

export default function RealSgp4ScreeningPanel({ apiKey, snapshotSha }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [filter, setFilter] = useState('nearest');
  const [selectedNorad, setSelectedNorad] = useState('');
  useEffect(() => {
    setData(null);
    setError('');
    if (!apiKey || !snapshotSha) return undefined;
    let disposed = false;
    const abort = new AbortController();
    setBusy(true);
    getJson('/real-data/stations/screening', apiKey, abort.signal)
      .then((payload) => {
        if (disposed) return;
        if (!realSgp4Summary(payload)) throw new Error('Unexpected real SGP4 response');
        setData(payload);
        setSelectedNorad(String(payload.position_states?.[0]?.norad_id || ''));
      })
      .catch((exc) => {
        if (!disposed && exc.name !== 'AbortError') setError(exc.message || 'Real screening failed');
      })
      .finally(() => { if (!disposed) setBusy(false); });
    return () => { disposed = true; abort.abort(); };
  }, [apiKey, snapshotSha, refresh]);
  const info = realSgp4Summary(data);
  const rows = realSgp4Pairs(data, filter);
  const picked = info?.states.find((x) => String(x.norad_id) === selectedNorad) || info?.states[0];
  return (
    <section className="rsgp-section" aria-label="Real orbital screening">
      <div className="rsgp-heading">
        <div><span className="eyebrow eyebrow-small">STEP 44 · REAL SGP4 PROPAGATION</span>
          <h3>Real orbital positions and pair screening</h3>
          <p>Cached CelesTrak station elements · SGP4 in TEME · 15-minute screening</p>
        </div>
        <button type="button" className="rgp-refresh" onClick={() => setRefresh((x) => x+1)} disabled={busy || !apiKey}>
          <RefreshCw size={15}/>{busy ? ' Calculating…' : ' Run screening'}
        </button>
      </div>
      <div className="rsgp-note"><Radar size={17}/><span>Real satellite inputs, separate from the synthetic collision demonstration. This is geometric screening only, not a confirmed collision warning or maneuver recommendation.</span></div>
      {busy && <p className="rgp-message" role="status">Propagating real GP orbital elements and evaluating station pairs…</p>}
      {error && !busy && <div className="rgp-error" role="alert"><AlertTriangle size={17}/>{error}</div>}
      {info && !busy && <>
        <div className="rsgp-stats">
          <div><small>PROPAGATED</small><strong>{info.objects}</strong></div>
          <div><small>PAIRS SCREENED</small><strong>{info.pairs}</strong></div>
          <div><small>REVIEW CANDIDATES</small><strong>{info.flags}</strong></div>
          <div><small>WINDOW-EDGE MINIMA</small><strong>{info.edge}</strong></div>
        </div>
        <p className="rsgp-meta">Evaluation begins {readableRealSgp4Time(info.time)} · {info.aged} older-element objects · {info.skipped} skipped · {info.cache.replaceAll('_', ' ')} snapshot.</p>
        {info.flags > 0 && <div className="rsgp-warning"><AlertTriangle size={17}/><span>{info.flags} geometric review candidate(s) below the illustrative 100 m threshold. Station modules might be docked or co-orbiting. Verify object associations before interpreting a close approach.</span></div>}
        {info.edge > 0 && <div className="rsgp-warning"><AlertTriangle size={17}/><span>{info.edge} minima occur at the 15-minute window boundary. Their closest approach is unresolved beyond this window.</span></div>}
        <div className="rsgp-toolbar">
          <strong>Nearest station pairs</strong>
          <select aria-label="Screening results filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="nearest">Nearest</option>
            <option value="flagged">Review candidates</option>
            <option value="edge">Window-limited</option>
          </select>
        </div>
        <div className="rgp-table-wrap rsgp-table-wrap"><table>
          <thead><tr><th>PAIR</th><th>MINIMUM SEPARATION</th><th>CLOSEST TIME</th><th>RESULT</th></tr></thead>
          <tbody>{rows.slice(0, 12).map((pair) => <tr key={`${pair.object_a_norad_id}-${pair.object_b_norad_id}`}>
            <td><strong>{pair.object_a_name}</strong> / {pair.object_b_name}<small className="rsgp-id">{pair.object_a_norad_id} / {pair.object_b_norad_id}</small></td>
            <td>{readableRealSgp4Distance(pair.minimum_sampled_separation_m)}</td>
            <td>{readableRealSgp4Time(pair.tca_within_window_utc)}</td>
            <td>{pair.flagged_for_review ? 'Review candidate' : pair.window_edge_minimum ? 'Window edge' : 'No threshold crossing'}</td>
          </tr>)}</tbody>
        </table></div>
        {!rows.length && <p className="rgp-message">No pairs match the selected filter.</p>}
        {!!info.states.length && <div className="rsgp-state">
          <div className="rsgp-toolbar"><strong>Calculated satellite position</strong>
            <select aria-label="Select real satellite position" value={selectedNorad || String(picked?.norad_id || '')} onChange={(e) => setSelectedNorad(e.target.value)}>
              {info.states.map((sat) => <option value={sat.norad_id} key={sat.norad_id}>{sat.name} · {sat.norad_id}</option>)}
            </select>
          </div>
          <p>{picked?.name} · TEME position (km): {picked?.position_teme_km.map((x) => x.toFixed(2)).join(', ')}</p>
          <p>Velocity (km/s): {picked?.velocity_teme_km_s.map((x) => x.toFixed(4)).join(', ')}</p>
        </div>}
        <p className="rgp-note">Screening uses a 10-second grid with local refinement. A brief encounter might be missed. The 100 m threshold is illustrative. No covariance, collision probability, validated docked-assembly exclusions, or operational safety clearance. Real TEME states are not blended with synthetic GCRS events.</p>
      </>}
      {!busy && !error && data && (
        <SatellitePriorityPanel
          assessment={data.satellite_priority_assessment}
          screening={data}
        />
      )}
      <ScreeningCoveragePanel apiKey={apiKey} snapshotSha={snapshotSha} />
    </section>
  );
}
