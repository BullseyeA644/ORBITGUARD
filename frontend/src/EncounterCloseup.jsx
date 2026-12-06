import { useMemo, useRef } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import { Line, OrbitControls } from '@react-three/drei';
import { Crosshair, Ruler, Info } from 'lucide-react';
import { Vector3 } from 'three';
import { relativeEncounterSamples, relativeToScene } from './encounterMath';

const A_COLOR = '#59e2d4';
const B_COLOR = '#ffbb78';
const TRACE_COLOR = '#d6adff';

function CloseupMarkers({ pointB, trace, tcaPoint, aLabel, bLabel }) {
  const world = useMemo(() => new Vector3(), []);
  const ndc = useMemo(() => new Vector3(), []);
  useFrame(({ camera, size }) => {
    for (const [point, label] of [[[0, 0, 0], aLabel.current], [pointB, bLabel.current]]) {
      if (!label) continue;
      world.fromArray(point);
      ndc.copy(world).project(camera);
      const visible = ndc.z >= -1 && ndc.z <= 1 && Math.abs(ndc.x) < 0.96 && Math.abs(ndc.y) < 0.93;
      label.style.display = visible ? 'inline-flex' : 'none';
      label.style.left = `${(ndc.x * 0.5 + 0.5) * size.width}px`;
      label.style.top = `${(0.5 - ndc.y * 0.5) * size.height}px`;
    }
  });
  return <>
    <gridHelper args={[2.5, 12, '#2c5364', '#142e3b']} position={[0, -1.06, 0]} />
    <Line points={[[-1.16, 0, 0], [1.16, 0, 0]]} color="#4d9b9d" transparent opacity={0.44} lineWidth={1.2} />
    <Line points={[[0, -1.16, 0], [0, 1.16, 0]]} color="#91a5d9" transparent opacity={0.48} lineWidth={1.2} />
    <Line points={[[0, 0, -1.16], [0, 0, 1.16]]} color="#d1b18c" transparent opacity={0.38} lineWidth={1.2} />
    <Line points={trace} color={TRACE_COLOR} transparent opacity={0.83} lineWidth={2.5} />
    <Line points={[[0,0,0], pointB]} color="#f0eadf" transparent opacity={0.8} lineWidth={1.3} dashed dashSize={0.05} gapSize={0.032} />
    <mesh position={tcaPoint}>
      <sphereGeometry args={[0.035, 16, 12]} />
      <meshBasicMaterial color={TRACE_COLOR} transparent opacity={0.9} />
    </mesh>
    <mesh position={[0,0,0]}>
      <sphereGeometry args={[0.069, 22, 16]} />
      <meshStandardMaterial color={A_COLOR} emissive={A_COLOR} emissiveIntensity={0.8}/>
    </mesh>
    <mesh position={pointB}>
      <sphereGeometry args={[0.069, 22, 16]} />
      <meshStandardMaterial color={B_COLOR} emissive={B_COLOR} emissiveIntensity={0.9}/>
    </mesh>
  </>;
}

function CloseupScene({ pointB, trace, tcaPoint, aLabel, bLabel }) {
  return <Canvas camera={{ position: [2.65, 1.75, 2.6], fov: 44, near: 0.02, far: 40 }} dpr={[1, 1.65]} gl={{ antialias: true }}>
    <color attach="background" args={['#061622']}/>
    <ambientLight intensity={1.5}/>
    <directionalLight position={[4, 6, 5]} intensity={2}/>
    <CloseupMarkers pointB={pointB} trace={trace} tcaPoint={tcaPoint} aLabel={aLabel} bLabel={bLabel}/>
    <OrbitControls enableRotate enablePan enableZoom enableDamping dampingFactor={0.08} minDistance={0.75} maxDistance={12} />
  </Canvas>;
}

function formatMetres(value) { return Number.isFinite(value) ? `${value.toFixed(3)} m` : '—'; }

export default function EncounterCloseup({ samples, cursor, nearTca, closest, caseId, aCode = 'A', bCode = 'B' }) {
  const aLabel = useRef(null);
  const bLabel = useRef(null);
  const calc = useMemo(() => {
    if (!samples?.length || samples.length < 2) return null;
    try {
      const index = nearTca === null || nearTca === undefined ? Math.floor(samples.length / 2) : Math.min(Math.max(nearTca, 0), samples.length - 1);
      // Build one fixed orbital reference frame near TCA. Positions are GCRS, in km.
      return { ...relativeEncounterSamples(samples, index), tcaIndex: index };
    } catch (err) {
      return { error: err.message || 'Unable to compute close-up geometry.' };
    }
  }, [samples, nearTca]);
  if (!calc) return null;
  if (calc.error) return <div className="encounter-error">Close-up unavailable: {calc.error}</div>;

  const actualIndex = Math.min(Math.max(cursor || 0, 0), calc.rows.length - 1);
  const current = calc.rows[actualIndex];
  const tcaSample = calc.rows[calc.tcaIndex];
  const trace = calc.rows.map((row) => relativeToScene(row, calc.maximumM));
  const pointB = trace[actualIndex];
  const tcaPoint = trace[calc.tcaIndex];
  const reportedTcaM = closest?.miss_distance_km == null ? null : closest.miss_distance_km * 1000;

  return <section className="encounter-closeup" aria-label="True-metre relative satellite encounter">
    <div className="encounter-header">
      <div>
        <span className="encounter-eyebrow"><Crosshair size={14}/> RELATIVE ENCOUNTER · TRUE GEOMETRY</span>
        <h3>Close-up: {aCode} versus {bCode}</h3>
        <p>Satellite {aCode} stays at the origin. Satellite {bCode} moves relative to {aCode}. The frame is fixed near predicted TCA.</p>
      </div>
      <span className="encounter-chip"><Ruler size={13}/> Metres</span>
    </div>
    <div className="encounter-stage" key={caseId}>
      <CloseupScene pointB={pointB} trace={trace} tcaPoint={tcaPoint} aLabel={aLabel} bLabel={bLabel}/>
      <div className="encounter-stage-labels" aria-hidden="true">
        <span className="encounter-plot-label encounter-plot-label-a" ref={aLabel}>{aCode}</span>
        <span className="encounter-plot-label encounter-plot-label-b" ref={bLabel}>{bCode}</span>
      </div>
      <div className="encounter-stage-legend">
        <span><i className="encounter-swatch-a"/> {aCode} · origin</span>
        <span><i className="encounter-swatch-b"/> {bCode} · relative position</span>
        <span><i className="encounter-swatch-track"/> {bCode}'s relative path</span>
      </div>
      <div className="encounter-stage-help">LEFT-DRAG: ORBIT · RIGHT-DRAG: PAN · WHEEL: ZOOM</div>
    </div>
    <div className="encounter-metrics">
      <div><span>NOW: TRUE SEPARATION</span><strong>{formatMetres(current.separationM)}</strong></div>
      <div><span>RADIAL (R)</span><strong>{formatMetres(current.radial)}</strong></div>
      <div><span>ALONG-TRACK (T)</span><strong>{formatMetres(current.alongTrack)}</strong></div>
      <div><span>CROSS-TRACK (N)</span><strong>{formatMetres(current.crossTrack)}</strong></div>
    </div>
    <div className="encounter-meta">
      <span><strong>Predicted TCA separation:</strong> {reportedTcaM === null ? 'Unavailable' : formatMetres(reportedTcaM)}</span>
      <span><strong>Nearest sampled time:</strong> {new Date(tcaSample.utc).toLocaleTimeString()} ({formatMetres(tcaSample.separationM)})</span>
      {closest?.tca_at_window_boundary && <span className="encounter-boundary">TCA at analysis boundary: further review needed.</span>}
    </div>
    <div className="encounter-explain"><Info size={14}/><span>Uses the same timeline as the Earth viewer. Geometry preserves real metre ratios, with one uniform auto-fit scale per scenario. Axes: X along-track, Y cross-track, Z radial. Satellite marker sizes and the visual path thickness are exaggerated. The purple point is the sample nearest predicted TCA, not the exact interpolated TCA.</span></div>
  </section>;
}
