import { useEffect, useState } from "react";
import { ArrowRight, ArrowRightLeft, Clock, Search } from "lucide-react";
import {
  getTrainsBetweenStations,
  getTravelToolSchedule,
} from "../../services/travelToolsApi";
import {
  CategoryPill,
  EmptyState,
  ErrorBanner,
  LoadingBlock,
  StationPicker,
  TrainPicker,
} from "./TravelToolsShared";

const CATEGORY_OPTIONS = [
  "All",
  "Vande Bharat",
  "Rajdhani",
  "Shatabdi",
  "Duronto",
  "Jan Shatabdi",
  "Sampark Kranti",
  "Superfast Express",
  "Express",
  "Others",
];

function extractCode(val) {
  const s = String(val || "").trim().toUpperCase();
  return s.split(/\s+/)[0] || "";
}

export function TrainsBetweenStationsTool({ onOpenTool }) {
  const [from, setFrom] = useState("HWH");
  const [to, setTo] = useState("NDLS");
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [category, setCategory] = useState("All");
  const [onlyRunning, setOnlyRunning] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [data, setData] = useState(null);

  const runSearch = async (e) => {
    e?.preventDefault();
    const f = extractCode(from);
    const t = extractCode(to);
    if (!f || !t) {
      setError("Enter both origin and destination station codes.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await getTrainsBetweenStations({
        from: f,
        to: t,
        date: date || undefined,
        category,
        onlyRunning,
      });
      setData(res);
    } catch (err) {
      setError(
        err?.response?.data?.detail || "Unable to find trains between those stations."
      );
      setData(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="t3-panel t3-border-glow t3-variant-a">
      <form onSubmit={runSearch} className="t3-form-grid">
        <StationPicker id="tbs-from" label="From Station" value={from} onChange={(c) => setFrom(c)} />
        <StationPicker id="tbs-to" label="To Station" value={to} onChange={(c) => setTo(c)} />
        <div className="t3-field">
          <label className="t3-label" htmlFor="tbs-date">
            Journey Date
          </label>
          <input
            id="tbs-date"
            type="date"
            className="t3-input"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
        </div>
        <div className="t3-field">
          <label className="t3-label" htmlFor="tbs-cat">
            Train Type
          </label>
          <select
            id="tbs-cat"
            className="t3-select"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            {CATEGORY_OPTIONS.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="t3-btn"
            title="Swap stations"
            onClick={() => {
              const prev = from;
              setFrom(to);
              setTo(prev);
            }}
          >
            <ArrowRightLeft size={14} />
          </button>
          <button type="submit" className="t3-btn t3-btn-primary" style={{ flex: 1 }}>
            <Search size={14} />
            Find Trains
          </button>
        </div>
      </form>

      <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 12.2, color: "var(--t3-muted)", cursor: "pointer" }}>
        <input
          type="checkbox"
          checked={onlyRunning}
          onChange={(e) => setOnlyRunning(e.target.checked)}
        />
        Only show trains running on the selected date
      </label>

      {error && <ErrorBanner message={error} />}
      {loading && <LoadingBlock label="Searching scheduled trains..." />}

      {!loading && data && (
        <>
          <div className="t3-result-head">
            <span className="t3-result-title">
              {data.from_station?.station_code} → {data.to_station?.station_code} ·{" "}
              {data.total_matches} direct train{data.total_matches === 1 ? "" : "s"}
            </span>
            {data.excluded_by_operating_day > 0 && (
              <span className="t3-badge t3-badge-neutral">
                {data.excluded_by_operating_day} not running on {data.travel_weekday}
              </span>
            )}
          </div>

          {data.trains.length === 0 ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <EmptyState
                title="No direct trains found"
                subtitle={
                  data.travel_date_indian
                    ? `No scheduled trains matched on ${data.travel_date_indian} (${data.travel_weekday}). Try unchecking the date filter or check Connecting Trains.`
                    : "Try check Connecting Trains for journeys with one change."
                }
              />
              {(data.nearby_terminals?.from?.length > 0 || data.nearby_terminals?.to?.length > 0) && (
                <div className="t3-banner" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap" }}>
                  <span>
                    Different station in the same city? These terminals are searched separately.
                  </span>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {(data.nearby_terminals?.from || []).map((alt) => (
                      <button
                        key={`alt-from-${alt}`}
                        type="button"
                        className="t3-btn t3-btn-sm"
                        onClick={() => {
                          setFrom(alt);
                          getTrainsBetweenStations({
                            from: alt,
                            to: extractCode(to),
                            date: date || undefined,
                            category,
                            onlyRunning,
                          }).then(setData).catch(() => {});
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
            <div className="t3-result-list">
              {data.trains.map((tr) => (
                <article key={tr.train_number} className="t3-result-card">
                  <div className="t3-result-head">
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <strong className="t3-result-title">
                        {tr.train_number} · {tr.train_name}
                      </strong>
                      <CategoryPill category={tr.category} color={tr.category_color} />
                    </div>
                    <span className="t3-badge t3-badge-neutral">
                      {tr.running_days || "Days not listed"}
                    </span>
                  </div>

                  <div className="t3-meta-row">
                    <span>
                      <strong>{tr.from_station.code}</strong>{" "}
                      {tr.from_station.scheduled_departure || tr.from_station.scheduled_arrival || "—"}
                    </span>
                    <ArrowRight size={13} />
                    <span>
                      <strong>{tr.to_station.code}</strong>{" "}
                      {tr.to_station.scheduled_arrival || tr.to_station.scheduled_departure || "—"}
                      {tr.overnight ? ` (+${tr.day_offset}d)` : ""}
                    </span>
                    <span>
                      <Clock size={12} style={{ marginRight: 4, verticalAlign: "middle" }} />
                      {tr.duration_label || "—"}
                    </span>
                    <span>{tr.intermediate_halts} stops in between</span>
                    {tr.distance_km != null && <span>{tr.distance_km} km</span>}
                  </div>

                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="t3-btn t3-btn-sm"
                      onClick={() => onOpenTool("train-schedule", { train: tr.train_number })}
                    >
                      View Schedule
                    </button>
                    <button
                      type="button"
                      className="t3-btn t3-btn-sm"
                      onClick={() => onOpenTool("route-explorer", { train: tr.train_number })}
                    >
                      Explore Route
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}

          <p className="t3-disclaimer">
            Scheduled timings only. Please check current day notices before boarding.
          </p>
        </>
      )}
    </div>
  );
}

export function TrainScheduleTool({
  initialTrainNumber = "",
  onOpenTool,
  CoachPositionSlot = null,
}) {
  const [trainNo, setTrainNo] = useState(initialTrainNumber || "12301");
  const [showPassThrough, setShowPassThrough] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [schedule, setSchedule] = useState(null);

  const loadSchedule = async (tn, passThrough = showPassThrough) => {
    const cleaned = String(tn || "").replace(/\D+/g, "");
    if (!/^\d{4,6}$/.test(cleaned)) {
      setError("Enter a valid 4–6 digit train number.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await getTravelToolSchedule(cleaned, {
        includePassThrough: passThrough,
      });
      setSchedule(res);
    } catch (err) {
      setError(err?.response?.data?.detail || "Unable to load schedule for this train.");
      setSchedule(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (initialTrainNumber) {
      setTrainNo(initialTrainNumber);
      loadSchedule(initialTrainNumber, false);
    }
  }, [initialTrainNumber]);

  return (
    <div className="t3-panel t3-border-glow t3-variant-b">
      <form
        className="t3-form-grid"
        onSubmit={(e) => {
          e.preventDefault();
          loadSchedule(trainNo, showPassThrough);
        }}
      >
        <TrainPicker
          id="sch-train"
          label="Train Number or Name"
          value={trainNo}
          onChange={(tn) => setTrainNo(tn)}
        />
        <button type="submit" className="t3-btn t3-btn-primary">
          <Search size={14} />
          Load Schedule
        </button>
      </form>

      {error && <ErrorBanner message={error} />}
      {loading && <LoadingBlock label="Loading train schedule..." />}

      {!loading && schedule && (
        <>
          <div className="t3-result-head">
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <h3 className="t3-result-title" style={{ margin: 0, fontSize: 16 }}>
                {schedule.train_number} · {schedule.train_name}
              </h3>
              <CategoryPill category={schedule.category} color={schedule.category_color} />
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="t3-btn t3-btn-sm"
                onClick={() => onOpenTool("route-explorer", { train: schedule.train_number })}
              >
                Explore Route
              </button>
              <button
                type="button"
                className="t3-btn t3-btn-sm"
                onClick={() => onOpenTool("delay-history", { train: schedule.train_number })}
              >
                Delay History
              </button>
            </div>
          </div>

          <div className="t3-kpi-grid">
            <div className="t3-kpi">
              <span className="t3-kpi-label">Route</span>
              <span className="t3-kpi-val" style={{ fontSize: 14.5 }}>
                {schedule.origin_code} → {schedule.destination_code}
              </span>
              <span className="t3-kpi-sub">
                {schedule.origin_name} to {schedule.destination_name}
              </span>
            </div>
            <div className="t3-kpi">
              <span className="t3-kpi-label">Travel Time</span>
              <span className="t3-kpi-val">{schedule.duration_label || "—"}</span>
              <span className="t3-kpi-sub">{schedule.running_days || "Days not listed"}</span>
            </div>
            <div className="t3-kpi">
              <span className="t3-kpi-label">Scheduled Stops</span>
              <span className="t3-kpi-val">{schedule.total_halts}</span>
              <span className="t3-kpi-sub">
                {schedule.pass_through_count} pass-through stations
              </span>
            </div>
            <div className="t3-kpi">
              <span className="t3-kpi-label">Distance</span>
              <span className="t3-kpi-val">
                {schedule.total_distance_km != null ? `${schedule.total_distance_km} km` : "—"}
              </span>
              <span className="t3-kpi-sub">Scheduled route</span>
            </div>
          </div>

          {/* Coach Position section renders ONLY when verified composition exists */}
          {CoachPositionSlot && (
            <CoachPositionSlot
              trainNumber={schedule.train_number}
              stationCode={schedule.origin_code}
            />
          )}

          {schedule.pass_through_count > 0 && (
            <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 12.2, color: "var(--t3-muted)", cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={showPassThrough}
                onChange={(e) => {
                  const checked = e.target.checked;
                  setShowPassThrough(checked);
                  loadSchedule(schedule.train_number, checked);
                }}
              />
              Show {schedule.pass_through_count} pass-through stations (non-stopping)
            </label>
          )}

          <div className="t3-table-wrap">
            <table className="t3-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Station</th>
                  <th>Scheduled Arr</th>
                  <th>Scheduled Dep</th>
                  <th>Halt</th>
                  <th>Day</th>
                  <th>Dist (km)</th>
                </tr>
              </thead>
              <tbody>
                {schedule.stops.map((st) => (
                  <tr
                    key={`${st.sequence}-${st.station_code}`}
                    style={!st.is_halt ? { opacity: 0.62 } : undefined}
                  >
                    <td>{st.sequence}</td>
                    <td>
                      <strong>{st.station_code || "—"}</strong> {st.station_name}
                      {!st.is_halt && (
                        <span className="t3-badge t3-badge-neutral" style={{ marginLeft: 6 }}>
                          Pass-through
                        </span>
                      )}
                    </td>
                    <td>{st.scheduled_arrival || "—"}</td>
                    <td>{st.scheduled_departure || "—"}</td>
                    <td>{st.halt_label || "—"}</td>
                    <td>Day {st.journey_day}</td>
                    <td>
                      {st.distance_km != null
                        ? `${st.distance_source === "ROUTE_ESTIMATE" ? "~" : ""}${st.distance_km}`
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {schedule.distance_meta?.source === "ROUTE_ESTIMATE" && (
            <p className="t3-disclaimer">
              ~ Estimated cumulative distance along the train&apos;s ordered route stops; origin (0 km) and destination total are from the timetable.
            </p>
          )}
        </>
      )}
    </div>
  );
}
