import { useEffect, useState } from "react";
import { BarChart3, Search } from "lucide-react";
import {
  compareTrains,
  getPunctualityOverview,
  getSingleTrainAnalytics,
} from "../../services/travelToolsApi";
import { formatDelayDuration } from "../../utils/delayFormatter";
import {
  CategoryPill,
  EmptyState,
  ErrorBanner,
  InfoBanner,
  LoadingBlock,
  TrainPicker,
} from "./TravelToolsShared";

export function TrainComparisonTool() {
  const [trainA, setTrainA] = useState("12301");
  const [trainB, setTrainB] = useState("12302");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [data, setData] = useState(null);

  const runCompare = async (e) => {
    e?.preventDefault();
    const a = String(trainA || "").replace(/\D+/g, "");
    const b = String(trainB || "").replace(/\D+/g, "");
    if (!/^\d{4,6}$/.test(a) || !/^\d{4,6}$/.test(b)) {
      setError("Enter two valid 4–6 digit train numbers.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await compareTrains(a, b);
      setData(res);
    } catch (err) {
      setError(err?.response?.data?.detail || "Unable to compare those trains.");
      setData(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="t3-panel t3-border-glow t3-variant-a">
      <form onSubmit={runCompare} className="t3-form-grid">
        <TrainPicker id="cmp-a" label="First Train" value={trainA} onChange={(v) => setTrainA(v)} />
        <TrainPicker id="cmp-b" label="Second Train" value={trainB} onChange={(v) => setTrainB(v)} />
        <button type="submit" className="t3-btn t3-btn-primary">
          <Search size={14} />
          Compare Trains
        </button>
      </form>

      {error && <ErrorBanner message={error} />}
      {loading && <LoadingBlock label="Comparing both trains..." />}

      {!loading && data && (
        <div className="t3-compare-grid">
          {[data.train_a, data.train_b].map((t) => (
            <article key={t.train_number} className="t3-result-card">
              <div className="t3-result-head">
                <strong className="t3-result-title">
                  {t.train_number} · {t.train_name}
                </strong>
                <CategoryPill category={t.category} color={t.category_color} />
              </div>
              <div className="t3-table-wrap">
                <table className="t3-table">
                  <tbody>
                    <tr><th>Route</th><td>{t.origin_code} → {t.destination_code}</td></tr>
                    <tr><th>Dep / Arr</th><td>{t.departure_time || "—"} / {t.arrival_time || "—"}</td></tr>
                    <tr><th>Travel Time</th><td>{t.duration_label || "—"}</td></tr>
                    <tr><th>Distance</th><td>{t.total_distance_km != null ? `${t.total_distance_km} km` : "—"}</td></tr>
                    <tr><th>Avg Scheduled Speed</th><td>{t.average_speed_kmh != null ? `${t.average_speed_kmh} km/h` : "—"}</td></tr>
                    <tr><th>Scheduled Stops</th><td>{t.total_halts}</td></tr>
                    <tr><th>Running Days</th><td>{t.running_days || "—"}</td></tr>
                    <tr>
                      <th>Recorded Delay Avg</th>
                      <td>
                        {t.historical_punctuality.sample_count > 0 && t.historical_punctuality.average_delay_minutes != null
                          ? `${formatDelayDuration(t.historical_punctuality.average_delay_minutes)} (${t.historical_punctuality.sample_count} trip${t.historical_punctuality.sample_count === 1 ? "" : "s"})`
                          : "No recorded trips yet"}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

export function DelayHistoryTool({ initialTrainNumber = "" }) {
  const [trainNo, setTrainNo] = useState(initialTrainNumber || "12301");
  const [loading, setLoading] = useState(false);
  const [state, setState] = useState("idle"); // idle | available | empty | invalid | unavailable
  const [message, setMessage] = useState("");
  const [record, setRecord] = useState(null);

  const lookup = async (tn = trainNo) => {
    const cleaned = String(tn || "").replace(/\D+/g, "");
    if (!/^\d{4,6}$/.test(cleaned)) {
      setState("invalid");
      setMessage("Enter a valid 4–6 digit train number.");
      setRecord(null);
      return;
    }
    setLoading(true);
    setRecord(null);
    setMessage("");
    try {
      const res = await getSingleTrainAnalytics(cleaned);
      const summary = res?.summary || res || {};
      const count = Number(summary.delay_sample_count ?? 0);
      if (count > 0) {
        setRecord(res);
        setState("available");
      } else {
        setState("empty");
        setMessage(
          `Historical delay records have not been collected for train ${cleaned} yet. This does not mean the train has never been delayed.`
        );
      }
    } catch (err) {
      if (err?.response?.status === 404) {
        setState("empty");
        setMessage(
          `Historical delay records have not been collected for train ${cleaned} yet. This does not mean the train has never been delayed.`
        );
      } else {
        setState("unavailable");
        setMessage("Delay history is temporarily unavailable. Please try again shortly.");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (initialTrainNumber) {
      setTrainNo(initialTrainNumber);
      lookup(initialTrainNumber);
    }
  }, [initialTrainNumber]);

  return (
    <div className="t3-panel t3-border-glow t3-variant-b">
      <InfoBanner message="Shows past delays only where actual trips have been recorded. Missing history never means zero delays." />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          lookup();
        }}
        className="t3-form-grid"
      >
        <TrainPicker id="dh-train" label="Train Number or Name" value={trainNo} onChange={(v) => setTrainNo(v)} />
        <button type="submit" className="t3-btn t3-btn-primary">
          <Search size={14} />
          Check Delay History
        </button>
      </form>

      {loading && <LoadingBlock label="Checking recorded trips..." />}
      {!loading && state === "invalid" && <ErrorBanner message={message} />}
      {!loading && state === "unavailable" && <ErrorBanner message={message} />}
      {!loading && state === "empty" && (
        <EmptyState title="No historical records collected yet" subtitle={message} />
      )}
      {!loading && state === "available" && record && (() => {
        const s = record.summary || record;
        const journeys = Array.isArray(record.journeys) ? record.journeys : [];
        const dates = journeys
          .map((j) => j.journey_date)
          .filter(Boolean)
          .sort();
        return (
          <>
            <div className="t3-kpi-grid">
              <div className="t3-kpi">
                <span className="t3-kpi-label">Recorded Trips</span>
                <span className="t3-kpi-val">{s.total_journeys ?? 0}</span>
                <span className="t3-kpi-sub">
                  {dates.length > 0 ? `${dates[0]} to ${dates[dates.length - 1]}` : "Recorded trips"}
                </span>
              </div>
              <div className="t3-kpi">
                <span className="t3-kpi-label">Delay Observations</span>
                <span className="t3-kpi-val">{s.delay_sample_count ?? 0}</span>
                <span className="t3-kpi-sub">recorded trips</span>
              </div>
              <div className="t3-kpi">
                <span className="t3-kpi-label">Average Delay</span>
                <span className="t3-kpi-val">
                  {formatDelayDuration(s.average_delay_minutes) ?? "—"}
                </span>
                {formatDelayDuration(s.max_delay_minutes) && (
                  <span className="t3-kpi-sub">Max: {formatDelayDuration(s.max_delay_minutes)}</span>
                )}
              </div>
              <div className="t3-kpi">
                <span className="t3-kpi-label">On Time (≤{s.on_time_threshold_minutes ?? 15} min)</span>
                <span className="t3-kpi-val">
                  {s.on_time_percentage != null
                    ? `${s.on_time_percentage}%`
                    : "—"}
                </span>
              </div>
            </div>

            {journeys.length > 0 && (
              <div className="t3-table-wrap">
                <table className="t3-table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Status</th>
                      <th>Recorded Delay</th>
                      <th>Distance</th>
                    </tr>
                  </thead>
                  <tbody>
                    {journeys.map((j) => (
                      <tr key={j.journey_date}>
                        <td>{j.journey_date}</td>
                        <td>{j.journey_status === "COMPLETED" ? "Completed" : j.journey_status === "RUNNING" ? "Running" : "Scheduled"}</td>
                        <td>{formatDelayDuration(j.overall_delay_minutes) ?? "—"}</td>
                        <td>{j.total_distance_km != null ? `${j.total_distance_km} km` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {Number(s.delay_sample_count ?? 0) < 5 && (
              <InfoBanner
                warn
                message="Only a small number of trips have been recorded so far. Treat these averages as an early summary."
              />
            )}
          </>
        );
      })()}
    </div>
  );
}

export function PunctualityStatsTool() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [payload, setPayload] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    getPunctualityOverview(controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setPayload(res);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setError("Punctuality statistics are temporarily unavailable.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, []);

  if (loading) {
    return (
      <div className="t3-panel t3-border-glow t3-variant-c">
        <LoadingBlock label="Loading punctuality and coverage figures..." />
      </div>
    );
  }
  if (error) {
    return (
      <div className="t3-panel t3-border-glow t3-variant-c">
        <ErrorBanner message={error} />
      </div>
    );
  }

  const ds = payload?.delay_statistics || {};
  const nc = payload?.network_coverage || {};
  const samples = Number(ds.delay_sample_count ?? 0);
  const bucketItems = Array.isArray(ds.distribution) ? ds.distribution : [];
  const totalBucketCount = bucketItems.reduce((sum, item) => sum + Number(item.count || 0), 0);

  return (
    <div className="t3-panel t3-border-glow t3-variant-c">
      <div className="t3-kpi-grid">
        <div className="t3-kpi">
          <span className="t3-kpi-label">Network Coverage</span>
          <span className="t3-kpi-val">
            {nc.catalogue_coverage_percentage != null ? `${nc.catalogue_coverage_percentage}%` : "0%"}
          </span>
          <span className="t3-kpi-sub">
            {nc.matched_catalogue_trains ?? 0} of {nc.catalogue_active_trains ?? 0} active trains
          </span>
        </div>
        <div className="t3-kpi">
          <span className="t3-kpi-label">Position Observations</span>
          <span className="t3-kpi-val">
            {Number(nc.total_position_observations ?? 0).toLocaleString()}
          </span>
          <span className="t3-kpi-sub">
            {nc.observation_period_start && nc.observation_period_end
              ? `${nc.observation_period_start} → ${nc.observation_period_end}`
              : `${nc.parquet_days_processed ?? 0} day(s)`}
          </span>
        </div>
        <div className="t3-kpi">
          <span className="t3-kpi-label">Recorded Delay Trips</span>
          <span className="t3-kpi-val">{samples}</span>
          <span className="t3-kpi-sub">across {ds.distinct_trains ?? 0} trains</span>
        </div>
        <div className="t3-kpi">
          <span className="t3-kpi-label">Average / Median Delay</span>
          <span className="t3-kpi-val">
            {formatDelayDuration(ds.average_delay_minutes) ?? "—"}
          </span>
          <span className="t3-kpi-sub">
            {formatDelayDuration(ds.median_delay_minutes)
              ? `Median: ${formatDelayDuration(ds.median_delay_minutes)} · On time ≤${ds.on_time_threshold_minutes ?? 15}m`
              : `On time = ≤${ds.on_time_threshold_minutes ?? 15} min`}
          </span>
        </div>
        <div className="t3-kpi">
          <span className="t3-kpi-label">On-Time Rate</span>
          <span className="t3-kpi-val">
            {ds.on_time_percentage != null ? `${ds.on_time_percentage}%` : "—"}
          </span>
          <span className="t3-kpi-sub">
            {ds.earliest_date && ds.latest_date
              ? `${ds.earliest_date} → ${ds.latest_date}`
              : "Completed trips"}
          </span>
        </div>
      </div>

      {bucketItems.length > 0 && (
        <div className="t3-result-card">
          <strong className="t3-result-title">
            <BarChart3 size={14} style={{ marginRight: 6, verticalAlign: "middle" }} />
            Recorded Delay Breakdown
          </strong>
          <div style={{ display: "flex", flexDirection: "column", gap: 7 }}>
            {bucketItems.map((b) => {
              const pct =
                totalBucketCount > 0
                  ? Math.round((Number(b.count || 0) / totalBucketCount) * 1000) / 10
                  : 0;
              return (
                <div key={b.range || b.bucket} style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 12.2 }}>
                  <span style={{ width: 120, color: "var(--t3-muted)" }}>{b.range || b.bucket}</span>
                  <div style={{ flex: 1, height: 8, borderRadius: 999, background: "var(--t3-surface)", overflow: "hidden" }}>
                    <div
                      style={{
                        width: `${Math.min(100, pct)}%`,
                        height: "100%",
                        background: "var(--t3-accent)",
                      }}
                    />
                  </div>
                  <span style={{ width: 78, textAlign: "right" }}>
                    {b.count} ({pct}%)
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <InfoBanner message={payload?.methodology} />
    </div>
  );
}
