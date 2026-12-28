import { useState } from "react";
import { ArrowRight, ArrowRightLeft, Clock, Search } from "lucide-react";
import { getJourneyPlan } from "../../services/travelToolsApi";
import {
  CategoryPill,
  EmptyState,
  ErrorBanner,
  InfoBanner,
  LoadingBlock,
  StationPicker,
} from "./TravelToolsShared";

function extractCode(val) {
  return String(val || "").trim().toUpperCase().split(/\s+/)[0] || "";
}

function riskBadgeClass(risk) {
  if (risk === "COMFORTABLE") return "t3-badge t3-badge-success";
  if (risk === "TIGHT") return "t3-badge t3-badge-danger";
  return "t3-badge t3-badge-warning";
}

function riskLabel(risk) {
  if (risk === "COMFORTABLE") return "Comfortable Wait";
  if (risk === "TIGHT") return "Short Wait";
  return "Moderate Wait";
}

function UnifiedJourneyCard({ journey, onOpenTool }) {
  const isDirect = journey.num_changes === 0;
  return (
    <article
      className="t3-result-card"
      data-testid="unified-journey-card"
      data-changes={journey.num_changes}
    >
      <div className="t3-result-head">
        <strong className="t3-result-title">
          Journey {journey.journey_index} — {journey.label}
        </strong>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <span className={isDirect ? "t3-badge t3-badge-success" : "t3-badge"}>
            {journey.label}
          </span>
          <span className="t3-badge t3-badge-neutral">
            <Clock size={11} style={{ marginRight: 3, verticalAlign: "middle" }} />
            {journey.total_duration_label || "—"}
          </span>
        </div>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {journey.legs.map((leg, idx) => {
          const transfer = idx > 0 ? journey.transfers[idx - 1] : null;
          return (
            <div key={`${leg.train_number}-${idx}`} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {transfer && (
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    flexWrap: "wrap",
                    padding: "5px 10px",
                    borderRadius: 8,
                    border: "1px dashed var(--t3-border-strong)",
                    background: "var(--t3-surface)",
                    fontSize: 12,
                  }}
                >
                  <span>
                    Change at <strong>{transfer.station_code}</strong> ({transfer.station_name})
                    {transfer.next_day ? " · next day" : ""}
                  </span>
                  <span className={riskBadgeClass(transfer.risk)}>
                    {riskLabel(transfer.risk)} · {transfer.wait_label}
                  </span>
                </div>
              )}

              <div className="t3-meta-row" style={{ justifyContent: "space-between" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <strong>
                    {leg.train_number} · {leg.train_name}
                  </strong>
                  <CategoryPill category={leg.category} color={leg.category_color} />
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                  <span>
                    <strong>{leg.from_code}</strong> {leg.scheduled_departure || "—"}{" "}
                    <ArrowRight size={11} style={{ verticalAlign: "middle" }} />{" "}
                    <strong>{leg.to_code}</strong> {leg.scheduled_arrival || "—"}
                  </span>
                  <span>{leg.duration_label || "—"}</span>
                  {leg.distance_km != null && <span>{leg.distance_km} km</span>}
                  <button
                    type="button"
                    className="t3-btn t3-btn-sm"
                    onClick={() => onOpenTool("train-schedule", { train: leg.train_number })}
                  >
                    Schedule
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </article>
  );
}

export function JourneyPlannerTool({ onOpenTool }) {
  const [from, setFrom] = useState("LKO");
  const [to, setTo] = useState("NLR");
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [maxChanges, setMaxChanges] = useState(4);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [plan, setPlan] = useState(null);

  const runPlan = async (e, overrideFrom, overrideTo) => {
    e?.preventDefault();
    const f = extractCode(overrideFrom ?? from);
    const t = extractCode(overrideTo ?? to);
    if (!f || !t) {
      setError("Enter both origin and destination station codes.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await getJourneyPlan({
        from: f,
        to: t,
        date: date || undefined,
        includeConnecting: maxChanges > 0,
        maxChanges: Number(maxChanges),
        limit: 30,
      });
      setPlan(res);
    } catch (err) {
      setError(err?.response?.data?.detail || "Unable to find journey options.");
      setPlan(null);
    } finally {
      setLoading(false);
    }
  };

  const journeys = plan?.journeys || [];

  return (
    <div className="t3-panel t3-border-glow t3-variant-c">
      <form onSubmit={runPlan} className="t3-form-grid">
        <StationPicker id="jp-from" label="From Station" value={from} onChange={(c) => setFrom(c)} />
        <StationPicker id="jp-to" label="To Station" value={to} onChange={(c) => setTo(c)} />
        <div className="t3-field">
          <label className="t3-label" htmlFor="jp-date">
            Departure Date
          </label>
          <input
            id="jp-date"
            type="date"
            className="t3-input"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
        </div>
        <div className="t3-field">
          <label className="t3-label" htmlFor="jp-changes">
            Max Changes
          </label>
          <select
            id="jp-changes"
            className="t3-select"
            value={maxChanges}
            onChange={(e) => setMaxChanges(Number(e.target.value))}
          >
            <option value={0}>Direct only</option>
            <option value={1}>Up to 1 change</option>
            <option value={2}>Up to 2 changes</option>
            <option value={3}>Up to 3 changes</option>
            <option value={4}>Up to 4 changes</option>
            <option value={5}>Up to 5 changes</option>
          </select>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="t3-btn"
            title="Swap stations"
            onClick={() => {
              const p = from;
              setFrom(to);
              setTo(p);
            }}
          >
            <ArrowRightLeft size={14} />
          </button>
          <button type="submit" className="t3-btn t3-btn-primary" style={{ flex: 1 }}>
            <Search size={14} />
            Plan Journey
          </button>
        </div>
      </form>

      {error && <ErrorBanner message={error} />}
      {loading && <LoadingBlock label="Searching direct and connecting journeys..." />}

      {!loading && plan && (
        <>
          <div className="t3-group">
            <div className="t3-group-header">
              <h3 className="t3-group-title">Available Journeys</h3>
              <span className="t3-group-count">
                {plan.total_journeys} found
                {plan.travel_date_indian ? ` · ${plan.travel_date_indian} (${plan.travel_weekday})` : ""}
              </span>
            </div>

            {journeys.length === 0 ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <EmptyState
                  title="No valid journeys found"
                  subtitle={
                    plan.diagnostics?.note ||
                    "No direct or connecting scheduled journeys matched this date."
                  }
                />
                {(plan.nearby_terminals?.from?.length > 0 || plan.nearby_terminals?.to?.length > 0) && (
                  <div className="t3-banner" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap" }}>
                    <span>Try another terminal in the same city separately:</span>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {(plan.nearby_terminals?.from || []).map((alt) => (
                        <button
                          key={`jp-alt-${alt}`}
                          type="button"
                          className="t3-btn t3-btn-sm"
                          onClick={() => {
                            setFrom(alt);
                            runPlan(null, alt, to);
                          }}
                        >
                          Try {alt} → {extractCode(to)}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <>
                <InfoBanner warn message={plan.disclaimer} />
                <div className="t3-result-list">
                  {journeys.map((j) => (
                    <UnifiedJourneyCard
                      key={`${j.journey_index}-${j.legs.map((l) => l.train_number).join("-")}`}
                      journey={j}
                      onOpenTool={onOpenTool}
                    />
                  ))}
                </div>
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
