import { useMemo } from 'react';
import { Pause, Play, RotateCcw, Crosshair, Clock3 } from 'lucide-react';
import { buildPresentationTrack, displaySeparation } from './presentationApproach';

function readableTime(utc) {
  if (!utc) return '—';
  return new Date(utc).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export default function PresentationApproach({
  scenarioTitle, aCode, bCode, samples, cursor, closest,
  nearTca, playing, onPlayPause, onRestart, onJumpTca,
  onCursorChange,
}) {
  const geometry = useMemo(() => {
    try { return buildPresentationTrack(samples, nearTca); }
    catch { return null; }
  }, [samples, nearTca]);
  if (!geometry?.plot?.length) return null;
  const index = Math.min(Math.max(0, cursor), geometry.plot.length - 1);
  const current = geometry.plot[index];
  const tcaPoint = geometry.plot[geometry.nearestSampleIndex];
  const fullTca = closest?.miss_distance_km == null ? null : closest.miss_distance_km * 1000;
  const distance = samples[index]?.separation_m ?? current.separationM;
  const near = fullTca !== null && distance < Math.max(500, 8 * fullTca);
  const progress = geometry.plot.length < 2 ? 0 : (100 * index / (geometry.plot.length - 1));
  const line = `M300 130 L${current.x.toFixed(2)} ${current.y.toFixed(2)}`;

  return (
    <section className="presentation-approach" aria-label="Animated close approach presentation">
      <div className="presentation-approach-heading">
        <div>
          <div className="presentation-approach-eyebrow"><Crosshair size={14}/> LIVE RELATIVE APPROACH</div>
          <h3>{scenarioTitle || 'Synthetic orbital approach'}</h3>
          <p>{aCode} stays at the centre. Watch {bCode} move relative to {aCode}. The distance updates as the simulation plays.</p>
        </div>
        <div className="presentation-approach-status" data-playing={playing ? 'true' : 'false'}>
          <span className="presentation-approach-indicator" />
          {playing ? 'Playing' : 'Paused'}
        </div>
      </div>
      <div className="presentation-approach-body">
        <div className="presentation-relative-chart">
          <svg viewBox="0 0 600 260" role="img" aria-label={`${aCode} at centre, ${bCode} relative position, ${displaySeparation(distance)} apart`}>
            <defs>
              <radialGradient id="presentation-stage-glow"><stop stopColor="#103d48" stopOpacity="0.45"/><stop offset="1" stopColor="#081a24" stopOpacity="0"/></radialGradient>
            </defs>
            <rect width="600" height="260" fill="#081722"/>
            <circle cx="300" cy="130" r="116" fill="url(#presentation-stage-glow)"/>
            <circle cx="300" cy="130" r="94" stroke="#2a4957" fill="none" strokeDasharray="4 7"/>
            <circle cx="300" cy="130" r="47" stroke="#244453" fill="none" strokeDasharray="4 6"/>
            <path d="M15 130H585 M300 10V250" stroke="#1c3645" strokeWidth="1" strokeDasharray="3 6"/>
            <path d={geometry.path} fill="none" stroke="#e7b473" strokeWidth="2.8" opacity="0.67"/>
            <path d={line} fill="none" stroke="#e8f1f4" strokeWidth="1.5" strokeDasharray="5 5" opacity="0.7"/>
            <circle cx={tcaPoint.x} cy={tcaPoint.y} r="13" stroke="#b5a0ec" fill="none" strokeWidth="1.8" strokeDasharray="3 3"/>
            <circle cx="300" cy="130" r="13" fill="#59e2d4" opacity="0.2" />
            <circle cx="300" cy="130" r="7" fill="#59e2d4" stroke="#e6ffff" strokeWidth="1.3"/>
            <circle cx={current.x} cy={current.y} r="16" fill="#ffbb78" opacity="0.18" />
            <circle cx={current.x} cy={current.y} r="8" fill="#ffbb78" stroke="#fff0df" strokeWidth="1.5"/>
            <text x="280" y="110" textAnchor="end" fill="#59e2d4" fontSize="14" fontWeight="700">{aCode}</text>
            <text x={Math.min(552, current.x + 17)} y={Math.max(24, current.y - 15)} fill="#ffbb78" fontSize="14" fontWeight="700">{bCode}</text>
            <text x="22" y="27" fill="#88a8b6" fontSize="12">Fixed local orbital frame</text>
            <text x="22" y="245" fill="#88a8b6" fontSize="11">Uniform geometry scale · markers enlarged</text>
          </svg>
        </div>
        <div className="presentation-approach-numbers">
          <span className="presentation-number-caption">CURRENT 3D SEPARATION</span>
          <strong className="presentation-live-distance" aria-live="off">{displaySeparation(distance)}</strong>
          <span className="presentation-current-state">{near ? 'Near predicted closest approach' : 'Watch the separation change'}</span>
          <div className="presentation-number-divider"/>
          <span className="presentation-number-caption">PREDICTED CLOSEST APPROACH</span>
          <strong className="presentation-target-distance">{displaySeparation(fullTca)}</strong>
          <span className="presentation-time-info"><Clock3 size={13}/>{readableTime(closest?.tca_utc)} · local</span>
          <div className="presentation-number-divider"/>
          <div className="presentation-number-caption">SIMULATION PLAYBACK</div>
          <div className="presentation-control-row">
            <button type="button" className="presentation-play-button" onClick={onPlayPause}>
              {playing ? <Pause size={16}/> : <Play size={16}/>} {playing ? 'Pause' : 'Play approach'}
            </button>
            <button type="button" className="presentation-icon-button" onClick={onRestart} title="Restart at first position"><RotateCcw size={17}/></button>
            <button type="button" className="presentation-tca-button" disabled={nearTca == null} onClick={onJumpTca}>Near TCA</button>
          </div>
          <input type="range" aria-label="Presentation encounter timeline" className="presentation-progress" min="0" max={samples.length - 1} value={index} style={{'--presentation-progress': `${progress}%`}} onChange={(e) => onCursorChange(Number(e.target.value))}/>
          <div className="presentation-play-timestamps"><span>{readableTime(samples[0]?.utc)}</span><span>{index + 1} / {samples.length}</span><span>{readableTime(samples[samples.length - 1]?.utc)}</span></div>
        </div>
      </div>
      <p className="presentation-approach-disclaimer">Synthetic propagation. The moving view uses a fixed relative frame and a uniform plot scale. The displayed separation is the full 3D model distance. Satellite marker sizes are enlarged. No real-world collision prediction.</p>
    </section>
  );
}
