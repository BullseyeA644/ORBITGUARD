import { useEffect, useState } from "react";
import {
  Activity,
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronRight,
  CircleDot,
  Clock3,
  Database,
  Eye,
  EyeOff,
  Fingerprint,
  Gauge,
  LockKeyhole,
  Orbit,
  RadioTower,
  RefreshCw,
  Satellite,
  ShieldCheck,
  SlidersHorizontal,
  Wifi,
  WifiOff,
} from "lucide-react";
import { getJson } from "./api";
import OrbitViewer from "./OrbitViewer";
import SecondaryScreeningPanel from "./SecondaryScreeningPanel";
import MultiSourceAssessmentPanel from "./MultiSourceAssessmentPanel";
import RealGpCatalogPanel from "./RealGpCatalogPanel";
// import MlManeuverPanel from './MlManeuverPanel';
import TrafficOverview from "./TrafficOverview";
import { objectCode } from "./satelliteIdentity";
import {
  caseTitles,
  operatorSatellite,
  pairName,
  selectedPair,
} from "./selectedPair";
import ManeuverPlanner from "./ManeuverPlanner";
import EventManager from "./EventManager";
import { caseView, screeningView, windowView } from "./screening";

import ResearchCdmPanel from "./ResearchCdmPanel";
import GpTemporalPanel from './GpTemporalPanel';
import DemoJourney from './DemoJourney';

const DEFAULT_EVENT_ID = "DEMO-001";
const POLL_MS = 3000;
const operators = [
  { id: "operator_a", short: "A", name: "Operator A", norad: 10001 },
  { id: "operator_b", short: "B", name: "Operator B", norad: 10002 },
];

function formatDate(iso, short = false) {
  if (!iso) return "—";
  const value = new Date(iso);
  if (Number.isNaN(value.getTime())) return "—";
  return short
    ? value.toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : value.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}
function kmToMeters(km) {
  return typeof km === "number" && Number.isFinite(km)
    ? (km * 1000).toFixed(3)
    : "—";
}
function mps(kms) {
  return typeof kms === "number" && Number.isFinite(kms)
    ? (kms * 1000).toFixed(4)
    : "—";
}
function titleCase(value) {
  return String(value || "unknown").replaceAll("_", " ");
}
function differenceText(km) {
  if (typeof km !== "number") return "—";
  const m = km * 1000;
  return `${m > 0 ? "+" : ""}${m.toFixed(3)} m`;
}
function Badge({ children, tone = "neutral" }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}
function Logo() {
  return (
    <span className="logo-symbol" aria-hidden="true">
      <span className="logo-orbit" />
      <span className="logo-center" />
      <span className="logo-dot" />
    </span>
  );
}

function useOperatorFeed(operator, key, eventId, refreshToken) {
  const [snapshot, setSnapshot] = useState(null);
  const [state, setState] = useState({ status: "idle", message: "" });

  useEffect(() => {
    setSnapshot(null);
    if (!key) {
      setState({
        status: "idle",
        message: "Enter your operator API key to connect.",
      });
      return undefined;
    }
    let disposed = false;
    let busy = false;
    let version = null;
    const controller = new AbortController();
    setState({ status: "connecting", message: "Checking operator access…" });

    async function refresh() {
      if (busy || disposed) return;
      busy = true;
      try {
        if (version === null) {
          const me = await getJson("/me", key, controller.signal);
          if (me?.operator_id !== operator.id) {
            throw new Error(
              `This API key belongs to ${titleCase(me?.operator_id)}. Select the matching operator.`,
            );
          }
        }
        const event = await getJson(
          `/events/${eventId}`,
          key,
          controller.signal,
        );
        if (version !== null && event.version === version) {
          if (!disposed)
            setState({
              status: "live",
              message: "Live, checking every 3 seconds",
            });
          return;
        }
        const [analysis, intents] = await Promise.all([
          getJson(`/events/${eventId}/analysis`, key, controller.signal),
          getJson(`/events/${eventId}/intents`, key, controller.signal),
        ]);
        if (
          analysis.event_version !== event.version ||
          intents.event_version !== event.version ||
          analysis.event_id !== event.event_id
        ) {
          throw new Error(
            "Event changed while loading. Retrying on the next poll.",
          );
        }
        if (!disposed) {
          version = event.version;
          setSnapshot({
            event,
            analysis,
            intents,
            operatorId: operator.id,
            checkedAt: new Date().toISOString(),
          });
          setState({
            status: "live",
            message: "Live, checking every 3 seconds",
          });
        }
      } catch (error) {
        if (!disposed && error.name !== "AbortError") {
          setState({
            status: "error",
            message: error.message || "Unable to connect to the API.",
          });
        }
      } finally {
        busy = false;
      }
    }

    refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => {
      disposed = true;
      controller.abort();
      clearInterval(timer);
    };
  }, [operator.id, key, eventId, refreshToken]);

  return { snapshot, state };
}

function OperatorSwitcher({ selected, onSelect }) {
  return (
    <div className="operator-toggle" role="group" aria-label="Select operator">
      {operators.map((op) => (
        <button
          type="button"
          key={op.id}
          className={`operator-choice ${selected === op.id ? "active" : ""}`}
          aria-pressed={selected === op.id}
          onClick={() => onSelect(op.id)}
        >
          <span className="operator-initial">{op.short}</span>
          <span>{op.name}</span>
        </button>
      ))}
    </div>
  );
}

function Metric({ icon: Icon, label, value, sub, accent }) {
  return (
    <div className="metric-card">
      <div className="metric-top">
        <span>{label}</span>
        <Icon size={17} strokeWidth={1.75} />
      </div>
      <div className={`metric-value ${accent ? "accent-text" : ""}`}>
        {value}
      </div>
      <div className="metric-sub">{sub}</div>
    </div>
  );
}

function ScenarioBars({ cases, analysis, pair }) {
  const merged = caseTitles(pair).map((item) => ({
    ...item,
    data: cases.find((c) => c.case === item.key),
  }));
  const distances = merged
    .map((c) => c.data?.closest_approach?.miss_distance_km)
    .filter((val) => typeof val === "number" && Number.isFinite(val));
  const max = Math.max(0.001, ...distances);
  return (
    <div className="scenario-list">
      {merged.map((item) => {
        const data = item.data;
        const closest = data?.closest_approach;
        const available = data?.available && closest;
        const width = available
          ? Math.max(2, (closest.miss_distance_km / max) * 100)
          : 0;
        const isBoth = item.key === "both";
        const effect = caseView(analysis, item.key);
        return (
          <div
            className={`scenario-row ${isBoth ? "scenario-both" : ""}`}
            key={item.key}
          >
            <div className="scenario-row-heading">
              <div className="scenario-name-row">
                <span className="scenario-index">{item.marker}</span>
                <div>
                  <div className="scenario-title">{item.title}</div>
                  <div className="scenario-subtitle">{item.subtitle}</div>
                </div>
              </div>
              <div className="scenario-distance">
                {available ? (
                  <>
                    <strong>{kmToMeters(closest.miss_distance_km)}</strong>
                    <span>m</span>
                  </>
                ) : (
                  <span className="muted">Unavailable</span>
                )}
              </div>
            </div>
            <div
              className="bar-track"
              aria-label={
                available
                  ? `${kmToMeters(closest.miss_distance_km)} meters`
                  : "Unavailable"
              }
            >
              <span
                className={`bar-fill ${isBoth ? "bar-fill-both" : ""}`}
                style={{ width: `${width}%` }}
              />
            </div>
            <div className="scenario-foot">
              <span>
                {available
                  ? `Δ from baseline ${differenceText(data.miss_distance_change_from_neither_km)}`
                  : effect.reason || "Requires a planned maneuver"}
              </span>
              {available && closest.tca_at_window_boundary && (
                <span className="boundary-label">
                  <CircleDot size={12} /> Window boundary
                </span>
              )}
            </div>
            {available && (
              <div className="scenario-effect-line">
                <span className={`effect-pill effect-${effect.tone}`}>
                  {effect.label}
                </span>
                {effect.preliminary && (
                  <span className="preliminary-hint">
                    Preliminary comparison
                  </span>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function AnalysisTable({ cases, analysis, pair }) {
  return (
    <div className="table-scroller">
      <table>
        <thead>
          <tr>
            <th>SCENARIO</th>
            <th>MISS DISTANCE</th>
            <th>REL. SPEED</th>
            <th>TCA (LOCAL)</th>
            <th>STATUS</th>
          </tr>
        </thead>
        <tbody>
          {caseTitles(pair).map((row) => {
            const item = cases.find((c) => c.case === row.key);
            const closest = item?.closest_approach;
            const effect = caseView(analysis, row.key);
            return (
              <tr key={row.key}>
                <td className="table-primary">{row.title}</td>
                <td>
                  {closest ? `${kmToMeters(closest.miss_distance_km)} m` : "—"}
                </td>
                <td>
                  {closest ? `${mps(closest.relative_speed_km_s)} m/s` : "—"}
                </td>
                <td>{closest ? formatDate(closest.tca_utc, true) : "—"}</td>
                <td>
                  {!item?.available ? (
                    <Badge>Unavailable</Badge>
                  ) : closest?.tca_at_window_boundary ? (
                    <Badge tone="warning">Boundary TCA</Badge>
                  ) : closest?.tca_at_burn_boundary ? (
                    <Badge tone="warning">Burn boundary</Badge>
                  ) : (
                    <Badge tone="teal">Inside window</Badge>
                  )}
                  <div className="table-effect">
                    {effect.label}
                    {effect.preliminary ? " · preliminary" : ""}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ScreeningPanel({ analysis, onRefresh }) {
  const screening = screeningView(analysis);
  const window = windowView(analysis);
  const displayMeters = (value) =>
    value === null || value === undefined ? "—" : `${value.toFixed(3)} m`;
  return (
    <section
      className="panel screening-panel"
      aria-label="Conjunction screening assessment"
    >
      <div className="panel-heading">
        <div>
          <span className="eyebrow eyebrow-small">
            SCREENING BEFORE MANEUVER PLANNING
          </span>
          <h2>Encounter assessment</h2>
          <p>
            Assessment uses the original no-burn trajectory. Operator intents
            remain what-if evaluations.
          </p>
        </div>
        <button
          type="button"
          className="refresh-analysis"
          onClick={onRefresh}
          title="Fetch fresh analysis, even if the event version did not change"
        >
          <RefreshCw size={14} /> Refresh analysis
        </button>
      </div>
      <div className="screening-main">
        <div className="screening-status">
          <span
            className={`screening-status-icon status-tone-${screening.tone}`}
          >
            <ShieldCheck size={20} />
          </span>
          <div>
            <span className="screening-kicker">SCREENING STATUS</span>
            <h3>{screening.label}</h3>
            <p>{screening.explanation || screening.guidance}</p>
          </div>
        </div>
        <div className="screening-facts">
          <div>
            <span>NO-BURN MISS DISTANCE</span>
            <strong>{displayMeters(screening.baselineM)}</strong>
          </div>
          <div>
            <span>DEMO THRESHOLD</span>
            <strong>{displayMeters(screening.thresholdM)}</strong>
          </div>
          <div>
            <span>ENCOUNTER WINDOW</span>
            <strong>
              {window.minutes === null || window.minutes === undefined
                ? "—"
                : `${window.minutes} min`}
            </strong>
          </div>
          <div>
            <span>WINDOW CHECK</span>
            <strong>{window.label}</strong>
          </div>
        </div>
      </div>
      <div className="screening-footer">
        <div>
          <CircleDot size={16} />
          <span>
            {screening.guidance}{" "}
            {window.present && window.fixed
              ? "Window is fixed across intent revisions."
              : ""}
          </span>
        </div>
        <div>
          <LockKeyhole size={16} />
          <span>
            No maneuver is automatically approved or commanded by this demo.
          </span>
        </div>
      </div>
    </section>
  );
}

function IntentList({ intents, currentOperator }) {
  if (!intents?.length)
    return (
      <div className="empty-small">
        No maneuver intents have been submitted.
      </div>
    );
  return (
    <div className="intent-list">
      {intents.map((intent) => (
        <div className="intent-entry" key={intent.intent_id}>
          <div className="intent-head">
            <span className="intent-satellite">
              <Satellite size={14} /> {objectCode(intent.norad_id)} · NORAD{" "}
              {intent.norad_id}
            </span>
            <Badge
              tone={
                intent.status === "withdrawn" || intent.status === "archived"
                  ? "neutral"
                  : "teal"
              }
            >
              {intent.status}
            </Badge>
          </div>
          <div className="intent-main">
            <span>{titleCase(intent.direction)}</span>
            <strong>
              {intent.delta_v_m_s} <small>m/s</small>
            </strong>
          </div>
          <div className="intent-details">
            <span>
              {intent.operator_id === currentOperator
                ? "Your satellite"
                : `Shared from ${titleCase(intent.operator_id)}`}
            </span>
            <span>{formatDate(intent.planned_at_utc)}</span>
          </div>
        </div>
      ))}
    </div>
  );
}

export default function App() {
  const [selected, setSelected] = useState("operator_a");
  const [selectedEventId, setSelectedEventId] = useState(DEFAULT_EVENT_ID);
  const [draftKeys, setDraftKeys] = useState({
    operator_a: "",
    operator_b: "",
  });
  const [activeKeys, setActiveKeys] = useState({
    operator_a: "",
    operator_b: "",
  });
  const [showKey, setShowKey] = useState(false);
  const [refreshToken, setRefreshToken] = useState(0);
  const operator = operators.find((op) => op.id === selected);
  const { snapshot: latestSnapshot, state } = useOperatorFeed(
    operator,
    activeKeys[selected],
    selectedEventId,
    refreshToken,
  );
  // Never render a previous event's analysis while the newly selected event loads.
  const snapshot =
    latestSnapshot?.event?.event_id === selectedEventId &&
    latestSnapshot?.operatorId === selected
      ? latestSnapshot
      : null;
  const { event, analysis, intents, checkedAt } = snapshot || {};
  const pair = selectedPair(event);
  const editableNorad = operatorSatellite(event, selected);
  const activeCount = (intents?.intents || []).filter(
    (intent) => intent.status !== "withdrawn" && intent.status !== "archived",
  ).length;
  const cases = analysis?.cases || [];
  const statusText =
    state.status === "live"
      ? "Connected"
      : state.status === "connecting"
        ? "Connecting"
        : state.status === "error"
          ? "Connection issue"
          : "Not connected";

  function switchOperator(operatorId) {
    setSelected(operatorId);
    setShowKey(false);
  }
  function connect(eventObject) {
    eventObject.preventDefault();
    setActiveKeys((prev) => ({
      ...prev,
      [selected]: draftKeys[selected].trim(),
    }));
  }
  function disconnect() {
    setActiveKeys((prev) => ({ ...prev, [selected]: "" }));
    setDraftKeys((prev) => ({ ...prev, [selected]: "" }));
  }

  return (
    <div className="app-layout">
      <aside className="sidebar">
        <div className="brand">
          <Logo />
          <div>
            <div className="brand-title">
              ORBITGUARD<span className="brand-dot">.</span>
            </div>
            <div className="brand-subtitle">SPACE TRAFFIC INTELLIGENCE</div>
          </div>
        </div>
        <div className="sidebar-label">WORKSPACE</div>
        <div className="sidebar-active">
          <Orbit size={18} />
          <span>Coordination overview</span>
          <ChevronRight size={16} />
        </div>
        <div className="sidebar-divider" />
        <div className="sidebar-label">ACTIVE EVENT</div>
        <div className="sidebar-event">
          <span className="side-event-ring">
            <CircleDot size={17} />
          </span>
          <div>
            <strong>{selectedEventId}</strong>
            <small>10-object traffic · {pairName(event)} coordination</small>
          </div>
        </div>
        <div className="sidebar-divider" />
        <div className="sidebar-label">OPERATOR ACCESS</div>
        <div className="sidebar-operator-box">
          <OperatorSwitcher selected={selected} onSelect={switchOperator} />
          <p>
            Each operator uses its own API key. Both access the shared event.
          </p>
        </div>
        <div className="sidebar-spacer" />
        <div className="sidebar-footer">
          <ShieldCheck size={19} />
          <div>
            <strong>Local prototype</strong>
            <span>Synthetic orbital scenario</span>
          </div>
        </div>
      </aside>

      <div className="page-area">
        <header className="header">
          <div className="breadcrumb">
            <span>Workspace</span>
            <ChevronRight size={15} />
            <strong>Coordination</strong>
          </div>
          <div className="header-right">
            <div className={`status-indicator status-${state.status}`}>
              <span />
              {statusText}
            </div>
            <span className="header-separator" />
            <div className="header-user">
              <span className="user-avatar">{operator.short}</span>
              <span>{operator.name}</span>
            </div>
          </div>
        </header>

        <main className="main-content">
          <div className="page-intro">
            <div>
              <div className="eyebrow">
                <RadioTower size={14} /> OPERATOR INTENT COORDINATION{" "}
                <span className="eyebrow-line" />
              </div>
              <h1>
                Shared conjunction analysis
                <span className="headline-period">.</span>
              </h1>
              <p>
                Monitor planned maneuvers, compare orbital scenarios, and keep
                both operators aligned.
              </p>
            </div>
            <div className="top-tag">
              <Activity size={16} />
              <span>EVENT {selectedEventId}</span>
            </div>
          </div>

          <div className="notice">
            <div className="notice-icon">
              <CircleDot size={18} />
            </div>
            <div>
              <strong>Controlled research environment</strong>
              <span>
                The shared A/B event uses synthetic GCRS orbits and two-body propagation.
                Real CelesTrak screening and research CDM/ML appear in separate sections.
                Geometric miss distance is not collision probability or operational clearance.
              </span>
            </div>
          </div>

          <div className="access-panel">
            <div className="access-copy">
              <div className="panel-emoji">
                <Fingerprint size={19} />
              </div>
              <div>
                <strong>{operator.name} session</strong>
                <span>
                  Your satellite in this event:{" "}
                  {editableNorad
                    ? `${objectCode(editableNorad)} (NORAD ${editableNorad})`
                    : "—"}
                  . Credentials stay in this browser tab's memory.
                </span>
              </div>
            </div>
            <form className="credential-form" onSubmit={connect}>
              <label className="visually-hidden" htmlFor="api-key">
                Operator API key
              </label>
              <div className="secret-input">
                <LockKeyhole size={15} />
                <input
                  id="api-key"
                  autoComplete="off"
                  spellCheck="false"
                  type={showKey ? "text" : "password"}
                  placeholder="Paste X-Operator-Key"
                  value={draftKeys[selected]}
                  onChange={(e) =>
                    setDraftKeys((prev) => ({
                      ...prev,
                      [selected]: e.target.value,
                    }))
                  }
                />
                <button
                  type="button"
                  className="secret-toggle"
                  title={showKey ? "Hide key" : "Show key"}
                  aria-label={showKey ? "Hide key" : "Show key"}
                  onClick={() => setShowKey((v) => !v)}
                >
                  {showKey ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
              <button
                className="primary-button"
                type="submit"
                disabled={!draftKeys[selected].trim()}
              >
                {activeKeys[selected] ? "Reconnect" : "Connect"}
                <ArrowRight size={15} />
              </button>
              {activeKeys[selected] && (
                <button
                  className="ghost-button"
                  type="button"
                  onClick={disconnect}
                >
                  Disconnect
                </button>
              )}
            </form>
          </div>

          <DemoJourney
            connected={!!snapshot}
            operatorName={operator.name}
            eventId={selectedEventId}
          />

          {activeKeys[selected] && (
            <div id="coordination-demo">
            <EventManager
              apiKey={activeKeys[selected]}
              operatorId={selected}
              eventId={selectedEventId}
              onSelect={setSelectedEventId}
              onRerun={() => setRefreshToken((n) => n + 1)}
            />
            </div>
          )}

          {state.status === "error" && (
            <div className="error-banner" role="alert">
              <WifiOff size={18} />
              <span>
                {state.message}. Check your key and confirm FastAPI is running
                on port 8000.
              </span>
            </div>
          )}

          {!snapshot && (
            <div className="empty-panel">
              <div className="empty-icon">
                {activeKeys[selected] ? (
                  <RefreshCw className="spinner" size={30} />
                ) : (
                  <Satellite size={30} />
                )}
              </div>
              <h2>
                {activeKeys[selected]
                  ? "Loading selected event"
                  : "Connect to view live analysis"}
              </h2>
              <p>
                {activeKeys[selected]
                  ? `Loading ${selectedEventId} and its matching orbital trajectory. Previous event data stays hidden.`
                  : "Enter the selected operator’s API key above. The dashboard updates every three seconds after connecting."}
              </p>
            </div>
          )}

          {snapshot && (
            <>
              <div className="metrics-grid">
                <Metric
                  icon={CircleDot}
                  label="SHARED EVENT"
                  value={event?.event_id || selectedEventId}
                  sub="Synthetic conjunction"
                />
                <Metric
                  icon={RefreshCw}
                  label="EVENT VERSION"
                  value={`v${event?.version ?? "—"}`}
                  sub="Changes after intent updates"
                  accent
                />
                <Metric
                  icon={Satellite}
                  label="ACTIVE INTENTS"
                  value={`${activeCount}`}
                  sub="Across both operators"
                />
                <Metric
                  icon={Clock3}
                  label="LAST UPDATE"
                  value={formatDate(checkedAt, true)}
                  sub="Auto-check every 3 seconds"
                />
              </div>

              <TrafficOverview
                eventId={selectedEventId}
                eventVersion={event?.version}
                selectedPair={pair}
                apiKey={activeKeys[selected]}
                onOpenCoordination={() =>
                  document
                    .getElementById("maneuver-planning")
                    ?.scrollIntoView({ behavior: "smooth", block: "start" })
                }
              />

              <ScreeningPanel
                analysis={analysis}
                onRefresh={() => setRefreshToken((value) => value + 1)}
              />

              <div id="maneuver-planning">
                {editableNorad ? (
                  <ManeuverPlanner
                    key={`${selected}:${selectedEventId}:${editableNorad}`}
                    operatorId={selected}
                    noradId={editableNorad}
                    apiKey={activeKeys[selected]}
                    snapshot={snapshot}
                  />
                ) : (
                  <div className="error-banner">
                    This event does not have a valid operator-owned satellite
                    pair.
                  </div>
                )}
              </div>

              <OrbitViewer
                key={`${selected}:${selectedEventId}`}
                pair={pair}
                eventId={selectedEventId}
                operatorId={selected}
                apiKey={activeKeys[selected]}
                analysis={analysis}
              />

              <div id="four-case-results" className="content-grid">
                <section className="panel scenarios-panel">
                  <div className="panel-heading">
                    <div>
                      <span className="eyebrow eyebrow-small">
                        GEOMETRIC SCREENING
                      </span>
                      <h2>Four-case comparison</h2>
                      <p>
                        What-if plans compared against the unchanged no-burn
                        baseline.
                      </p>
                    </div>
                    <Badge tone="teal">
                      <Wifi size={12} /> Live event
                    </Badge>
                  </div>
                  <ScenarioBars cases={cases} analysis={analysis} pair={pair} />
                  <div className="panel-note">
                    <Gauge size={16} />
                    <span>
                      Scenario differences show geometry in the fixed window,
                      not collision probability. Boundary and burn-time TCAs
                      require further review.
                    </span>
                  </div>
                </section>
                <section className="panel context-panel">
                  <div className="panel-heading">
                    <div>
                      <span className="eyebrow eyebrow-small">
                        EVENT CONTEXT
                      </span>
                      <h2>Shared orbital view</h2>
                      <p>Same event version for both clients.</p>
                    </div>
                    <SlidersHorizontal size={18} className="light-icon" />
                  </div>
                  <div className="orbital-context-note">
                    <Orbit size={24} />
                    <span>
                      The interactive 3D orbital viewer above shows propagated
                      positions for this shared event.
                    </span>
                  </div>
                  <div className="context-grid">
                    <div>
                      <span>REFERENCE FRAME</span>
                      <strong>{analysis?.reference_frame || "—"}</strong>
                    </div>
                    <div>
                      <span>MODEL</span>
                      <strong>Two-body numerical</strong>
                    </div>
                    <div>
                      <span>OBJECT {pair?.aCode || "A"}</span>
                      <strong>
                        {objectCode(event?.object_a_norad_id)} · NORAD{" "}
                        {event?.object_a_norad_id}
                      </strong>
                    </div>
                    <div>
                      <span>OBJECT {pair?.bCode || "B"}</span>
                      <strong>
                        {objectCode(event?.object_b_norad_id)} · NORAD{" "}
                        {event?.object_b_norad_id}
                      </strong>
                    </div>
                  </div>
                  <div className="window-summary">
                    <Clock3 size={15} />
                    <div>
                      <span>
                        EVALUATION WINDOW{" "}
                        {analysis?.evaluation_window
                          ?.window_identical_across_intent_revisions === true
                          ? "· FIXED BETWEEN VERSIONS"
                          : ""}
                      </span>
                      <strong>
                        {formatDate(analysis?.evaluation_start_utc)}{" "}
                        <ArrowRight size={13} />{" "}
                        {formatDate(analysis?.evaluation_end_utc)}
                      </strong>
                    </div>
                  </div>
                </section>
              </div>

              <section className="panel table-panel">
                <div className="panel-heading">
                  <div>
                    <span className="eyebrow eyebrow-small">
                      SIMULATION RESULTS
                    </span>
                    <h2>Closest approach details</h2>
                  </div>
                  <Badge>Version {event?.version}</Badge>
                </div>
                <AnalysisTable cases={cases} analysis={analysis} pair={pair} />
              </section>
              <SecondaryScreeningPanel
                key={`${selected}:${selectedEventId}`}
                eventId={selectedEventId}
                eventVersion={event?.version}
                apiKey={activeKeys[selected]}
              />
              <MultiSourceAssessmentPanel
                key={`multisource:${selected}:${selectedEventId}`}
                eventId={selectedEventId}
                eventVersion={event?.version}
                apiKey={activeKeys[selected]}
              />
              <div id="real-gp-section" className="demo-section-intro">
                <span>REAL CelesTrak GP INPUTS</span>
                <h2>Real orbital data and SGP4 screening</h2>
                <p>Public station elements, independently screened. No link to the synthetic maneuver scenario above.</p>
              </div>
              <RealGpCatalogPanel apiKey={activeKeys[selected]} />

              <div id="research-pc-section" className="demo-section-intro">
                <span>RESEARCH ONLY</span>
                <h2>Separate research assessments</h2>
                <p>Supplied CDM collision-probability estimates and experimental temporal ML do not control the shared maneuvers.</p>
              </div>
              <ResearchCdmPanel apiKey={activeKeys[selected]} />
              <GpTemporalPanel apiKey={activeKeys[selected]} />

              <section id="shared-plans" className="panel intents-panel">
                <div className="panel-heading">
                  <div>
                    <span className="eyebrow eyebrow-small">SHARED PLANS</span>
                    <h2>Operator maneuver intents</h2>
                    <p>
                      Readable by both participating operators. Ownership
                      controls remain enforced by the backend.
                    </p>
                  </div>
                  <Badge>{intents?.intents?.length || 0} recorded</Badge>
                </div>
                <IntentList
                  intents={intents?.intents}
                  currentOperator={selected}
                />
              </section>
            </>
          )}
          <footer className="footer">
            <span>ORBITGUARD / Research prototype / Local development</span>
            <span>
              <Database size={13} /> API :8000{" "}
              <span className="footer-dot">·</span> Dashboard :5173
            </span>
          </footer>
        </main>
      </div>
    </div>
  );
}
