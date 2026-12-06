import MultiSourceDecisionHelp from './MultiSourceDecisionHelp';
import { useEffect, useState } from 'react';
import { AlertTriangle, ArrowRightLeft, CheckCircle2, RefreshCw } from 'lucide-react';
import { getJson } from './api';
import { objectCode } from './satelliteIdentity';
import {
  SOURCE_CASES, isMatchingAssessment, getSourceCase, sourceCaseView, multiSourceSummary,
  formatMeters, formatSignedMeters, formatSignedSeconds, distanceBars,
} from './multiSourceView.js';
import { sourceQualityView, sourceGateCase, utcTimeLabel } from './sourceQualityView.js';
import './multiSourceAssessment.css';

function localTime(utc) {
  if (!utc) return '—';
  const date = new Date(utc);
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

const CLASS_TEXT = {
  below: 'Below demo threshold',
  above: 'Above demo threshold',
  unknown: 'Not classified',
};

export default function MultiSourceAssessmentPanel({ eventId, eventVersion, apiKey }) {
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [selectedCase, setSelectedCase] = useState('neither');

  useEffect(() => {
    setResult(null);
    setError('');
    if (!apiKey || !eventId || !Number.isInteger(eventVersion)) return undefined;
    const abort = new AbortController();
    let cancelled = false;
    setLoading(true);
    const path = `/events/${encodeURIComponent(eventId)}/multi-source/assessment`;
    getJson(path, apiKey, abort.signal)
      .then((data) => {
        if (cancelled) return;
        if (!isMatchingAssessment(data, eventId, eventVersion)) {
          setError('Event version changed while loading. Refresh when the dashboard catches up.');
          return;
        }
        setResult(data);
      })
      .catch((err) => {
        if (!cancelled && err?.name !== 'AbortError') {
          setError(`${err?.message || 'Could not load source comparison.'} Confirm Step 41A is installed and FastAPI is running.`);
        }
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; abort.abort(); };
  }, [apiKey, eventId, eventVersion, revision]);

  // Never show another event/version's results even for one render during a switch.
  const data = isMatchingAssessment(result, eventId, eventVersion) ? result : null;
  const summary = multiSourceSummary(data);
  const quality = sourceQualityView(data);
  const selectedQualityCase = sourceGateCase(quality, selectedCase);
  const threshold = data?.demo_screening_threshold_m ?? 100;
  const caseResult = sourceCaseView(getSourceCase(data, selectedCase), threshold);
  const bars = distanceBars(caseResult);
  const labels = Array.isArray(data?.sources) ? data.sources : [];
  const pairText = Array.isArray(data?.pair_norad_ids)
    ? data.pair_norad_ids.map((id) => objectCode(id)).join(' / ')
    : 'selected encounter';

  return (
    <section className="panel msa-panel" aria-label="Multi-source orbital assessment">
      <div className="panel-heading msa-heading">
        <div>
          <span className="eyebrow eyebrow-small">STEP 41A · SYNTHETIC SOLUTION COMPARISON</span>
          <h2>Multi-source assessment</h2>
          <p>Compare two orbital predictions for {pairText} under the same saved maneuver plans.</p>
        </div>
        <button className="msa-refresh" type="button" disabled={loading} onClick={() => setRevision((v) => v + 1)}>
          <RefreshCw size={15} /> {loading ? 'Comparing…' : 'Refresh sources'}
        </button>
      </div>

      {!loading && error && <div className="msa-error" role="alert"><AlertTriangle size={17}/>{error}</div>}
      {loading && <div className="msa-loading" role="status">Calculating both synthetic solutions for event v{eventVersion}…</div>}
      {!loading && !error && !data && <div className="msa-loading">No multi-source results loaded.</div>}

      {data && !loading && !error && <>
        <div className="msa-provenance" role="note">
          <AlertTriangle size={18} />
          <div>
            <strong>Controlled simulation, not two independent tracking providers</strong>
            <span>The alternative changes Operator B's synthetic starting position by {formatMeters(labels[1]?.alternative_epoch_radial_position_shift_m)}. Both solutions share the same source basis. The shift is not a measured uncertainty.</span>
          </div>
        </div>

        <section className="msa-quality" aria-label="Source provenance and uncertainty assessment">
          <div className="msa-quality-title">Source provenance and uncertainty</div>
          {quality ? <>
            <div className="msa-quality-metrics">
              <div><small>INDEPENDENCE</small><strong>{quality.independenceText}</strong></div>
              <div><small>OBSERVATION FRESHNESS</small><strong>{quality.freshnessText}</strong></div>
              <div><small>UNCERTAINTY</small><strong>{quality.uncertaintyText}</strong></div>
            </div>
            <p className="msa-quality-note">
              Both predictions use the same synthetic event basis. The reference epoch ({utcTimeLabel(quality.referenceEpoch)})
              is not an observation timestamp. Neither solution supplies measured covariance.
            </p>
            <details className="msa-quality-details">
              <summary>View orbit solution records</summary>
              <div className="msa-table-scroll"><table className="msa-table">
                <thead><tr><th>SOLUTION</th><th>OBJECT</th><th>SOURCE ID</th><th>REFERENCE EPOCH</th><th>OBSERVATION TIME</th><th>UNCERTAINTY</th></tr></thead>
                <tbody>{[
                  ...quality.nominal.map((record) => ({...record, solutionLabel: 'Nominal'})),
                  ...quality.alternate.map((record) => ({...record, solutionLabel: 'Alternative'})),
                ].map((record) => <tr key={`${record.solutionLabel}-${record.norad_id}`}>
                  <td>{record.solutionLabel}</td><td>{objectCode(record.norad_id)}</td>
                  <td>{record.source_id}</td><td>{utcTimeLabel(record.reference_epoch_utc)}</td>
                  <td>{utcTimeLabel(record.observation_timestamp_utc)}</td>
                  <td>{record.covariance_available ? 'Reported' : 'Missing'}</td>
                </tr>)}</tbody>
              </table></div>
            </details>
            <div className="msa-quality-gate" role="note">
              <AlertTriangle size={17} />
              <span><strong>Reconciliation: {selectedQualityCase?.action === 'review_synthetic_disagreement' ? 'Review required' : selectedQualityCase?.action === 'scenario_unavailable' ? 'Scenario unavailable' : 'Synthetic comparison only'}.</strong>
                {' '}No confidence weighting, averaging of correlated distances, collision probability, or operational clearance.</span>
            </div>
          </> : <div className="msa-quality-missing">Step 42 provenance is not loaded. Install the updated backend assessment service and refresh. No source freshness or uncertainty conclusion is available.</div>}
        </section>

        <div className="msa-stats">
          <div><small>AVAILABLE CASES</small><strong>{summary.available} / 4</strong></div>
          <div><small>REQUIRE REVIEW</small><strong className={summary.review ? 'msa-caution' : ''}>{summary.review}</strong></div>
          <div><small>THRESHOLD DISAGREEMENTS</small><strong className={summary.classification ? 'msa-caution' : ''}>{summary.classification}</strong></div>
          <div><small>INDEPENDENT SOURCES</small><strong>{summary.independent ? 'Verified' : 'Not verified'}</strong></div>
        </div>

        <div className="msa-cases" role="group" aria-label="Select maneuver scenario for source comparison">
          {SOURCE_CASES.map((c) => <button key={c.id} type="button"
            aria-pressed={selectedCase === c.id} onClick={() => setSelectedCase(c.id)}>
            {c.label}
          </button>)}
        </div>

        {caseResult.available ? <>
          <div className={`msa-status msa-status-${caseResult.status}`} role="status">
            {caseResult.status === 'review' ? <AlertTriangle size={19}/> : <CheckCircle2 size={19}/>}
            <div>
              <strong>{caseResult.status === 'review' ? 'Disagreement requires review' : 'No configured disagreement trigger in this case'}</strong>
              <span>{caseResult.flags.length ? caseResult.flags.join(' · ') : 'The reported values agree under the configured demonstration rules.'}</span>
            </div>
          </div>
          <div className="msa-source-grid">
            {[
              { k: 'nominal', label: labels[0]?.label || 'Nominal solution', value: caseResult.nominalM, classification: caseResult.nominalClass, tca: caseResult.nominalTca },
              { k: 'alternative', label: labels[1]?.label || 'Controlled alternative', value: caseResult.alternateM, classification: caseResult.alternateClass, tca: caseResult.alternateTca },
            ].map((s) => <div className={`msa-source msa-source-${s.k}`} key={s.k}>
              <div className="msa-source-title"><span className={`msa-dot msa-dot-${s.k}`}/>{s.label}</div>
              <strong className="msa-distance">{formatMeters(s.value)}</strong>
              <span className={`msa-class msa-class-${s.classification}`}>{CLASS_TEXT[s.classification]}</span>
              <div className="msa-bar-track"><span style={{ width: `${bars[s.k]}%` }}/></div>
              <small>Predicted TCA (local): {localTime(s.tca)}</small>
            </div>)}
          </div>
          <div className="msa-differences">
            <div><ArrowRightLeft size={16}/><span>Alternative minus nominal</span><strong>{formatSignedMeters(caseResult.deltaM)}</strong></div>
            <div><span>TCA difference</span><strong>{formatSignedSeconds(caseResult.tcaDeltaS)}</strong></div>
            <div><span>Demo screening threshold</span><strong>{formatMeters(threshold)}</strong></div>
          </div>
        </> : <div className="msa-loading">This case is unavailable. {caseResult.reason}</div>}

        <div className="msa-all-heading">All four scenarios</div>
        <div className="msa-table-scroll">
          <table className="msa-table">
            <thead><tr><th>MANEUVER CASE</th><th>NOMINAL</th><th>ALTERNATIVE</th><th>DIFFERENCE</th><th>ASSESSMENT</th></tr></thead>
            <tbody>{SOURCE_CASES.map((c) => {
              const row = sourceCaseView(getSourceCase(data, c.id), threshold);
              return <tr key={c.id}>
                <td>{c.label}</td>
                <td>{row.available ? formatMeters(row.nominalM) : '—'}</td>
                <td>{row.available ? formatMeters(row.alternateM) : '—'}</td>
                <td>{row.available ? formatSignedMeters(row.deltaM) : '—'}</td>
                <td>{row.available ? <span className={`msa-table-state msa-table-${row.status}`}>{row.status === 'review' ? 'Review' : 'No trigger'}</span> : <span className="msa-muted">Unavailable</span>}</td>
              </tr>;
            })}</tbody>
          </table>
        </div>
        <p className="msa-footnote">
          Trigger rules: distance difference ≥ {formatMeters(data.disagreement_rules?.absolute_miss_distance_difference_m)}, TCA difference ≥ {data.disagreement_rules?.absolute_tca_difference_s ?? '—'} s, different screening classification, or a boundary-limited minimum.
          {' '}No covariance, collision probability, independent-source verification, automatic maneuver approval, or operational clearance is provided.
        </p>
      </>}
          <MultiSourceDecisionHelp eventId={eventId} eventVersion={eventVersion} apiKey={apiKey} />
    </section>
  );
}
