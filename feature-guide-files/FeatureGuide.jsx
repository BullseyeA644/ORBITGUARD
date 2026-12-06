import { useState } from 'react';
import './FeatureGuide.css';

const FEATURES = [
  {title:'Real satellite screening', type:'REAL DATA', simple:'Uses real CelesTrak orbital elements to predict positions and flag close approaches for review.', advanced:'SGP4 propagation in TEME. Geometric proximity alone cannot establish collision probability or authorize a maneuver.', anchor:'real-gp'},
  {title:'3D traffic and orbit views', type:'SYNTHETIC DEMO', simple:'Shows satellite motion and the geometry of the selected demonstration encounter.', advanced:'The shared event uses synthetic GCRS states and two-body numerical propagation. These scenes do not represent live spacecraft control.'},
  {title:'Encounter and maneuver planning', type:'SYNTHETIC DEMO', simple:'Lets an operator test a planned change to its own satellite trajectory.', advanced:'A planned maneuver is a proposal, not an executed command. Burn times must lie in the allowed event window.', anchor:'maneuver-planning'},
  {title:'Two-operator coordination', type:'SYNTHETIC DEMO', simple:'Shares authorized plans between operators and updates the joint assessment.', advanced:'Operators use separate API keys, control only their own intents, and view shared event versions. The four cases are neither, A only, B only and both.'},
  {title:'Secondary screening', type:'SYNTHETIC DEMO', simple:'Checks whether a planned change leads to another nearby object.', advanced:'A second geometric screening pass assesses possible new encounters. This is not an operational safety clearance.'},
  {title:'Multi-source assessment', type:'RESEARCH', simple:'Shows when different orbital assessments disagree about the same encounter.', advanced:'Compare source assumptions, model quality and disagreements. A single preferred result is not proof of correctness.'},
  {title:'CDM covariance and collision probability', type:'RESEARCH', simple:'Examines how uncertainty about satellite positions affects an estimated collision probability.', advanced:'Requires validated covariance, geometry, a documented combined hard-body radius and explicit statistical assumptions. CelesTrak GP elements do not supply operational covariance.', anchor:'cdm-research-assessment'},
  {title:'Orbital update consistency (AI/ML)', type:'EXPERIMENTAL', simple:'Checks whether new orbital predictions change unusually compared with previous updates.', advanced:'Compares SGP4 radial, along-track, cross-track and velocity differences. Isolation Forest needs adequate genuine history. Synthetic benchmark scores are not real-world accuracy.', anchor:'gp-temporal-consistency'},
];

export default function FeatureGuide() {
  const [mode, setMode] = useState('simple');
  const [open, setOpen] = useState(true);
  return (
    <section className="og-guide" aria-label="OrbitGuard feature explanations">
      <div className="og-guide-top">
        <div>
          <span className="og-guide-kicker">START HERE · DEMONSTRATION GUIDE</span>
          <h2>What does each OrbitGuard feature do?</h2>
          <p>Follow the workflow without confusing real screening, synthetic coordination or research results.</p>
        </div>
        <button className="og-guide-toggle" type="button" aria-expanded={open} onClick={() => setOpen(x => !x)}>{open ? 'Hide explanations' : 'Show explanations'}</button>
      </div>
      {open && <>
        <div className="og-guide-modes" role="group" aria-label="Explanation detail">
          <button type="button" aria-pressed={mode === 'simple'} className={mode === 'simple' ? 'active' : ''} onClick={() => setMode('simple')}>Simple view</button>
          <button type="button" aria-pressed={mode === 'advanced'} className={mode === 'advanced' ? 'active' : ''} onClick={() => setMode('advanced')}>Advanced view</button>
        </div>
        <div className="og-guide-grid">
          {FEATURES.map((feature) => <article key={feature.title} className="og-guide-item">
            <div className="og-guide-item-heading"><strong>{feature.title}</strong><small>{feature.type}</small></div>
            <p>{mode === 'simple' ? feature.simple : feature.advanced}</p>
            {feature.anchor && feature.anchor !== 'real-gp' && <button type="button" className="og-guide-jump" onClick={() => document.getElementById(feature.anchor)?.scrollIntoView({behavior:'smooth',block:'start'})}>Go to section ↓</button>}
          </article>)}
        </div>
        <p className="og-guide-disclaimer">Experimental ML results and research collision probabilities are not operational maneuver recommendations.</p>
      </>}
    </section>
  );
}
