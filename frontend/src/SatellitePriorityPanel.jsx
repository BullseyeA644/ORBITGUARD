import { useState } from 'react';
import { AlertTriangle, ListOrdered } from 'lucide-react';

export default function SatellitePriorityPanel({ assessment, screening }) {

  const [expanded, setExpanded] = useState(false);

  if (!assessment || !Array.isArray(assessment.satellites)) {
    return null;
  }

  const rows = assessment.satellites;

  const counts = {
    HIGH: 0,
    MEDIUM: 0,
    LOW: 0,
    UNRESOLVED: 0
  };

  for (const row of rows) {
    if (row.priority_level in counts) {
      counts[row.priority_level]++;
    }
  }

  const reviewCount = rows.filter(
    row => row.requires_additional_review
  ).length;

  const unresolved = rows.filter(
    row => row.priority_level === 'UNRESOLVED'
  );

  const scored = rows.filter(
    row => row.priority_score !== null
  );

  const visible = expanded
    ? rows
    : [...scored.slice(0, 5), ...unresolved];

  const colors = {
    HIGH: '#ef4444',
    MEDIUM: '#f59e0b',
    LOW: '#94a3b8',
    UNRESOLVED: '#f59e0b'
  };

  const descriptions = {
    provider_associated: 'Provider associated',
    possible_association: 'Possible association',
    association_conflict: 'Association conflict',
    association_unresolved: 'Association unresolved',
    element_quality_review: 'Element quality review',
    window_edge: 'Window edge',
    close_window_edge: 'Close window edge',
    tca_unresolved: 'TCA unresolved'
  };

  const distance = m => {
    if (!Number.isFinite(m)) return 'N/A';

    return m < 1000
      ? `${m.toFixed(2)} m`
      : `${(m / 1000).toFixed(2)} km`;
  };

  return (
    <section
      aria-label="Satellite screening priority"
      style={{
        border: '1px solid rgba(148,163,184,0.25)',
        borderRadius: 12,
        padding: 16,
        marginTop: 18
      }}
    >

      <div className="rsgp-toolbar">
        <strong style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8
        }}>
          <ListOrdered size={18}/>
          Satellite Screening Priority
        </strong>

        <small>Geometric heuristic</small>
      </div>

      <p className="rgp-note">
        Real CelesTrak orbital inputs.
        {` ${assessment.pairs_considered} complete pairs
        among ${rows.length} propagated objects.`}
        Scores are not collision probabilities.
      </p>

      <div style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(4, minmax(0, 1fr))',
        gap: 8,
        margin: '14px 0'
      }}>
        {Object.entries(counts).map(([level, count]) => (
          <div key={level} style={{
            background: 'rgba(148,163,184,0.08)',
            borderRadius: 8,
            padding: 10,
            textAlign: 'center'
          }}>
            <div style={{
              color: colors[level],
              fontSize: 22,
              fontWeight: 700
            }}>
              {count}
            </div>

            <small>{level}</small>
          </div>
        ))}
      </div>

      <div style={{
        maxHeight: 360,
        overflow: 'auto'
      }}>
        <table style={{
          width: '100%',
          borderCollapse: 'collapse',
          fontSize: 12
        }}>
          <thead>
            <tr>
              <th align="left">Satellite</th>
              <th align="left">Score</th>
              <th align="left">Closest scorable pair</th>
              <th align="left">Review indicators</th>
            </tr>
          </thead>

          <tbody>
            {visible.map(row => (
              <tr
                key={row.norad_id}
                style={{
                  borderBottom:
                    '1px solid rgba(148,163,184,0.15)'
                }}
              >

                <td style={{padding: '12px 5px'}}>
                  <strong>{row.name}</strong>
                  <small style={{
                    display: 'block',
                    opacity: 0.7
                  }}>
                    NORAD {row.norad_id}
                  </small>
                </td>

                <td style={{padding: '12px 5px'}}>
                  <strong style={{
                    color: colors[row.priority_level]
                  }}>
                    {Number.isFinite(row.priority_score)
                      ? row.priority_score.toFixed(2)
                      : 'N/A'}
                  </strong>

                  <small style={{
                    display: 'block',
                    color: colors[row.priority_level]
                  }}>
                    {row.priority_level}
                  </small>
                </td>

                <td style={{padding: '12px 5px'}}>
                  {distance(row.minimum_separation_m)}
                </td>

                <td style={{padding: '12px 5px'}}>
                  {Object.entries(
                    row.review_indicators || {}
                  ).length ? (

                    Object.entries(
                      row.review_indicators
                    ).map(([status, count]) => (
                      <small
                        key={status}
                        style={{display: 'block'}}
                      >
                        {descriptions[status] || status}
                        {`: ${count}`}
                      </small>
                    ))

                  ) : 'None reported'}
                </td>

              </tr>
            ))}
          </tbody>

        </table>
      </div>

      {visible.length < rows.length || expanded ? (
        <button
          type="button"
          className="rgp-refresh"
          onClick={() => setExpanded(v => !v)}
          style={{marginTop: 12}}
        >
          {expanded
            ? 'Show compact view'
            : `Show all ${rows.length} objects`}
        </button>
      ) : null}

      {reviewCount > 0 && (
        <div className="rsgp-warning">
          <AlertTriangle size={17}/>
          <span>
            {reviewCount} objects require additional
            association, element-quality or window review.
            Low priority does not establish safety.
          </span>
        </div>
      )}

      <p className="rgp-note">
        Snapshot: {screening?.fetched_at_utc || 'Unknown'}
        <br/>
        Analysis: {assessment.analysis_start_utc}
        <br/>
        Skipped objects:
        {` ${screening?.skipped_objects?.length ?? 0}`}
        {' | '}
        Omitted by catalogue cap:
        {` ${screening?.objects_omitted_due_to_cap ?? 0}`}
      </p>

      <p className="rgp-note">
        {counts.HIGH === 0
          ? 'No high-priority scorable encounters in this window.'
          : `${counts.HIGH} high-priority objects require review.`}
        {' Automated planning is not enabled yet.'}
      </p>

    </section>
  );
}
