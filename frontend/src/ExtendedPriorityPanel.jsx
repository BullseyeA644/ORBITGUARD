import { useEffect, useState, useRef } from 'react';
import {
  Satellite,
  ListOrdered,
  AlertTriangle,
  RefreshCw,
  Play
} from 'lucide-react';
import { getJson, requestJson } from './api';

const formatDistance = km => {
  if (!Number.isFinite(km)) return 'N/A';

  return km < 1
    ? `${(km * 1000).toFixed(2)} m`
    : `${km.toFixed(3)} km`;
};

const colors = {
  HIGH: '#ef4444',
  MEDIUM: '#f59e0b',
  LOW: '#94a3b8'
};

const tile = {
  padding: 12,
  borderRadius: 8,
  background: 'rgba(148,163,184,0.08)'
};

export default function ExtendedPriorityPanel({ apiKey }) {

  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [selected, setSelected] = useState('');
  const [expanded, setExpanded] = useState(false);

  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState('');
  const [runMessage, setRunMessage] = useState('');

  const runGuard = useRef(false);

  async function runNewAnalysis() {

    if (!apiKey || busy || runGuard.current) return;

    runGuard.current = true;

    setRunning(true);
    setRunError('');
    setRunMessage('');

    try {

      const result = await requestJson(
        '/real-data/priority-planning/run',
        apiKey,
        { method: 'POST' }
      );

      if (result.status !== 'ANALYSIS_COMPLETE') {

        throw new Error(
          'Unexpected analysis response'
        );
      }

      setRunMessage(
        'New analysis completed. ' +
        (result.catalogue_refreshed
          ? 'New catalogue downloaded.'
          : 'Verified catalogue cache reused.')
      );

      setRefresh(v => v + 1);

    } catch (exc) {

      setRunError(
        (exc.message || 'Analysis request failed') +
        '. Reload results to check the latest published report.'
      );

    } finally {

      runGuard.current = false;

      setRunning(false);
    }
  }

  useEffect(() => {

    setData(null);
    setError('');
    setSelected('');
    setBusy(false);

    if (!apiKey) return;

    const controller = new AbortController();

    let cancelled = false;

    setBusy(true);

    getJson(
      '/real-data/priority-planning',
      apiKey,
      controller.signal
    )
      .then(payload => {

        if (cancelled) return;

        if (
          ![
            'historical_real_gp_replay',
            'dynamic_real_gp_snapshot'
          ].includes(payload.mode)
          || !Array.isArray(payload.plans)
          || !Array.isArray(payload.top_satellites)
        ) {
          throw new Error('Unexpected priority report');
        }

        setData(payload);

        setSelected(String(
          payload.plans[0]?.satellite_norad_id ?? ''
        ));
      })
      .catch(exc => {

        if (!cancelled && exc.name !== 'AbortError') {

          setError(exc.message || 'Report unavailable');
        }
      })
      .finally(() => {

        if (!cancelled) setBusy(false);
      });

    return () => {

      cancelled = true;
      controller.abort();
    };

  }, [apiKey, refresh]);

  const plan = data?.plans.find(
    p => String(p.satellite_norad_id) === selected
  );

  const best = plan?.best_candidate;

  const completed = data?.plans.filter(
    p => Boolean(p.best_candidate)
  ).length ?? 0;

  const rows = expanded
    ? data?.top_satellites ?? []
    : data?.top_satellites?.slice(0, 5) ?? [];

  return (
    <section
      className="panel"
      id="extended-priority-panel"
      aria-label="Satellite priority and research planning"
    >

      <div className="panel-heading">

        <div>

          <span className="eyebrow eyebrow-small">
            REAL ORBITAL INPUTS | SNAPSHOT ANALYSIS
          </span>

          <h2>
            Satellite Priority &amp; Automated Planning
          </h2>

          <p>
            Active satellite and debris screening,
            priority ranking and hypothetical
            maneuver optimization.
          </p>

        </div>

        <div style={{
          display: 'flex',
          gap: 10,
          flexWrap: 'wrap'
        }}>

          <button
            type="button"
            className="rgp-refresh"
            disabled={running || busy || !apiKey}
            onClick={runNewAnalysis}
            style={{
              background: '#2563eb',
              color: '#fff',
              borderColor: '#2563eb'
            }}
          >
            <Play size={15}/>
            {running
              ? ' Analysis running...'
              : ' Run new analysis'}
          </button>

          <button
            type="button"
            className="rgp-refresh"
            disabled={running || busy || !apiKey}
            onClick={() => setRefresh(v => v + 1)}
          >
            <RefreshCw size={15}/>
            {busy ? ' Loading...' : ' Reload results'}
          </button>

        </div>

      </div>

      {!apiKey && <p>Operator authentication required.</p>}

      {running && (

        <div role="status" style={{
          padding: 12,
          margin: '12px 0',
          border: '1px solid rgba(56,189,248,0.35)',
          borderRadius: 8
        }}>

          <strong>Analysis in progress</strong>

          <p style={{marginBottom: 4}}>
            Refreshing or reusing the catalogue,
            screening encounters, ranking satellites
            and simulating hypothetical maneuvers.
          </p>

          <small>
            The displayed results belong to the previous
            completed analysis until publication succeeds.
            Keep the backend running.
          </small>

        </div>

      )}

      {runError && (
        <div className="error-banner" role="alert">
          {runError}
        </div>
      )}

      {runMessage && (
        <p role="status" style={{color: '#22c55e'}}>
          {runMessage}
        </p>
      )}

      {busy && (
        <p role="status">
          Loading historical planning results...
        </p>
      )}

      {error && (
        <div className="error-banner" role="alert">
          {error}
        </div>
      )}

      {data && !busy && !error && <>

        <p className="panel-note">
          {data.mode === 'dynamic_real_gp_snapshot'
            ? 'Latest completed analysis'
            : 'Historical research replay'}
          <br/>
          Snapshot: {data.snapshot_name}
          <br/>
          Analysis epoch (UTC):
          {' '}{data.analysis_epoch_utc}
          <br/>
          Screening coverage:
          {' '}
          {data.coverage?.active_vs_active
            ? 'Satellite-satellite and satellite-debris'
            : 'Satellite-debris'}
          <br/>
          Encounter search interval:
          {' '}{data.search_start_seconds / 60}
          {' to '}
          {data.search_end_seconds / 60}
          {' minutes after epoch.'}
        </p>

        <div style={{
          display: 'grid',
          gridTemplateColumns:
            'repeat(auto-fit, minmax(125px, 1fr))',
          gap: 10,
          margin: '16px 0'
        }}>

          {[
            ['Active-group objects', data.active_objects],
            ['Debris objects', data.debris_objects],
            ['Predicted encounters', data.refined_encounters],
            ['Planning cases', `${completed}/${data.plans.length}`]
          ].map(([label, value]) => (

            <div key={label} style={tile}>

              <small>{label}</small>

              <div style={{
                fontSize: 24,
                fontWeight: 700,
                marginTop: 5
              }}>
                {typeof value === 'number'
                  ? value.toLocaleString()
                  : value}
              </div>

            </div>

          ))}

        </div>

        <div style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 16,
          margin: '12px 0'
        }}>

          {[
            ['High', 'HIGH'],
            ['Medium', 'MEDIUM'],
            ['Low', 'LOW'],
            ['Unresolved', 'UNRESOLVED'],
            ['No discovered pair', 'NO_DISCOVERED_PAIR']
          ].map(([label, key]) => (

            <small
              key={key}
              style={{
                color: colors[key] || 'inherit'
              }}
            >
              {label}:{' '}
              <strong>
                {(
                  data.priority_distribution?.[key] ?? 0
                ).toLocaleString()}
              </strong>
            </small>

          ))}

        </div>

        <h3 style={{
          display: 'flex',
          gap: 8,
          alignItems: 'center',
          marginTop: 18
        }}>
          <ListOrdered size={18}/>
          Highest-ranked satellites
        </h3>

        <div style={{overflowX: 'auto'}}>

          <table style={{
            width: '100%',
            borderCollapse: 'collapse',
            fontSize: 13
          }}>

            <thead>

              <tr>
                <th align="left">Rank</th>
                <th align="left">Satellite</th>
                <th align="left">Priority</th>
                <th align="left">Encounter counterpart</th>
                <th align="left">SGP4 separation</th>
              </tr>

            </thead>

            <tbody>

              {rows.map((row, index) => {

                const encounter =
                  row.highest_priority_encounter;

                const hasPlan = data.plans.some(
                  p => p.satellite_norad_id === row.norad_id
                );

                return (

                  <tr
                    key={row.norad_id}
                    style={{
                      borderBottom:
                        '1px solid rgba(148,163,184,0.15)',
                      background:
                        selected === String(row.norad_id)
                          ? 'rgba(56,189,248,0.08)'
                          : 'transparent'
                    }}
                  >

                    <td style={{padding: 10}}>
                      {index + 1}
                    </td>

                    <td style={{padding: 10}}>

                      {hasPlan ? (

                        <button
                          type="button"
                          onClick={() => setSelected(
                            String(row.norad_id)
                          )}
                          style={{
                            padding: 0,
                            border: 0,
                            background: 'transparent',
                            color: 'inherit',
                            cursor: 'pointer',
                            textAlign: 'left',
                            fontWeight: 600
                          }}
                        >
                          {row.name}
                        </button>

                      ) : <strong>{row.name}</strong>}

                      <small style={{
                        display: 'block',
                        opacity: 0.7
                      }}>
                        NORAD {row.norad_id}
                      </small>

                    </td>

                    <td style={{padding: 10}}>

                      <strong style={{
                        color: colors[row.priority_level]
                      }}>
                        {row.priority_score.toFixed(2)}
                      </strong>

                      <small style={{
                        display: 'block',
                        color: colors[row.priority_level]
                      }}>
                        {row.priority_level}
                      </small>

                    </td>

                    <td style={{padding: 10}}>
                      {encounter?.counterpart_name}

                      <small style={{
                        display: 'block',
                        color: '#94a3b8'
                      }}>

                        {encounter?.counterpart_population
                          === 'active'
                          ? 'Satellite counterpart'
                          : 'Debris counterpart'}

                      </small>
                      <small style={{display: 'block'}}>
                        NORAD {encounter?.counterpart_norad_id}
                      </small>
                    </td>

                    <td style={{padding: 10}}>
                      {formatDistance(
                        encounter?.minimum_separation_m / 1000
                      )}
                    </td>

                  </tr>

                );
              })}

            </tbody>

          </table>

        </div>

        <button
          type="button"
          className="rgp-refresh"
          style={{marginTop: 10}}
          onClick={() => setExpanded(v => !v)}
        >
          {expanded
            ? 'Show top 5'
            : 'Show top 15 satellites'}
        </button>

        <div style={{
          marginTop: 22,
          paddingTop: 16,
          borderTop: '1px solid rgba(148,163,184,0.2)'
        }}>

          <div style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12
          }}>

            <h3 style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              margin: 0
            }}>
              <Satellite size={19}/>
              Independent hypothetical planning results
            </h3>

            <select
              aria-label="Select planned satellite"
              value={selected}
              onChange={e => setSelected(e.target.value)}
            >

              {data.plans.map(p => (

                <option
                  key={p.satellite_norad_id}
                  value={p.satellite_norad_id}
                >
                  {p.queue_position}. {p.satellite_name}
                </option>

              ))}

            </select>

          </div>

          <p className="panel-note">
            The queue contains up to five distinct
            primary encounters. Each case simulates
            one object independently, while its
            counterpart remains on the baseline orbit.
            These are not coordinated maneuver commands.
          </p>

          {plan && !best && (
            <p>
              Simulation result unavailable:
              {' '}{plan.error || plan.status}
            </p>
          )}

          {best && <>

            <p className="panel-note">
              {plan.satellite_name}
              {' / '}
              {plan.counterpart_name ?? plan.debris_name}
              {' | Priority: '}
              {plan.priority_score}
              <br/>
              Predicted encounter time (UTC):
              {' '}{plan.tca_utc}
            </p>

            <div style={{
              display: 'grid',
              gridTemplateColumns:
                'repeat(auto-fit, minmax(150px, 1fr))',
              gap: 10,
              margin: '14px 0'
            }}>

              {[
                [
                  'J2 baseline',
                  formatDistance(best.primary_before_km)
                ],
                [
                  'J2 after hypothetical burn',
                  formatDistance(best.primary_after_km)
                ],
                [
                  'Separation improvement',
                  formatDistance(best.primary_improvement_km)
                ]
              ].map(([label, value]) => (

                <div key={label} style={tile}>

                  <small>{label}</small>

                  <div style={{
                    fontSize: 22,
                    fontWeight: 700,
                    marginTop: 5
                  }}>
                    {value}
                  </div>

                </div>

              ))}

            </div>

            <div style={{
              display: 'grid',
              gridTemplateColumns:
                'repeat(auto-fit, minmax(130px, 1fr))',
              gap: 10
            }}>

              {[
                ['Direction', best.direction],
                ['Delta-v', `${best.delta_v_m_s} m/s`],
                [
                  'Burn lead',
                  `${best.burn_lead_minutes} min`
                ],
                [
                  'Secondary neighbors',
                  `${plan.secondary_objects_retained}/${plan.secondary_objects_discovered}`
                ],
                [
                  'New threshold crossings (retained only)',
                  best.new_secondary_crossings?.length ?? 'Unknown'
                ],
                [
                  'Case execution time',
                  `${plan.elapsed_seconds.toFixed(2)} s`
                ]
              ].map(([label, value]) => (

                <div key={label} style={tile}>

                  <small>{label}</small>

                  <div style={{
                    marginTop: 5,
                    fontWeight: 600
                  }}>
                    {value}
                  </div>

                </div>

              ))}

            </div>

            <div style={{
              display: 'flex',
              flexWrap: 'wrap',
              gap: 10,
              alignItems: 'center',
              margin: '16px 0'
            }}>

              {[
                [
                  plan.candidate_counts.initial,
                  'Initial candidates'
                ],
                [
                  plan.candidate_counts.cw_shortlist,
                  'CW shortlist'
                ],
                [
                  plan.candidate_counts.j2_verified,
                  'J2 verification'
                ]
              ].map(([count, label], index) => (

                <div
                  key={label}
                  style={{
                    ...tile,
                    flex: '1 1 110px',
                    textAlign: 'center'
                  }}
                >

                  <strong style={{fontSize: 22}}>
                    {count}
                  </strong>

                  <small style={{display: 'block'}}>
                    {label}
                  </small>

                </div>

              ))}

            </div>

            {(plan.secondary_screening_truncated
              || plan.invalid_screening_samples > 0) && (

              <div className="rsgp-warning">

                <AlertTriangle size={17}/>

                <span>

                  {plan.secondary_screening_truncated
                    ? 'Secondary neighbor coverage is truncated. '
                    : ''}

                  {plan.invalid_screening_samples > 0
                    ? `Invalid propagation samples: ${plan.invalid_screening_samples}.`
                    : ''}

                </span>

              </div>

            )}

            {best.secondary_pairs?.length > 0 && (

              <details style={{marginTop: 14}}>

                <summary style={{cursor: 'pointer'}}>
                  Inspect retained secondary encounters
                </summary>

                <div style={{overflowX: 'auto'}}>

                  <table style={{
                    width: '100%',
                    fontSize: 12,
                    marginTop: 10
                  }}>

                    <thead>
                      <tr>
                        <th align="left">Object</th>
                        <th align="left">Before</th>
                        <th align="left">After</th>
                        <th align="left">Window edge</th>
                      </tr>
                    </thead>

                    <tbody>

                      {best.secondary_pairs.map(pair => (

                        <tr key={pair.norad_id}>

                          <td style={{padding: 8}}>
                            {pair.name}
                            <small style={{display: 'block'}}>
                              NORAD {pair.norad_id}
                            </small>
                          </td>

                          <td>
                            {formatDistance(pair.before_km)}
                          </td>

                          <td>
                            {formatDistance(pair.after_km)}
                          </td>

                          <td>
                            {pair.window_edge
                              ? 'Unresolved'
                              : 'No'}
                          </td>

                        </tr>

                      ))}

                    </tbody>

                  </table>

                </div>

              </details>

            )}

          </>}

        </div>

        <p className="panel-note" style={{marginTop: 18}}>

          Snapshot-based real-input research simulation.
          Results describe the displayed analysis epoch,
          not continuously updated satellite positions.
          Reload retrieves saved results without
          running a new analysis.
          Priority scores use an experimental geometric
          heuristic, not machine learning or collision probability.
          {data.coverage?.active_vs_active
            ? 'Primary screening includes active-to-active and active-to-debris pairs.'
            : 'Primary screening includes active-to-debris pairs.'}
          {' '}
          Debris coverage is limited to three populations.
          Active-group membership does not establish
          maneuver capability or ownership.
          Secondary screening is sampled and neighbor-limited.
          No operational authorization or satellite commands.
          Safety remains undetermined.

        </p>

      </>}

    </section>
  );
}
