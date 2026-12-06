import { Component, Suspense, useEffect, useMemo, useState } from 'react';
import { Canvas } from '@react-three/fiber';
import { Line, OrbitControls, Stars, useTexture } from '@react-three/drei';
import { AlertTriangle, Clock3, Globe2, Pause, Play, RefreshCw, Satellite, ShieldAlert, Crosshair } from 'lucide-react';
import { getJson } from './api';
import { GLOBE_RADIUS, gcrsToScene } from './orbitViewerMath';
import { samplePosition, trafficGroup, trafficLocalTime, trafficSummary, visibleTraffic } from './trafficOverviewMath';
import './trafficOverview.css';
import { objectPermission } from './satelliteIdentity';
import { detectWebGL2 } from './webglSupport.mjs';

const COLORS = { operator_a: '#54dfd0', operator_b: '#ffb977', debris: '#9facc0' };
const GROUP_OPTIONS = [
  ['all', 'All objects'], ['operator_a', 'Operator A'], ['operator_b', 'Operator B'], ['debris', 'Debris'],
];

// Three.js Canvas errors must stay inside the traffic panel. A failing GPU
// context must never take down operator access, shared plans, or screening data.
function TrafficGraphicsFallback({ pending = false }) {
  return <div className="traffic-placeholder" role="status">
    <Globe2 size={29}/>
    <strong>{pending ? 'Checking 3D graphics support…' : '3D traffic view unavailable'}</strong>
    <span>WebGL is unavailable in this browser. Object catalogue, pair screening,
      timeline and maneuver controls remain usable.</span>
  </div>;
}

class TrafficGraphicsBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { failed: false };
  }

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error) {
    console.warn('OrbitGuard traffic WebGL error: displaying non-3D fallback.', error);
    this.props.onFailure?.();
  }

  render() {
    if (this.state.failed) return <TrafficGraphicsFallback />;
    return this.props.children;
  }
}

function Earth() {
  const texture = useTexture('/earth-orbitguard.jpg');
  return <mesh><sphereGeometry args={[GLOBE_RADIUS, 48, 32]} /><meshStandardMaterial map={texture} roughness={0.95} /></mesh>;
}

function TrafficScene({ objects, cursor, highlighted, selectedNorad }) {
  return (
    <Canvas camera={{ position: [8, 5, 8], fov: 44, near: 0.01, far: 100 }} dpr={[1, 1.5]} gl={{ antialias: true }}>
      <color attach="background" args={['#050e18']} />
      <ambientLight intensity={1.0} />
      <directionalLight position={[7, 6, 8]} intensity={2.0} color="#e1ebff" />
      <Stars radius={38} depth={20} count={400} factor={2} fade saturation={0}/>
      <Suspense fallback={null}><Earth /></Suspense>
      {objects.map((object) => {
        const point = samplePosition(object, cursor);
        if (!point) return null;
        const points = object.positions_km.map(gcrsToScene);
        const group = trafficGroup(object);
        const color = COLORS[group] || '#c4cbd4';
        const highlightedObject = selectedNorad === object.norad_id || Boolean(highlighted && [highlighted.object_a, highlighted.object_b].includes(object.norad_id));
        return <group key={object.norad_id}>
          <Line points={points} color={color} transparent opacity={highlightedObject ? 1 : 0.55} lineWidth={highlightedObject ? 2.7 : 1.4} />
          <mesh position={gcrsToScene(point)}>
            <sphereGeometry args={[highlightedObject ? 0.075 : 0.052, 14, 10]} />
            <meshBasicMaterial color={color} />
          </mesh>
        </group>;
      })}
      <OrbitControls enablePan enableRotate enableZoom enableDamping dampingFactor={0.08} minDistance={3.3} maxDistance={25}/>
    </Canvas>
  );
}

export default function TrafficOverview({ eventId, eventVersion, selectedPair, apiKey, onOpenCoordination }) {
  const [report, setReport] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const [group, setGroup] = useState('all');
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [highlighted, setHighlighted] = useState(null);
  const [selectedNorad, setSelectedNorad] = useState(null);

  // Probe before mounting Canvas. Some browsers report a context initially but
  // fail during renderer initialization, so the local boundary also catches it.
  const [graphicsStatus, setGraphicsStatus] = useState('checking');
  useEffect(() => {
    setGraphicsStatus(detectWebGL2() ? 'available' : 'unavailable');
  }, []);

  useEffect(() => {
    if (!apiKey || !eventId || !Number.isInteger(eventVersion)) return undefined;
    const controller = new AbortController();
    let cancelled = false;
    setLoading(true);
    setError('');
    setReport(null);
    setCursor(0);
    setPlaying(false);
    setHighlighted(null);
    setSelectedNorad(null);
    getJson(`/traffic/events/${encodeURIComponent(eventId)}/overview?samples=91`, apiKey, controller.signal)
      .then((data) => {
        if (cancelled) return;
        if (data.event_id !== eventId || data.event_version !== eventVersion) throw new Error('Event changed during traffic screening. Reload the overview.');
        if (!Array.isArray(data.objects) || !Array.isArray(data.samples_utc)) throw new Error('Invalid traffic overview response.');
        setReport(data);
        const primary = data.encounters?.find((item) => item.object_a === selectedPair?.aId && item.object_b === selectedPair?.bId);
        setHighlighted(primary || null);
        setSelectedNorad(selectedPair?.aId ?? 10001);
      })
      .catch((err) => { if (!cancelled && err.name !== 'AbortError') setError(err.message || 'Unable to load traffic data.'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; controller.abort(); };
  }, [eventId, eventVersion, apiKey, refresh, selectedPair?.aId, selectedPair?.bId]);

  useEffect(() => {
    if (!playing || !report?.samples_utc?.length) return undefined;
    const timer = setInterval(() => setCursor((current) => (current + 1) % report.samples_utc.length), 200);
    return () => clearInterval(timer);
  }, [playing, report]);

  const objects = useMemo(() => visibleTraffic(report?.objects, group), [report, group]);
  const summary = trafficSummary(report);
  const events = report?.encounters || [];
  const shownEvents = events.filter((item) => item.screening_flagged).slice(0, 6);
  const time = report?.samples_utc?.[cursor];
  const selectedObject = report?.objects?.find((item) => item.norad_id === selectedNorad) || null;
  const selectedGroup = selectedObject && trafficGroup(selectedObject);
  const coordinationSelected = selectedObject && [selectedPair?.aId, selectedPair?.bId].includes(selectedObject.norad_id);

  return <section className="panel traffic-panel" aria-label="Multi-object space traffic overview">
    <div className="panel-heading">
      <div>
        <span className="eyebrow eyebrow-small">MULTI-OBJECT TRAFFIC SCREENING</span>
        <h2>Space traffic overview</h2>
        <p>Ten simulated objects. The selected event coordinates {selectedPair?.aCode || 'A'} and {selectedPair?.bCode || 'B'}.</p>
      </div>
      <button type="button" className="refresh-analysis" onClick={() => setRefresh((v) => v + 1)}><RefreshCw size={14}/> Reload traffic</button>
    </div>

    <div className="traffic-metrics">
      <div><span>TRACKED OBJECTS</span><strong>{summary?.objects ?? '—'}</strong></div>
      <div><span>PAIRS SCREENED</span><strong>{summary?.pairs ?? '—'}</strong></div>
      <div><span>FLAGGED FOR REVIEW</span><strong>{summary?.flagged ?? '—'}</strong></div>
      <div><span>GEOMETRIC DEMO LIMIT</span><strong>{report?.screening_threshold_m ?? '—'} m</strong></div>
    </div>

    <div className="traffic-filters" role="group" aria-label="Filter space objects">
      {GROUP_OPTIONS.map(([value, label]) => <button key={value} type="button" aria-pressed={group === value} className={group === value ? 'chosen' : ''} onClick={() => setGroup(value)}>{label}</button>)}
      <span className="traffic-filter-note">{objects.length} visible</span>
    </div>

    <div className="traffic-columns">
      <div>
        <div className="traffic-canvas">
          {report && !error && objects.length > 0
            ? (graphicsStatus === 'available'
                ? <TrafficGraphicsBoundary onFailure={() => setGraphicsStatus('unavailable')}>
                    <TrafficScene objects={objects} cursor={cursor} highlighted={highlighted} selectedNorad={selectedNorad}/>
                  </TrafficGraphicsBoundary>
                : <TrafficGraphicsFallback pending={graphicsStatus === 'checking'} />)
            : <div className="traffic-placeholder"><Globe2 size={29}/><strong>{loading ? 'Calculating 45 pair encounters…' : 'Traffic view unavailable'}</strong><span>{error || 'Check FastAPI and your operator session.'}</span></div>}
          {selectedObject && <div className="traffic-selected-hud" aria-live="polite">
            Selected: {selectedObject.code} · NORAD {selectedObject.norad_id}
          </div>}
          <span className="traffic-canvas-caption">DRAG: ORBIT CAMERA · WHEEL: ZOOM · GCRS SYNTHETIC TRAJECTORIES</span>
        </div>
        <div className="traffic-timeline">
          <button type="button" disabled={!report} onClick={() => setPlaying((v) => !v)}>{playing ? <Pause size={14}/> : <Play size={14}/>} {playing ? 'Pause' : 'Play'}</button>
          <div><div className="traffic-time"><Clock3 size={13}/>{trafficLocalTime(time)}<span>{report ? `${cursor + 1}/${report.samples_utc.length}` : '—'}</span></div>
            <input type="range" min="0" max={Math.max(0, (report?.samples_utc?.length || 1) - 1)} disabled={!report} value={cursor} onChange={(event) => { setPlaying(false); setCursor(Number(event.target.value)); }} aria-label="Traffic timeline" /></div>
        </div>
        <div className="traffic-legend">
          {GROUP_OPTIONS.slice(1).map(([value, label]) => <span key={value}><i style={{ background: COLORS[value] }}/>{label}</span>)}
          <span>Markers enlarged for visibility</span>
        </div>
      </div>
      <div className="traffic-side">
        <h3><Satellite size={16}/> Object catalogue</h3>
        <div className="traffic-object-list">
          {objects.map((item) => <button
            key={item.norad_id} type="button" aria-pressed={selectedNorad === item.norad_id}
            className={`traffic-object-entry ${selectedNorad === item.norad_id ? 'chosen' : ''}`}
            onClick={() => { setSelectedNorad(item.norad_id); setPlaying(false); }}
          >
            <span className="traffic-object-dot" style={{ background: COLORS[trafficGroup(item)] || '#c4cbd4' }}/>
            <strong>{item.code}</strong><span>{item.name}</span>
            <small>{item.maneuver_control_enabled ? 'Selected for coordination' : (trafficGroup(item) === 'debris' ? 'Unowned debris' : 'Available in another pair event')}</small>
          </button>)}
        </div>
        {selectedObject && <div className="traffic-object-detail" aria-live="polite">
          <strong><Crosshair size={14}/> Selected: {selectedObject.code}</strong>
          <span>{selectedObject.name}</span>
          <span>NORAD {selectedObject.norad_id} · {selectedGroup === 'debris' ? 'Unowned debris' : selectedGroup === 'operator_a' ? 'Owned by Operator A' : 'Owned by Operator B'}</span>
          <small>{objectPermission(selectedObject.norad_id, selectedPair)}</small>
          {coordinationSelected && selectedObject.maneuver_control_enabled && <button type="button" className="traffic-open-pair" onClick={onOpenCoordination}>Open {selectedPair?.aCode}/{selectedPair?.bCode} maneuver planner</button>}
        </div>}
        <h3><ShieldAlert size={16}/> Flagged close approaches</h3>
        {shownEvents.length === 0 ? <p className="traffic-muted">No pairs cross the demo screening threshold.</p> :
          shownEvents.map((event) => <button type="button" key={`${event.object_a}-${event.object_b}`} className={`traffic-event ${highlighted?.label === event.label ? 'chosen' : ''}`} onClick={() => { setHighlighted(event); setGroup('all'); setSelectedNorad(event.object_a); const index = report.samples_utc.reduce((best, current, i) => Math.abs(new Date(current) - new Date(event.tca_utc)) < Math.abs(new Date(report.samples_utc[best]) - new Date(event.tca_utc)) ? i : best, 0); setCursor(index); setPlaying(false); }}>
            <span>{event.label}{event.object_a === selectedPair?.aId && event.object_b === selectedPair?.bId ? ' · Selected event pair' : ''}</span>
            <strong>{event.miss_distance_m.toFixed(1)} m</strong>
            <small>Estimated TCA: {trafficLocalTime(event.tca_utc)}</small>
          </button>)}
        <p className="traffic-muted">Selecting an object highlights its orbit. The event's chosen A/B satellites have owner-authorized maneuver controls. Other operator satellites require their own selected-pair event. Debris is monitoring-only.</p>
      </div>
    </div>
    <div className="traffic-notice"><AlertTriangle size={15}/><span>Research demo only. All objects are synthetic. Screening distances are not collision probabilities. Objects move on different orbital planes; the 3D markers are not to physical scale.</span></div>
  </section>;
}
