import { useEffect, useRef, useState } from 'react';
import { Network, Play, RefreshCw } from 'lucide-react';
import { getJson, requestJson } from './api';

const ENDPOINT = '/real-data/hierarchical-planning';

const tile = {
  padding: 12,
  borderRadius: 8,
  background: 'rgba(148,163,184,0.08)'
};

const grid = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
  gap: 10,
  margin: '14px 0'
};

function formatTime(seconds) {
  if (!Number.isFinite(seconds)) return 'N/A';

  return `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`;
}

function formatStatus(status) {
  return String(status || 'UNKNOWN')
    .replaceAll('_', ' ')
    .toLowerCase();
}

function Metric({ label, value }) {
  return (
    <div style={tile}>
      <small>{label}</small>
      <div style={{
        fontSize: 23,
        fontWeight: 700,
        marginTop: 5
      }}>
        {value}
      </div>
    </div>
  );
}

export default function HierarchicalPlanningPanel({ apiKey }) {

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const [runError, setRunError] = useState('');
  const [message, setMessage] = useState('');
  const [refresh, setRefresh] = useState(0);

  const runGuard = useRef(false);

  useEffect(() => {

    const controller = new AbortController();

    let cancelled = false;

    setError('');

    if (!apiKey) {

      setData(null);
      setLoading(false);

      return;
    }

    setLoading(true);

    getJson(ENDPOINT, apiKey, controller.signal)

      .then(payload => {

        if (cancelled) return;

        if (
          payload.mode !== 'experimental_hierarchical_planning'
          || payload.maneuver_authorized !== false
          || !Array.isArray(payload.clusters)
          || !payload.result
        ) {
          throw new Error('Invalid hierarchical report');
        }

        setData(payload);
      })

      .catch(exc => {

        if (!cancelled && exc.name !== 'AbortError') {

          setError(exc.message || 'Report unavailable');
        }
      })

      .finally(() => {

        if (!cancelled) setLoading(false);
      });

    return () => {

      cancelled = true;
      controller.abort();
    };

  }, [apiKey, refresh]);


  async function runAnalysis() {

    if (!apiKey || loading || runGuard.current) return;

    runGuard.current = true;

    setRunning(true);
    setRunError('');
    setMessage('');

    try {

      const result = await requestJson(
        `${ENDPOINT}/run`,
        apiKey,
        { method: 'POST' }
      );

      if (
        result.status !== 'HIERARCHICAL_ANALYSIS_COMPLETE'
        || result.maneuver_authorized !== false
      ) {
        throw new Error('Unexpected workflow response');
      }

      setMessage(
        'Analysis completed: ' +
        formatStatus(result.optimization_status)
      );

      setRefresh(v => v + 1);

    } catch (exc) {

      setRunError(
        (exc.message || 'Hierarchical analysis failed') +
        '. Reload results to check the published report.'
      );

    } finally {

      runGuard.current = false;
      setRunning(false);
    }
  }

  const selection = data?.result?.selection || {};

  const selectedCount = Object.keys(selection).length;

  const burns = (data?.selected_maneuvers || [])
    .filter(c => c.dv_mm_s > 0);

  const summary = data?.outside_summary || {};

  const totalDv = data?.result?.total_delta_v_m_s;

  return (

    <section
      className="panel"
      id="hierarchical-planning-panel"
      aria-label="Experimental hierarchical maneuver planning"
    >

      <div className="panel-heading">

        <div>

          <span className="eyebrow eyebrow-small">
            EXPERIMENTAL MULTI-SATELLITE COORDINATION
          </span>

          <h2 style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8
          }}>
            <Network size={21}/>
            Hierarchical Maneuver Optimization
          </h2>

          <p>
            Encounter clustering, joint maneuver planning,
            minimum delta-v search and outside-object screening.
          </p>

        </div>

        <div style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 8
        }}>

          <button
            type="button"
            className="rgp-refresh"
            disabled={!apiKey || loading || running}
            onClick={runAnalysis}
            style={{
              background: '#2563eb',
              color: '#fff',
              borderColor: '#2563eb'
            }}
          >
            <Play size={15}/>
            {running
              ? ' Optimizing...'
              : ' Run hierarchical analysis'}
          </button>

          <button
            type="button"
            className="rgp-refresh"
            disabled={!apiKey || loading || running}
            onClick={() => setRefresh(v => v + 1)}
          >
            <RefreshCw size={15}/>
            Reload results
          </button>

        </div>

      </div>

      {!apiKey && <p>Operator authentication required.</p>}

      {loading && <p role="status">Loading report...</p>}

      {running && (
        <p role="status" className="panel-note">
          Evaluating cluster alternatives and outside-object
          interactions. Previous results remain visible until
          the new report is published.
        </p>
      )}

      {message && <p role="status">{message}</p>}

      {error && (
        <div className="error-banner" role="alert">
          {error}
        </div>
      )}

      {runError && (
        <div className="error-banner" role="alert">
          {runError}
        </div>
      )}

      {data && <>

        <p className="panel-note">

          Source: {
            data.origin === 'validated_research_pilot'
              ? 'Saved research pilot'
              : 'Completed hierarchical analysis'
          }

          <br/>

          Analysis epoch (UTC): {data.analysis_epoch_utc}

          <br/>

          Window: {data.window_seconds[0] / 60}
          {' to '}
          {data.window_seconds[1] / 60}
          {' minutes after epoch'}

          <br/>

          Primary target: {data.target_km} km
          {' | Secondary threshold: '}
          {data.secondary_km} km

        </p>

        {!data.matches_latest_analysis && (
          <p className="panel-note" style={{color: '#f59e0b'}}>
            This report belongs to an older analysis snapshot.
            Run hierarchical analysis to use the latest
            completed catalogue analysis.
          </p>
        )}

        <div style={grid}>

          <Metric
            label="Catalogue objects"
            value={data.catalogue_objects.toLocaleString()}
          />

          <Metric
            label="Selected pilot clusters"
            value={`${selectedCount}/${data.clusters.length}`}
          />

          <Metric
            label="Total delta-v"
            value={Number.isFinite(totalDv)
              ? `${totalDv.toFixed(3)} m/s`
              : 'Unresolved'}
          />

          <Metric
            label="Outside objects screened"
            value={data.screening_performed
              ? data.outside_objects_screened.toLocaleString()
              : 'Not screened'}
          />

        </div>

        <p>

          Search status: <strong>
            {formatStatus(data.result.status)}
          </strong>

        </p>

        {data.screening_performed && (

          <p className="panel-note">

            Maneuver trajectories: {summary.candidates}
            {' | No detected outside conflict: '}
            {summary.no_detected_conflict}
            {' | Conflicting candidates: '}
            {summary.conflict}
            {' | Unknown: '}
            {summary.unknown}

          </p>
        )}

        {(
          data.research?.unselected_clusters
          ?? data.unresolved_clusters
        ).length > 0 && (

          <div className="rsgp-warning">
            <span>
              {(
                data.research?.unselected_clusters
                ?? data.unresolved_clusters
              ).length} selected
              pilot clusters remain unresolved.
              No complete catalogue-wide solution is claimed.
            </span>
          </div>

        )}

        {burns.length > 0 && <>

          <h3>Selected hypothetical maneuvers</h3>

          <div style={{overflowX: 'auto'}}>

            <table style={{
              width: '100%',
              borderCollapse: 'collapse',
              fontSize: 13
            }}>

              <thead>
                <tr>
                  <th align="left">Cluster</th>
                  <th align="left">NORAD ID</th>
                  <th align="left">Direction</th>
                  <th align="left">Delta-v</th>
                  <th align="left">Burn offset</th>
                </tr>
              </thead>

              <tbody>

                {burns.map(c => (

                  <tr
                    key={`${c.cluster_id}:${c.norad_id}`}
                    style={{
                      borderBottom:
                        '1px solid rgba(148,163,184,0.15)'
                    }}
                  >

                    <td style={{padding: 10}}>
                      {c.cluster_id}
                    </td>

                    <td>{c.norad_id}</td>

                    <td>{c.direction.replaceAll('_', ' ')}</td>

                    <td>{c.delta_v_m_s} m/s</td>

                    <td>{formatTime(c.burn_s)}</td>

                  </tr>

                ))}

              </tbody>

            </table>

          </div>

        </>}


        {/* ORBITGUARD_RESEARCH_RESULTS_V2 */}

        {data.research && <>

          <div style={grid}>

            <Metric
              label="Discovered encounter clusters"
              value={
                data.research.discovered_clusters
                ?? 'Unavailable'
              }
            />

            <Metric
              label="Clusters selected for pilot"
              value={data.research.pilot_clusters}
            />

          </div>

          <h3 style={{marginTop: 20}}>
            Maneuver effectiveness
          </h3>

          <p className="panel-note">
            Minimum separation over the common analysis
            window. Distances are in kilometres.
          </p>

          {data.research.maneuver_effectiveness.length > 0
            ? (

              <div style={{overflowX: 'auto'}}>

                <table style={{
                  width: '100%',
                  borderCollapse: 'collapse',
                  fontSize: 13
                }}>

                  <thead>
                    <tr>
                      <th align="left">Cluster / pair</th>
                      <th align="left">J2 before</th>
                      <th align="left">J2 after</th>

                      {data.research.hybrid_verification && <>
                        <th align="left">SGP4 before</th>
                        <th align="left">Hybrid after</th>
                      </>}

                    </tr>
                  </thead>

                  <tbody>

                    {data.research.maneuver_effectiveness
                      .map(r => (

                        <tr
                          key={
                            r.cluster_id + ':' +
                            r.objects.join(':')
                          }
                          style={{
                            borderBottom:
                              '1px solid rgba(148,163,184,0.15)'
                          }}
                        >

                          <td style={{padding: '10px 4px'}}>

                            <strong>{r.cluster_id}</strong>

                            <br/>

                            <small>
                              {r.objects.join(' / ')}
                            </small>

                          </td>

                          <td>
                            {Number.isFinite(r.j2_before_km)
                              ? r.j2_before_km.toFixed(3)
                              : 'Unavailable'}
                          </td>

                          <td style={{
                            color: r.j2_target_met
                              ? '#22c55e'
                              : 'inherit'
                          }}>
                            {r.j2_after_km.toFixed(3)}
                          </td>

                          {data.research.hybrid_verification && <>

                            <td>
                              {Number.isFinite(r.sgp4_before_km)
                                ? r.sgp4_before_km.toFixed(3)
                                : 'Unavailable'}
                            </td>

                            <td style={{color: '#22c55e'}}>
                              {r.hybrid_after_km.toFixed(3)}
                            </td>

                          </>}

                        </tr>

                      ))}

                  </tbody>

                </table>

              </div>

            ) : <p>No selected maneuver results.</p>}

          <details style={{marginTop: 16}}>

            <summary style={{cursor: 'pointer'}}>
              Research benchmarks and computational efficiency
            </summary>

            <div style={grid}>

              <Metric
                label="Combinations in nonempty domains"
                value={
                  data.research.retained_combinations
                    .toLocaleString()
                }
              />

              <Metric
                label="Full compatibility matrix entries"
                value={
                  data.research.full_compatibility_matrix_entries
                }
              />

              <Metric
                label="Actual compatibility checks"
                value={
                  data.research.actual_compatibility_checks
                }
              />

              <Metric
                label="Global search nodes"
                value={data.result.statistics?.nodes ?? 0}
              />

            </div>

            <p className="panel-note">
              Compatibility entry counts compare lazy evaluation
              with full matrix construction, not runtime.
            </p>

            {data.research.screening_benchmark && <>

              <h3>Spatial screening benchmark</h3>

              <p className="panel-note">
                Saved benchmark: {
                  data.research.screening_benchmark.analysis_name
                }. Median search time across three repetitions.
                Shared SGP4 propagation excluded.
              </p>

              {data.research.screening_benchmark.results
                .map(r => (

                  <div
                    key={r.objects}
                    style={{...tile, marginTop: 10}}
                  >

                    <strong>
                      {r.objects.toLocaleString()} objects
                      {' | KDTree speedup: '}
                      {r.speedup.toFixed(2)}x
                    </strong>

                    {[
                      ['Brute force', 'A_BRUTE_FORCE'],
                      ['KDTree', 'B_KDTREE'],
                      ['Radial + KDTree', 'C_RADIAL_KDTREE']
                    ].map(([label, key]) => (

                      <div key={key} style={{marginTop: 10}}>

                        <div style={{
                          display: 'flex',
                          justifyContent: 'space-between'
                        }}>

                          <small>{label}</small>

                          <small>
                            {r.median_seconds[key].toFixed(3)} s
                          </small>

                        </div>

                        <div style={{
                          height: 12,
                          marginTop: 4,
                          borderRadius: 4,
                          background: 'rgba(148,163,184,0.12)',
                          overflow: 'hidden'
                        }}>

                          <div style={{
                            height: '100%',
                            borderRadius: 4,

                            background: key === 'B_KDTREE'
                              ? '#22c55e'
                              : '#64748b',

                            width: `${
                              100 * r.median_seconds[key] /
                              Math.max(
                                ...Object.values(r.median_seconds)
                              )
                            }%`
                          }}/>

                        </div>

                      </div>

                    ))}

                    <p className="panel-note">
                      Sampled-pair agreement:
                      {' '}
                      {r.exact_agreement ? '100%' : 'Failed'}
                    </p>

                  </div>

                ))}

            </>}

            {data.research.altitude_benchmark && <>

              <h3 style={{marginTop: 18}}>
                Propagation sensitivity
              </h3>

              <p className="panel-note">
                Saved SGP4 versus J2 benchmark.
                {' '}
                {data.research.altitude_benchmark.sample_count}
                {' objects. Source: '}
                {data.research.altitude_benchmark.analysis_name}.
                Position disagreement is not absolute
                prediction error or isolated atmospheric drag.
              </p>

              {data.research.altitude_benchmark.bands
                .map(r => (

                  <div
                    key={r.band.join(':')}
                    style={{...tile, marginTop: 8}}
                  >

                    <strong>
                      {r.band.join(' to ')} km altitude
                    </strong>

                    <p style={{fontSize: 13}}>
                      After {r.minutes} minutes:
                      {' | Median: '}
                      {r.median_km.toFixed(3)} km
                      {' | Maximum: '}
                      {r.maximum_km.toFixed(3)} km
                    </p>

                  </div>

                ))}

            </>}

          </details>

          <h3 style={{marginTop: 20}}>
            Hybrid physics verification
          </h3>

          {data.research.hybrid_verification
            ? (

              <div style={tile}>

                <strong style={{color: '#22c55e'}}>
                  Saved retained-space verification passed
                </strong>

                <div style={grid}>

                  <Metric
                    label="Internal checks passed"
                    value={
                      data.research.hybrid_verification
                        .internal_checks
                    }
                  />

                  <Metric
                    label="Cross-cluster checks passed"
                    value={
                      data.research.hybrid_verification
                        .cross_checks
                    }
                  />

                  <Metric
                    label="Cost lower bound"
                    value={
                      data.research.hybrid_verification
                        .lower_bound_m_s + ' m/s'
                    }
                  />

                  <Metric
                    label="Verified minimum cost"
                    value={
                      data.research.hybrid_verification
                        .verified_cost_m_s + ' m/s'
                    }
                  />

                </div>

                <p style={{fontSize: 13}}>

                  Outside objects:
                  {' '}
                  {data.research.hybrid_verification
                    .outside_objects.toLocaleString()}

                  {' | Candidates screened: '}

                  {data.research.hybrid_verification
                    .outside_candidates}

                  {' | Detected conflicts: '}

                  {data.research.hybrid_verification
                    .outside_conflicts}

                  {' | Unknown: '}

                  {data.research.hybrid_verification
                    .outside_unknown}

                </p>

                <p className="panel-note">

                  One complete combination verified.
                  Its cost equals the retained-space lower bound.
                  This standalone research benchmark matches
                  the displayed analysis run.
                  Hybrid verification is not part of automatic
                  live execution.

                </p>

              </div>

            ) : (

              <p className="panel-note">

                No matching saved hybrid verification for this run.
                Current maneuver results use J2 propagation.

              </p>

            )}

        </>}


        <details style={{marginTop: 16}}>

          <summary style={{cursor: 'pointer'}}>
            Inspect cluster results
          </summary>

          {data.clusters.map(cluster => (

            <div
              key={cluster.cluster_id}
              style={{...tile, marginTop: 10}}
            >

              <strong>{cluster.cluster_id}</strong>

              <p style={{fontSize: 13}}>

                Members: {cluster.members.join(', ')}

                <br/>

                Alternatives: {cluster.alternative_count}

                <br/>

                Local status: {formatStatus(cluster.status)}

                <br/>

                Selected: {
                  cluster.selected_alternative?.alternative_id
                  || 'None'
                }

              </p>

              {cluster.selected_alternative
                ?.internal_pair_results?.map(pair => (

                  <small
                    key={pair.objects.join(':')}
                    style={{display: 'block'}}
                  >

                    {pair.objects.join(' / ')}

                    {' | Minimum separation: '}

                    {pair.distance.toFixed(3)} km

                  </small>

              ))}

            </div>

          ))}

        </details>

        <details style={{marginTop: 12}}>

          <summary style={{cursor: 'pointer'}}>
            Computational search statistics
          </summary>

          <div style={grid}>

            {Object.entries(data.result.statistics || {})
              .map(([label, value]) => (

                <Metric
                  key={label}
                  label={formatStatus(label)}
                  value={value}
                />

              ))}

          </div>

        </details>

        <p className="panel-note" style={{marginTop: 16}}>
          Experimental optimization over selected clusters and
          retained candidates. Delta-v is a propellant cost proxy.
          Outside screening uses sampled and refined geometric
          distances. No collision probability, continuous detection
          guarantee, confirmed maneuver capability or operational
          authorization. Safety remains undetermined.
        </p>

      </>}

    </section>

  );
}
