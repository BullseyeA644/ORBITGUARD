import { useEffect, useState } from 'react';
import { getJson } from './api';

const meters = (value) => typeof value === 'number' ? `${value.toFixed(3)} m` : 'Unavailable';
const velocity = (value) => typeof value === 'number' ? `${value.toFixed(6)} m/s` : 'Unavailable';
const pretty = (value) => String(value ?? '').replaceAll('_', ' ');
const dateText = (value) => {
  if (!value) return 'Unavailable';
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? 'Unavailable' : date.toLocaleString();
};

export default function AutomaticManeuverPanel({ eventId, eventVersion, operatorId, apiKey }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [targetM, setTargetM] = useState(100);
  const [maxDv, setMaxDv] = useState(0.5);
  const [attempt, setAttempt] = useState(0);

  // A new operator, event, or version invalidates older results.
  useEffect(() => { setData(null); setError(''); setLoading(false); }, [eventId, eventVersion, operatorId, apiKey]);

  // Explicit calculation only. No polling and no intent writes.
  useEffect(() => {
    if (attempt === 0 || !apiKey || !eventId) return;
    let cancelled = false;
    const controller = new AbortController();
    const run = async () => {
      setLoading(true);
      setError('');
      setData(null);
      try {
        const query = `?target_m=${encodeURIComponent(targetM)}&max_dv=${encodeURIComponent(maxDv)}`;
        const result = await getJson(`/events/${encodeURIComponent(eventId)}/automatic-maneuver-proposals${query}`, apiKey, controller.signal);
        if (!cancelled) {
          if (typeof eventVersion === 'number' && result.event_version !== eventVersion) {
            setError('Event version changed. Refresh the event and calculate again.');
          } else if (result.operator_id !== operatorId || result.event_id !== eventId) {
            setError('Received a response for a different event or operator.');
          } else {
            setData(result);
          }
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    run();
    return () => { cancelled = true; controller.abort(); };
  }, [attempt]); // Inputs are captured when Calculate is clicked; parent key remounts on event/version changes.

  const calculate = () => {
    if (loading || !apiKey || !eventId || !(targetM > 0 && targetM <= 100000) || !(maxDv > 0 && maxDv <= 10)) return;
    setAttempt((value) => value + 1);
  };

  return (
    <section className="panel" id="automatic-maneuver-panel" aria-label="Automatic maneuver proposals">
      <div className="panel-heading">
        <div>
          <span className="eyebrow eyebrow-small">OPERATOR DECISION SUPPORT · SYNTHETIC RESEARCH</span>
          <h2>Automatic maneuver planning</h2>
          <p>Calculate read-only proposals for your satellite. Manual planning remains available above.</p>
        </div>
      </div>
      <div style={{display:'flex', flexWrap:'wrap', gap:12, alignItems:'end', margin:'16px 0'}}>
        <label style={{display:'grid', gap:5}}>
          <span>Minimum separation target (m)</span>
          <input type="number" min="0.001" max="100000" step="1" value={targetM} onChange={(event) => setTargetM(Number(event.target.value))} />
        </label>
        <label style={{display:'grid', gap:5}}>
          <span>Maximum Δv (m/s)</span>
          <input type="number" min="0.001" max="10" step="0.05" value={maxDv} onChange={(event) => setMaxDv(Number(event.target.value))} />
        </label>
        <button type="button" onClick={calculate} disabled={loading || !apiKey || !eventId || targetM <= 0 || targetM > 100000 || maxDv <= 0 || maxDv > 10}>
          {loading ? 'Calculating…' : 'Generate maneuver proposals'}
        </button>
      </div>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {data && <div aria-live="polite">
        <p><strong>Event:</strong> {data.event_id} (v{data.event_version}) · <strong>Operator:</strong> {pretty(data.operator_id)} · <strong>Baseline:</strong> {meters(data.baseline_miss_distance_m)}</p>
        <p><strong>Status:</strong> {pretty(data.status)} · <strong>Target:</strong> {meters(data.target_miss_distance_m)} · <strong>Source:</strong> correlated synthetic alternative, not independent observations</p>
        {data.proposals?.length ? (
          <div style={{display:'grid', gap:12, marginTop:14}}>
            {data.proposals.map((proposal, index) => {
              const secondary = proposal.secondary_screening ?? {};
              const alternate = proposal.source_consistency ?? {};
              const degraded = typeof alternate.alternate_change_m === 'number' && alternate.alternate_change_m < 0;
              const hasFullChecks = secondary.status === 'CHECKED_SYNTHETIC_CATALOGUE' && alternate.status === 'CONTROLLED_SYNTHETIC_CHECK';
              return <article key={`${proposal.direction}-${proposal.burn_time_utc}-${index}`} style={{border:'1px solid var(--border, #54607444)', borderRadius:12, padding:14}}>
                <h3 style={{margin:'0 0 10px'}}>#{index+1} {pretty(proposal.direction)}</h3>
                <p><strong>Δv:</strong> {velocity(proposal.delta_v_m_s)} · <strong>Burn:</strong> {dateText(proposal.burn_time_utc)}</p>
                <p><strong>Nominal miss:</strong> {meters(proposal.post_miss_distance_m)} · <strong>Nominal change:</strong> {meters(proposal.change_vs_no_a_burn_m)}</p>
                <p><strong>Alternate miss:</strong> {meters(alternate.alternate_post_miss_m)} · <strong>Alternate change:</strong> {meters(alternate.alternate_change_m)}</p>
                <p><strong>Secondary pairs:</strong> {secondary.pairs_checked ?? 'Not checked'} · <strong>New flags:</strong> {secondary.new_flags_vs_counterpart_baseline ?? 'Unknown'} · <strong>Remaining flags:</strong> {secondary.remaining_flags ?? 'Unknown'}</p>
                {degraded && <p role="status" style={{fontWeight:600}}>Review: this maneuver reduces separation in the alternate simulated solution.</p>}
                {!hasFullChecks && <p role="status">Review required: one or more screening checks are incomplete or boundary-limited.</p>}
                <p><strong>Research review:</strong> {pretty(proposal.review_status)}. Operator approval required.</p>
              </article>;
            })}
          </div>
        ) : <p>No feasible proposals returned for these constraints. No maneuver was created.</p>}
        <p className="panel-note">Secondary checks cover the selected ten-object synthetic catalogue only. The alternative is a correlated simulated state. These results do not establish collision probability or operational clearance.</p>
      </div>}
    </section>
  );
}
