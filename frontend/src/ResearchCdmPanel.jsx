/** Checkpoint 5H: isolated, read-only frontend for research collision probability.
 * No effect on shared coordination, maneuver plans, or screening decisions.
 */
import { useEffect, useRef, useState } from 'react';
import CovarianceSensitivityPanel from './CovarianceSensitivityPanel';
import {
  requestResearchCdmPc,
  formatMetric,
  formatProbabilityFraction,
  DEFAULT_RESEARCH_CDM_ENDPOINT,
} from './researchCdmClient.mjs';
import { SYNTHETIC_RESEARCH_CDM } from './researchCdmSample.mjs';
import { runResearchRadiusSensitivity } from './researchCdmSensitivity.mjs';
import { presentResearchPc, SYNTHETIC_EXTREME_TAIL_CDM } from './researchCdmPresentation.mjs';
import './ResearchCdmPanel.css';

function Metric({ label, value, sub }) {
  return (
    <div className="cdmr-metric">
      <span className="cdmr-metric-label">{label}</span>
      <strong>{value}</strong>
      {sub && <small>{sub}</small>}
    </div>
  );
}

export default function ResearchCdmPanel({ apiKey, endpoint = DEFAULT_RESEARCH_CDM_ENDPOINT }) {
  const [cdmKvn, setCdmKvn] = useState('');
  const [fileLabel, setFileLabel] = useState('No CDM loaded');
  const [radius, setRadius] = useState('');
  const [radiusSource, setRadiusSource] = useState('');
  const [independent, setIndependent] = useState(false);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState(null);
  const [sensitivity, setSensitivity] = useState(null);
  const [error, setError] = useState('');
  const [errorStage, setErrorStage] = useState('');
  const controllerRef = useRef(null);
  const fileInputRef = useRef(null);

  function invalidate() {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setPending(false);
    setResult(null);
    setSensitivity(null);
    setError('');
    setErrorStage('');
  }

  useEffect(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setResult(null);
    setSensitivity(null);
    setPending(false);
    setError('');
    setErrorStage('');
  }, [apiKey]);
  useEffect(() => () => controllerRef.current?.abort(), []);

  function loadSyntheticExample() {
    invalidate();
    setCdmKvn(SYNTHETIC_RESEARCH_CDM);
    setFileLabel('Synthetic test fixture, not provider data');
    setRadius('2');
    setRadiusSource('synthetic_test_radius_only');
    setIndependent(true);
    if (fileInputRef.current) fileInputRef.current.value = '';
  }

  function loadExtremeTailExample() {
    invalidate();
    setCdmKvn(SYNTHETIC_EXTREME_TAIL_CDM);
    setFileLabel('Synthetic extreme-tail fixture, not provider data');
    setRadius('2');
    setRadiusSource('synthetic_extreme_tail_test');
    setIndependent(true);
    if (fileInputRef.current) fileInputRef.current.value = '';
  }

  async function loadFile(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    invalidate();
    // External inputs must never inherit the demo's invented radius or opt-in.
    setRadius('');
    setRadiusSource('');
    setIndependent(false);
    if (file.size > 1_000_000) {
      setError('CDM exceeds the 1 MB intake limit.');
      event.target.value = '';
      return;
    }
    try {
      const text = await file.text();
      if (new TextEncoder().encode(text).length > 1_000_000) {
        setError('CDM exceeds the 1 MB intake limit.');
        return;
      }
      setCdmKvn(text);
      setFileLabel(file.name);
    } catch {
      setError('Could not read the selected CDM file.');
    }
  }

  async function runSensitivity(event) {
    event.preventDefault();
    invalidate();
    const controller = new AbortController();
    controllerRef.current = controller;
    setPending(true);
    try {
      const rows = await runResearchRadiusSensitivity({
        apiKey, cdmKvn,
        assumeIndependentPositionErrors: independent,
        signal: controller.signal,
        endpoint,
      });
      if (controllerRef.current === controller && !controller.signal.aborted) {
        setSensitivity(rows);
      }
    } catch (caught) {
      if (controllerRef.current === controller && caught?.name !== 'AbortError') {
        setError(caught?.message || 'Research radius comparison failed.');
        setErrorStage(caught?.stage || '');
      }
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null;
        setPending(false);
      }
    }
  }

  async function submit(event) {
    event.preventDefault();
    invalidate();
    const controller = new AbortController();
    controllerRef.current = controller;
    setPending(true);
    try {
      const data = await requestResearchCdmPc({
        apiKey,
        cdmKvn,
        hardBodyRadiusM: radius,
        radiusProvenance: radiusSource,
        assumeIndependentPositionErrors: independent,
        endpoint,
        signal: controller.signal,
      });
      if (controllerRef.current === controller && !controller.signal.aborted) {
        setResult(data);
      }
    } catch (caught) {
      if (controllerRef.current === controller && caught?.name !== 'AbortError') {
        setError(caught?.message || 'Research assessment failed.');
        setErrorStage(caught?.stage || '');
      }
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null;
        setPending(false);
      }
    }
  }

  const check = result?.cdm_validation?.geometry_check;
  const covariance = result?.encounter_covariance_2x2_m2;
  const covDiag = Array.isArray(covariance) && covariance.length === 2
    ? [covariance[0]?.[0], covariance[1]?.[1]]
    : null;
  const sigmas = covDiag && covDiag.every((v) => typeof v === 'number' && v >= 0)
    ? covDiag.map((v) => Math.sqrt(v)) : null;
  const notes = Array.isArray(result?.notes) ? result.notes : [];
  const pcView = presentResearchPc(result);
  const transformInfo = result?.cdm_validation?.state_transform;

  return (
    <section className="cdmr-panel" aria-labelledby="cdmr-heading" id="cdm-research-assessment">
      <div className="cdmr-top">
        <div>
          <span className="cdmr-eyebrow">CHECKPOINT 5H · EXTERNAL CDM</span>
          <h2 id="cdmr-heading">Research collision probability</h2>
          <p>Analyze a supplied CDM independently of the shared maneuver-intent workflow. ITRF input is transformed to GCRF only when final Earth-orientation data exists.</p>
        </div>
        <span className="cdmr-label">RESEARCH ONLY</span>
      </div>

      <div className="cdmr-info" role="note">
        No automatic maneuver recommendation or operational clearance. Source identity and the independence of position errors are not verified by this assessment.
      </div>

      <form onSubmit={submit} className="cdmr-form">
        <div className="cdmr-field">
          <div className="cdmr-field-heading">
            <label htmlFor="cdmr-kvn">CDM KVN message (v1.0 or supported v2.0 subset)</label>
            <button type="button" className="cdmr-link-button" onClick={loadSyntheticExample}>Load synthetic example</button>
            <button type="button" className="cdmr-link-button" onClick={loadExtremeTailExample}>Load extreme-tail example</button>
          </div>
          <textarea
            id="cdmr-kvn"
            rows={7}
            value={cdmKvn}
            spellCheck={false}
            placeholder="Paste CCSDS_CDM_VERS = ... followed by the complete CDM"
            onChange={(event) => { invalidate(); setCdmKvn(event.target.value); setFileLabel('Manually entered CDM'); }}
          />
          <div className="cdmr-upload-row">
            <input
              ref={fileInputRef}
              type="file"
              accept=".txt,.cdm,.kvn,text/plain"
              aria-label="Load a CDM KVN file"
              onChange={loadFile}
            />
            <span>{fileLabel}</span>
          </div>
        </div>

        <div className="cdmr-input-grid">
          <div className="cdmr-field">
            <label htmlFor="cdmr-radius">Combined hard-body radius (m)</label>
            <input
              id="cdmr-radius" type="number" min="0.0000001" max="1000000" step="any"
              value={radius} placeholder="Example: 2"
              onChange={(event) => { invalidate(); setRadius(event.target.value); }}
            />
            <small>Must come from a documented source. Not derived from TLE data.</small>
          </div>
          <div className="cdmr-field">
            <label htmlFor="cdmr-source">Radius evidence or provenance</label>
            <input
              id="cdmr-source" type="text" maxLength={256}
              value={radiusSource} placeholder="Documented combined radius source"
              onChange={(event) => { invalidate(); setRadiusSource(event.target.value); }}
            />
            <small>Example data must be identified as synthetic.</small>
          </div>
        </div>
        <label className="cdmr-check">
          <input
            type="checkbox" checked={independent}
            onChange={(event) => { invalidate(); setIndependent(event.target.checked); }}
          />
          <span>I explicitly assume independent Gaussian position errors for this research calculation. This is not proof of independence.</span>
        </label>
        <div className="cdmr-actions">
          <button type="submit" className="cdmr-submit" disabled={pending || !apiKey}>
            {pending ? 'Calculating…' : 'Calculate research Pc'}
          </button>
          <button type="button" className="cdmr-link-button" disabled={pending || !apiKey} onClick={runSensitivity}>
            Compare hypothetical radii: 1 / 2 / 5 m
          </button>
          <span>{apiKey ? 'Using connected operator credentials' : 'Connect an operator above to enable assessment'}</span>
        </div>
      </form>

      {error && <div className="cdmr-error" role="alert">{errorStage ? `${errorStage}: ` : ''}{error}</div>}
      {sensitivity && (
        <div className="cdmr-results" aria-live="polite">
          <div className="cdmr-results-heading">
            <div>
              <span className="cdmr-eyebrow">RESEARCH SENSITIVITY ONLY</span>
              <h3>Hypothetical hard-body radius comparison</h3>
            </div>
          </div>
          <div className="cdmr-info" role="note">
            Radii of 1 m, 2 m and 5 m are hypothetical, not verified satellite dimensions.
            {' '}The Gaussian model assumes independent position errors. These outputs are not maneuver recommendations.
          </div>
          <div className="cdmr-metrics">
            {sensitivity.map(({ radiusM, result: rowResult }) => {
              const view = presentResearchPc(rowResult);
              return (
                <Metric
                  key={radiusM}
                  label={`Radius ${radiusM} m`}
                  value={view.displayedPc}
                  sub={view.isTail ? `log10(Pc) upper bound: ${view.log10UpperBound}` : view.subtitle}
                />
              );
            })}
          </div>
          <div className="cdmr-provenance">All values are research-only. Numerical upper bounds are not point estimates. Input origin and cross-object covariance independence remain unverified.</div>
        </div>
      )}
      <CovarianceSensitivityPanel
        apiKey={apiKey} cdmKvn={cdmKvn} radius={radius}
        radiusSource={radiusSource} independent={independent}
      />
      {result && (
        <div className="cdmr-results" aria-live="polite">
          <div className="cdmr-results-heading">
            <div>
              <span className="cdmr-eyebrow">RESEARCH RESULT · {result.cdm_validation?.input_type || 'CDM'}</span>
              <h3>Encounter assessment</h3>
            </div>
            <span className="cdmr-status">{result.status || 'unverified'}</span>
          </div>
          {pcView.isTail && (
            <div className="cdmr-info" role="note">
              Numerical integration did not resolve a collision probability. Only a Gaussian logarithmic upper bound is available. This is not a zero-risk claim.
            </div>
          )}
          {transformInfo && (
            <div className="cdmr-info" role="note">
              CDM state conversion: {transformInfo.source_frame} → {transformInfo.target_frame}
              {' '}at TCA, using {transformInfo.iers_ut1_source} UT1 and
              {' '}{transformInfo.iers_polar_motion_source} polar-motion data.
              {' '}Original SHA-256 preserved. Source authentication not verified.
            </div>
          )}
          <div className="cdmr-metrics">
            <Metric label="Calculated Pc" value={pcView.displayedPc} sub={pcView.subtitle} />
            {pcView.isTail && (
              <Metric label="log10(Pc) upper bound" value={pcView.log10UpperBound} sub="Upper bound only, not a probability estimate" />
            )}
            <Metric label="Provider-reported Pc" value={result.provider_reported_collision_probability == null ? 'Not supplied' : formatProbabilityFraction(result.provider_reported_collision_probability)} sub="Unverified CDM field, not ground truth" />
            <Metric label="Projected miss distance" value={`${formatMetric(result.projected_miss_distance_m, 4)} m`} sub="Encounter-plane separation" />
            <Metric label="Relative speed" value={typeof result.relative_speed_m_s === 'number' && Number.isFinite(result.relative_speed_m_s) ? `${formatMetric(result.relative_speed_m_s, 3)} m/s` : 'Unavailable'} sub="At the supplied TCA" />
          </div>
          <div className="cdmr-details">
            <div><span>Message ID</span><strong>{result.message_id || 'Unavailable'}</strong></div>
            <div><span>TCA (UTC)</span><strong>{result.cdm_validation?.tca_utc || 'Unavailable'}</strong></div>
            <div><span>Reference frame</span><strong>{result.reference_frame || 'Unavailable'}</strong></div>
            <div><span>Combined hard-body radius</span><strong>{formatMetric(result.hard_body_radius_m)} m</strong></div>
            <div><span>Encounter-plane sigma axes</span><strong>{sigmas ? sigmas.map((s) => `${formatMetric(s, 4)} m`).join(' / ') : 'Unavailable'}</strong></div>
            <div><span>Numerical integration error</span><strong>{typeof result.estimated_absolute_quadrature_error === 'number' ? result.estimated_absolute_quadrature_error.toExponential(3) : (pcView.isTail ? 'No numeric integral' : 'Unavailable')}</strong></div>
            {pcView.isTail && <div><span>Bound method</span><strong>{result.bound_method}</strong></div>}
            <div><span>Geometry check</span><strong>{check?.consistent_with_reported_miss_distance === true ? 'Consistent' : 'Review required'}</strong></div>
            <div><span>Input SHA-256</span><code className="cdmr-hash">{result.input_sha256 || 'Unavailable'}</code></div>
          </div>
          <div className="cdmr-provenance">
            <strong>Data and decision limits</strong>
            <p>Source: {result.data_provenance?.kind || 'Unverified'}. Independent source verified: {result.data_provenance?.independent_source_verified === true ? 'Yes' : 'No'}. Operational clearance: {result.operational_clearance === true ? 'Unexpected, review required' : 'No'}. Automatic maneuver recommendation: {result.automatic_maneuver_recommendation === true ? 'Unexpected, review required' : 'No'}.</p>
            {notes.length > 0 && <ul>{notes.map((note, i) => <li key={`${i}:${note}`}>{note}</li>)}</ul>}
          </div>
        </div>
      )}
    </section>
  );
}
