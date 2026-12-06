// Presentation-only camera-relative view of two numerical GCRS trajectories.
// Geometry uses a fixed local frame, identical time samples and one uniform
// scale. Marker radii are illustrative. True 3-D separation is shown separately.
import { relativeEncounterSamples } from './encounterMath.js';

export const PRESENTATION_TYPES = new Set([
  'same_track_closing_v1',
  'crossing_orbit_planes_v1',
  'coordination_tradeoff_v1',
]);

export function isPresentationScenario(scenarioType) {
  return PRESENTATION_TYPES.has(scenarioType);
}

export function displaySeparation(metres) {
  if (typeof metres !== 'number' || !Number.isFinite(metres)) return '—';
  if (metres >= 100000) return `${(metres / 1000).toLocaleString('en-US', { maximumFractionDigits: 1 })} km`;
  if (metres >= 1000) return `${(metres / 1000).toFixed(2)} km`;
  if (metres >= 100) return `${metres.toFixed(1)} m`;
  return `${metres.toFixed(2)} m`;
}

export function buildPresentationTrack(samples, tcaIndex = 0) {
  if (!Array.isArray(samples) || samples.length < 2) return null;
  const closestIndex = Math.max(0, Math.min(samples.length - 1, tcaIndex || 0));
  const { rows } = relativeEncounterSamples(samples, closestIndex);
  const dimensions = ['alongTrack', 'crossTrack', 'radial']
    .map((key) => ({ key, spread: Math.max(...rows.map((row) => Math.abs(row[key]))) }))
    .sort((a, b) => b.spread - a.spread);
  const xAxis = dimensions[0].key;
  const yAxis = dimensions[1].key;
  const maxRadius = Math.max(1, ...rows.map((row) => Math.hypot(row[xAxis], row[yAxis])));
  const plot = rows.map((row) => ({
    x: 300 + (row[xAxis] / maxRadius) * 238,
    y: 130 - (row[yAxis] / maxRadius) * 100,
    separationM: row.separationM,
    utc: row.utc,
  }));
  const path = plot.map((p, index) => `${index === 0 ? 'M' : 'L'}${p.x.toFixed(2)} ${p.y.toFixed(2)}`).join(' ');
  const maxSeparationM = Math.max(1, ...rows.map((row) => row.separationM));
  const minSeparationM = Math.min(...rows.map((row) => row.separationM));
  return { plot, path, xAxis, yAxis, maxSeparationM, minSeparationM, nearestSampleIndex: closestIndex };
}
