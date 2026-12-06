import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, Clock3, LockKeyhole, RadioTower, RefreshCcw, Trash2 } from 'lucide-react';
import { reviseIntent, submitIntent, withdrawIntent } from './api';
import { objectCode } from './satelliteIdentity';
import { suggestedPresetBurn } from './presentationPresetBurn';
import {
  MANEUVER_DIRECTIONS,
  hasMeaningfulChange,
  ownedActiveIntents,
  toLocalInput,
  validatePlan,
  versionConflictMessage,
} from './intentPlanning';

function displayUtc(iso) {
  if (!iso || Number.isNaN(Date.parse(iso))) return 'Unknown';
  return new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
}

// Suggest a future burn only when the backend's fixed window supports it.
// This helper uses local input formatting; the API still receives UTC.
function validBurnTime(analysis, nowMs = Date.now()) {
  const start = Date.parse(analysis?.evaluation_start_utc || '');
  const end = Date.parse(analysis?.evaluation_end_utc || '');
  if (!Number.isFinite(start) || !Number.isFinite(end) || start >= end) return '';
  const earliest = Math.ceil(Math.max(nowMs + 120_000, start + 60_000) / 60_000) * 60_000;
  const preferred = Math.ceil(Math.max(nowMs + 600_000, start + 60_000) / 60_000) * 60_000;
  const chosen = preferred < end - 60_000 ? preferred : earliest;
  if (chosen >= end - 60_000) return '';
  return toLocalInput(new Date(chosen).toISOString());
}

function IntentEditor({ operatorId, noradId, apiKey, snapshot }) {
  const { event, analysis, intents } = snapshot;
  const owned = useMemo(
    () => ownedActiveIntents(intents?.intents, operatorId, noradId),
    [intents, operatorId, noradId],
  );
  const active = owned[0] || null;
  const ownCount = owned.length;
  const [draft, setDraft] = useState({ direction: 'prograde', deltaV: '0.1', plannedLocal: '' });
  const [busy, setBusy] = useState(false);
  const [withdrawCheck, setWithdrawCheck] = useState(false);
  const [notice, setNotice] = useState(null);

  // Changing operator or receiving a new saved plan resets the editor.
  useEffect(() => {
    setDraft({
      direction: active?.direction || 'prograde',
      deltaV: String(active?.delta_v_m_s ?? 0.1),
      plannedLocal: active ? toLocalInput(active.planned_at_utc) : validBurnTime(analysis),
    });
    setNotice(null);
    setWithdrawCheck(false);
  }, [operatorId, active?.intent_id, active?.updated_at_utc]);

  const checked = validatePlan(draft, analysis);
  const changed = checked.valid && hasMeaningfulChange(draft, active, checked);
  const windowStart = Date.parse(analysis?.evaluation_start_utc || '');
  const windowEnd = Date.parse(analysis?.evaluation_end_utc || '');
  const windowKnown = Number.isFinite(windowStart) && Number.isFinite(windowEnd) && windowStart < windowEnd;
  const eventWindowExpired = windowKnown && windowEnd <= Date.now();
  const recommendedTime = validBurnTime(analysis);
  const presetBurn = suggestedPresetBurn(analysis);
  const noFutureWindowTime = !recommendedTime;
  const badScope = ownCount > 1;

  async function saveIntent(e) {
    e.preventDefault();
    setNotice(null);
    const valid = validatePlan(draft, analysis);
    if (!valid.valid) { setNotice({ tone: 'error', text: valid.error }); return; }
    if (!valid.withinWindow || !validBurnTime(analysis)) {
      setNotice({ tone: 'warning', text: 'This event has no usable future burn time. Use New demo event above, then select a valid burn time.' });
      return;
    }
    if (!hasMeaningfulChange(draft, active, valid)) {
      setNotice({ tone: 'error', text: 'Change the direction, delta-v or burn time before saving.' });
      return;
    }
    setBusy(true);
    try {
      const body = {
        direction: draft.direction,
        delta_v_m_s: valid.deltaVMps,
        planned_at_utc: valid.plannedAtUTC,
      };
      const response = active
        ? await reviseIntent(event.event_id, active.intent_id, apiKey, event.version, body)
        : await submitIntent(event.event_id, apiKey, { ...body, norad_id: noradId });
      setNotice({
        tone: 'success',
        text: `Intent ${active ? 'revised' : 'submitted'}. Shared event version ${response.event_version}. Both operator views will refresh shortly.`,
      });
    } catch (error) {
      setNotice({ tone: 'error', text: versionConflictMessage(error) });
    } finally { setBusy(false); }
  }

  async function doWithdraw() {
    if (!active || busy) return;
    if (!withdrawCheck) { setWithdrawCheck(true); return; }
    setBusy(true);
    setNotice(null);
    try {
      const response = await withdrawIntent(event.event_id, active.intent_id, apiKey, event.version);
      setNotice({ tone: 'success', text: `Intent withdrawn at event version ${response.event_version}. Both operator views will refresh shortly.` });
      setWithdrawCheck(false);
    } catch (error) {
      setNotice({ tone: 'error', text: versionConflictMessage(error) });
    } finally { setBusy(false); }
  }

  return (
    <section className="panel maneuver-planner" aria-label="Operator maneuver planning">
      <div className="panel-heading">
        <div>
          <span className="eyebrow eyebrow-small">OWNER-AUTHORIZED MANEUVER INTENT</span>
          <h2>{active ? 'Revise your maneuver plan' : 'Submit a what-if maneuver plan'}</h2>
          <p>You are planning for {objectCode(noradId)} (NORAD {noradId}). Only the two satellites chosen for this event have maneuver controls. The other operator sees your shared plan.</p>
        </div>
        <div className="planner-version"><RefreshCcw size={14} /> Event v{event.version}</div>
      </div>
      <div className="planner-disclaimer"><LockKeyhole size={16} /><span>Research simulation only. This form stores an intent, not a spacecraft command or collision-avoidance approval.</span></div>
      <div className="planner-window-guide" style={{padding: '16px', border: '1px solid #325968', borderRadius: '10px', marginTop: '14px', marginBottom: '14px'}}>
        <strong>Encounter evaluation window</strong>
        <p style={{margin: '8px 0'}}>This is the period ORBITGUARD analyzes for this close approach. Schedule a proposed burn inside this period, while the event is still in the future.</p>
        <p style={{margin: '6px 0'}}><strong>Starts:</strong> {displayUtc(analysis?.evaluation_start_utc)} &nbsp; <strong>Ends:</strong> {displayUtc(analysis?.evaluation_end_utc)}</p>
        <p style={{margin: '6px 0'}}><strong>Selected event:</strong> {event.event_id}</p>
        {!noFutureWindowTime && <p className="planner-time-hint">
          Suggested simulation burn: <strong>{recommendedTime.replace('T', ' ')}</strong> (your local time).
          Use the button to fill this time. Change only if your plan requires another time inside the window.
        </p>}
        <button type="button" className="ghost-button" disabled={busy || badScope || noFutureWindowTime} onClick={() => {setDraft((old) => ({...old, plannedLocal: validBurnTime(analysis)})); setNotice(null);}}>
          Auto-fill suggested burn time
        </button>
        {analysis?.scenario?.scenario_type === 'coordination_tradeoff_v1' && (
          <div style={{marginTop:'12px',fontSize:'13px'}}>
            <strong>Presentation experiment:</strong> A1 radial-out moves the pair closer, B1 radial-out moves them farther apart in this synthetic setup.
            <div style={{marginTop:'8px'}}>
              <button type="button" className="ghost-button" disabled={!presetBurn || busy || badScope || noFutureWindowTime} onClick={() => {
                setDraft((old) => ({ ...old, direction: presetBurn.direction, deltaV: presetBurn.deltaV, plannedLocal: toLocalInput(presetBurn.plannedUtc) }));
                setNotice(null);
              }}>Fill example 0.5 m/s burn (epoch +4 min)</button>
            </div>
            <p style={{margin:'5px 0 0',opacity:.8}}>This fills the form only. Submit separately as the satellite's owner.</p>
          </div>
        )}
      </div>
      {noFutureWindowTime && <div className="planner-alert"><AlertTriangle size={17}/><span><strong>{eventWindowExpired ? 'Encounter window has passed.' : 'No usable future burn time in this event.'}</strong> In <strong>Choose an encounter</strong>, launch a fresh preset, or expand <strong>Advanced options</strong> and re-run the event. The re-run archives earlier intents.</span></div>}
      {badScope && <div className="planner-alert"><AlertTriangle size={17} /><span>Multiple active intents exist for your satellite. Withdraw extras in Swagger before making further changes.</span></div>}
      <div className="planner-current">
        <RadioTower size={16}/>
        <span>{active ? `Active: ${active.direction.replaceAll('_', ' ')} · ${active.delta_v_m_s} m/s · ${displayUtc(active.planned_at_utc)}` : 'No active maneuver for your satellite. The no-burn baseline remains available.'}</span>
      </div>
      <form onSubmit={saveIntent} className="planner-form">
        <label>Direction
          <select value={draft.direction} disabled={busy || badScope || noFutureWindowTime} onChange={(e) => setDraft((old) => ({...old, direction: e.target.value}))}>
            {MANEUVER_DIRECTIONS.map((direction) => <option key={direction.value} value={direction.value}>{direction.label}</option>)}
          </select>
        </label>
        <label>Delta-v magnitude (m/s)
          <input type="number" min="0.000001" max="10" step="any" required value={draft.deltaV} disabled={busy || badScope || noFutureWindowTime} onChange={(e) => setDraft((old) => ({ ...old, deltaV: e.target.value }))} />
        </label>
        <label>Planned time (your local time)
          <input type="datetime-local" required value={draft.plannedLocal} disabled={busy || badScope || noFutureWindowTime} onChange={(e) => setDraft((old) => ({...old, plannedLocal: e.target.value}))} />
        </label>
        <div className="planner-window-state">
          <Clock3 size={15}/>
          {noFutureWindowTime ? <span>Use New demo event above to create a fresh evaluation window.</span> : checked.valid ? (checked.withinWindow ? <span>Future burn within the evaluation window</span> : <span>Choose a time inside the displayed window, or click Auto-fill suggested burn time.</span>) : <span>{checked.error}</span>}
        </div>
        <div className="planner-actions">
          <button type="submit" className="primary-button" disabled={busy || badScope || noFutureWindowTime || !checked.valid || !checked.withinWindow || !changed}>
            {busy ? 'Saving…' : active ? 'Save revision' : 'Submit intent'}
          </button>
          {active && <button type="button" className={withdrawCheck ? 'planner-danger-confirm' : 'planner-danger'} disabled={busy || badScope} onClick={doWithdraw}><Trash2 size={14}/>{withdrawCheck ? 'Confirm withdrawal' : 'Withdraw intent'}</button>}
          {withdrawCheck && <button type="button" className="ghost-button" onClick={() => setWithdrawCheck(false)} disabled={busy}>Cancel</button>}
        </div>
      </form>
      {notice && <div className={`planner-feedback planner-${notice.tone}`} role="status">{notice.tone === 'success' ? <CheckCircle2 size={17}/> : <AlertTriangle size={17}/>}<span>{notice.text}</span></div>}
    </section>
  );
}

export default function ManeuverPlanner({ operatorId, noradId, apiKey, snapshot }) {
  // Remount on operator switch, so drafts and permissions never cross sessions.
  return <IntentEditor key={`${operatorId}:${noradId}`} operatorId={operatorId} noradId={noradId} apiKey={apiKey} snapshot={snapshot}/>;
}
