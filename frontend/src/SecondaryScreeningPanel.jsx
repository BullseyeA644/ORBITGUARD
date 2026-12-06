import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Radar, RefreshCw } from 'lucide-react';
import { getJson } from './api';
import { objectCode } from './satelliteIdentity';
import {
  SECONDARY_CASES, formatChangeMeters, formatDistanceMeters,
  getSecondaryCase, secondaryAssessment, secondaryImpact, secondaryCoverageLabel,
  secondaryCoverageStatus, adaptiveWindowSummary, adaptiveStopDescription,
  secondarySummary, visibleSecondaryPairs,
} from './secondaryScreeningView';
import './secondaryScreening.css';

const IMPACT_LABELS = {
  'new-flag': 'New review flag',
  flagged: 'Flagged for review',
  closer: 'Closer than baseline',
  farther: 'Farther than baseline',
  unchanged: 'Unchanged',
  unknown: 'Not comparable',
};

export default function SecondaryScreeningPanel({ eventId, eventVersion, apiKey }) {
  const [response, setResponse] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [caseId, setCaseId] = useState('neither');
  const [filter, setFilter] = useState('nearest');
  const [windowMode, setWindowMode] = useState('adaptive');

  useEffect(() => {
    if (!apiKey || !eventId || !Number.isInteger(eventVersion)) {
      setResponse(null);
      return undefined;
    }
    let cancelled = false;
    const controller = new AbortController();
    setLoading(true);
    setError('');
    // Clear stale secondary results immediately when event or version changes.
    setResponse(null);
    const endpoint = `/events/${encodeURIComponent(eventId)}/secondary-screening${windowMode === 'adaptive' ? '/adaptive' : ''}`;
    getJson(endpoint, apiKey, controller.signal)
      .then((data) => {
        if (cancelled) return;
        if (data?.event_id !== eventId || data?.event_version !== eventVersion) {
          setError('The event changed during screening. Select Refresh to load the latest version.');
          return;
        }
        if (windowMode === 'adaptive' && !data?.adaptive) {
          setError('The adaptive response is missing Step 39 window details. Switch to Original window or check the API.');
          return;
        }
        setResponse(data);
      })
      .catch((err) => {
        if (!cancelled && err?.name !== 'AbortError') {
          setError((err?.message || 'Secondary screening request failed.') + (windowMode === 'adaptive' ? ' Check that Step 39 is installed, or switch to Original window.' : ''));
        }
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; controller.abort(); };
  }, [apiKey, eventId, eventVersion, revision, windowMode]);

  const scenario = getSecondaryCase(response, caseId);
  const summary = secondarySummary(scenario);
  const assessment = secondaryAssessment(summary);
  const adaptive = windowMode === 'adaptive' && response?.adaptive ? adaptiveWindowSummary(response, scenario) : null;
  const rows = visibleSecondaryPairs(scenario, filter);
  const primaryLabel = Array.isArray(response?.pair_norad_ids)
    ? response.pair_norad_ids.map((id) => objectCode(id)).join(' / ')
    : 'selected pair';

  return (
    <section className="panel sec-screen-panel" aria-label="Secondary encounter assessment">
      <div className="panel-heading sec-screen-heading">
        <div>
          <span className="eyebrow eyebrow-small">CHECK AGAINST THE REST OF THE CATALOGUE</span>
          <h2>Secondary encounter assessment</h2>
          <p>For {primaryLabel}, compare encounters with other satellites and debris after hypothetical maneuvers.</p>
        </div>
        <button className="sec-refresh" type="button" disabled={loading} onClick={() => setRevision((n) => n + 1)}>
          <RefreshCw size={15} /> {loading ? 'Checking…' : 'Refresh secondary'}
        </button>
      </div>

      <div className="sec-window-modes" role="group" aria-label="Secondary evaluation window">
        <button type="button" aria-pressed={windowMode === 'original'}
          onClick={() => { setWindowMode('original'); setFilter('nearest'); }}>
          Original window
        </button>
        <button type="button" aria-pressed={windowMode === 'adaptive'}
          onClick={() => { setWindowMode('adaptive'); setFilter('nearest'); }}>
          Adaptive window (up to 60 min)
        </button>
      </div>
      <div className="sec-window-hint">
        {windowMode === 'adaptive'
          ? 'Extended secondary screening. The primary encounter window and saved maneuver timestamps stay unchanged.'
          : 'Original secondary screening using the primary event evaluation window.'}
      </div>

      <div className="sec-cases" role="group" aria-label="Select maneuver case">
        {SECONDARY_CASES.map((item) => (
          <button type="button" key={item.id} aria-pressed={caseId === item.id}
            className={`sec-case-btn ${caseId === item.id ? 'sec-active' : ''}`}
            onClick={() => { setCaseId(item.id); setFilter('nearest'); }}>
            {item.label}
          </button>
        ))}
      </div>

      {loading && <div className="sec-message" role="status">Calculating secondary approaches for event v{eventVersion}…</div>}
      {!loading && error && <div className="sec-error" role="alert"><AlertTriangle size={17} /> {error}</div>}
      {!loading && !error && !response && <div className="sec-message">No secondary results loaded.</div>}

      {!loading && !error && response && !summary.available && (
        <div className="sec-message">
          This scenario is not evaluated. {scenario?.reason || 'A required active maneuver intent is missing.'}
        </div>
      )}

      {!loading && !error && response && summary.available && (
        <>
          {adaptive && (
            <div className="sec-adaptive-panel" aria-label="Adaptive evaluation details">
              <div className="sec-adaptive-heading">
                <strong>Adaptive search coverage</strong>
                <span>{adaptive.iterations} extension{adaptive.iterations === 1 ? '' : 's'} · Same window for all available cases</span>
              </div>
              <div className="sec-adaptive-metrics">
                <div><small>ORIGINAL WINDOW</small><strong>{adaptive.initialMinutes} min</strong></div>
                <div><small>EXTENDED WINDOW</small><strong>{adaptive.finalMinutes} min</strong></div>
                <div><small>END-EDGE MINIMA RESOLVED</small><strong>{adaptive.resolvedEnd} of {adaptive.initialEnd}</strong></div>
                <div><small>STILL UNRESOLVED</small><strong className={adaptive.unresolvedTotal ? 'sec-caution' : ''}>{adaptive.unresolvedTotal}</strong></div>
              </div>
              <p className="sec-adaptive-explain">
                {adaptiveStopDescription(adaptive)}
                {' '}{adaptive.unresolvedStart} start-edge, {adaptive.unresolvedEnd} end-edge, and {adaptive.unresolvedOther} other boundary or burn-instant minima remain unresolved for this case.
                {' '}An extension changes which time interval is searched, not the stored maneuver.
              </p>
            </div>
          )}
          <div className="sec-metrics">
            <div><span>SECONDARY PAIRS</span><strong>{summary.screened}</strong></div>
            <div><span>DISTANCES CHANGED</span><strong>{summary.changed}</strong></div>
            <div><span>NEW REVIEW FLAGS</span><strong className={summary.newFlags ? 'sec-danger' : ''}>{summary.newFlags}</strong></div>
            <div><span>NEAREST SECONDARY</span><strong>{formatDistanceMeters(summary.nearest?.miss_distance_m)}</strong></div>
          </div>
          <div className="sec-coverage" aria-label="Closest approach assessment coverage">
            <span><strong>{summary.interior}</strong> interior minima</span>
            <span className={summary.windowEdges ? 'sec-coverage-caution' : ''}><strong>{summary.windowEdges}</strong> window-edge minima</span>
            <span className={summary.burnInstants ? 'sec-coverage-caution' : ''}><strong>{summary.burnInstants}</strong> burn-instant minima</span>
            {(summary.unknownCoverage > 0 || summary.missingPairs > 0) && <span className="sec-coverage-caution"><strong>{summary.unknownCoverage + summary.missingPairs}</strong> unresolved records</span>}
          </div>
          <div className={`sec-summary sec-summary-${assessment.status}`} role="status">
            {assessment.status === 'interior' ? <CheckCircle2 size={18} /> : <AlertTriangle size={18} />}
            <span>
              <strong>{assessment.headline}</strong>
              <small>{assessment.detail}</small>
              <small>Demonstration threshold: {response.screening_threshold_m ?? 'configured'} m. A boundary-limited result must not be presented as cleared.</small>
            </span>
          </div>

          <div className="sec-list-heading">
            <div className="sec-mini-title"><Radar size={16} /> Predicted closest approaches</div>
            <div className="sec-filters" role="group" aria-label="Filter secondary pairs">
              <button type="button" aria-pressed={filter === 'nearest'} onClick={() => setFilter('nearest')}>All</button>
              <button type="button" aria-pressed={filter === 'changes'} onClick={() => setFilter('changes')}>{adaptive ? 'Maneuver changes' : 'Changed'}</button>
              {adaptive && <button type="button" aria-pressed={filter === 'window'} onClick={() => setFilter('window')}>Window changes</button>}
              <button type="button" aria-pressed={filter === 'flags'} onClick={() => setFilter('flags')}>Flagged</button>
              <button type="button" aria-pressed={filter === 'limited'} onClick={() => setFilter('limited')}>Boundary review</button>
            </div>
          </div>
          {rows.length ? (
            <div className="sec-table-scroll">
              <table className={`sec-table ${adaptive ? 'sec-table-adaptive' : ''}`}>
                <thead>
                  {adaptive ? (
                    <tr><th>PAIR</th><th>ORIGINAL WINDOW</th><th>EXTENDED WINDOW</th><th>WINDOW CHANGE</th><th>VS NO-BURN</th><th>RESULT</th><th>ASSESSMENT</th></tr>
                  ) : (
                    <tr><th>PAIR</th><th>NO-BURN BASELINE</th><th>SELECTED CASE</th><th>MANEUVER CHANGE</th><th>RESULT</th><th>ASSESSMENT</th></tr>
                  )}
                </thead>
                <tbody>
                  {rows.map((item) => {
                    const impact = secondaryImpact(item);
                    return (
                      <tr key={`${item.maneuvering_satellite_id}-${item.other_object_id}`}>
                        <td className="sec-pair">{objectCode(item.maneuvering_satellite_id)} / {item.other_object_code || objectCode(item.other_object_id)}<small>{item.other_object_kind === 'debris' ? 'Debris' : 'Satellite'}</small></td>
                        {adaptive ? (
                          <>
                            <td>{formatDistanceMeters(item.original_window_miss_distance_m)}</td>
                            <td>{formatDistanceMeters(item.miss_distance_m)}</td>
                            <td>{formatChangeMeters(item.change_from_original_window_m)}</td>
                            <td className={impact === 'closer' || impact === 'new-flag' ? 'sec-danger' : impact === 'farther' ? 'sec-positive' : ''}>{formatChangeMeters(item.change_from_baseline_m)}</td>
                          </>
                        ) : (
                          <>
                            <td>{formatDistanceMeters(item.baseline_miss_distance_m)}</td>
                            <td>{formatDistanceMeters(item.miss_distance_m)}</td>
                            <td className={impact === 'closer' || impact === 'new-flag' ? 'sec-danger' : impact === 'farther' ? 'sec-positive' : ''}>{formatChangeMeters(item.change_from_baseline_m)}</td>
                          </>
                        )}
                        <td><span className={`sec-impact sec-impact-${impact}`}>{IMPACT_LABELS[impact]}</span></td>
                        <td><span className={`sec-coverage-label sec-coverage-${secondaryCoverageStatus(item)}`}>{secondaryCoverageLabel(item)}</span></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="sec-message">{filter === 'flags' ? 'No returned secondary pairs crossed the configured review threshold.' : filter === 'changes' ? 'No maneuver-induced secondary distance changes in this scenario.' : filter === 'window' ? 'No differences between the original and extended windows.' : filter === 'limited' ? 'No boundary-limited secondary results in this scenario.' : 'No secondary pairs available.'}</div>
          )}
          <div className="sec-explain">
            {adaptive
              ? 'Window change compares the selected case at two horizon lengths. Vs no-burn compares maneuver plans over the same extended window.'
              : 'Positive maneuver change = larger predicted closest separation. Negative change = smaller separation.'}
            {' '}A window-edge minimum is incomplete for times outside the evaluated interval. A burn-instant minimum needs piecewise-model review.
            Only stored intents for the selected pair are applied. This synthetic geometric screening does not estimate collision probability, approve a maneuver, or certify safety.
          </div>
        </>
      )}
    </section>
  );
}
