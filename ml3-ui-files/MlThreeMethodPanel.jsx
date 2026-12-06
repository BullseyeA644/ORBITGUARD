import { useEffect, useRef, useState } from 'react';
import './MlThreeMethodPanel.css';

const ENDPOINT = '/api/v1/coordination/real-data/stations/update-consistency/benchmark/compare';
const ROWS = [
  ['rules', 'Statistical rules'],
  ['isolation_forest', 'Isolation Forest'],
  ['local_outlier_factor', 'Local Outlier Factor (LOF)'],
];
const pct = (a, b) => b > 0 ? `${(100 * a / b).toFixed(0)}%` : 'n/a';
const fmt = v => typeof v === 'number' && Number.isFinite(v) ? v.toFixed(2) : 'n/a';

export default function MlThreeMethodPanel({ apiKey }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [detail, setDetail] = useState(false);
  const controller = useRef(null);
  useEffect(() => {
    controller.current?.abort();
    controller.current = null;
    setData(null);
    setLoading(false);
    setError('');
  }, [apiKey]);
  useEffect(() => () => controller.current?.abort(), []);

  async function compare() {
    if (!apiKey || loading) return;
    controller.current?.abort();
    const request = new AbortController();
    controller.current = request;
    setLoading(true);
    setError('');
    try {
      const response = await fetch(ENDPOINT, {
        headers: { 'Accept': 'application/json', 'X-Operator-Key': apiKey },
        signal: request.signal,
        cache: 'no-store',
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : `API returned ${response.status}`);
      if (payload.benchmark !== 'controlled_feature_perturbation_only' ||
          !ROWS.every(([key]) => payload[key]?.injected_total > 0 && payload[key]?.normal_total > 0)) {
        throw new Error('Unexpected comparison response from OrbitGuard.');
      }
      if (controller.current === request) setData(payload);
    } catch (failure) {
      if (failure.name !== 'AbortError' && controller.current === request) setError(failure.message || 'Comparison failed.');
    } finally {
      if (controller.current === request) { controller.current = null; setLoading(false); }
    }
  }

  return <section id="ml-three-method-comparison" className="og-ml3" aria-labelledby="og-ml3-title">
    <div className="og-ml3-heading"><div>
      <span className="og-ml3-overline">EXPERIMENTAL AI/ML · SYNTHETIC DATA</span>
      <h2 id="og-ml3-title">Which anomaly detector performs better?</h2>
      <p>Compare three ways of spotting unusual changes in orbital data. All methods receive the same controlled test examples.</p>
    </div><span className="og-ml3-tag">RESEARCH ONLY</span></div>
    <div className="og-ml3-explain"><strong>In simple terms:</strong> A detector raises a flag when an update looks unusual. More detected changes are good, but false alarms and missed changes also matter. These test changes are synthetic, not verified satellite anomalies.</div>
    <div className="og-ml3-toolbar"><button type="button" disabled={!apiKey || loading} onClick={compare}>{loading ? 'Running comparison…' : 'Compare all 3 methods'}</button><button type="button" className="og-ml3-secondary" onClick={() => setDetail(v => !v)} aria-expanded={detail}>{detail ? 'Hide technical details' : 'Show technical details'}</button></div>
    {!apiKey && <p className="og-ml3-status">Connect Operator A or B to run the comparison.</p>}
    {error && <p className="og-ml3-error" role="alert">{error}</p>}
    {data && <div aria-live="polite">
      <div className="og-ml3-scroll"><table><thead><tr><th>Method</th><th>Detected injected changes</th><th>Missed changes</th><th>False alerts on normal examples</th></tr></thead><tbody>
        {ROWS.map(([key,label]) => { const v = data[key]; return <tr key={key}><th scope="row">{label}</th><td>{v.injected_detected} / {v.injected_total} ({pct(v.injected_detected, v.injected_total)})</td><td>{v.injected_missed} / {v.injected_total}</td><td>{v.normal_false_alerts} / {v.normal_total} ({pct(v.normal_false_alerts, v.normal_total)})</td></tr>; })}
      </tbody></table></div>
      <div className="og-ml3-chart"><h3>Detected injected changes</h3>{ROWS.map(([key,label]) => {const v=data[key]; return <div key={key} className="og-ml3-bar"><span>{label}</span><div className="og-ml3-track"><div className="og-ml3-fill" style={{width:pct(v.injected_detected,v.injected_total)}} /></div><b>{pct(v.injected_detected,v.injected_total)}</b></div>; })}</div>
      <p className="og-ml3-caveat">These results measure detection of controlled feature perturbations. They do not establish accuracy on real orbital updates or authorize maneuver decisions. A higher detection rate on this experiment is not proof of a better operational model.</p>
    </div>}
    {detail && <div className="og-ml3-technical"><h3>Technical details</h3><p>Rules use statistical thresholds. Isolation Forest isolates unusual examples. LOF compares local densities around each update. Training examples are separate from test examples.</p>{data ? <><p>Training set: {data.synthetic_train_samples}. Normal test examples: {data.synthetic_normal_test_samples}. Injected test examples: {data.synthetic_injected_test_samples}.</p><p>One-run fitting and scoring times: {ROWS.map(([key,label]) => `${label}: ${fmt(data.single_run_elapsed_ms?.[key])} ms`).join(' · ')}. Timings vary between runs and computers.</p><p>Reference fingerprint: <code>{data.sample_fingerprint_sha256}</code></p></> : <p>Run the comparison to see the exact sample counts, measured times, and dataset fingerprint.</p>}</div>}
  </section>;
}
