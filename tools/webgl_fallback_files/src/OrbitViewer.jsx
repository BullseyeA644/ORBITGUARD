import { Component, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Line, OrbitControls, Stars, useTexture } from '@react-three/drei';
import { Clock3, Globe2, Pause, Play, Satellite, ZoomIn, RefreshCw, AlertTriangle } from 'lucide-react';
import { getJson } from './api';
import { Ray, Sphere, Vector3 } from 'three';
import EncounterCloseup from './EncounterCloseup';
import PresentationApproach from './PresentationApproach.jsx';
import { isPresentationScenario } from './presentationApproach';
import { detectWebGL2 } from './webglSupport.mjs';
import { GLOBE_RADIUS, gcrsToScene, displayPosition, positionDifferenceM, nearestSampleIndex } from './orbitViewerMath';


const A_COLOR = '#59e2d4';
const B_COLOR = '#ffbb78';
const SIDEREAL_SECONDS = 86164.0905;

// Limit 3D failures to the orbit viewer. A WebGL error must not hide the
// operator dashboard, shared intents, research tools or numerical results.
class ViewerGraphicsBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { failed: false };
  }

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error) {
    console.warn('OrbitGuard 3D graphics unavailable; switching to numeric fallback:', error);
    this.props.onGraphicsFailure();
  }

  render() {
    if (this.state.failed) return <div className="viewer-loading" role="status">3D graphics failed. Trajectory numbers and the dashboard remain available.</div>;
    return this.props.children;
  }
}


function Earth({ seconds = 0 }) {
  const texture = useTexture('/earth-orbitguard.jpg');
  return (
    <group rotation={[0, (seconds / SIDEREAL_SECONDS) * Math.PI * 2, 0]}>
      <mesh>
        <sphereGeometry args={[GLOBE_RADIUS, 64, 48]} />
        <meshStandardMaterial map={texture} roughness={0.92} metalness={0.02} />
      </mesh>
      <mesh>
        <sphereGeometry args={[GLOBE_RADIUS * 1.015, 48, 32]} />
        <meshBasicMaterial color="#5cb2ff" transparent opacity={0.07} depthWrite={false} />
      </mesh>
    </group>
  );
}

function SatellitePoint({ position, color }) {
  return (
    <group position={position}>
      <mesh>
        <sphereGeometry args={[0.075, 20, 12]} />
        <meshStandardMaterial color={color} emissive={color} emissiveIntensity={1.25} />
      </mesh>
      <mesh>
        <sphereGeometry args={[0.115, 16, 12]} />
        <meshBasicMaterial color={color} transparent opacity={0.13} depthWrite={false} />
      </mesh>
    </group>
  );
}

// Draw labels in a screen-space overlay outside WebGL. In contrast to drei Html,
// their stacking order never depends on satellite distance or the 3D depth buffer.
function ProjectSatelliteLabels({ pointA, pointB, labelARef, labelBRef }) {
  const world = useMemo(() => new Vector3(), []);
  const ndc = useMemo(() => new Vector3(), []);
  const direction = useMemo(() => new Vector3(), []);
  const hitPoint = useMemo(() => new Vector3(), []);
  const ray = useMemo(() => new Ray(), []);
  const earth = useMemo(() => new Sphere(new Vector3(0, 0, 0), GLOBE_RADIUS * 0.95), []);

  useFrame(({ camera, size }) => {
    for (const [point, element] of [[pointA, labelARef.current], [pointB, labelBRef.current]]) {
      if (!element || !point) continue;
      world.fromArray(point);
      ndc.copy(world).project(camera);
      // Keep labels hidden when offscreen or fully behind Earth. Allow a margin near the horizon for oversized marker spheres.
      const withinFrame = ndc.z >= -1 && ndc.z <= 1 && Math.abs(ndc.x) < 0.96 && Math.abs(ndc.y) < 0.92;
      direction.copy(world).sub(camera.position);
      const distanceToMarker = direction.length();
      direction.normalize();
      ray.set(camera.position, direction);
      const earthHit = ray.intersectSphere(earth, hitPoint);
      const behindEarth = earthHit !== null && camera.position.distanceTo(hitPoint) + 0.06 < distanceToMarker;
      element.style.display = withinFrame && !behindEarth ? 'inline-flex' : 'none';
      element.style.left = `${(ndc.x * 0.5 + 0.5) * size.width}px`;
      element.style.top = `${(0.5 - ndc.y * 0.5) * size.height}px`;
    }
  });
  return null;
}

function CameraController({ request, pointA, pointB }) {
  const controlsRef = useRef(null);
  const { camera } = useThree();

  useEffect(() => {
    const controls = controlsRef.current;
    if (!controls || !pointA || !pointB) return;
    const mid = new Vector3().fromArray(pointA).add(new Vector3().fromArray(pointB)).multiplyScalar(0.5);
    if (request.mode === 'top') {
      controls.target.set(0, 0, 0);
      camera.position.set(0.01, 10, 0);
    } else if (request.mode === 'side') {
      controls.target.set(0, 0, 0);
      camera.position.set(10, 0.7, 0);
    } else if (request.mode === 'focus') {
      controls.target.copy(mid);
      // Look at the real pair midpoint, with the camera outside Earth.
      const outward = mid.clone().normalize().multiplyScalar(1.6);
      camera.position.copy(mid).add(outward).add(new Vector3(0.35, 0.4, 0.35));
    } else {
      controls.target.set(0, 0, 0);
      camera.position.set(6.2, 4.2, 6.5);
    }
    camera.lookAt(controls.target);
    controls.update();
  }, [request.id, camera]);

  return (
    <OrbitControls
      ref={controlsRef}
      enableRotate
      enablePan
      enableZoom
      minDistance={0.7}
      maxDistance={30}
      enableDamping
      dampingFactor={0.07}
    />
  );
}

function OrbitalScene({ samples, cursor, magnify, baselineOnly, labelARef, labelBRef, cameraRequest }) {
  const current = samples[cursor];
  const pointsA = useMemo(() => samples.map((s) => displayPosition(s.a_km, s.baseline_a_km, magnify)), [samples, magnify]);
  const pointsB = useMemo(() => samples.map((s) => displayPosition(s.b_km, s.baseline_b_km, magnify)), [samples, magnify]);
  const baseA = useMemo(() => samples.map((s) => gcrsToScene(s.baseline_a_km)), [samples]);
  const baseB = useMemo(() => samples.map((s) => gcrsToScene(s.baseline_b_km)), [samples]);
  const elapsedSeconds = (new Date(current.utc).getTime() - new Date(samples[0].utc).getTime()) / 1000;
  return (
    <Canvas camera={{ position: [6.2, 4.2, 6.5], fov: 44, near: 0.02, far: 90 }} dpr={[1, 1.65]} gl={{ antialias: true, alpha: false }}>
      <color attach="background" args={['#050e18']} />
      <ambientLight intensity={0.9} />
      <directionalLight position={[7, 4, 6]} intensity={2.6} color="#d8e9ff" />
      <pointLight position={[-8, -2, -7]} intensity={0.35} color="#3aa3b7" />
      <Stars radius={35} depth={17} count={600} factor={2.1} fade saturation={0} />
      <Suspense fallback={null}><Earth seconds={elapsedSeconds} /></Suspense>
      {(!baselineOnly && magnify) && <>
        <Line points={baseA} color={A_COLOR} transparent opacity={0.2} lineWidth={1} dashed dashSize={0.08} gapSize={0.065} />
        <Line points={baseB} color={B_COLOR} transparent opacity={0.2} lineWidth={1} dashed dashSize={0.08} gapSize={0.065} />
      </>}
      <Line points={pointsA} color={A_COLOR} lineWidth={2.8} transparent opacity={0.98} />
      <Line points={pointsB} color={B_COLOR} lineWidth={2.6} transparent opacity={0.92} />
      <SatellitePoint position={pointsA[cursor]} color={A_COLOR} />
      <SatellitePoint position={pointsB[cursor]} color={B_COLOR} />
      <ProjectSatelliteLabels
        pointA={pointsA[cursor]}
        pointB={pointsB[cursor]}
        labelARef={labelARef}
        labelBRef={labelBRef}
      />
      <CameraController request={cameraRequest} pointA={pointsA[cursor]} pointB={pointsB[cursor]} />
    </Canvas>
  );
}

function localTime(utc) {
  if (!utc) return '—';
  return new Date(utc).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export default function OrbitViewer({ eventId, operatorId, apiKey, analysis, pair }) {
  const aCode = pair?.aCode || 'A';
  const bCode = pair?.bCode || 'B';
  const aId = pair?.aId;
  const bId = pair?.bId;
  const options = [
    { id: 'neither', name: 'No maneuvers' },
    { id: 'operator_a_only', name: `${aCode} only (Operator A)` },
    { id: 'operator_b_only', name: `${bCode} only (Operator B)` },
    { id: 'both', name: `Both ${aCode} and ${bCode}` },
  ];
  const [caseId, setCaseId] = useState('neither');
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [playbackSpeed, setPlaybackSpeed] = useState(1);
  const [magnify, setMagnify] = useState(false);
  const [refetch, setRefetch] = useState(0);
  const labelARef = useRef(null);
  const labelBRef = useRef(null);
  const [cameraRequest, setCameraRequest] = useState({ mode: 'orbit', id: 0 });
  // Check before mounting react-three-fiber Canvas; otherwise browsers with
  // disabled WebGL throw inside CanvasImpl and crash the entire dashboard.
  const [graphicsStatus, setGraphicsStatus] = useState('checking');
  useEffect(() => {
    setGraphicsStatus(detectWebGL2() ? 'available' : 'unavailable');
  }, []);
  const graphicsAvailable = graphicsStatus === 'available';

  const setCameraView = (mode) => setCameraRequest((old) => ({ mode, id: old.id + 1 }));
  const version = analysis?.event_version;
  const selectedCase = analysis?.cases?.find((entry) => entry.case === caseId);

  useEffect(() => {
    if (selectedCase && !selectedCase.available) setCaseId('neither');
  }, [selectedCase?.available, caseId]);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setCursor(0);
    setPlaying(false);
    setData(null);
    setError('');
    if (!apiKey || version === undefined || selectedCase?.available === false) return () => controller.abort();
    setLoading(true);
    getJson(`/events/${eventId}/trajectory?case=${caseId}&samples=72`, apiKey, controller.signal)
      .then((response) => {
        if (cancelled) return;
        if (response.event_version !== version || response.event_id !== eventId || response.case !== caseId) {
          throw new Error('Event changed while loading the trajectory. The viewer will retry after the next refresh.');
        }
        if (!Array.isArray(response.samples) || response.samples.length < 2) {
          throw new Error('The API returned no valid trajectory samples.');
        }
        setData(response);
      })
      .catch((err) => { if (!cancelled && err.name !== 'AbortError') setError(err.message || 'Trajectory unavailable.'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; controller.abort(); };
  }, [eventId, operatorId, apiKey, version, caseId, selectedCase?.available, refetch]);

  const sampleCount = data?.samples?.length || 0;
  // Playback depends on the stable sample count, not the polling parent render.
  // The presentation stage and both 3D views share this exact cursor.
  useEffect(() => {
    if (!playing || sampleCount < 2) return undefined;
    const timer = setInterval(() => {
      setCursor((previous) => (previous + 1) % sampleCount);
    }, Math.round(210 / playbackSpeed));
    return () => clearInterval(timer);
  }, [playing, sampleCount, playbackSpeed]);

  const samples = data?.samples || [];
  const actualIndex = Math.max(0, Math.min(cursor, samples.length - 1));
  const current = samples[actualIndex];
  const closest = selectedCase?.closest_approach;
  const nearTca = nearestSampleIndex(samples, closest?.tca_utc);
  const devA = current ? positionDifferenceM(current.a_km, current.baseline_a_km) : null;
  const devB = current ? positionDifferenceM(current.b_km, current.baseline_b_km) : null;
  const caseIsBaseline = caseId === 'neither';
  const presetScenario = data?.scenario?.scenario_type || analysis?.scenario?.scenario_type;
  const hasPresentationStage = isPresentationScenario(presetScenario);
  const togglePlayback = () => {
    if (playing) { setPlaying(false); return; }
    if (actualIndex >= samples.length - 1) setCursor(0);
    setPlaying(true);
  };
  const restartPlayback = () => { setPlaying(false); setCursor(0); };
  const jumpToTca = () => { setPlaying(false); if (nearTca !== null) setCursor(nearTca); };
  const changeCursor = (index) => { setPlaying(false); setCursor(index); };

  return (
    <section className="panel orbital-viewer-panel" aria-label="Interactive three-dimensional satellite orbits">
      <div className="panel-heading orbital-viewer-heading">
        <div>
          <span className="eyebrow eyebrow-small"><Globe2 size={14} /> 3D ORBITAL VISUALIZATION</span>
          <h2>Earth & satellite trajectories</h2>
          <p>Actual sampled positions from the synthetic GCRS two-body model, with shared intent scenarios.</p>
        </div>
        <div className="viewer-header-actions">
          <span className="viewer-version">{eventId} · v{version ?? '—'}</span>
          <button type="button" className="viewer-refresh" title="Reload the selected trajectory" onClick={() => setRefetch((n) => n + 1)}><RefreshCw size={14}/> Reload 3D</button>
        </div>
      </div>
      <div className="viewer-topbar">
        <label className="viewer-select-label" htmlFor="orbit-case">SCENARIO</label>
        <select id="orbit-case" className="viewer-select" value={caseId} onChange={(event) => setCaseId(event.target.value)}>
          {options.map((option) => {
            const scenario = analysis?.cases?.find((entry) => entry.case === option.id);
            return <option key={option.id} value={option.id} disabled={scenario?.available === false}>{option.name}{scenario?.available === false ? ' (unavailable)' : ''}</option>;
          })}
        </select>
        <label className="viewer-checkbox"><input type="checkbox" checked={magnify} onChange={(event) => setMagnify(event.target.checked)} /> Magnify deviations ×20,000</label>
        <div className="viewer-legend"><span><i className="viewer-a"/> {aCode} · NORAD {aId}</span><span><i className="viewer-b"/> {bCode} · NORAD {bId}</span></div>
      </div>
      {data && hasPresentationStage && !error && <PresentationApproach
        scenarioTitle={data.scenario?.title || analysis?.scenario?.title}
        aCode={aCode} bCode={bCode} samples={samples} cursor={actualIndex}
        closest={closest} nearTca={nearTca} playing={playing}
        onPlayPause={togglePlayback} onRestart={restartPlayback}
        onJumpTca={jumpToTca} onCursorChange={changeCursor}
      />}
      <div className="viewer-scene-wrap">
        {data && !error ? (graphicsAvailable ? (
          <ViewerGraphicsBoundary onGraphicsFailure={() => setGraphicsStatus('unavailable')}>
            <OrbitalScene samples={samples} cursor={actualIndex} magnify={magnify} baselineOnly={caseIsBaseline} labelARef={labelARef} labelBRef={labelBRef} cameraRequest={cameraRequest} />
            <div className="viewer-projected-labels" aria-hidden="true">
              <span ref={labelARef} className="viewer-projected-label viewer-projected-label-a">{aCode}</span>
              <span ref={labelBRef} className="viewer-projected-label viewer-projected-label-b">{bCode}</span>
            </div>
          </ViewerGraphicsBoundary>
        ) : (
          <div className="viewer-loading" role="status">
            <Globe2 size={34} />
            <strong>{graphicsStatus === 'checking' ? 'Checking 3D graphics support…' : '3D viewer unavailable: WebGL disabled'}</strong>
            <span>OrbitGuard still provides trajectory samples, the time slider, separation values, and maneuver analysis. To restore 3D, enable graphics acceleration in your browser and relaunch it.</span>
          </div>
        )) : <div className="viewer-loading"><Globe2 size={34}/><strong>{loading ? 'Loading propagated trajectories…' : '3D orbital data unavailable'}</strong><span>{error || 'Connect to your operator session and check the trajectory endpoint.'}</span>{error && <button type="button" onClick={() => setRefetch((n) => n+1)}>Try again</button>}</div>}
        {graphicsAvailable && <div className="viewer-scene-hud"><span>LEFT-DRAG: ORBIT VIEW · RIGHT-DRAG: PAN · WHEEL: ZOOM</span><span>GCRS · KM · TWO-BODY</span></div>}
        {data && !error && graphicsAvailable && <div className="viewer-camera-presets" aria-label="Camera viewpoints">
          <span>CAMERA</span>
          <button type="button" onClick={() => setCameraView('orbit')}>Orbit</button>
          <button type="button" onClick={() => setCameraView('top')}>Top</button>
          <button type="button" onClick={() => setCameraView('side')}>Side</button>
          <button type="button" onClick={() => setCameraView('focus')}>Focus Pair</button>
        </div>}
        {magnify && graphicsAvailable && <div className="viewer-magnify-banner"><AlertTriangle size={14} /> DISPLAY DISTORTED ×20,000. REAL DISTANCES SHOWN BELOW.</div>}
      </div>
      <div className="viewer-controls">
        <button type="button" className="viewer-play" disabled={!samples.length} onClick={togglePlayback} aria-label={playing ? 'Pause timeline' : 'Play timeline'}>{playing ? <Pause size={16} /> : <Play size={16} />}{playing ? 'Pause' : 'Play'}</button>
        <div className="viewer-timeline-wrap"><div className="viewer-time-head"><span><Clock3 size={13}/> {current ? localTime(current.utc) : 'Awaiting trajectory'}</span><span>{samples.length ? `${actualIndex+1} / ${samples.length}` : '—'}</span></div><input className="viewer-timeline" type="range" min="0" max={Math.max(0, samples.length - 1)} value={actualIndex} disabled={!samples.length} onChange={(event) => changeCursor(Number(event.target.value))} aria-label="Trajectory sample timeline" /></div>
        {hasPresentationStage && <label className="viewer-speed">Speed <select aria-label="Playback speed" value={playbackSpeed} onChange={(event) => setPlaybackSpeed(Number(event.target.value))}><option value={0.5}>0.5×</option><option value={1}>1×</option><option value={2}>2×</option></select></label>}
        <button type="button" className="viewer-tca-jump" disabled={nearTca === null} onClick={jumpToTca}><ZoomIn size={14}/> Near TCA</button>
      </div>
      <div className="viewer-facts">
        <div><span>CURRENT PAIR SEPARATION</span><strong>{current ? `${current.separation_m.toFixed(2)} m` : '—'}</strong></div>
        <div><span>{aCode} VS NO-BURN</span><strong>{devA === null ? '—' : `${devA.toFixed(2)} m`}</strong></div>
        <div><span>{bCode} VS NO-BURN</span><strong>{devB === null ? '—' : `${devB.toFixed(2)} m`}</strong></div>
        <div><span>WINDOW</span><strong>{data ? `${Math.round((new Date(data.end_utc) - new Date(data.start_utc))/60000)} min` : '—'}</strong></div>
      </div>
      {data && !error && graphicsAvailable && <ViewerGraphicsBoundary onGraphicsFailure={() => setGraphicsStatus('unavailable')}><EncounterCloseup aCode={aCode} bCode={bCode} samples={samples} cursor={actualIndex} nearTca={nearTca} closest={closest} caseId={caseId} /></ViewerGraphicsBoundary>}
      <div className="viewer-footnote"><Satellite size={16}/><span>The demo satellites are metres apart, so physical separation is invisible from Earth scale. Marker sizes and Earth texture orientation are illustrative. {magnify ? 'The toggle exaggerates trajectory deviations for display only.' : 'All plotted coordinates use their true model scale.'} The model is synthetic and does not establish collision probability.</span></div>
    </section>
  );
}
