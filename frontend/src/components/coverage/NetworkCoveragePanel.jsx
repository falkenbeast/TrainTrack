import {
  Activity,
  AlertCircle,
  Compass,
  Database,
  Layers,
  MapPin,
  Network,
  RefreshCw,
  TrainFront,
  X,
} from "lucide-react";

import { formatTimestampIST } from "../../utils/trainUtils";

function fmt(val) {
  if (val == null || Number.isNaN(Number(val))) return "Unavailable";
  return Number(val).toLocaleString("en-IN");
}

function fmtPct(val) {
  if (val == null || Number.isNaN(Number(val))) return "Unavailable";
  return `${Number(val).toFixed(1)}%`;
}

export default function NetworkCoveragePanel({
  data,
  loading,
  error,
  onClose,
  onRetry,
}) {
  const sc = data?.station_coverage || null;
  const inf = data?.infrastructure || null;
  const conn = data?.station_connectivity || null;
  const topo = data?.topology || null;
  const cat = data?.catalogue_coverage || null;
  const geo = data?.geographic_coverage || null;
  const run = data?.analysis_run || null;

  const totalConn = conn
    ? (conn.verified_connected || 0) +
      (conn.probable_connected || 0) +
      (conn.multiple_possible_connections || 0) +
      (conn.no_track_connection_found || 0) +
      (conn.missing_coordinates || 0)
    : 0;

  return (
    <aside
      className="tt-details-drawer tt-coverage-panel"
      aria-label="Network Coverage Intelligence"
    >
      <div className="tt-drawer-header">
        <div className="tt-station-header-main">
          <div className="tt-station-title-row">
            <span className="tt-station-code-pill">INFRASTRUCTURE</span>
            {run?.completed_at ? (
              <span className="tt-station-kind-pill tt-station-kind-regular">
                Analysis #{run.id} · {formatTimestampIST(run.completed_at)}
              </span>
            ) : null}
          </div>
          <h2 className="tt-station-title">Network Coverage Intelligence</h2>
        </div>

        <button
          type="button"
          className="tt-station-close-btn"
          onClick={onClose}
          title="Close network coverage"
          aria-label="Close network coverage"
        >
          <X size={16} />
        </button>
      </div>

      <div className="tt-drawer-body tt-station-body">
        {loading ? (
          <div className="tt-station-state-box">
            <RefreshCw size={18} className="tt-spin" />
            <span>Loading network coverage summary…</span>
          </div>
        ) : null}

        {!loading && error ? (
          <div className="tt-station-error-box">
            <AlertCircle size={16} />
            <div className="tt-station-error-text">
              <strong>Unable to load network coverage</strong>
              <span>{error}</span>
            </div>
            {onRetry ? (
              <button type="button" className="tt-station-retry-btn" onClick={onRetry}>
                Retry
              </button>
            ) : null}
          </div>
        ) : null}

        {!loading && data ? (
          <>
            {/* Geographic Completeness */}
            <section className="tt-station-section">
              <div className="tt-station-section-heading">
                <Compass size={14} />
                <span>Geographic Coverage</span>
                <span className="tt-station-source-tag">
                  {geo?.completeness_label || "Unavailable"}
                </span>
              </div>
              <p className="tt-station-note">
                {geo?.note ||
                  "Geographic completeness against the full operational Indian Railways network cannot be measured from OSM imports alone."}
              </p>
            </section>

            {/* A. Station Coverage */}
            {sc ? (
              <section className="tt-station-section">
                <div className="tt-station-section-heading">
                  <MapPin size={14} />
                  <span>Station Coverage</span>
                </div>
                <div className="tt-station-kv-grid">
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Mapped Stations</span>
                    <span className="tt-station-v">{fmt(sc.total_stations)}</span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Coordinate Coverage</span>
                    <span className="tt-station-v">
                      {fmt(sc.with_coordinates)} ({fmtPct(sc.coordinate_coverage_pct)})
                    </span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Missing Coordinates</span>
                    <span className="tt-station-v">{fmt(sc.without_coordinates)}</span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">In Train Catalogue</span>
                    <span className="tt-station-v">
                      {fmt(sc.in_catalogue_count)} / {fmt(sc.absent_from_catalogue_count)} absent
                    </span>
                  </div>
                </div>
                <p className="tt-station-completeness-note">{sc.note}</p>
              </section>
            ) : null}

            {/* B. Railway Infrastructure */}
            {inf ? (
              <section className="tt-station-section">
                <div className="tt-station-section-heading">
                  <Layers size={14} />
                  <span>Railway Infrastructure</span>
                  <span className="tt-station-source-tag">OSM-derived</span>
                </div>
                <div className="tt-station-kv-grid">
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Conventional Tracks</span>
                    <span className="tt-station-v">
                      {fmt(inf.conventional_track_segments)} ({fmt(inf.conventional_track_length_km)} km)
                    </span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Transit / Industrial</span>
                    <span className="tt-station-v">
                      {fmt(inf.non_conventional_track_segments)} ({fmt(inf.non_conventional_track_length_km)} km)
                    </span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Total Infrastructure Features</span>
                    <span className="tt-station-v">{fmt(inf.total_features)}</span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Platforms / Yards / Depots</span>
                    <span className="tt-station-v">
                      {fmt(inf.features_by_type?.platform ?? 0)} /{" "}
                      {fmt(inf.features_by_type?.yard ?? 0)} /{" "}
                      {fmt(inf.features_by_type?.depot ?? 0)}
                    </span>
                  </div>
                </div>

                {inf.features_by_type ? (
                  <div className="tt-station-chip-wrap">
                    {Object.entries(inf.features_by_type).map(([k, v]) => (
                      <span key={k} className="tt-station-infra-chip">
                        {k}: <strong>{fmt(v)}</strong>
                      </span>
                    ))}
                  </div>
                ) : null}

                <p className="tt-station-completeness-note">{inf.source_note}</p>
              </section>
            ) : null}

            {/* C. Station Connectivity */}
            {conn ? (
              <section className="tt-station-section">
                <div className="tt-station-section-heading">
                  <Activity size={14} />
                  <span>Station Connectivity</span>
                </div>
                <div className="tt-coverage-bars">
                  {(conn.classification_breakdown || []).map((row) => {
                    const widthPct =
                      totalConn > 0 ? Math.max(2, (row.count / totalConn) * 100) : 0;
                    return (
                      <div key={row.category} className="tt-coverage-bar-row">
                        <div className="tt-coverage-bar-head">
                          <span>{row.category}</span>
                          <strong>{fmt(row.count)}</strong>
                        </div>
                        <div className="tt-coverage-bar-track">
                          <div
                            className="tt-coverage-bar-fill"
                            style={{ width: `${widthPct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
                <p className="tt-station-completeness-note">{conn.proximity_note}</p>
              </section>
            ) : null}

            {/* D. Network Topology */}
            {topo ? (
              <section className="tt-station-section">
                <div className="tt-station-section-heading">
                  <Network size={14} />
                  <span>Network Topology</span>
                  <span className="tt-station-source-tag">
                    {topo.analysis_available ? "Available" : "Unavailable"}
                  </span>
                </div>
                <div className="tt-station-kv-grid">
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Nodes / Edges</span>
                    <span className="tt-station-v">
                      {fmt(topo.total_nodes)} / {fmt(topo.total_edges)}
                    </span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Connected Components</span>
                    <span className="tt-station-v">{fmt(topo.total_components)}</span>
                  </div>
                  <div className="tt-station-kv tt-station-kv-wide">
                    <span className="tt-station-k">Node Degrees (Terminal / Pass / Junction 3+)</span>
                    <span className="tt-station-v">
                      {fmt(topo.junction_degree_distribution?.degree_1_terminal)} /{" "}
                      {fmt(topo.junction_degree_distribution?.degree_2_passthrough)} /{" "}
                      {fmt(topo.junction_degree_distribution?.degree_3_plus_junction)}
                    </span>
                  </div>
                </div>

                {topo.components_by_classification ? (
                  <div className="tt-station-chip-wrap">
                    {Object.entries(topo.components_by_classification).map(([k, v]) => (
                      <span key={k} className="tt-station-infra-chip">
                        {k}: <strong>{fmt(v)}</strong>
                      </span>
                    ))}
                  </div>
                ) : null}

                <p className="tt-station-completeness-note">{topo.note}</p>
              </section>
            ) : null}

            {/* E. Train Catalogue Coverage */}
            {cat ? (
              <section className="tt-station-section">
                <div className="tt-station-section-heading">
                  <Database size={14} />
                  <span>Train Catalogue Coverage</span>
                </div>
                <div className="tt-station-kv-grid">
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Catalogue Trains</span>
                    <span className="tt-station-v">
                      <TrainFront size={12} style={{ marginRight: 4, verticalAlign: "middle" }} />
                      {fmt(cat.total_trains)}
                    </span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Catalogue Stops</span>
                    <span className="tt-station-v">{fmt(cat.total_stops)}</span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Unique Station Codes</span>
                    <span className="tt-station-v">{fmt(cat.unique_station_codes)}</span>
                  </div>
                  <div className="tt-station-kv">
                    <span className="tt-station-k">Stops With Timings</span>
                    <span className="tt-station-v">
                      {fmt(cat.stops_with_times)} ({fmtPct(cat.timetable_coverage_pct)})
                    </span>
                  </div>
                </div>
                <p className="tt-station-completeness-note">{cat.source_note}</p>
              </section>
            ) : null}
          </>
        ) : null}
      </div>
    </aside>
  );
}
