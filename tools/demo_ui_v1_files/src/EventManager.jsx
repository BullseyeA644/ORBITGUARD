import { useEffect, useState } from 'react';
import { CalendarClock, Plus, RefreshCw, RotateCcw } from 'lucide-react';
import { createDemoEvent, createPairEvent, createPresetEvent, getJson, rerunDemoEvent } from './api';
import { OPERATOR_A_FLEET, OPERATOR_B_FLEET, pairName, validFleetPair } from './selectedPair';
import { objectCode } from './satelliteIdentity';

function when(iso) {
  if (!iso) return 'Epoch not recorded';
  const time = new Date(iso);
  return Number.isNaN(time.getTime())
    ? 'Unknown epoch'
    : `Orbit epoch: ${time.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}`;
}

export default function EventManager({ apiKey, operatorId, eventId, onSelect, onRerun }) {
  const [events, setEvents] = useState([]);
  const [presets, setPresets] = useState([]);
  const [presetId, setPresetId] = useState('closing_track');
  const [presetLead, setPresetLead] = useState(30);
  const [creatingPreset, setCreatingPreset] = useState(false);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [creatingPair, setCreatingPair] = useState(false);
  const [aId, setAId] = useState(10001);
  const [bId, setBId] = useState(10002);
  const [pairLead, setPairLead] = useState(30);
  const [rerunning, setRerunning] = useState(false);
  const [leadMinutes, setLeadMinutes] = useState(60);
  const [resultNotice, setResultNotice] = useState('');
  const [error, setError] = useState('');
  const [refreshToken, setRefreshToken] = useState(0);

  useEffect(() => {
    if (!apiKey) { setEvents([]); setError(''); return undefined; }
    const controller = new AbortController();
    setLoading(true);
    setError('');
    getJson('/presentation-presets', apiKey, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setPresets(data.presets || []); })
      .catch((err) => { if (!controller.signal.aborted) setError(`Unable to load demo presets: ${err.message}`); });
    getJson('/events', apiKey, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setEvents(data.events || []); })
      .catch((err) => { if (!controller.signal.aborted) setError(err.message || 'Unable to load events.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [apiKey, operatorId, refreshToken]);

  async function createEvent() {
    if (creating || !apiKey) return;
    setCreating(true);
    setError('');
    try {
      const created = await createDemoEvent(apiKey);
      // Each new event is a distinct shared event with its own UTC epoch.
      onSelect(created.event_id);
      setRefreshToken((n) => n + 1);
    } catch (err) {
      setError(err.message || 'Unable to create the demo event.');
    } finally {
      setCreating(false);
    }
  }

  async function createSelectedPair() {
    if (creating || creatingPair || rerunning || !apiKey) return;
    if (!validFleetPair(aId, bId)) { setError('Choose one A-owned satellite and one B-owned satellite.'); return; }
    setCreatingPair(true);
    setError('');
    setResultNotice('');
    try {
      const created = await createPairEvent(apiKey, aId, bId, pairLead);
      onSelect(created.event_id);
      setResultNotice(`Created ${objectCode(aId)} / ${objectCode(bId)} event ${created.event_id}.`);
      setRefreshToken((n) => n + 1);
    } catch (err) {
      setError(err.message || 'Unable to create the selected-pair event.');
    } finally {
      setCreatingPair(false);
    }
  }

  async function createPresentationPreset() {
    if (creatingPreset || creating || creatingPair || rerunning || !apiKey) return;
    setCreatingPreset(true);
    setError('');
    setResultNotice('');
    try {
      const created = await createPresetEvent(apiKey, presetId, presetLead);
      onSelect(created.event_id);
      const title = presets.find((item) => item.id === presetId)?.title || presetId;
      setResultNotice(`${title} created: ${created.event_id}. A1 and B1 start apart and approach in the simulation.`);
      setRefreshToken((n) => n + 1);
    } catch (err) {
      setError(err.message || 'Unable to create preset event. Check that the new backend files are installed.');
    } finally {
      setCreatingPreset(false);
    }
  }

  async function rerunSelected() {
    if (rerunning || creating || !apiKey || !eventId) return;
    const accepted = window.confirm(
      `Re-run ${eventId} with a new simulation epoch ${leadMinutes} minutes from now?\n\n` +
      'Previous simulation results will be archived. Existing active maneuver intents will be ' +
      'archived with the prior run, so each operator starts with no active plan.'
    );
    if (!accepted) return;
    setRerunning(true);
    setError('');
    setResultNotice('');
    try {
      const latest = await getJson(`/events/${encodeURIComponent(eventId)}`, apiKey);
      const result = await rerunDemoEvent(eventId, apiKey, latest.version, leadMinutes);
      setResultNotice(`Run ${result.run_number} created. Previous plans archived. Event v${result.event_version}.`);
      setRefreshToken((n) => n + 1);
      onRerun?.(); // refresh the same event ID's analysis and 3-D trajectory
    } catch (err) {
      setError(err.status === 409 ? 'Event changed. Reload events and try the rerun again.' : (err.message || 'Rerun failed.'));
    } finally {
      setRerunning(false);
    }
  }

  const selected = events.find((item) => item.event_id === eventId);
  return (
    <section className="panel event-manager" aria-label="Shared synthetic event selection">
      <div className="event-manager-top">
        <div>
          <span className="eyebrow eyebrow-small">SYNTHETIC EVENT WORKSPACE</span>
          <h2>Choose an encounter</h2>
          <p>Each new event starts with a future orbital epoch. Both operators use the same event ID.</p>
        </div>
        <div className="event-manager-buttons">
          <button type="button" className="event-refresh" onClick={() => setRefreshToken((n) => n + 1)} disabled={loading || creating || creatingPair || rerunning} title="Load events created by either operator">
            <RefreshCw size={14}/> Reload events
          </button>
          <button type="button" className="primary-button" onClick={createEvent} disabled={creating || creatingPair || loading || rerunning}>
            <Plus size={15}/>{creating ? 'Creating…' : 'New demo event'}
          </button>
        </div>
      </div>
      <div className="event-manager-select">
        <label htmlFor="coordination-event-select">SHARED EVENT</label>
        <select id="coordination-event-select" value={eventId} onChange={(e) => { setResultNotice(''); onSelect(e.target.value); }} disabled={loading || creating || creatingPair || rerunning}>
          {!events.some((e) => e.event_id === eventId) && <option value={eventId}>{eventId}</option>}
          {events.map((e) => (
            <option key={e.event_id} value={e.event_id}>{e.event_id} · {presets.find((p) => p.scenario_type === e.scenario_type)?.title || pairName(e)} (v{e.version})</option>
          ))}
        </select>
        <span className="event-epoch"><CalendarClock size={14}/>{when(selected?.analysis_epoch_utc)}</span>
      </div>
      <div className="rerun-controls preset-create-controls" style={{display:'flex',flexWrap:'wrap',gap:'12px',alignItems:'end',marginTop:'16px',padding:'16px',border:'1px solid #377b7b',borderRadius:'12px',background:'rgba(35,110,105,0.09)'}}>
        <div style={{flex:'1 1 100%'}}>
          <strong>Presentation mode: three ready-made encounters</strong>
          <p style={{margin:'6px 0 0',fontSize:'13px',opacity:.85}}>A1 and B1 start separated. Two-body propagation predicts their approach about 10 minutes after the orbit epoch. These are controlled synthetic cases, not live satellite warnings.</p>
        </div>
        <label style={{fontSize:'13px',flex:'1 1 270px'}}>Choose a story
          <select aria-label="Presentation scenario" value={presetId} onChange={(e) => setPresetId(e.target.value)} disabled={creatingPreset || !presets.length} style={{display:'block',marginTop:'5px',padding:'9px',width:'100%'}}>
            {presets.map((preset) => <option key={preset.id} value={preset.id}>{preset.title}</option>)}
          </select>
        </label>
        <label style={{fontSize:'13px'}}>Orbit epoch in
          <select aria-label="Preset epoch offset" value={presetLead} onChange={(e) => setPresetLead(Number(e.target.value))} disabled={creatingPreset} style={{display:'block',marginTop:'5px',padding:'9px'}}>
            <option value={15}>15 min</option><option value={30}>30 min</option><option value={60}>1 hour</option><option value={120}>2 hours</option>
          </select>
        </label>
        <button type="button" className="primary-button" onClick={createPresentationPreset} disabled={creatingPreset || creating || creatingPair || rerunning || !presets.length}>
          <Plus size={15}/>{creatingPreset ? 'Creating…' : 'Launch preset encounter'}
        </button>
        {presets.find((preset) => preset.id === presetId) && (
          <div style={{flex:'1 1 100%',fontSize:'13px',opacity:.93}}>
            <p style={{margin:'2px 0'}}>{presets.find((p) => p.id === presetId).description}</p>
            <p style={{margin:'5px 0 0',opacity:.85}}><strong>Audience takeaway:</strong> {presets.find((p) => p.id === presetId).lesson}</p>
            {presets.find((p) => p.id === presetId)?.suggested_experiment && <p style={{margin:'5px 0 0',opacity:.85}}><strong>Try in the planner:</strong> {presets.find((p) => p.id === presetId).suggested_experiment}</p>}
          </div>
        )}
      </div>
      <details className="event-advanced">
        <summary>Advanced options: choose a different satellite pair or re-run this event</summary>
        <p className="event-advanced-help">These controls are optional for the standard demonstration. Re-running archives the previous simulation and its active intents.</p>
      <div className="rerun-controls pair-create-controls" style={{display:'flex',flexWrap:'wrap',gap:'12px',alignItems:'end',marginTop:'16px',padding:'15px',border:'1px solid #315462',borderRadius:'12px'}}>
        <div style={{flex:'1 1 100%', marginBottom:'3px'}}>
          <strong>Create an event for a selected satellite pair</strong>
          <p style={{margin:'6px 0 0',fontSize:'13px',opacity:.8}}>Choose one satellite owned by each operator. A selected pair is a research what-if case, not necessarily a detected conjunction.</p>
        </div>
        <label style={{fontSize:'13px'}}>Operator A satellite
          <select aria-label="Operator A satellite" value={aId} onChange={(e) => setAId(Number(e.target.value))} disabled={creating || creatingPair || rerunning} style={{display:'block',marginTop:'5px',padding:'9px',minWidth:'145px'}}>
            {OPERATOR_A_FLEET.map((id) => <option key={id} value={id}>{objectCode(id)} · NORAD {id}</option>)}
          </select>
        </label>
        <label style={{fontSize:'13px'}}>Operator B satellite
          <select aria-label="Operator B satellite" value={bId} onChange={(e) => setBId(Number(e.target.value))} disabled={creating || creatingPair || rerunning} style={{display:'block',marginTop:'5px',padding:'9px',minWidth:'145px'}}>
            {OPERATOR_B_FLEET.map((id) => <option key={id} value={id}>{objectCode(id)} · NORAD {id}</option>)}
          </select>
        </label>
        <label style={{fontSize:'13px'}}>Epoch starts in
          <select aria-label="Pair epoch offset" value={pairLead} onChange={(e) => setPairLead(Number(e.target.value))} disabled={creating || creatingPair || rerunning} style={{display:'block',marginTop:'5px',padding:'9px'}}>
            <option value={15}>15 minutes</option><option value={30}>30 minutes</option><option value={60}>1 hour</option><option value={120}>2 hours</option>
          </select>
        </label>
        <button type="button" className="primary-button" onClick={createSelectedPair} disabled={creating || creatingPair || rerunning || loading || !validFleetPair(aId,bId)}>
          <Plus size={15}/>{creatingPair ? 'Creating pair…' : 'Create pair event'}
        </button>
      </div>
      <div className="rerun-controls" style={{display:'flex',flexWrap:'wrap',gap:'12px',alignItems:'center',marginTop:'16px',padding:'15px',border:'1px solid #315462',borderRadius:'12px'}}>
        <div style={{flex:'1 1 260px'}}>
          <strong>Re-run this event</strong>
          <p style={{margin:'6px 0 0',fontSize:'13px',opacity:.8}}>
            Keep the same event ID and operators. Archive earlier predictions and start a future simulation run.
            Previous intents stay in history, but no longer affect new predictions.
          </p>
        </div>
        <label style={{fontSize:'13px'}}>New orbital epoch in
          <select aria-label="New simulation epoch offset" value={leadMinutes} onChange={(e) => setLeadMinutes(Number(e.target.value))} style={{display:'block',marginTop:'5px',padding:'9px',minWidth:'150px'}} disabled={rerunning}>
            <option value={30}>30 minutes</option>
            <option value={60}>1 hour</option>
            <option value={120}>2 hours</option>
            <option value={180}>3 hours</option>
          </select>
        </label>
        <button type="button" className="event-refresh" onClick={rerunSelected} disabled={rerunning || creating || creatingPair || loading || !apiKey || !eventId}>
          <RotateCcw size={15}/>{rerunning ? 'Restarting…' : 'Re-run selected event'}
        </button>
      </div>
      </details>
      {resultNotice && <div role="status" style={{marginTop:'10px',color:'#68dfc8'}}>{resultNotice}</div>}
      {error && <div className="event-manager-error" role="alert">{error}</div>}
      <p className="event-manager-note">Presentation presets create A1/B1 scenarios with real numerical propagation. The traffic overview covers the ten synthetic objects for the selected event. Pair events still support any A/B fleet pair. No demonstration is a real collision warning.</p>
    </section>
  );
}
