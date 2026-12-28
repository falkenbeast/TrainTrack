import { memo, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowUpDown,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  GitBranch,
  Layers,
  MapPin,
  Network,
  RefreshCw,
  Search,
  Train as TrainIcon,
  X,
} from "lucide-react";

import {
  getStationNearbyConnectivity,
  getStationPairConnections,
  getStationTimetableBoard,
} from "../../services/stationApi";
import {
  APPROVED_TRAIN_CATEGORIES,
} from "../../utils/trainColors";

const RAILWAY_ZONE_NAMES = {
  CR: "Central Railway (CR)",
  ER: "Eastern Railway (ER)",
  ECR: "East Central Railway (ECR)",
  ECoR: "East Coast Railway (ECoR)",
  NR: "Northern Railway (NR)",
  NCR: "North Central Railway (NCR)",
  NER: "North Eastern Railway (NER)",
  NFR: "Northeast Frontier Railway (NFR)",
  NWR: "North Western Railway (NWR)",
  SR: "Southern Railway (SR)",
  SCR: "South Central Railway (SCR)",
  SER: "South Eastern Railway (SER)",
  SECR: "South East Central Railway (SECR)",
  SWR: "South Western Railway (SWR)",
  WR: "Western Railway (WR)",
  WCR: "West Central Railway (WCR)",
  KR: "Konkan Railway (KR)",
  SCoR: "South Coast Railway (SCoR)",
};

function getTodayISTIso() {
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(new Date());
    const y = parts.find((p) => p.type === "year")?.value;
    const m = parts.find((p) => p.type === "month")?.value;
    const d = parts.find((p) => p.type === "day")?.value;
    if (y && m && d) return `${y}-${m}-${d}`;
  } catch {
    // fallback below
  }
  return new Date().toISOString().slice(0, 10);
}

const STATION_CATEGORY_LABELS = {
  capital_hub: { label: "Capital Hub", color: "#B58CFF" },
  tier_1_hub: { label: "Tier 1 Hub", color: "#36D6FF" },
  tier_2_hub: { label: "Tier 2 Hub", color: "#36D69A" },
  regional_station: { label: "Regional Station", color: "#F5B94C" },
};

function formatZoneLabel(zoneCode) {
  const code = String(zoneCode || "").trim();
  if (!code || code === "?") return null;
  return RAILWAY_ZONE_NAMES[code] || code;
}

const CONNECTIVITY_BADGE_MAP = {
  VERIFIED_CONNECTED: {
    label: "Verified",
    className: "tt-conn-badge-verified",
  },
  PROBABLE_CONNECTED: {
    label: "Probable",
    className: "tt-conn-badge-probable",
  },
  MULTIPLE_POSSIBLE_CONNECTIONS: {
    label: "Multiple possible connections",
    className: "tt-conn-badge-ambiguous",
  },
  AMBIGUOUS: {
    label: "Multiple possible connections",
    className: "tt-conn-badge-ambiguous",
  },
  NO_TRACK_CONNECTION_FOUND: {
    label: "No track connection found",
    className: "tt-conn-badge-disconnected",
  },
  MISSING_COORDINATES: {
    label: "Coordinates unavailable",
    className: "tt-conn-badge-unavailable",
  },
  UNRESOLVED: {
    label: "Information unavailable",
    className: "tt-conn-badge-unavailable",
  },
};

function formatCoord(value) {
  const num = Number(value);
  return Number.isFinite(num) ? num.toFixed(4) : null;
}

function formatTimetableTime(value) {
  if (!value) return null;
  const parts = String(value).trim().split(":");
  if (parts.length >= 2) {
    return `${parts[0].padStart(2, "0")}:${parts[1].padStart(2, "0")}`;
  }
  return String(value);
}

function StationDetailsPanel({
  selectedStation,
  intelligence,
  loading,
  error,
  onClose,
  onRetry,
  onSelectTrain,
  onInspectRoute,
  onSelectStation,
}) {
  const basic = intelligence?.basic || selectedStation || {};
  const network = intelligence?.network || null;
  const infrastructure = intelligence?.infrastructure || null;

  const stationName = basic.station_name || selectedStation?.station_name || "Station";
  const stationCode = (basic.station_code || selectedStation?.station_code || "").trim().toUpperCase();
  const isJunction = Boolean(basic.is_junction);
  const latStr = formatCoord(basic.latitude);
  const lonStr = formatCoord(basic.longitude);
  const hasCoords = Boolean(latStr && lonStr);

  const connStatus = network?.connectivity_status || (hasCoords ? null : "MISSING_COORDINATES");
  const connBadge = connStatus ? CONNECTIVITY_BADGE_MAP[connStatus] : null;
  const nearestNode = network?.nearest_node || null;
  const component = network?.component || null;

  // Station Arrivals & Departures Board (date-aware TrainCatalogueStop lookup)
  const [boardType, setBoardType] = useState("departures");
  const [boardDate, setBoardDate] = useState(() => getTodayISTIso());
  const [categoryFilter, setCategoryFilter] = useState("");
  const [trainQuery, setTrainQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [sortBy, setSortBy] = useState("time");
  const [page, setPage] = useState(1);
  const [trainsData, setTrainsData] = useState(null);
  const [trainsLoading, setTrainsLoading] = useState(false);
  const [trainsError, setTrainsError] = useState(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [techDetailsOpen, setTechDetailsOpen] = useState(false);
  const trainsAbortRef = useRef(null);

  // Stage 2.6: Nearby Railway Stations & Connectivity Intelligence
  const [nearbyRadiusKm, setNearbyRadiusKm] = useState(50);
  const [nearbyData, setNearbyData] = useState(null);
  const [nearbyLoading, setNearbyLoading] = useState(false);
  const [expandedPairCode, setExpandedPairCode] = useState(null);
  const [pairData, setPairData] = useState(null);
  const [pairLoading, setPairLoading] = useState(false);

  const categoryMeta =
    STATION_CATEGORY_LABELS[basic.station_category] ||
    STATION_CATEGORY_LABELS.regional_station;
  const zoneLabel = formatZoneLabel(basic.zone);

  // Reset search/pagination when switching to a different station
  useEffect(() => {
    setTrainQuery("");
    setDebouncedQuery("");
    setCategoryFilter("");
    setPage(1);
    setTrainsData(null);
    setTrainsError(null);
    setNearbyData(null);
    setExpandedPairCode(null);
    setPairData(null);
  }, [stationCode]);

  // Fetch Stage 2.6 nearby stations & connectivity summary
  useEffect(() => {
    if (!stationCode || !hasCoords) return;
    const controller = new AbortController();
    setNearbyLoading(true);
    getStationNearbyConnectivity(stationCode, {
      radiusKm: nearbyRadiusKm,
      limit: 20,
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) {
          setNearbyData(res?.data || null);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setNearbyData(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setNearbyLoading(false);
        }
      });
    return () => controller.abort();
  }, [stationCode, hasCoords, nearbyRadiusKm]);

  const handleTogglePairConnections = (targetCode) => {
    if (expandedPairCode === targetCode) {
      setExpandedPairCode(null);
      setPairData(null);
      return;
    }
    setExpandedPairCode(targetCode);
    setPairData(null);
    setPairLoading(true);
    getStationPairConnections(stationCode, targetCode, { limit: 8 })
      .then((res) => setPairData(res?.data || null))
      .catch(() => setPairData(null))
      .finally(() => setPairLoading(false));
  };

  // Debounce search input (300ms) and reset page only when query actually changes
  useEffect(() => {
    const trimmed = trainQuery.trim();
    const timer = setTimeout(() => {
      setDebouncedQuery((prev) => {
        if (prev === trimmed) return prev;
        setPage(1);
        return trimmed;
      });
    }, 300);
    return () => clearTimeout(timer);
  }, [trainQuery]);

  // Fetch paginated Arrivals / Departures board
  useEffect(() => {
    if (!stationCode) return;

    if (trainsAbortRef.current) {
      trainsAbortRef.current.abort();
    }
    const controller = new AbortController();
    trainsAbortRef.current = controller;

    setTrainsLoading(true);
    setTrainsError(null);

    getStationTimetableBoard(stationCode, {
      boardType,
      boardDate,
      q: debouncedQuery,
      category: categoryFilter,
      sortBy,
      page,
      limit: 10,
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) {
          setTrainsData(res?.data || null);
        }
      })
      .catch((err) => {
        if (err?.name !== "AbortError" && err?.code !== "ERR_CANCELED") {
          setTrainsError(
            err?.response?.data?.detail || err?.message || "Failed to load timetable board"
          );
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setTrainsLoading(false);
        }
      });

    return () => controller.abort();
  }, [stationCode, boardType, boardDate, debouncedQuery, categoryFilter, sortBy, page, reloadNonce]);

  if (!selectedStation && !intelligence && !loading && !error) {
    return null;
  }

  const totalTrains = trainsData?.total_items ?? 0;
  const totalPages = trainsData?.total_pages ?? 1;
  const currentPage = trainsData?.page ?? page;
  const trainItems = Array.isArray(trainsData?.items) ? trainsData.items : [];
  const hasLoadedOnce = trainsData !== null;

  const renderedTrainCards = useMemo(
    () =>
      trainItems.map((item) => {
        const arr = formatTimetableTime(item.scheduled_arrival);
        const dep = formatTimetableTime(item.scheduled_departure);
        const destArr = formatTimetableTime(item.destination_scheduled_arrival);
        const originText =
          item.origin_station_code || item.origin_station_name
            ? `${item.origin_station_code || ""}${
                item.origin_station_name ? ` ${item.origin_station_name}` : ""
              }`.trim()
            : "Origin";
        const destText =
          item.destination_station_code || item.destination_station_name
            ? `${item.destination_station_code || ""}${
                item.destination_station_name ? ` ${item.destination_station_name}` : ""
              }`.trim()
            : "Destination";

        const primaryTime = boardType === "arrivals" ? arr : dep;
        const primaryLabel = boardType === "arrivals" ? "Sch Arr" : "Sch Dep";
        const secondaryText =
          boardType === "arrivals"
            ? dep
              ? `Dep ${dep}`
              : "Terminates"
            : destArr
            ? `Dest Arr ${destArr}`
            : null;
        const haltText =
          typeof item.halt_minutes === "number" && item.halt_minutes > 0
            ? `Halt ${item.halt_minutes}m`
            : null;

        return (
          <div key={`${item.train_number}-${item.sequence}-${item.origin_date}`} className="tt-station-route-card">
            <div className="tt-station-route-top">
              <span className="tt-station-route-num">
                <TrainIcon size={12} />
                {item.train_number}
              </span>
              <span className="tt-station-route-name">{item.train_name}</span>
              <div className="tt-station-train-actions">
                {onInspectRoute ? (
                  <button
                    type="button"
                    className="tt-station-route-open-btn"
                    onClick={() => onInspectRoute(item.train_number)}
                    title={`Inspect route intelligence for ${item.train_number}`}
                  >
                    Route
                  </button>
                ) : null}
                {onSelectTrain ? (
                  <button
                    type="button"
                    className="tt-station-train-open-btn"
                    onClick={() => onSelectTrain(item.train_number)}
                    title={`Open ${item.train_number} in Train Search`}
                  >
                    Track
                  </button>
                ) : null}
              </div>
            </div>

            <div className="tt-station-route-meta">
              <span>
                {originText} → {destText}
              </span>
            </div>

            <div className="tt-station-route-meta">
              <span>
                <strong>
                  {primaryLabel}: {primaryTime || "—"}
                </strong>
                {secondaryText ? ` · ${secondaryText}` : ""}
                {haltText ? ` · ${haltText}` : ""}
                {item.platform_number ? ` · PF ${item.platform_number}` : ""}
              </span>
            </div>
          </div>
        );
      }),
    [trainItems, boardType, onInspectRoute, onSelectTrain]
  );

  return (
    <aside className="tt-details-drawer tt-station-panel" aria-label="Station Intelligence">
      <div className="tt-drawer-header">
        <div className="tt-station-header-main">
          <h2 className="tt-station-title" style={{ marginBottom: 4 }}>
            {stationName}
          </h2>
          <div className="tt-station-title-row">
            <span className="tt-station-code-pill">{stationCode}</span>
            <span
              className="tt-station-kind-pill"
              style={{
                color: categoryMeta.color,
                borderColor: `${categoryMeta.color}55`,
                backgroundColor: `${categoryMeta.color}18`,
              }}
            >
              {categoryMeta.label}
            </span>
            {isJunction ? (
              <span className="tt-station-kind-pill tt-station-kind-junction">
                Junction
              </span>
            ) : null}
          </div>
        </div>

        <button
          type="button"
          className="tt-station-close-btn"
          onClick={onClose}
          title="Close station intelligence"
          aria-label="Close station intelligence"
        >
          <X size={16} />
        </button>
      </div>

      <div className="tt-drawer-body tt-station-body">
        {loading ? (
          <div className="tt-station-state-box">
            <RefreshCw size={18} className="tt-spin" />
            <span>Loading station intelligence…</span>
          </div>
        ) : null}

        {!loading && error ? (
          <div className="tt-station-error-box">
            <AlertCircle size={16} />
            <div className="tt-station-error-text">
              <strong>Unable to load station details</strong>
              <span>{error}</span>
            </div>
            {onRetry ? (
              <button type="button" className="tt-station-retry-btn" onClick={onRetry}>
                Retry
              </button>
            ) : null}
          </div>
        ) : null}

        {/* A. Station Overview */}
        <section className="tt-station-section">
          <div className="tt-station-section-heading">
            <MapPin size={14} />
            <span>Station Overview</span>
          </div>
          <div className="tt-station-kv-grid">
            <div className="tt-station-kv">
              <span className="tt-station-k">Station Code</span>
              <span className="tt-station-v">{stationCode || "Not listed in available records"}</span>
            </div>
            <div className="tt-station-kv">
              <span className="tt-station-k">Station Category</span>
              <span className="tt-station-v" style={{ color: categoryMeta.color }}>
                {categoryMeta.label}
              </span>
            </div>
            <div className="tt-station-kv">
              <span className="tt-station-k">State</span>
              <span className="tt-station-v">{basic.state || "Not listed in available records"}</span>
            </div>
            <div className="tt-station-kv">
              <span className="tt-station-k">Railway Zone</span>
              <span className="tt-station-v">{zoneLabel || "Not listed in available records"}</span>
            </div>
            <div className="tt-station-kv">
              <span className="tt-station-k">Platforms</span>
              <span className="tt-station-v">
                {basic.platform_count != null
                  ? `${basic.platform_count}`
                  : basic.mapped_osm_platform_count > 0
                  ? `${basic.mapped_osm_platform_count} mapped in OSM (unverified)`
                  : "Not listed in available records"}
              </span>
            </div>
            <div className="tt-station-kv">
              <span className="tt-station-k">Location</span>
              <span className="tt-station-v tt-mono" style={{ fontSize: "11.5px" }}>
                {hasCoords ? `${latStr}° N, ${lonStr}° E` : "Not listed in available records"}
              </span>
            </div>
          </div>
        </section>

        {/* B. Railway Network Connectivity */}
        {!loading && network ? (
          <section className="tt-station-section">
            <div className="tt-station-section-heading">
              <Network size={14} />
              <span>Railway Network Connectivity</span>
            </div>
            <div className="tt-station-network-card">
              <div className="tt-station-network-top">
                {connBadge ? (
                  <span className={`tt-conn-badge ${connBadge.className}`}>
                    {connBadge.label}
                  </span>
                ) : null}
                {network.distance_to_track_meters != null ? (
                  <span className="tt-station-snap-meta">
                    ~{Math.round(network.distance_to_track_meters)} m from mapped railway line
                  </span>
                ) : null}
              </div>

              <p className="tt-station-note">
                {connStatus === "VERIFIED_CONNECTED"
                  ? "This station is connected to TrainTrack's mapped Indian Railways track network."
                  : network.proximity_note ||
                    "Shows how this station connects to mapped railway tracks nearby."}
              </p>

              {(nearestNode?.node_type ||
                component ||
                (Array.isArray(network.candidate_tracks) &&
                  network.candidate_tracks.length > 0)) ? (
                <div style={{ marginTop: 8 }}>
                  <button
                    type="button"
                    className="tt-station-retry-btn"
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 5,
                      fontSize: 11,
                      padding: "4px 9px",
                    }}
                    onClick={() => setTechDetailsOpen((o) => !o)}
                    aria-expanded={techDetailsOpen}
                  >
                    <span>Technical network details</span>
                    {techDetailsOpen ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                  </button>

                  {techDetailsOpen && (
                    <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 8 }}>
                      <div className="tt-station-kv-grid">
                        <div className="tt-station-kv">
                          <span className="tt-station-k">Node Type</span>
                          <span className="tt-station-v">
                            {nearestNode?.node_type || "Unassigned"}
                          </span>
                        </div>
                        <div className="tt-station-kv">
                          <span className="tt-station-k">Network Component</span>
                          <span className="tt-station-v">
                            {component
                              ? `${component.component_code || `#${component.component_id}`}${
                                  component.edge_count != null
                                    ? ` (${component.edge_count.toLocaleString()} edges)`
                                    : ""
                                }`
                              : "Unavailable"}
                          </span>
                        </div>
                      </div>

                      {Array.isArray(network.candidate_tracks) &&
                      network.candidate_tracks.length > 0 ? (
                        <div className="tt-station-sublist">
                          <div className="tt-station-sublist-title">
                            <GitBranch size={12} />
                            <span>
                              Nearby Railway Tracks ({network.candidate_tracks.length})
                            </span>
                          </div>
                          {network.candidate_tracks.slice(0, 5).map((track, idx) => (
                            <div key={`${track.track_id || idx}`} className="tt-station-track-row">
                              <span className="tt-station-track-name">
                                {track.name || track.track_type || "Unnamed Track"}
                              </span>
                              <span className="tt-station-track-meta">
                                {[
                                  track.usage || track.track_type || null,
                                  track.length_km != null
                                    ? `${Number(track.length_km).toFixed(1)} km`
                                    : null,
                                ]
                                  .filter(Boolean)
                                  .join(" · ")}
                              </span>
                            </div>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  )}
                </div>
              ) : null}
            </div>
          </section>
        ) : null}

        {/* C. Railway Infrastructure Nearby (OSM-derived) - only render when meaningful facilities exist */}
        {!loading && infrastructure
          ? (() => {
              const excludedTypes = new Set(["station", "track", "rail", "railway_track"]);
              const meaningfulTypes = Object.entries(infrastructure.by_type || {}).filter(
                ([type]) => !excludedTypes.has(String(type).toLowerCase())
              );
              const meaningfulFeatures = (infrastructure.features || []).filter(
                (f) => !excludedTypes.has(String(f.feature_type || "").toLowerCase())
              );
              if (meaningfulTypes.length === 0 && meaningfulFeatures.length === 0) {
                return null;
              }
              return (
                <section className="tt-station-section">
                  <div className="tt-station-section-heading">
                    <Layers size={14} />
                    <span>Railway Infrastructure Nearby</span>
                    <span className="tt-station-source-tag">OSM-derived</span>
                  </div>
                  <p className="tt-station-completeness-note">
                    Mapped railway facilities and track infrastructure around this station, based on available OpenStreetMap data.
                  </p>
                  <div className="tt-station-infra-card">
                    <div className="tt-station-chip-wrap">
                      {meaningfulTypes.map(([type, count]) => (
                        <span key={type} className="tt-station-infra-chip">
                          {type}: <strong>{count}</strong>
                        </span>
                      ))}
                    </div>
                    <div className="tt-station-sublist">
                      {meaningfulFeatures.slice(0, 8).map((feat) => (
                        <div key={feat.id} className="tt-station-track-row">
                          <span className="tt-station-track-name">
                            {feat.name || feat.feature_type}
                          </span>
                          <span className="tt-station-track-meta">
                            {[feat.feature_type, feat.railway_classification]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </section>
              );
            })()
          : null}

        {/* D. Station Arrivals & Departures Board (TrainCatalogueStop) */}
        <section className="tt-station-section" aria-label="Station Arrivals and Departures Board">
          <div className="tt-station-section-heading">
            <TrainIcon size={14} />
            <span>
              Arrivals &amp; Departures{trainsData ? ` (${totalTrains})` : ""}
            </span>
            {trainsLoading && hasLoadedOnce ? (
              <span className="tt-station-trains-updating" aria-live="polite">
                <RefreshCw size={12} className="tt-spin" />
                <span>Updating…</span>
              </span>
            ) : null}
          </div>

          <div
            role="tablist"
            aria-label="Station timetable direction"
            style={{ display: "flex", gap: "6px", marginBottom: "8px", flexWrap: "wrap", alignItems: "center" }}
          >
            <button
              type="button"
              role="tab"
              aria-selected={boardType === "departures"}
              className={`tt-station-page-btn ${boardType === "departures" ? "is-active" : ""}`}
              style={
                boardType === "departures"
                  ? { background: "rgba(102, 191, 255, 0.16)", borderColor: "rgba(102, 191, 255, 0.45)", color: "#E2E8F0" }
                  : undefined
              }
              onClick={() => {
                setBoardType("departures");
                setPage(1);
              }}
            >
              Departures
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={boardType === "arrivals"}
              className={`tt-station-page-btn ${boardType === "arrivals" ? "is-active" : ""}`}
              style={
                boardType === "arrivals"
                  ? { background: "rgba(102, 191, 255, 0.16)", borderColor: "rgba(102, 191, 255, 0.45)", color: "#E2E8F0" }
                  : undefined
              }
              onClick={() => {
                setBoardType("arrivals");
                setPage(1);
              }}
            >
              Arrivals
            </button>
            <input
              type="date"
              value={boardDate}
              onChange={(e) => {
                if (e.target.value) {
                  setBoardDate(e.target.value);
                  setPage(1);
                }
              }}
              aria-label="Timetable operating date"
              style={{
                marginLeft: "auto",
                background: "rgba(15, 23, 42, 0.55)",
                border: "1px solid rgba(148, 163, 184, 0.25)",
                borderRadius: "6px",
                color: "inherit",
                fontSize: "11.5px",
                padding: "3px 6px",
              }}
            />
          </div>

          <div className="tt-station-trains-controls" style={{ flexWrap: "wrap", gap: "6px" }}>
            <div className="tt-station-trains-search">
              <Search size={13} className="tt-muted-text" />
              <input
                type="text"
                value={trainQuery}
                onChange={(e) => setTrainQuery(e.target.value)}
                placeholder="Search train no. or name..."
                aria-label="Filter trains serving this station"
              />
              {trainQuery ? (
                <button
                  type="button"
                  className="tt-ac-clear-btn"
                  onClick={() => setTrainQuery("")}
                  aria-label="Clear train filter"
                >
                  <X size={12} />
                </button>
              ) : null}
            </div>

            <select
              value={categoryFilter}
              onChange={(e) => {
                setCategoryFilter(e.target.value);
                setPage(1);
              }}
              aria-label="Filter by train category"
              style={{
                background: "rgba(15, 23, 42, 0.55)",
                border: "1px solid rgba(148, 163, 184, 0.25)",
                borderRadius: "6px",
                color: "inherit",
                fontSize: "11.5px",
                padding: "4px 6px",
              }}
            >
              <option value="">All Categories</option>
              {APPROVED_TRAIN_CATEGORIES.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>

            <label className="tt-station-trains-sort">
              <ArrowUpDown size={12} />
              <select
                value={sortBy}
                onChange={(e) => {
                  setSortBy(e.target.value);
                  setPage(1);
                }}
                aria-label="Sort trains by"
              >
                <option value="time">Time</option>
                <option value="train_number">Train No.</option>
                <option value="train_name">Train Name</option>
              </select>
            </label>
          </div>

          {trainsLoading && !hasLoadedOnce ? (
            <div className="tt-station-state-box">
              <RefreshCw size={15} className="tt-spin" />
              <span>Loading timetable board…</span>
            </div>
          ) : trainsError ? (
            <div className="tt-station-error-box">
              <AlertCircle size={15} />
              <div className="tt-station-error-text">
                <span>{trainsError}</span>
              </div>
              <button
                type="button"
                className="tt-station-retry-btn"
                onClick={() => setReloadNonce((n) => n + 1)}
              >
                Retry
              </button>
            </div>
          ) : (
            <div
              className={`tt-station-trains-results-wrap ${
                trainsLoading ? "is-updating" : ""
              }`}
            >
              {trainItems.length === 0 ? (
                <p className="tt-station-empty-note">
                  {debouncedQuery || categoryFilter
                    ? `No ${boardType} found matching current filters on ${boardDate}.`
                    : `No ${boardType} scheduled at this station on ${boardDate}.`}
                </p>
              ) : (
                <div className="tt-station-route-list">{renderedTrainCards}</div>
              )}

              {totalPages > 1 ? (
                <div className="tt-station-pagination" aria-label="Station trains pagination">
                  <button
                    type="button"
                    className="tt-station-page-btn"
                    disabled={currentPage <= 1 || trainsLoading}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    <ChevronLeft size={13} />
                    <span>Prev</span>
                  </button>
                  <span className="tt-station-page-info">
                    Page {currentPage} of {totalPages}
                  </span>
                  <button
                    type="button"
                    className="tt-station-page-btn"
                    disabled={currentPage >= totalPages || trainsLoading}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  >
                    <span>Next</span>
                    <ChevronRight size={13} />
                  </button>
                </div>
              ) : null}
            </div>
          )}
        </section>

        {/* E. Nearby Railway Stations & Connectivity Intelligence (Stage 2.6) */}
        {!loading ? (
          <section className="tt-station-section" aria-label="Nearby Railway Stations">
            <div className="tt-station-section-heading" style={{ justifyContent: "space-between" }}>
              <span style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                <MapPin size={14} />
                <span>Nearby Railway Stations</span>
              </span>
              {hasCoords ? (
                <select
                  value={nearbyRadiusKm}
                  onChange={(e) => setNearbyRadiusKm(Number(e.target.value))}
                  aria-label="Nearby station radius"
                  style={{
                    background: "rgba(15, 23, 42, 0.55)",
                    border: "1px solid rgba(148, 163, 184, 0.25)",
                    borderRadius: "6px",
                    color: "inherit",
                    fontSize: "11px",
                    padding: "2px 6px",
                  }}
                >
                  <option value={25}>25 km</option>
                  <option value={50}>50 km</option>
                  <option value={75}>75 km</option>
                  <option value={100}>100 km</option>
                </select>
              ) : null}
            </div>

            {!hasCoords ? (
              <p className="tt-station-empty-note">Coordinates unavailable</p>
            ) : nearbyLoading && !nearbyData ? (
              <div className="tt-station-state-box">
                <RefreshCw size={14} className="tt-spin" />
                <span>Loading nearby connectivity…</span>
              </div>
            ) : nearbyData && Array.isArray(nearbyData.items) && nearbyData.items.length > 0 ? (
              <>
                {nearbyData.summary ? (
                  <div
                    style={{
                      display: "flex",
                      flexWrap: "wrap",
                      gap: "8px",
                      fontSize: "11.5px",
                      color: "#CBD5E1",
                      marginBottom: "8px",
                    }}
                  >
                    {nearbyData.summary.direct_connected_nearby_count > 0 ? (
                      <span>
                        Direct nearby: <strong>{nearbyData.summary.direct_connected_nearby_count}</strong>
                      </span>
                    ) : null}
                    {nearbyData.summary.distinct_reachable_destinations > 0 ? (
                      <span>
                        Reachable: <strong>{nearbyData.summary.distinct_reachable_destinations}</strong>
                      </span>
                    ) : null}
                    {nearbyData.summary.nearby_junction_count > 0 ? (
                      <span>
                        Junctions: <strong>{nearbyData.summary.nearby_junction_count}</strong>
                      </span>
                    ) : null}
                    {Array.isArray(nearbyData.summary.zones_represented) &&
                    nearbyData.summary.zones_represented.length > 0 ? (
                      <span>
                        Zones: <strong>{nearbyData.summary.zones_represented.join(", ")}</strong>
                      </span>
                    ) : null}
                  </div>
                ) : null}

                <div className="tt-station-route-list">
                  {nearbyData.items.map((nb) => {
                    const tierMeta =
                      STATION_CATEGORY_LABELS[nb.station_category] ||
                      STATION_CATEGORY_LABELS.regional_station;
                    const isExpanded = expandedPairCode === nb.station_code;
                    return (
                      <div key={nb.station_code} className="tt-station-route-card">
                        <div className="tt-station-route-top">
                          <button
                            type="button"
                            onClick={() => onSelectStation?.(nb)}
                            style={{
                              background: "none",
                              border: "none",
                              padding: 0,
                              color: "inherit",
                              display: "inline-flex",
                              alignItems: "center",
                              gap: "6px",
                              cursor: onSelectStation ? "pointer" : "default",
                              textAlign: "left",
                              flex: "1 1 auto",
                              minWidth: 0,
                            }}
                          >
                            <span className="tt-station-route-num">{nb.station_code}</span>
                            <span className="tt-station-route-name">{nb.station_name}</span>
                          </button>
                          <span className="tt-station-snap-meta">
                            {Number(nb.distance_km).toFixed(1)} km
                          </span>
                          {nb.direct_connection ? (
                            <button
                              type="button"
                              className="tt-station-route-open-btn"
                              onClick={() => handleTogglePairConnections(nb.station_code)}
                              title={`Inspect direct trains to ${nb.station_code}`}
                            >
                              {isExpanded ? "Hide" : `Direct (${nb.direct_train_count})`}
                            </button>
                          ) : null}
                        </div>

                        <div className="tt-station-route-meta" style={{ fontSize: "11px" }}>
                          <span>
                            {tierMeta.label}
                            {nb.state ? ` · ${nb.state}` : ""}
                            {nb.zone ? ` · ${nb.zone}` : ""}
                            {nb.is_junction ? " · Junction" : ""}
                          </span>
                        </div>

                        {isExpanded ? (
                          <div style={{ marginTop: "6px", paddingTop: "6px", borderTop: "1px solid rgba(148,163,184,0.16)", fontSize: "11.5px" }}>
                            {pairLoading ? (
                              <span className="tt-muted-text">Loading direct services…</span>
                            ) : pairData && Array.isArray(pairData.items) && pairData.items.length > 0 ? (
                              <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
                                {pairData.items.map((svc) => (
                                  <div
                                    key={svc.train_number}
                                    style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "6px" }}
                                  >
                                    <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                      <strong>{svc.train_number}</strong> {svc.train_name}
                                    </span>
                                    <span className="tt-muted-text" style={{ flexShrink: 0 }}>
                                      {svc.duration_minutes ? `${svc.duration_minutes}m` : ""}
                                      {svc.intermediate_stops > 0 ? ` · ${svc.intermediate_stops} stops` : ""}
                                    </span>
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <span className="tt-muted-text">No direct scheduled services listed.</span>
                            )}
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </>
            ) : (
              <p className="tt-station-empty-note">
                No nearby stations within {nearbyRadiusKm} km
              </p>
            )}
          </section>
        ) : null}

        {/* F. Upcoming Passenger Sections (Architecture Ready) */}
        <section className="tt-station-section" aria-label="Station Passenger Guides">
          <div className="tt-station-section-heading">
            <Layers size={14} />
            <span>Facilities &amp; Interchange</span>
          </div>
          <div className="tt-station-future-grid">
            <div className="tt-station-future-card">
              <span className="tt-station-future-title">Station Facilities</span>
              <span className="tt-tool-badge">Coming Soon</span>
            </div>
            <div className="tt-station-future-card">
              <span className="tt-station-future-title">Interchange Guide</span>
              <span className="tt-tool-badge">Coming Soon</span>
            </div>
          </div>
        </section>
      </div>
    </aside>
  );
}

export default memo(StationDetailsPanel);
