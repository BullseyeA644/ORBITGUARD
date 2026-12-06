import { useState } from 'react';
import { getJson } from './api';

const labels = {
  baseline: 'Original baseline',
  increases_separation_in_both: 'Greater separation in both tested solutions',
  reduces_separation_in_both: 'Less separation in both tested solutions',
  mixed_effect_or_no_improvement: 'Inconsistent or mixed effect',
  unchanged_in_both: 'No change in either solution',
  not_evaluable: 'Unavailable: missing maneuver information',
  baseline_missing: 'Unavailable: missing baseline',
};

function BoundaryNotice({ row }) {
  const details = row?.source_minima;
  if (!details) return null;
  return <div style={{ fontSize: 13, lineHeight: 1.55, marginTop: 6, opacity: 0.92 }}>
    {['nominal', 'alternate'].map(source => {
      const d = details[source];
      if (!d?.available) return null;
      return <div key={source}>
        {source === 'nominal' ? 'Nominal' : 'Alternate'} predicted miss distance: {Number(d.absolute_miss_distance_m).toFixed(3)} m.
        {d.at_window_boundary ? ' Minimum lies at the evaluation-window boundary; the true TCA may fall outside this window.' : ' Minimum lies inside the evaluated window.'}
        {d.zero_change_is_inconclusive ? ' A zero change in the window minimum does not prove the maneuver had no effect later.' : ''}
      </div>;
    })}
  </div>;
}

export default function MultiSourceDecisionHelp({ eventId, eventVersion, apiKey }) {
  const [state, setState] = useState({});
  const busy = !!state.loading;
  const valid = state.data?.event_id === eventId && state.data?.event_version === eventVersion;
  const run = async () => {
    setState({ loading: true });
    try {
      const result = await getJson(`/events/${encodeURIComponent(eventId)}/multi-source/decision-support`, apiKey);
      setState({ data: result });
    } catch (error) { setState({ error: String(error?.message || error) }); }
  };
  return <div style={{ marginTop: 20, padding: 16, border: '1px solid #416176', borderRadius: 12 }}>
    <h3 style={{ marginTop: 0 }}>What does the disagreement mean for the maneuver?</h3>
    <p>Compare the geometric effect of each planned maneuver across both controlled simulated solutions. This does not rank real tracking providers or approve a burn.</p>
    <button type="button" onClick={run} disabled={!apiKey || !eventId || busy}>
      {busy ? 'Evaluating…' : 'Evaluate maneuver consistency'}
    </button>
    {state.error && <p role="alert">{state.error}</p>}
    {valid && <div style={{ marginTop: 12 }}>
      {state.data.case_assessments.map(row => <div key={row.case} style={{ padding: '10px 0', borderBottom: '1px solid #345166' }}>
        <strong>{row.label}:</strong> {labels[row.consistency] || row.consistency}
        {row.consistency === 'baseline' && row.absolute_miss_distance_m && <span> | Predicted miss distances: nominal {row.absolute_miss_distance_m.nominal.toFixed(3)} m, alternate {row.absolute_miss_distance_m.alternate.toFixed(3)} m. No maneuver applied.</span>}
        {row.geometric_improvement_m && <span> | Change in separation vs no maneuver: nominal {row.geometric_improvement_m.nominal > 0 ? '+' : ''}{row.geometric_improvement_m.nominal.toFixed(3)} m, alternate {row.geometric_improvement_m.alternate > 0 ? '+' : ''}{row.geometric_improvement_m.alternate.toFixed(3)} m</span>}
        <BoundaryNotice row={row} />
        {row.still_below_demo_threshold?.nominal && <span> | Nominal remains below demo review threshold</span>}
      </div>)}
      <p><strong>Missing evidence:</strong> {state.data.evidence_gaps.join('; ')}</p>
      <p><strong>Next step:</strong> {state.data.next_action}</p>
      <p style={{ opacity: 0.8, fontSize: 12 }}>Both solutions share a synthetic source basis. No measured covariance, source fusion, collision probability, or operational clearance.</p>
    </div>}
  </div>;
}
