import { useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Search, X } from "lucide-react";
import { getTrainRouteGeometry } from "../../services/trainApi";
import { getTravelToolSchedule } from "../../services/travelToolsApi";
import {
  CategoryPill,
  ErrorBanner,
  InfoBanner,
  LoadingBlock,
  TrainPicker,
} from "./TravelToolsShared";

const OPENFREEMAP_STYLE = "https://tiles.openfreemap.org/styles/dark";

function collectCoords(geom, out = []) {
  if (!geom) return out;
  if (geom.type === "LineString" && Array.isArray(geom.coordinates)) {
    for (const c of geom.coordinates) out.push(c);
  } else if (geom.type === "MultiLineString" && Array.isArray(geom.coordinates)) {
    for (const line of geom.coordinates) {
      for (const c of line) out.push(c);
    }
  } else if (geom.type === "GeometryCollection" && Array.isArray(geom.geometries)) {
    for (const g of geom.geometries) collectCoords(g, out);
  }
  return out;
}

export function RouteExplorerTool({ initialTrainNumber = "" }) {
  const [trainNo, setTrainNo] = useState(initialTrainNumber || "12301");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [routeData, setRouteData] = useState(null);
  const [schedule, setSchedule] = useState(null);
  const [selectedStop, setSelectedStop] = useState(null);
  const mapRef = useRef(null);
  const containerRef = useRef(null);

  const loadRoute = async (tn = trainNo) => {
    const cleaned = String(tn || "").replace(/\D+/g, "");
    if (!/^\d{4,6}$/.test(cleaned)) {
      setError("Enter a valid 4–6 digit train number.");
      return;
    }
    setLoading(true);
    setError(null);
    setSelectedStop(null);
    try {
      // Load verified scheduled halts ONLY (no pass-through clutter)
      const [geomRes, schedRes] = await Promise.all([
        getTrainRouteGeometry(cleaned),
        getTravelToolSchedule(cleaned, { includePassThrough: false }),
      ]);
      setRouteData(geomRes?.data || null);
      setSchedule(schedRes || null);
    } catch (err) {
      setError(err?.response?.data?.detail || "Unable to load route details for this train.");
      setRouteData(null);
      setSchedule(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (initialTrainNumber) {
      setTrainNo(initialTrainNumber);
      loadRoute(initialTrainNumber);
    }
  }, [initialTrainNumber]);

  const stopFeatures = useMemo(() => {
    const halts = (schedule?.stops || []).filter((s) => s.is_halt);
    return {
      type: "FeatureCollection",
      features: halts
        .filter((s) => s.latitude != null && s.longitude != null)
        .map((s) => ({
          type: "Feature",
          geometry: {
            type: "Point",
            coordinates: [Number(s.longitude), Number(s.latitude)],
          },
          properties: {
            sequence: s.sequence,
            station_code: s.station_code || "",
            station_name: s.station_name || "",
            scheduled_arrival: s.scheduled_arrival || "",
            scheduled_departure: s.scheduled_departure || "",
            halt_label: s.halt_label || "",
            journey_day: s.journey_day || 1,
            distance_km: s.distance_km != null ? s.distance_km : "",
            distance_source: s.distance_source || "",
            is_origin: Boolean(s.is_origin),
            is_destination: Boolean(s.is_destination),
          },
        })),
    };
  }, [schedule]);

  useEffect(() => {
    if (!containerRef.current || !routeData?.geometry) return undefined;

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: OPENFREEMAP_STYLE,
      center: [78.96, 22.59],
      zoom: 4.5,
      attributionControl: true,
    });
    mapRef.current = map;

    map.on("load", () => {
      map.addSource("tt-route-explorer-src", {
        type: "geojson",
        data: {
          type: "Feature",
          geometry: routeData.geometry,
          properties: {},
        },
      });
      map.addLayer({
        id: "tt-route-explorer-glow",
        type: "line",
        source: "tt-route-explorer-src",
        paint: {
          "line-color": "#66BFFF",
          "line-width": 7,
          "line-opacity": 0.25,
        },
      });
      map.addLayer({
        id: "tt-route-explorer-line",
        type: "line",
        source: "tt-route-explorer-src",
        paint: {
          "line-color": "#55DFA5",
          "line-width": 3,
          "line-opacity": 0.96,
        },
      });

      map.addSource("tt-route-stops-src", {
        type: "geojson",
        data: stopFeatures,
      });

      map.addLayer({
        id: "tt-route-halt-markers",
        type: "circle",
        source: "tt-route-stops-src",
        paint: {
          "circle-radius": [
            "case",
            ["any", ["get", "is_origin"], ["get", "is_destination"]],
            8,
            6,
          ],
          "circle-color": [
            "case",
            ["get", "is_origin"],
            "#34d399",
            ["get", "is_destination"],
            "#f59e0b",
            "#66bfff",
          ],
          "circle-stroke-width": 2,
          "circle-stroke-color": "#0b0e17",
        },
      });

      map.addLayer({
        id: "tt-route-halt-labels",
        type: "symbol",
        source: "tt-route-stops-src",
        layout: {
          "text-field": ["get", "station_code"],
          "text-size": 11,
          "text-offset": [0, 1.2],
          "text-anchor": "top",
        },
        paint: {
          "text-color": "#f2f5fc",
          "text-halo-color": "#0b0e17",
          "text-halo-width": 1.5,
        },
      });

      const showStop = (e) => {
        const feat = e.features?.[0];
        if (!feat?.properties) return;
        setSelectedStop({
          sequence: feat.properties.sequence,
          station_code: feat.properties.station_code,
          station_name: feat.properties.station_name,
          scheduled_arrival: feat.properties.scheduled_arrival,
          scheduled_departure: feat.properties.scheduled_departure,
          halt_label: feat.properties.halt_label,
          journey_day: feat.properties.journey_day,
          distance_km: feat.properties.distance_km,
          distance_source: feat.properties.distance_source,
        });
      };

      map.on("click", "tt-route-halt-markers", showStop);
      map.on("mouseenter", "tt-route-halt-markers", (e) => {
        map.getCanvas().style.cursor = "pointer";
        showStop(e);
      });
      map.on("mouseleave", "tt-route-halt-markers", () => {
        map.getCanvas().style.cursor = "";
      });

      const coords = collectCoords(routeData.geometry);
      if (coords.length > 0) {
        const bounds = new maplibregl.LngLatBounds(coords[0], coords[0]);
        for (const c of coords) bounds.extend(c);
        map.fitBounds(bounds, { padding: 48, maxZoom: 10, duration: 0 });
      }
    });

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, [routeData, stopFeatures]);

  const quality = routeData?.geometry_quality || schedule?.route_geometry_quality;
  const scheduledHaltCount = stopFeatures.features.length;

  return (
    <div className="t3-panel t3-border-glow t3-variant-d">
      <form
        className="t3-form-grid"
        onSubmit={(e) => {
          e.preventDefault();
          loadRoute();
        }}
      >
        <TrainPicker
          id="re-train"
          label="Train Number or Name"
          value={trainNo}
          onChange={(tn) => setTrainNo(tn)}
        />
        <button type="submit" className="t3-btn t3-btn-primary">
          <Search size={14} />
          Explore Route
        </button>
      </form>

      {error && <ErrorBanner message={error} />}
      {loading && <LoadingBlock label="Loading train route and scheduled stops..." />}

      {!loading && schedule && (
        <>
          <div className="t3-result-head">
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <strong className="t3-result-title">
                {schedule.train_number} · {schedule.train_name}
              </strong>
              <CategoryPill category={schedule.category} color={schedule.category_color} />
            </div>
            <span className="t3-badge t3-badge-neutral">
              {scheduledHaltCount} scheduled stop{scheduledHaltCount === 1 ? "" : "s"}
            </span>
          </div>

          {(() => {
            const totalHalts = (schedule.stops || []).filter((s) => s.is_halt).length;
            const unmapped = totalHalts - scheduledHaltCount;
            return unmapped > 0 ? (
              <InfoBanner
                warn
                message={`${unmapped} scheduled stop${unmapped === 1 ? " has" : "s have"} no verified coordinates and cannot be placed on the map.`}
              />
            ) : null;
          })()}

          {quality === "PARTIAL" && (
            <InfoBanner
              warn
              message="Only part of this train's route is currently mapped along railway tracks. Missing sections are left blank rather than drawn with straight lines."
            />
          )}

          {routeData?.geometry ? (
            <div className="t3-map-shell">
              <div
                ref={containerRef}
                className="t3-map-box"
                aria-label="Train route and scheduled halt stations map"
              />
              {selectedStop && (
                <div className="t3-stop-popover" data-testid="route-stop-popover">
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
                    <strong>
                      #{selectedStop.sequence} · {selectedStop.station_code}
                    </strong>
                    <button
                      type="button"
                      onClick={() => setSelectedStop(null)}
                      aria-label="Close stop details"
                      style={{ background: "none", border: "none", color: "#94a3b8", cursor: "pointer" }}
                    >
                      <X size={14} />
                    </button>
                  </div>
                  <span>{selectedStop.station_name}</span>
                  <span style={{ color: "#96a2b8" }}>
                    Arr: {selectedStop.scheduled_arrival || "—"} · Dep: {selectedStop.scheduled_departure || "—"}
                  </span>
                  <span style={{ color: "#96a2b8" }}>
                    Halt: {selectedStop.halt_label || "—"} · Day {selectedStop.journey_day}
                    {selectedStop.distance_km !== "" && selectedStop.distance_km != null
                      ? ` · ${selectedStop.distance_source === "ROUTE_ESTIMATE" ? "~" : ""}${selectedStop.distance_km} km`
                      : ""}
                  </span>
                </div>
              )}
            </div>
          ) : (
            <InfoBanner
              warn
              message="A mapped railway route is not available for this train yet. TrainTrack never draws straight placeholder lines between stations."
            />
          )}

          <div className="t3-meta-row">
            <span><strong>Origin:</strong> {schedule.origin_code} ({schedule.origin_name})</span>
            <span><strong>Destination:</strong> {schedule.destination_code} ({schedule.destination_name})</span>
            <span><strong>Distance:</strong> {schedule.total_distance_km != null ? `${schedule.total_distance_km} km` : "—"}</span>
          </div>

          <div className="t3-table-wrap" style={{ maxHeight: 240, overflowY: "auto" }}>
            <table className="t3-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Scheduled Stop</th>
                  <th>Arr</th>
                  <th>Dep</th>
                  <th>Halt</th>
                  <th>Dist (km)</th>
                </tr>
              </thead>
              <tbody>
                {(schedule.stops || [])
                  .filter((s) => s.is_halt)
                  .map((s) => {
                    const isSelected =
                      selectedStop &&
                      String(selectedStop.station_code) === String(s.station_code);
                    return (
                      <tr
                        key={`${s.sequence}-${s.station_code}`}
                        style={{
                          cursor: s.latitude != null ? "pointer" : "default",
                          background: isSelected ? "var(--t3-accent-bg)" : undefined,
                        }}
                        onClick={() => {
                          setSelectedStop({
                            sequence: s.sequence,
                            station_code: s.station_code,
                            station_name: s.station_name,
                            scheduled_arrival: s.scheduled_arrival,
                            scheduled_departure: s.scheduled_departure,
                            halt_label: s.halt_label,
                            journey_day: s.journey_day,
                            distance_km: s.distance_km != null ? s.distance_km : "",
                            distance_source: s.distance_source || "",
                          });
                          if (mapRef.current && s.latitude != null && s.longitude != null) {
                            mapRef.current.flyTo({
                              center: [Number(s.longitude), Number(s.latitude)],
                              zoom: Math.max(mapRef.current.getZoom(), 7.5),
                              duration: 500,
                            });
                          }
                        }}
                      >
                        <td>{s.sequence}</td>
                        <td>
                          <strong>{s.station_code}</strong> {s.station_name}
                        </td>
                        <td>{s.scheduled_arrival || "—"}</td>
                        <td>{s.scheduled_departure || "—"}</td>
                        <td>{s.halt_label || "—"}</td>
                        <td>
                          {s.distance_km != null
                            ? `${s.distance_source === "ROUTE_ESTIMATE" ? "~" : ""}${s.distance_km}`
                            : "—"}
                        </td>
                      </tr>
                    );
                  })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
