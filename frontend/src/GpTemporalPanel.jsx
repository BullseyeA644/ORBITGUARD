/** Orbital update-consistency monitor. Exploratory, no collision or maneuver authority. */
import {useEffect, useRef, useState} from 'react';
import {metric, requestTemporalGp} from './gpTemporalClient.mjs';
import {describeBenchmark} from './gpBenchmarkPresentation.mjs';
import './GpTemporalPanel.css';

function Summary({label, value}) {
  return <div className="ogtm-stat"><span>{label}</span><strong>{value}</strong></div>;
}

function BenchmarkBar({label, count, total, color}) {
  const fraction = total > 0 ? Math.max(0, Math.min(100, 100 * count / total)) : 0;
  return <div className="ogtm-bar-row">
    <div className="ogtm-bar-heading"><span>{label}</span><strong>{count} / {total}</strong></div>
    <div className="ogtm-bar-track" role="img" aria-label={`${label}: ${count} of ${total}`}>
      <div className={`ogtm-bar-fill ogtm-bar-${color}`} style={{width: `${fraction}%`}} />
    </div>
  </div>;
}

export default function GpTemporalPanel({apiKey}) {
  const [capture, setCapture] = useState(null);
  const [report, setReport] = useState(null);
  const [benchmark, setBenchmark] = useState(null);
  const [benchmarkRun, setBenchmarkRun] = useState(null);
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const controller = useRef(null);

  useEffect(() => {
    controller.current?.abort();
    controller.current = null;
    setCapture(null); setReport(null); setBenchmark(null); setBenchmarkRun(null); setPending(''); setError('');
  }, [apiKey]);
  useEffect(() => () => controller.current?.abort(), []);

  async function run(action) {
    controller.current?.abort();
    const task = new AbortController();
    controller.current = task;
    setError(''); setPending(action);
    try {
      const result = await requestTemporalGp({apiKey, action, signal: task.signal});
      if (controller.current !== task || task.signal.aborted) return;
      if (action === 'capture') {setCapture(result); setReport(null);}
      else if (action === 'report') setReport(result);
      else {
        setBenchmark(result);
        setBenchmarkRun(prev => ({
          count: (prev?.count ?? 0) + 1,
          completedAt: new Date().toLocaleTimeString(undefined, {hour: '2-digit', minute: '2-digit', second: '2-digit'}),
        }));
      }
    } catch (err) {
      if (controller.current === task && err?.name !== 'AbortError') setError(err?.message || 'Analysis failed.');
    } finally {
      if (controller.current === task) {controller.current = null; setPending('');}
    }
  }

  const benchmarkDetails = benchmark ? describeBenchmark(benchmark) : null;

  return <section className="ogtm-panel" id="gp-temporal-consistency" aria-labelledby="ogtm-title">
    <header className="ogtm-head"><div><span className="ogtm-eyebrow">ORBITGUARD · AI/ML RESEARCH</span>
      <h2 id="ogtm-title">Orbital update consistency</h2>
      <p>Compare successive GP solutions for the same satellite using SGP4. Explore temporal anomalies only after historical training is sufficient.</p>
    </div><span className="ogtm-badge">REVIEW ONLY</span></header>
    <div className="ogtm-notice">A GP revision difference is not a confirmed tracking error or maneuver. The model uses one aggregate data source and has no role in collision-risk or maneuver decisions.</div>
    <div className="ogtm-actions">
      <button type="button" onClick={() => run('capture')} disabled={!apiKey || !!pending}>{pending === 'capture' ? 'Saving…' : 'Capture latest CelesTrak GP'}</button>
      <button type="button" onClick={() => run('report')} disabled={!apiKey || !!pending}>{pending === 'report' ? 'Analyzing…' : 'Analyze historical changes'}</button>
      <details className="ogtm-legacy-benchmark">
  <summary>Older two-method experiment (optional)</summary>
  <p>The main three-method comparison below includes LOF. Open this section for the earlier experiment.</p>
  <button className="ogtm-secondary" type="button" onClick={() => run('benchmark')} disabled={!apiKey || !!pending}>{pending === 'benchmark' ? 'Testing…' : 'Controlled ML vs rules experiment'}</button>
</details>
    </div>
    {benchmarkRun && <div className="ogtm-benchmark-status" role="status" aria-live="polite">
      Benchmark completed, run {benchmarkRun.count} at {benchmarkRun.completedAt}. Results refreshed below.
    </div>}
    <p className="ogtm-hint">Capture reuses OrbitGuard's existing two-hour provider cache. Repeated captures of the same GP snapshot do not create new training observations. Model requires 24 prior transitions per satellite.</p>
    {!apiKey && <p className="ogtm-notice">Connect Operator A or B first.</p>}
    {error && <div className="ogtm-error" role="alert">{error}</div>}
    {capture && <div className="ogtm-notice" aria-live="polite">Snapshot: {capture.snapshot_already_recorded ? 'Already recorded' : 'Saved'} · New element solutions: {capture.new_element_solutions} · Cache: {capture.cache_status}</div>}
    {report && <div className="ogtm-block" aria-live="polite">
      <h3>Temporal GP monitoring</h3>
      <div className="ogtm-grid">
        <Summary label="Distinct snapshots" value={report.snapshot_count}/>
        <Summary label="Satellites tracked" value={report.satellite_count_with_history}/>
        <Summary label="Valid epoch transitions" value={report.valid_temporal_transitions}/>
        <Summary label="ML eligible satellites" value={report.scored_satellites}/>
      </div>
      {report.scored_satellites === 0 && <div className="ogtm-notice">Collecting history. No ML claims or anomaly decisions yet. Orbital changes need distinct GP element epochs, not repeated downloads.</div>}
      {report.records.length > 0 ? <div className="ogtm-scroll"><table><thead><tr><th>NORAD ID</th><th>New GP epoch</th><th>Along-track change</th><th>Total velocity change</th><th>Rule review</th><th>ML review</th></tr></thead>
      <tbody>{report.records.slice(0, 30).map(row => <tr key={`${row.norad_id}-${row.new_epoch_utc}`}>
        <td>{row.norad_id}</td><td>{row.new_epoch_utc}</td><td>{metric(row.along_track_residual_m, 1)} m</td>
        <td>{metric(row.velocity_residual_m_s, 4)} m/s</td>
        <td>{row.rule_review == null ? 'Pending history' : row.rule_review ? 'Review' : 'No flag'}</td>
        <td>{row.ml_review == null ? 'Not trained' : row.ml_review ? 'Review' : 'No flag'}</td>
      </tr>)}</tbody></table></div> : <p>Only one GP element epoch per satellite is available. Capture again after the provider publishes a new GP solution.</p>}
      <p className="ogtm-hint">Unusually large differences require investigation. Fresh GP changes sometimes reflect legitimate maneuvers or normal orbit refits.</p>
    </div>}
    {benchmark && <div className="ogtm-block" aria-live="polite"><h3>Controlled feature perturbation</h3>
      <div className="ogtm-notice">Synthetic feature experiment only. These are not real tracking anomalies, orbit-prediction accuracy, or proof ML outperforms rules.</div>
      <div className="ogtm-grid">
        <Summary label="Rules injected recall" value={`${metric(100 * benchmark.rules.recall, 1)}%`}/>
        <Summary label="ML injected recall" value={`${metric(100 * benchmark.isolation_forest.recall, 1)}%`}/>
        <Summary label="Rules false alerts" value={`${metric(100 * benchmark.rules.false_alert_rate, 1)}%`}/>
        <Summary label="ML false alerts" value={`${metric(100 * benchmark.isolation_forest.false_alert_rate, 1)}%`}/>
      </div>
      {benchmarkDetails && <>
        <div className="ogtm-benchmark-charts">
          <div className="ogtm-chart-card">
            <h4>Injected changes detected</h4>
            <p>Out of {benchmarkDetails.injectedTotal} synthetic changes</p>
            <BenchmarkBar label="Rules" count={benchmarkDetails.rules.detected} total={benchmarkDetails.injectedTotal} color="rules" />
            <BenchmarkBar label="Isolation Forest" count={benchmarkDetails.ml.detected} total={benchmarkDetails.injectedTotal} color="ml" />
          </div>
          <div className="ogtm-chart-card">
            <h4>False alerts on normal examples</h4>
            <p>Out of {benchmarkDetails.normalTotal} synthetic normal examples</p>
            <BenchmarkBar label="Rules" count={benchmarkDetails.rules.falseAlerts} total={benchmarkDetails.normalTotal} color="rules" />
            <BenchmarkBar label="Isolation Forest" count={benchmarkDetails.ml.falseAlerts} total={benchmarkDetails.normalTotal} color="ml" />
          </div>
        </div>
        <div className="ogtm-benchmark-interpretation">{benchmarkDetails.explanation}</div>
      </>}
      <p className="ogtm-hint">Both approaches use the same synthetic train/test split and calibrated thresholds. No model is enabled for safety decisions.</p>
    </div>}
  </section>;
}
