/** Guided links for a mixed-data research demonstration. Navigation only. */
import './DemoJourney.css';

const stops = [
  { number: '01', target: 'real-gp-section', title: 'Real orbital inputs', description: 'CelesTrak GP catalog and SGP4 pair screening', kind: 'REAL DATA' },
  { number: '02', target: 'coordination-demo', title: 'Select a demo event', description: 'A/B-owned satellites in a synthetic encounter', kind: 'SYNTHETIC' },
  { number: '03', target: 'maneuver-planning', title: 'Coordinate maneuvers', description: 'Submit A and B intents for the same event', kind: 'SYNTHETIC' },
  { number: '04', target: 'four-case-results', title: 'Compare four cases', description: 'No burn, A only, B only, and both', kind: 'SYNTHETIC' },
  { number: '05', target: 'research-pc-section', title: 'Research results', description: 'Independent CDM probability and experimental ML', kind: 'RESEARCH' },
];

export default function DemoJourney({ connected, operatorName, eventId }) {
  return <nav className="demo-journey" aria-label="OrbitGuard demonstration sections">
    <div className="demo-journey-top">
      <div>
        <span className="demo-journey-eyebrow">DEMONSTRATION GUIDE</span>
        <h2>Show OrbitGuard in five steps</h2>
        <p>Start with real screening, then demonstrate coordination using a separate synthetic event.</p>
      </div>
      <div className="demo-journey-status" role="status">
        <strong>{connected ? operatorName : 'Connect an operator first'}</strong>
        <span>{connected ? `Shared event: ${eventId}` : 'Use the access form above to enable section links'}</span>
      </div>
    </div>
    <div className="demo-journey-stops">
      {stops.map((stop) => {
        const content = <>
          <span className="demo-stop-number">{stop.number}</span>
          <span className="demo-stop-body">
            <span className="demo-stop-kind">{stop.kind}</span>
            <strong>{stop.title}</strong>
            <small>{stop.description}</small>
          </span>
          <span className="demo-stop-arrow" aria-hidden="true">↗</span>
        </>;
        return connected
          ? <a className="demo-stop" href={`#${stop.target}`} key={stop.target}>{content}</a>
          : <span className="demo-stop demo-stop-disabled" key={stop.target}>{content}</span>;
      })}
    </div>
    <p className="demo-journey-boundary">The real GP catalog is independent of the synthetic A/B event. Neither real screening nor research results authorize a spacecraft maneuver.</p>
  </nav>;
}
