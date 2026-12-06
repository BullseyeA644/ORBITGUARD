// Step 27D: true-metre relative encounter geometry for the existing GCRS samples.
// The origin is Satellite A. The axes form one FIXED local orbital frame at
// the sample nearest the predicted TCA. No physical distances are exaggerated.

const sub = (a, b) => a.map((v, i) => v - b[i]);
const dot = (a, b) => a.reduce((sum, v, i) => sum + v * b[i], 0);
const cross = (a, b) => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
];
const norm = (v) => Math.hypot(...v);
const unit = (v) => {
  const magnitude = norm(v);
  if (!Number.isFinite(magnitude) || magnitude < 1e-12) {
    throw new Error('Cannot build a local encounter frame from degenerate positions.');
  }
  return v.map((value) => value / magnitude);
};
const finiteVector = (a) => Array.isArray(a) && a.length === 3 && a.every(Number.isFinite);

export function encounterFrame(samples, atIndex) {
  if (!Array.isArray(samples) || samples.length < 2 || !Number.isInteger(atIndex) ||
      atIndex < 0 || atIndex >= samples.length ||
      !samples.every((s) => finiteVector(s.baseline_a_km))) {
    throw new Error('A valid sampled no-burn satellite A trajectory is required.');
  }
  const i0 = Math.max(0, atIndex - 1);
  const i1 = Math.min(samples.length - 1, atIndex + 1);
  const r = unit(samples[atIndex].baseline_a_km);
  let advance = sub(samples[i1].baseline_a_km, samples[i0].baseline_a_km);
  advance = advance.map((v, i) => v - dot(advance, r) * r[i]);
  // For degenerate/duplicate samples, choose a mathematically valid fallback.
  if (norm(advance) < 1e-10) {
    const helper = Math.abs(r[2]) < 0.8 ? [0, 0, 1] : [0, 1, 0];
    advance = cross(helper, r);
  }
  const alongTrack = unit(advance);
  const crossTrack = unit(cross(r, alongTrack));
  return { radial: r, alongTrack, crossTrack };
}

export function relativeEncounterSamples(samples, atIndex) {
  const frame = encounterFrame(samples, atIndex);
  const rows = samples.map((s, i) => {
    if (!finiteVector(s.a_km) || !finiteVector(s.b_km)) {
      throw new Error(`Invalid GCRS position at sample ${i}.`);
    }
    const relativeKm = sub(s.b_km, s.a_km);
    const valuesM = {
      radial: 1000 * dot(relativeKm, frame.radial),
      alongTrack: 1000 * dot(relativeKm, frame.alongTrack),
      crossTrack: 1000 * dot(relativeKm, frame.crossTrack),
    };
    const separationM = norm(relativeKm) * 1000;
    return { utc: s.utc, ...valuesM, separationM };
  });
  const maximumM = Math.max(1, ...rows.map((r) => r.separationM));
  return { frame, rows, maximumM };
}

// Three.js uses Y-up. X=along-track, Y=cross-track, Z=radial.
// A *single uniform scale factor* makes the entire encounter fit in view.
export function relativeToScene(row, maximumM) {
  if (!row || !Number.isFinite(maximumM) || maximumM <= 0) {
    throw new Error('Invalid close-up scale.');
  }
  const scale = 1 / (maximumM * 1.15);
  return [row.alongTrack * scale, row.crossTrack * scale, row.radial * scale];
}
