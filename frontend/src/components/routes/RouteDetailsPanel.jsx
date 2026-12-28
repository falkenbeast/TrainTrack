import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  GitBranch,
  MapPin,
  Network,
  RefreshCw,
  Route as RouteIcon,
  TrainFront,
  X,
} from "lucide-react";

const COMPLETENESS_BADGE = {
  COMPLETE_CATALOGUE: {
    label: "Complete (catalogue data)",
    className: "tt-conn-badge-verified",
  },
  PARTIAL_CATALOGUE: {
    label: "Partially available",
    className: "tt-conn-badge-ambiguous",
  },
  MISSING_CRITICAL_DATA: {
    label: "Missing station info",
    className: "tt-conn-badge-ambiguous",
  },
  UNAVAILABLE: {
    label: "Unavailable",
    className: "tt-conn-badge-unavailable",
  },
};

export default function RouteDetailsPanel({
  routeIntelligence,
  loading,
  error,
  onClose,
  onRetry,
  onSelectStation,
}) {
  const [showNonStop, setShowNonStop] = useState(false);

  const basic = routeIntelligence?.basic || {};
  const completeness = routeIntelligence?.completeness || null;
  const network = routeIntelligence?.network || null;
  const geometry = routeIntelligence?.geometry || null;
  const stops = Array.isArray(routeIntelligence?.stops) ? routeIntelligence.stops : [];

  useEffect(() => {
    setShowNonStop(false);
  }, [basic.train_number]);

  const { stoppingStops, nonStopCount, visibleStops } = useMemo(() => {
    const stopping = stops.filter((stop) => !stop.no_halt_scheduled);
    const nonStop = stops.length - stopping.length;
    const visible = showNonStop || nonStop === 0 ? stops : stopping;
    return {
      stoppingStops: stopping,
      nonStopCount: nonStop,
      visibleStops: visible,
    };
  }, [stops, showNonStop]);

  if (!routeIntelligence && !loading && !error) {
    return null;
  }

  const badge = completeness
    ? COMPLETENESS_BADGE[completeness.status] || COMPLETENESS_BADGE.UNAVAILABLE
    : null;

  return (
    <aside className="tt-details-drawer tt-station-panel" aria-label="Route Intelligence">
      <div className="tt-drawer-header">
        <div className="tt-station-header-main">
          <div className="tt-station-title-row">
            <span className="tt-station-code-pill">
              <TrainFront size={12} style={{ marginRight: 4 }} />
              {basic.train_number || "Route"}
            </span>
            {basic.train_type ? (
              <span className="tt-station-kind-pill tt-station-kind-junction">
                {basic.train_type}
              </span>
            ) : null}
            {basic.running_days ? (
              <span className="tt-station-kind-pill tt-station-kind-regular">
                {basic.running_days}
              </span>
            ) : null}
          </div>
          <h2 className="tt-station-title">
            {basic.train_name || "Route Intelligence"}
          </h2>
        </div>

        <button
          type="button"
          className="tt-station-close-btn"
          onClick={onClose}
          title="Close route intelligence"
          aria-label="Close route intelligence"
        >
          <X size={16} />
        </button>
      </div>

      <div className="tt-drawer-body tt-station-body">
        {loading ? (
          <div className="tt-station-state-box">
            <RefreshCw size={18} className="tt-spin" />
            <span>Loading route intelligence & matching railway tracks…</span>
          </div>
        ) : null}

        {!loading && error ? (
          <div className="tt-station-error-box">
            <AlertCircle size={16} />
            <div className="tt-station-error-text">
              <strong>Unable to load route intelligence</strong>
              <span>{error}</span>
            </div>
            {onRetry ? (
              <button type="button" className="tt-station-retry-btn" onClick={onRetry}>
                Retry
              </button>
            ) : null}
          </div>
        ) : null}

        {!loading && routeIntelligence ? (
          <>
            {/* A. Basic Information */}
            <section className="tt-station-section">
              <div className="tt-station-section-heading">
                <RouteIcon size={14} />
                <span>Basic Information</span>
              </div>
              <div className="tt-station-kv-grid">
                <div className="tt-station-kv">
                  <span className="tt-station-k">Origin</span>
                  <span className="tt-station-v">
                    {basic.origin
                      ? `${basic.origin.station_code || "?"} · ${basic.origin.station_name || "Unavailable"}`
                      : "Unavailable"}
                  </span>
                </div>
                <div className="tt-station-kv">
                  <span className="tt-station-k">Destination</span>
                  <span className="tt-station-v">
                    {basic.destination
                      ? `${basic.destination.station_code || "?"} · ${basic.destination.station_name || "Unavailable"}`
                      : "Unavailable"}
                  </span>
                </div>
                <div className="tt-station-kv">
                  <span className="tt-station-k">Known Stops</span>
                  <span className="tt-station-v">{basic.total_stops ?? 0}</span>
                </div>
                <div className="tt-station-kv">
                  <span className="tt-station-k">Distance</span>
                  <span className="tt-station-v">
                    {basic.total_distance_km != null ? `${basic.total_distance_km} km` : "Unavailable"}
                  </span>
                </div>
                <div className="tt-station-kv">
                  <span className="tt-station-k">Duration</span>
                  <span className="tt-station-v">
                    {basic.estimated_duration_label || "Unavailable"}
                  </span>
                </div>
                <div className="tt-station-kv">
                  <span className="tt-station-k">Source</span>
                  <span className="tt-station-v">
                    {basic.data_source === "TRAIN_CATALOGUE"
                      ? "Train Catalogue"
                      : basic.data_source === "INGESTED_OPERATIONAL_ROUTE"
                      ? "Ingested NTES Route"
                      : "Catalogue Metadata"}
                  </span>
                </div>
              </div>
            </section>

            {/* B. Route Completeness */}
            {completeness ? (
              <section className="tt-station-section">
                <div className="tt-station-section-heading">
                  <CheckCircle2 size={14} />
                  <span>Route Completeness</span>
                </div>
                <div className="tt-station-network-top">
                  {badge ? (
                    <span className={`tt-conn-badge ${badge.className}`}>
                      {completeness.label || badge.label}
                    </span>
                  ) : null}
                  <span className="tt-station-snap-meta">
                    Coords {completeness.stops_with_coordinates}/{completeness.total_stops} · Times{" "}
                    {completeness.stops_with_times}/{completeness.total_stops}
                  </span>
                </div>
                <p className="tt-station-note">{completeness.summary}</p>
                <p className="tt-station-completeness-note">
                  Route information is based on the available TrainTrack railway timetable catalogue. Not officially verified or exhaustive.
                </p>
              </section>
            ) : null}

            {/* C. Route & Network Intelligence */}
            {network ? (
              <section className="tt-station-section">
                <div className="tt-station-section-heading">
                  <Network size={14} />
                  <span>Network & Track Intelligence</span>
                </div>
                <div className="tt-station-kv-grid">
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Mapped Station Coords</span>
                    <span className="tt-station-v">
                      {network.total_stops > 0
                        ? `${network.located_stops}/${network.total_stops} (${((network.located_stops / network.total_stops) * 100).toFixed(1)}%)`
                        : "Unavailable"}
                    </span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Topology-Matched Stops</span>
                    <span className="tt-station-v">
                      {network.total_stops > 0
                        ? `${network.network_associated_stops}/${network.total_stops}${
                            network.station_network_coverage_pct != null
                              ? ` (${network.station_network_coverage_pct}%)`
                              : ""
                          }`
                        : "Unavailable"}
                    </span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Matched Track Hops</span>
                    <span className="tt-station-v">
                      {network.total_consecutive_hops > 0 && network.hop_coverage_pct != null
                        ? `${network.matched_hops}/${network.total_consecutive_hops} (${network.hop_coverage_pct}%)`
                        : "Unavailable"}
                    </span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Track Geometry</span>
                    <span className="tt-station-v">
                      {geometry?.geometry_available
                        ? `${network.matched_track_segments} mapped segments`
                        : "Unavailable"}
                    </span>
                  </div>
                </div>

                {Array.isArray(network.components) && network.components.length > 0 ? (
                  <div className="tt-station-chip-wrap">
                    {network.components.slice(0, 4).map((comp) => (
                      <span key={comp.component_id} className="tt-station-infra-chip">
                        {comp.component_code || `#${comp.component_id}`} ·{" "}
                        <strong>{comp.classification || "COMPONENT"}</strong>
                      </span>
                    ))}
                  </div>
                ) : null}

                {Array.isArray(network.unmatched_sections) &&
                network.unmatched_sections.length > 0 ? (
                  <div className="tt-station-sublist">
                    <div className="tt-station-sublist-title">
                      <GitBranch size={12} />
                      <span>
                        Unmatched Track Gaps ({network.unmatched_hops} hops omitted)
                      </span>
                    </div>
                    {network.unmatched_sections.slice(0, 4).map((sec, idx) => (
                      <div key={idx} className="tt-station-track-row">
                        <span className="tt-station-track-name">
                          {sec.from_code || sec.from_name} → {sec.to_code || sec.to_name}
                        </span>
                        <span className="tt-station-track-meta">Omitted</span>
                      </div>
                    ))}
                  </div>
                ) : null}
              </section>
            ) : null}

            {/* D. Ordered Station Sequence */}
            <section className="tt-station-section" aria-label="Station Sequence">
              <div className="tt-station-section-heading">
                <MapPin size={14} />
                <span>
                  {nonStopCount > 0 && !showNonStop
                    ? `Station Sequence (${visibleStops.length} of ${stops.length})`
                    : `Station Sequence (${stops.length})`}
                </span>
              </div>

              {stops.length > 0 && nonStopCount > 0 ? (
                <div className="tt-route-seq-toolbar">
                  <span className="tt-route-seq-summary">
                    {showNonStop
                      ? `${stops.length} stations · Including non-stop stations`
                      : `${stoppingStops.length} stopping stations · ${nonStopCount} non-stop stations hidden`}
                  </span>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={showNonStop}
                    className={`tt-route-nonstop-toggle ${showNonStop ? "is-on" : ""}`}
                    onClick={() => setShowNonStop((prev) => !prev)}
                  >
                    <span className="tt-route-nonstop-label">Show non-stop stations</span>
                    <span className="tt-route-nonstop-track" aria-hidden="true">
                      <span className="tt-route-nonstop-thumb" />
                    </span>
                  </button>
                </div>
              ) : null}

              {visibleStops.length > 0 ? (
                <div className="tt-route-stops-list">
                  {visibleStops.map((stop) => {
                    const clickable = Boolean(stop.station_code && onSelectStation);
                    return (
                      <button
                        key={`${stop.sequence}-${stop.station_code || stop.station_name}`}
                        type="button"
                        disabled={!clickable}
                        onClick={() => clickable && onSelectStation(stop, { focus: false })}
                        className={`tt-route-stop-card ${
                          stop.is_origin
                            ? "is-origin"
                            : stop.is_destination
                            ? "is-destination"
                            : ""
                        }`}
                      >
                        <div className="tt-route-stop-top">
                          <span className="tt-route-stop-seq">#{stop.sequence}</span>
                          {stop.station_code ? (
                            <span className="tt-route-stop-code">{stop.station_code}</span>
                          ) : null}
                          <span className="tt-route-stop-name">{stop.station_name}</span>
                          {stop.is_origin ? (
                            <span className="tt-route-badge-origin">ORIGIN</span>
                          ) : stop.is_destination ? (
                            <span className="tt-route-badge-dest">DEST</span>
                          ) : null}
                        </div>

                        <div className="tt-route-stop-times">
                          <span>
                            <Clock size={11} style={{ marginRight: 3, verticalAlign: "middle" }} />
                            Arr {stop.scheduled_arrival || "—"} · Dep{" "}
                            {stop.scheduled_departure || "—"}
                          </span>
                          <span>
                            {stop.no_halt_scheduled
                              ? "Pass (no halt)"
                              : stop.halt_minutes != null
                              ? `Halt ${stop.halt_minutes}m`
                              : "Halt —"}
                          </span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <p className="tt-station-empty-note">
                  No ordered station stops recorded for this route.
                </p>
              )}
            </section>
          </>
        ) : null}
      </div>
    </aside>
  );
}
