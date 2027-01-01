import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Info } from "lucide-react";
import maplibregl from "maplibre-gl";

import {
  getInfrastructureJunctionsInBounds,
  getInfrastructureTracksInBounds,
  getInfrastructureYardsInBounds,
} from "../../services/stationApi";
import {
  createAtlasStyle,
  EMPTY_FEATURE_COLLECTION,
  RAIL_VISUAL_STYLES,
} from "../../utils/atlasStyle";
import {
  computeScaleKmPer100Px,
} from "../../utils/railwayZones";
import { registerStationExplorerIcons } from "../../utils/stationIcons";
import {
  formatTimestampIST,
  isValidCoordinatePair,
} from "../../utils/trainUtils";
import { getDelayDisplayMeta } from "../../utils/delayFormatter";
import {
  APPROVED_TRAIN_CATEGORIES,
  computeLiveTrainInstanceId,
  getTrainCategoryColor,
  isTrainVisibleForCategories,
  resolveTrainClassification,
  SELECTED_ROUTE_COLOR,
  UNRESOLVED_TRAIN_COLOR,
} from "../../utils/trainColors";
import { resolveJourneyDate } from "../../utils/journeyDateResolver";
import MapLegend from "./MapLegend";

const INDIA_CENTER = [82.2, 21.8];
const INDIA_ZOOM = 4.05;
const INDIA_BEARING = 0;
const DEFAULT_INDIA_CAMERA = {
  center: INDIA_CENTER,
  zoom: INDIA_ZOOM,
  bearing: INDIA_BEARING,
  pitch: 0,
};

function prefersReducedMotion() {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

function resetCameraToIndia(map, { animate = true } = {}) {
  if (!map) return;
  map.stop();
  if (animate && !prefersReducedMotion()) {
    map.easeTo({
      ...DEFAULT_INDIA_CAMERA,
      duration: 480,
    });
  } else {
    map.jumpTo(DEFAULT_INDIA_CAMERA);
  }
}
const LIVE_MAP_STATION_MIN_CLICK_ZOOM = 9.0;

const STATION_CATEGORY_META = {
  capital_hub: { label: "Capital Hub", color: "#B58CFF" },
  tier_1_hub: { label: "Tier 1 Hub", color: "#36D6FF" },
  tier_2_hub: { label: "Tier 2 Hub", color: "#36D69A" },
  regional_station: { label: "Regional Station", color: "#F5B94C" },
};

function getScaleBarKm(map) {
  if (!map) return Infinity;
  const container = map.getContainer?.();
  const scaleEl = container?.querySelector?.(".maplibregl-ctrl-scale");
  const raw = scaleEl?.textContent?.trim();
  if (raw) {
    const m = /^([\d.]+)\s*(km|m)$/i.exec(raw);
    if (m) {
      const val = Number(m[1]);
      if (Number.isFinite(val)) {
        return m[2].toLowerCase() === "m" ? val / 1000 : val;
      }
    }
  }
  const center = map.getCenter?.();
  const zoom = map.getZoom?.();
  if (!center || !Number.isFinite(zoom)) return Infinity;
  const metersPerPx =
    (40075016.686 * Math.cos((center.lat * Math.PI) / 180)) /
    (512 * Math.pow(2, zoom));
  return (metersPerPx * 100) / 1000;
}

function buildStationHoverHtml(p) {
  const name = escapeHtml(p.station_name || p.station_code || "Station");
  const code = escapeHtml(p.station_code || "");
  const catMeta =
    STATION_CATEGORY_META[p.station_category] ||
    STATION_CATEGORY_META.regional_station;
  const state = p.state ? escapeHtml(p.state) : "";
  const zone = p.zone ? escapeHtml(p.zone) : "";
  const pf =
    p.platform_count != null && Number(p.platform_count) > 0
      ? Number(p.platform_count)
      : null;

  const metaItems = [];
  if (state) {
    metaItems.push(
      `<div class="tt-station-hover-field"><span class="tt-station-hover-k">State</span><span class="tt-station-hover-v">${state}</span></div>`
    );
  }
  if (zone) {
    metaItems.push(
      `<div class="tt-station-hover-field"><span class="tt-station-hover-k">Railway Zone</span><span class="tt-station-hover-v">${zone}</span></div>`
    );
  }
  if (pf !== null) {
    metaItems.push(
      `<div class="tt-station-hover-field"><span class="tt-station-hover-k">Platforms</span><span class="tt-station-hover-v">${pf}</span></div>`
    );
  }

  return `
    <div class="tt-station-hover-card" style="--tt-station-hover-cat:${catMeta.color};">
      <div class="tt-station-hover-accent"></div>
      <div class="tt-station-hover-title">${name}</div>
      <div class="tt-station-hover-sub">
        <span class="tt-station-hover-code">${code}</span>
        <span class="tt-station-hover-cat" style="color:${catMeta.color};border-color:${catMeta.color}4D;background:${catMeta.color}18;">
          <span class="tt-station-hover-cat-dot" style="background:${catMeta.color};"></span>
          ${escapeHtml(catMeta.label)}
        </span>
      </div>
      ${metaItems.length > 0 ? `<div class="tt-station-hover-grid">${metaItems.join("")}</div>` : ""}
    </div>
  `;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function buildHoverCardHtml(p) {
  const trainNumber = escapeHtml(p.train_number || "—");
  const isPending = String(p.enrichment_status || "").toUpperCase() === "PENDING";
  const isProvisional = Boolean(p.is_provisional) || String(p.enrichment_status || "").toUpperCase() === "PROVISIONAL_UNVERIFIED";
  const rawName = String(p.train_name || "").trim();
  const hasName = Boolean(rawName);
  const trainNameHtml = hasName
    ? escapeHtml(rawName)
    : isPending
    ? `<span class="tt-circular-train-loader" style="width:14px;height:14px;margin-right:6px;vertical-align:middle" aria-hidden="true"><span class="tt-circular-train-ring" style="border-width:1.5px"></span></span>`
    : escapeHtml(`Train ${trainNumber}`);
  const catColor = escapeHtml(
    p.train_color ||
      (p.train_category && getTrainCategoryColor(p.train_category)?.color) ||
      UNRESOLVED_TRAIN_COLOR
  );

  const rawSpeed = p.speed !== "" && p.speed != null ? Number(p.speed) : NaN;
  const hasSpeed = Number.isFinite(rawSpeed) && rawSpeed >= 0;
  const speedText = hasSpeed
    ? `${Math.round(rawSpeed)} km/h`
    : "—";

  const delayMeta = getDelayDisplayMeta(p.delay_minutes, { onTimeLabel: "On Time" });
  const delayText = delayMeta ? delayMeta.text : "—";
  const delayTone = !delayMeta
    ? "is-muted"
    : delayMeta.tone === "delayed"
    ? "is-delayed"
    : delayMeta.tone === "early"
    ? "is-early"
    : "is-ontime";

  const originName = String(p.source_station_name || "").trim();
  const destName = String(p.destination_station_name || "").trim();
  const hasRoute = Boolean(originName && destName);

  return `
    <div class="tt-hover-card" style="--tt-hover-cat:${catColor}">
      <div class="tt-hover-accent" aria-hidden="true"></div>
      <div class="tt-hover-identity">
        <div class="tt-hover-num-row">
          <span class="tt-hover-cat-dot" aria-hidden="true"></span>
          <span class="tt-hover-num">${trainNumber}</span>
        </div>
        <div class="tt-hover-name">${trainNameHtml}</div>
      </div>
      <div class="tt-hover-metrics">
        <div class="tt-hover-metric">
          <span class="tt-hover-metric-label">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 14 4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0"/></svg>
            APPROX. SPEED
          </span>
          <span class="tt-hover-metric-val ${hasSpeed ? "" : "is-muted"}">${escapeHtml(speedText)}</span>
        </div>
        <div class="tt-hover-metric">
          <span class="tt-hover-metric-label">DELAY</span>
          <span class="tt-hover-metric-val ${delayTone}">${escapeHtml(delayText)}</span>
        </div>
      </div>
      ${
        hasRoute
          ? `<div class="tt-hover-route"><span class="tt-hover-endpoint">${escapeHtml(originName)}</span><span class="tt-hover-arrow" aria-hidden="true">→</span><span class="tt-hover-endpoint">${escapeHtml(destName)}</span></div>`
          : isPending
          ? `<div class="tt-hover-route"><span class="tt-circular-train-loader" style="width:14px;height:14px" aria-hidden="true"><span class="tt-circular-train-ring" style="border-width:1.5px"></span></span></div>`
          : ``
      }
      ${
        isProvisional
          ? `<div class="tt-hover-route" style="opacity:0.78;font-size:10.5px;">Provisional · Others (verifying)</div>`
          : ``
      }
    </div>
  `;
}

function padBounds(bounds, ratio = 0.35) {
  const lonSpan = Math.max(0.5, bounds.maxLon - bounds.minLon);
  const latSpan = Math.max(0.5, bounds.maxLat - bounds.minLat);
  return {
    minLon: Math.max(-180, bounds.minLon - lonSpan * ratio),
    minLat: Math.max(-90, bounds.minLat - latSpan * ratio),
    maxLon: Math.min(180, bounds.maxLon + lonSpan * ratio),
    maxLat: Math.min(90, bounds.maxLat + latSpan * ratio),
  };
}

function isBoundsCovered(bounds, regions, minRank = 1) {
  return regions.some(
    (r) =>
      r.rank >= minRank &&
      bounds.minLon >= r.bounds.minLon &&
      bounds.minLat >= r.bounds.minLat &&
      bounds.maxLon <= r.bounds.maxLon &&
      bounds.maxLat <= r.bounds.maxLat
  );
}

function mergeGeoJsonIntoCache(cacheMap, geojson, rank = 1) {
  const incoming = Array.isArray(geojson?.features) ? geojson.features : [];
  let changed = 0;
  for (let i = 0; i < incoming.length; i += 1) {
    const f = incoming[i];
    if (!f || !f.geometry) continue;
    const coords = f.geometry.coordinates;
    const fallbackCoord = Array.isArray(coords?.[0])
      ? `${coords[0][0]},${coords[0][1]}`
      : Array.isArray(coords)
      ? `${coords[0]},${coords[1]}`
      : String(i);
    const key =
      f.id ??
      f.properties?.id ??
      f.properties?.osm_id ??
      f.properties?.station_code ??
      `${f.geometry.type}:${fallbackCoord}`;
    const existing = cacheMap.get(key);
    if (!existing || (existing._ttRank || 0) < rank) {
      cacheMap.set(key, { ...f, _ttRank: rank });
      changed += 1;
    }
  }
  return {
    added: changed,
    featureCollection: {
      type: "FeatureCollection",
      features: Array.from(cacheMap.values()),
    },
  };
}

export const DEFAULT_LAYERS = {
  stateBoundaries: true,
  districtBoundaries: true,
  railwayCorridors: true,
  physicalTracks: true,
  railwayStations: true,
  majorJunctions: true,
  railwayYards: true,
  sidingsLoops: true,
  railwayDepots: true,
  platformInfrastructure: true,
  citiesSettlements: true,
  trainMarkers: true,
};

const LAYER_ID_MAP = {
  stateBoundaries: ["boundary-state", "place-state"],
  districtBoundaries: ["boundary-district"],
  railwayCorridors: ["rail-corridors"],
  physicalTracks: [
    "rail-tracks",
    "infra-tracks-main",
    "infra-tracks-secondary",
    "infra-tracks-narrow-gauge",
    "infra-tracks-industrial",
  ],
  railwayStations: [
    "traintrack-stations-circle",
    "station-explorer-hubs-pin",
    "station-explorer-tier2-pin",
    "station-explorer-regional-pin",
    "station-explorer-hubs-label",
    "station-explorer-tier2-label",
    "traintrack-stations-label",
  ],
  trainMarkers: [
    "live-map-trains-pulse",
    "live-map-trains-halo",
    "live-map-trains-circle",
    "live-map-trains-core-highlight",
    "live-map-trains-selected-outer-glow",
    "live-map-trains-selected-glow",
    "live-map-trains-selected-core",
  ],
  majorJunctions: [
    "traintrack-junctions-circle",
    "infra-junctions-circle",
    "infra-junctions-label",
  ],
  railwayYards: ["rail-yards", "infra-yards-fill", "infra-yards-outline"],
  sidingsLoops: ["infra-tracks-siding"],
  railwayDepots: ["infra-depots-circle"],
  platformInfrastructure: ["infra-platforms-fill", "infra-platforms-line"],
  citiesSettlements: ["place-city", "place-town", "place-village"],
};

export default function TrainMap({
  mode = "live",
  appMode = "LIVE_MODE",
  onMapReady = null,
  onMapError = null,
  infraRetryNonce = 0,
  selectedTrain,
  selectedPosition,
  selectedRoute,
  journeyProgress = null,
  routeIntelligence = null,
  liveTrains = [],
  classificationReady = false,
  onSelectLiveTrain = null,
  onRequestTrainEnrichment = null,
  selectedStation = null,
  onSelectStation = null,
  stationFocusNonce = 0,
  visibleStations,
  onBoundsChange,
  filters,
  layers: layersProp,
  selectedCategories = APPROVED_TRAIN_CATEGORIES,
  onToggleCategory = null,
  onResetCategories = null,
  onHideAllCategories = null,
  animateLiveMarkers = false,
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const debounceRef = useRef(null);
  const infraAbortRef = useRef(null);
  const initialInfraInFlightRef = useRef(false);
  const emitBoundsRef = useRef(null);
  const activeSelectionKeyRef = useRef(null);
  const lastFramedSelectionKeyRef = useRef(null);
  const lastRouteKeyRef = useRef(null);
  const lastLiveTrainsSigRef = useRef("");
  const hasPublishedTrainsRef = useRef(false);
  const lastStationsSigRef = useRef("");
  const infraTracksCacheRef = useRef({ featuresByKey: new Map(), loadedRegions: [] });
  const infraJunctionsCacheRef = useRef({ featuresByKey: new Map(), loadedRegions: [] });
  const infraYardsCacheRef = useRef({ featuresByKey: new Map(), loadedRegions: [] });
  const [infraNetworkReady, setInfraNetworkReady] = useState(false);
  const infraNetworkReadyRef = useRef(false);
  const onMapReadyRef = useRef(onMapReady);
  const onMapErrorRef = useRef(onMapError);
  onMapReadyRef.current = onMapReady;
  onMapErrorRef.current = onMapError;
  const lifecycleDiagRef = useRef({
    mapCreateCount: 0,
    styleLoadCount: 0,
    infraTracksSetDataCount: 0,
    infraRequestCount: 0,
    infraJunctionsSetDataCount: 0,
    infraYardsSetDataCount: 0,
    stationsSetDataCount: 0,
    liveTrainsSetDataCount: 0,
    mapInitAt: null,
    infraRequestStartAt: null,
    infraReadyAt: null,
    mapRevealedAt: null,
    liveTrainsRevealedAt: null,
  });
  const resizeRafRef = useRef(null);
  const onSelectStationRef = useRef(onSelectStation);
  const onSelectLiveTrainRef = useRef(onSelectLiveTrain);
  const onRequestTrainEnrichmentRef = useRef(onRequestTrainEnrichment);
  const hoveredInstanceIdRef = useRef(null);
  const liveHoverPopupRef = useRef(null);
  const liveTrainsRef = useRef(liveTrains);
  const modeRef = useRef(mode);
  const prevModeRef = useRef(mode);
  modeRef.current = mode;
  const lastStationFocusNonceRef = useRef(0);

  const [attributionOpen, setAttributionOpen] = useState(false);
  const attributionControlRef = useRef(null);
  const [currentScaleKm, setCurrentScaleKm] = useState(null);

  useEffect(() => {
    if (!attributionOpen) return undefined;
    const handlePointerDown = (e) => {
      if (
        attributionControlRef.current &&
        !attributionControlRef.current.contains(e.target)
      ) {
        setAttributionOpen(false);
      }
    };
    const handleKeyDown = (e) => {
      if (e.key === "Escape") setAttributionOpen(false);
    };
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
      return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [attributionOpen]);
  const [stationCategoryCounts, setStationCategoryCounts] = useState({
    capital_hub: 0,
    tier_1_hub: 0,
    tier_2_hub: 0,
    regional_station: 0,
  });
  const [selectedStationCategories, setSelectedStationCategories] = useState([
    "capital_hub",
    "tier_1_hub",
    "tier_2_hub",
    "regional_station",
  ]);
  const layers = layersProp || DEFAULT_LAYERS;

  const activeCategoryList = Array.isArray(selectedCategories)
    ? selectedCategories
    : APPROVED_TRAIN_CATEGORIES;
  const activeCategorySet = new Set(activeCategoryList);
  const selectedTrainCls = selectedTrain
    ? resolveTrainClassification({
        verifiedEntry:
          selectedTrain.category && selectedTrain.category !== "Others"
            ? { category: selectedTrain.category }
            : null,
        trainName: selectedTrain.train_name,
        explicitCategory: selectedTrain.category,
      })
    : null;
  const trainMatchesFilters = Boolean(
    selectedTrain && isTrainVisibleForCategories(selectedTrainCls, activeCategorySet)
  );

  const hasValidTrainCoords =
    layers.trainMarkers &&
    trainMatchesFilters &&
    selectedPosition &&
    isValidCoordinatePair(selectedPosition.latitude, selectedPosition.longitude);

  // Initialize MapLibre GL map once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return undefined;

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: createAtlasStyle("standard"),
      center: INDIA_CENTER,
      zoom: INDIA_ZOOM,
      bearing: INDIA_BEARING,
      pitch: 0,
      minZoom: 3.5,
      maxZoom: 17,
      attributionControl: false,
      trackResize: false,
      refreshExpiredTiles: false,
      maxTileCacheSize: 512,
    });
    lifecycleDiagRef.current.mapCreateCount += 1;
    lifecycleDiagRef.current.mapInitAt = performance.now();
    containerRef.current._ttLifecycleDiagnostics = lifecycleDiagRef.current;
    containerRef.current._ttMap = map;

    map.addControl(
      new maplibregl.NavigationControl({ showCompass: false }),
      "bottom-right"
    );
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");

    const emitBounds = () => {
      const b = map.getBounds();
      if (!b) return;
      const bounds = {
        minLon: Math.max(-180, b.getWest()),
        minLat: Math.max(-90, b.getSouth()),
        maxLon: Math.min(180, b.getEast()),
        maxLat: Math.min(90, b.getNorth()),
      };
      onBoundsChange(bounds);

      const zoom = map.getZoom();
      const tracksCache = infraTracksCacheRef.current;
      const juncCache = infraJunctionsCacheRef.current;
      const yardsCache = infraYardsCacheRef.current;
      const trackTier = zoom < 7 ? 1 : zoom < 11 ? 2 : 3;

      const needTracks =
        Boolean(map.getSource("infra-tracks")) &&
        zoom >= 3.5 &&
        !isBoundsCovered(bounds, tracksCache.loadedRegions, trackTier) &&
        !( !infraNetworkReadyRef.current && initialInfraInFlightRef.current );
      const needJunctions =
        Boolean(map.getSource("infra-junctions")) &&
        zoom >= 5.5 &&
        !isBoundsCovered(bounds, juncCache.loadedRegions, 1);
      const needYards =
        Boolean(map.getSource("infra-yards")) &&
        zoom >= 11.5 &&
        !isBoundsCovered(bounds, yardsCache.loadedRegions, 1);

      if (!needTracks && !needJunctions && !needYards) {
        return;
      }

      if (infraNetworkReadyRef.current && infraAbortRef.current) {
        infraAbortRef.current.abort();
      }
      const controller = new AbortController();
      infraAbortRef.current = controller;
      const padded = padBounds(bounds, 0.35);

      const confirmInfraReady = () => {
        if (infraNetworkReadyRef.current) return;
        const src = map.getSource("infra-tracks");
        const hasTracks = tracksCache.featuresByKey.size > 0;
        if (!src || !hasTracks) return;

        const finalizeReady = () => {
          if (infraNetworkReadyRef.current) return;
          const now = performance.now();
          lifecycleDiagRef.current.infraReadyAt = now;
          lifecycleDiagRef.current.mapRevealedAt = now;
          infraNetworkReadyRef.current = true;
          setInfraNetworkReady(true);
          onMapReadyRef.current?.();
        };

        if (map.isSourceLoaded("infra-tracks")) {
          requestAnimationFrame(finalizeReady);
          return;
        }
        const onSourceData = (ev) => {
          if (ev.sourceId === "infra-tracks" && map.isSourceLoaded("infra-tracks")) {
            map.off("sourcedata", onSourceData);
            requestAnimationFrame(finalizeReady);
          }
        };
        map.on("sourcedata", onSourceData);
      };

      if (needTracks) {
        const isInitialLoad = !infraNetworkReadyRef.current;
        if (isInitialLoad) {
          initialInfraInFlightRef.current = true;
        }
        if (lifecycleDiagRef.current.infraRequestStartAt == null) {
          lifecycleDiagRef.current.infraRequestStartAt = performance.now();
        }
        lifecycleDiagRef.current.infraRequestCount += 1;

        getInfrastructureTracksInBounds({
          ...padded,
          zoom,
          limit: zoom < 7 ? 60000 : 20000,
          signal: controller.signal,
        })
          .then((res) => {
            if (isInitialLoad) {
              initialInfraInFlightRef.current = false;
            }
            if (controller.signal.aborted) return;
            const src = map.getSource("infra-tracks");
            if (res?.success && res?.data && src) {
              tracksCache.loadedRegions.push({ bounds: padded, rank: trackTier });
              if (tracksCache.loadedRegions.length > 24) {
                tracksCache.loadedRegions.shift();
              }
              const merged = mergeGeoJsonIntoCache(
                tracksCache.featuresByKey,
                res.data,
                trackTier
              );
              if (merged.added > 0) {
                lifecycleDiagRef.current.infraTracksSetDataCount += 1;
                src.setData(merged.featureCollection);
              }
              if (tracksCache.featuresByKey.size > 0) {
                confirmInfraReady();
              } else if (isInitialLoad) {
                onMapErrorRef.current?.("Railway network data returned no track segments.");
              }
            } else if (isInitialLoad) {
              onMapErrorRef.current?.("Railway network data could not be loaded.");
            }
          })
          .catch((err) => {
            if (isInitialLoad) {
              initialInfraInFlightRef.current = false;
            }
            if (controller.signal.aborted || err?.name === "CanceledError" || err?.name === "AbortError") {
              return;
            }
            if (!infraNetworkReadyRef.current && tracksCache.featuresByKey.size === 0) {
              onMapErrorRef.current?.(
                err?.message || "Failed to load railway network geometry."
              );
            }
          });
      }

      if (needJunctions) {
        getInfrastructureJunctionsInBounds({
          ...padded,
          limit: 500,
          signal: controller.signal,
        })
          .then((res) => {
            if (controller.signal.aborted) return;
            const src = map.getSource("infra-junctions");
            if (res?.success && res?.data && src) {
              juncCache.loadedRegions.push({ bounds: padded, rank: 1 });
              if (juncCache.loadedRegions.length > 24) {
                juncCache.loadedRegions.shift();
              }
              const merged = mergeGeoJsonIntoCache(juncCache.featuresByKey, res.data);
              if (merged.added > 0) {
                lifecycleDiagRef.current.infraJunctionsSetDataCount += 1;
                src.setData(merged.featureCollection);
              }
            }
          })
          .catch(() => {});
      }

      if (needYards) {
        getInfrastructureYardsInBounds({
          ...padded,
          limit: 1000,
          signal: controller.signal,
        })
          .then((res) => {
            if (controller.signal.aborted) return;
            const src = map.getSource("infra-yards");
            if (res?.success && res?.data && src) {
              yardsCache.loadedRegions.push({ bounds: padded, rank: 1 });
              if (yardsCache.loadedRegions.length > 24) {
                yardsCache.loadedRegions.shift();
              }
              const merged = mergeGeoJsonIntoCache(yardsCache.featuresByKey, res.data);
              if (merged.added > 0) {
                lifecycleDiagRef.current.infraYardsSetDataCount += 1;
                src.setData(merged.featureCollection);
              }
            }
          })
          .catch(() => {});
      }
    };

    emitBoundsRef.current = emitBounds;

    const scheduleBounds = () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
      debounceRef.current = setTimeout(emitBounds, 280);
    };

    const ensureStationIcons = () => {
      if (map.style) {
        registerStationExplorerIcons(map);
      }
    };
    ensureStationIcons();
    map.on("style.load", () => {
      lifecycleDiagRef.current.styleLoadCount += 1;
      ensureStationIcons();
    });
    map.on("styledata", ensureStationIcons);

    let initialBoundsEmitted = false;
    const updateScaleReadout = () => {
      const km = computeScaleKmPer100Px(map);
      if (Number.isFinite(km)) {
        setCurrentScaleKm((prev) =>
          prev === null || Math.abs(prev - km) >= 1 ? Math.round(km) : prev
        );
      }
    };

    const emitBoundsOnceOnLoad = () => {
      if (initialBoundsEmitted) return;
      initialBoundsEmitted = true;
      updateScaleReadout();
      emitBounds();
    };
    map.on("load", () => {
      ensureStationIcons();
      emitBoundsOnceOnLoad();
    });
    map.on("zoom", updateScaleReadout);
    map.on("moveend", updateScaleReadout);
    if (map.loaded() || map.isStyleLoaded()) {
      emitBoundsOnceOnLoad();
    }
    map.on("error", (e) => {
      console.warn("MapLibre:", e?.error?.message || e?.message || "map error");
    });
    map.on("moveend", scheduleBounds);

    const markUserCameraControl = (e) => {
      if (e?.originalEvent && activeSelectionKeyRef.current) {
        lastFramedSelectionKeyRef.current = activeSelectionKeyRef.current;
      }
    };
    map.on("dragstart", markUserCameraControl);
    map.on("zoomstart", markUserCameraControl);

    const isStationClickAllowed = () =>
      modeRef.current !== "live" || map.getZoom() >= LIVE_MAP_STATION_MIN_CLICK_ZOOM;

    const handleStationClick = (e) => {
      if (!isStationClickAllowed()) return;
      if (e?.originalEvent?._ttStationHandled) return;
      const feature = e.features?.[0];
      if (!feature) return;
      if (e?.originalEvent) {
        e.originalEvent._ttStationHandled = true;
      }
      const props = feature.properties || {};
      const coords = feature.geometry?.coordinates || [];
      const lon = Number(coords[0]);
      const lat = Number(coords[1]);
      if (onSelectStationRef.current && props.station_code) {
        onSelectStationRef.current(
          {
            station_code: props.station_code,
            station_name: props.station_name || props.station_code,
            latitude: Number.isFinite(lat) ? lat : null,
            longitude: Number.isFinite(lon) ? lon : null,
            is_junction: Boolean(props.is_junction),
            zone: props.zone || null,
            state: props.state || null,
          },
          { focus: false }
        );
        return;
      }
      new maplibregl.Popup({ closeButton: true, maxWidth: "240px" })
        .setLngLat(feature.geometry.coordinates)
        .setHTML(
          `<div class="tt-maplib-popup"><strong>${props.station_code || ""}</strong> — ${
            props.station_name || ""
          }</div>`
        )
        .addTo(map);
    };

    map.on("click", "traintrack-junctions-circle", handleStationClick);
    map.on("click", "traintrack-stations-circle", handleStationClick);
    map.on("click", "station-explorer-hubs-pin", handleStationClick);
    map.on("click", "station-explorer-tier2-pin", handleStationClick);
    map.on("click", "station-explorer-regional-pin", handleStationClick);
    map.on("click", "selected-route-stops-circle", handleStationClick);
    map.on("click", "selected-route-origin-circle", handleStationClick);
    map.on("click", "selected-route-dest-circle", handleStationClick);

    const setPointer = () => {
      if (!isStationClickAllowed()) return;
      map.getCanvas().style.cursor = "pointer";
    };
    const clearPointer = () => {
      map.getCanvas().style.cursor = "";
    };
    map.on("mouseenter", "traintrack-stations-circle", setPointer);
    map.on("mouseleave", "traintrack-stations-circle", clearPointer);
    map.on("mouseenter", "traintrack-junctions-circle", setPointer);
    map.on("mouseleave", "traintrack-junctions-circle", clearPointer);
    map.on("mouseenter", "station-explorer-hubs-pin", setPointer);
    map.on("mouseleave", "station-explorer-hubs-pin", clearPointer);
    map.on("mouseenter", "station-explorer-tier2-pin", setPointer);
    map.on("mouseleave", "station-explorer-tier2-pin", clearPointer);
    map.on("mouseenter", "station-explorer-regional-pin", setPointer);
    map.on("mouseleave", "station-explorer-regional-pin", clearPointer);
    map.on("mouseenter", "selected-route-stops-circle", setPointer);
    map.on("mouseleave", "selected-route-stops-circle", clearPointer);
    map.on("mouseenter", "selected-route-origin-circle", setPointer);
    map.on("mouseleave", "selected-route-origin-circle", clearPointer);
    map.on("mouseenter", "selected-route-dest-circle", setPointer);
    map.on("mouseleave", "selected-route-dest-circle", clearPointer);

    const stationHoverPopup = new maplibregl.Popup({
      closeButton: false,
      closeOnClick: false,
      className: "tt-hover-intel-popup tt-station-hover-popup",
      maxWidth: "300px",
      offset: 16,
    });

    let activeStationHoverCode = null;
    const showStationHover = (e) => {
      if (modeRef.current !== "station") return;
      setPointer();
      if (getScaleBarKm(map) > 30.5) {
        activeStationHoverCode = null;
        stationHoverPopup.remove();
        return;
      }
      const feature = e.features?.[0];
      if (!feature) return;
      const p = feature.properties || {};
      const code = String(p.station_code || p.code || "").trim().toUpperCase();
      if (code && code === activeStationHoverCode && stationHoverPopup.isOpen()) {
        return;
      }
      activeStationHoverCode = code || null;
      stationHoverPopup
        .setLngLat(feature.geometry.coordinates)
        .setHTML(buildStationHoverHtml(p))
        .addTo(map);
    };
    const hideStationHover = () => {
      activeStationHoverCode = null;
      clearPointer();
      stationHoverPopup.remove();
    };

    map.on("mousemove", "station-explorer-hubs-pin", showStationHover);
    map.on("mouseleave", "station-explorer-hubs-pin", hideStationHover);
    map.on("mousemove", "station-explorer-tier2-pin", showStationHover);
    map.on("mouseleave", "station-explorer-tier2-pin", hideStationHover);
    map.on("mousemove", "station-explorer-regional-pin", showStationHover);
    map.on("mouseleave", "station-explorer-regional-pin", hideStationHover);
    map.on("dragstart", hideStationHover);
    map.on("click", hideStationHover);
    map.on("zoomend", () => {
      if (getScaleBarKm(map) > 30.5 || modeRef.current !== "station") {
        stationHoverPopup.remove();
      }
    });

    const liveHoverPopup = new maplibregl.Popup({
      closeButton: false,
      closeOnClick: false,
      className: "tt-hover-intel-popup",
      maxWidth: "340px",
      offset: 14,
    });
    liveHoverPopupRef.current = liveHoverPopup;

    const showLiveHover = (e) => {
      setPointer();
      const feature = e.features?.[0];
      if (!feature) return;
      const p = feature.properties || {};
      const tn = String(p.train_number || "").trim();
      hoveredInstanceIdRef.current = String(p.instance_id || tn || "").trim() || null;
      liveHoverPopup
        .setLngLat(feature.geometry.coordinates)
        .setHTML(buildHoverCardHtml(p))
        .addTo(map);
    };
    const hideLiveHover = () => {
      clearPointer();
      hoveredInstanceIdRef.current = null;
      liveHoverPopup.remove();
    };

    map.on("mouseenter", "live-map-trains-circle", showLiveHover);
    map.on("mouseleave", "live-map-trains-circle", hideLiveHover);
    map.on("mouseenter", "live-map-trains-selected-core", showLiveHover);
    map.on("mouseleave", "live-map-trains-selected-core", hideLiveHover);
    map.on("click", "live-map-trains-circle", (e) => {
      const feature = e.features?.[0];
      if (!feature) return;
      if (e?.originalEvent) {
        e.originalEvent._ttTrainHandled = true;
      }
      const p = feature.properties || {};
      if (onSelectLiveTrainRef.current && p.train_number) {
        liveHoverPopup.remove();
        onSelectLiveTrainRef.current({
          train_number: p.train_number,
          train_name: p.train_name || null,
          train_category: p.train_category || null,
          journey_date: p.journey_date || null,
          day_offset:
            p.day_offset !== "" && p.day_offset != null ? Number(p.day_offset) : null,
          feed_timestamp: p.feed_timestamp || null,
          observation_timestamp: p.observation_timestamp || null,
          departed:
            p.departed === true || p.departed === "true"
              ? true
              : p.departed === false || p.departed === "false"
              ? false
              : null,
          is_live:
            p.is_live === true || p.is_live === "true"
              ? true
              : p.is_live === false || p.is_live === "false"
              ? false
              : null,
          current_station: p.current_station || null,
          current_kilometre:
            p.current_kilometre !== "" && p.current_kilometre != null
              ? Number(p.current_kilometre)
              : null,
          next_station: p.next_station || null,
          next_kilometre:
            p.next_kilometre !== "" && p.next_kilometre != null
              ? Number(p.next_kilometre)
              : null,
          delay_minutes:
            p.delay_minutes !== "" && p.delay_minutes != null
              ? Number(p.delay_minutes)
              : null,
          speed: p.speed !== "" && p.speed != null ? Number(p.speed) : null,
          provider: p.provider || "LOKO",
        });
      }
    });

    mapRef.current = map;
    if (containerRef.current) {
      containerRef.current._ttMap = map;
    }

    const scheduleMapResize = () => {
      if (resizeRafRef.current) cancelAnimationFrame(resizeRafRef.current);
      resizeRafRef.current = requestAnimationFrame(() => {
        resizeRafRef.current = null;
        if (mapRef.current) {
          mapRef.current.resize();
        }
      });
    };

    const resizeObserver =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => {
            scheduleMapResize();
          })
        : null;
    if (resizeObserver && containerRef.current) {
      resizeObserver.observe(containerRef.current);
    }
    if (typeof window !== "undefined") {
      window.addEventListener("resize", scheduleMapResize);
    }

      return () => {
      if (typeof window !== "undefined") {
        window.removeEventListener("resize", scheduleMapResize);
      }
      if (resizeObserver) resizeObserver.disconnect();
      if (resizeRafRef.current) cancelAnimationFrame(resizeRafRef.current);
      if (debounceRef.current) clearTimeout(debounceRef.current);
      if (infraAbortRef.current) infraAbortRef.current.abort();
      if (containerRef.current) {
        delete containerRef.current._ttMap;
        delete containerRef.current._ttMarkerDiagnostics;
      }
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Sync stations GeoJSON source
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const updateStations = () => {
      const src = map.getSource("traintrack-stations");
      if (!src) return;
      const list = visibleStations || [];
      const firstCode = list[0]?.station_code || "";
      const lastCode = list[list.length - 1]?.station_code || "";
      const nextSig = `${list.length}:${firstCode}:${lastCode}`;
      if (lastStationsSigRef.current === nextSig) return;
      lastStationsSigRef.current = nextSig;
      const counts = {
        capital_hub: 0,
        tier_1_hub: 0,
        tier_2_hub: 0,
        regional_station: 0,
      };
      const rankMap = {
        capital_hub: 1,
        tier_1_hub: 2,
        tier_2_hub: 3,
        regional_station: 4,
      };
      const features = (visibleStations || [])
        .filter((s) => isValidCoordinatePair(s.latitude, s.longitude))
        .map((s) => {
          const rawCat = String(s.station_category || "").trim();
          const stationCategory =
            rawCat === "capital_hub" ||
            rawCat === "tier_1_hub" ||
            rawCat === "tier_2_hub" ||
            rawCat === "regional_station"
              ? rawCat
              : "regional_station";
          counts[stationCategory] += 1;
          return {
            type: "Feature",
            geometry: {
              type: "Point",
              coordinates: [s.longitude, s.latitude],
            },
            properties: {
              station_code: s.station_code || "",
              station_name: s.station_name || "",
              is_junction: Boolean(s.is_junction),
              station_category: stationCategory,
              classification_confidence: s.classification_confidence || "LOW",
              priority_rank: rankMap[stationCategory] ?? 4,
              zone: s.zone || "",
              state: s.state || "",
              platform_count: s.platform_count ?? null,
            },
          };
        });
      setStationCategoryCounts(counts);
      const tSet0 = performance.now();
      lifecycleDiagRef.current.stationsSetDataCount += 1;
      src.setData({
        type: "FeatureCollection",
        features,
      });
      lifecycleDiagRef.current.stationsSetDataMs = Number(
        (performance.now() - tSet0).toFixed(2)
      );
    };

    if (map.getSource("traintrack-stations")) {
      updateStations();
    } else {
      map.once("load", updateStations);
        return () => map.off("load", updateStations);
    }
  }, [visibleStations]);

  // Sync selected train route OR route intelligence overlay (cleared when neither is active)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !infraNetworkReady) return;

    const activeRouteSource = selectedTrain
      ? selectedRoute
      : routeIntelligence?.geometry || null;
    const activeTrainNum = selectedTrain?.train_number || routeIntelligence?.basic?.train_number || "";
    const gtype = activeRouteSource?.geometry?.type;
    const hasRenderableRoute =
      Boolean(filters.showRoutes) &&
      (Boolean(selectedTrain) || Boolean(routeIntelligence)) &&
      Boolean(activeRouteSource?.geometry_available) &&
      (gtype === "LineString" || gtype === "MultiLineString");
    const lifecycleState = selectedTrain?.lifecycle?.lifecycle_state || null;
    const routeMode = selectedTrain?.lifecycle?.route_presentation_mode || null;
    const isHistoricalMode = selectedTrain?.data_mode === "HISTORICAL";
    const isFutureMode = selectedTrain?.data_mode === "FUTURE";
    const isCompletedGreen =
      routeMode === "COMPLETED_GREEN" ||
      (isHistoricalMode && selectedTrain?.journey_status === "COMPLETED");
    const isPlannedWhite = isFutureMode || routeMode === "PLANNED_WHITE";
    const isSplit =
      Boolean(selectedTrain) &&
      !isCompletedGreen &&
      !isPlannedWhite &&
      Boolean(journeyProgress?.isSplitEligible) &&
      Boolean(journeyProgress?.completedGeometry) &&
      Boolean(journeyProgress?.remainingGeometry);
    const splitCoordKey = isSplit && Array.isArray(journeyProgress?.currentCoordinates)
      ? `${journeyProgress.currentCoordinates[0].toFixed(4)},${journeyProgress.currentCoordinates[1].toFixed(4)}`
      : isCompletedGreen
      ? "COMPLETED_GREEN"
      : isPlannedWhite
      ? "PLANNED_WHITE"
      : lifecycleState || "UNSPLIT";
    const routeKey = hasRenderableRoute
      ? `${activeTrainNum}:${selectedTrain?.journey_date || "ROUTE"}:${gtype}:${
          activeRouteSource.geometry.coordinates?.length || 0
        }:${splitCoordKey}`
      : "EMPTY";

    const updateRoute = () => {
      const src = map.getSource("selected-train-route");
      if (!src) return;
      if (lastRouteKeyRef.current === routeKey) return;
      lastRouteKeyRef.current = routeKey;

      if (hasRenderableRoute) {
        const baseProps = {
          train_number: activeTrainNum,
          category: selectedTrain?.category || routeIntelligence?.basic?.train_type || "",
          color: SELECTED_ROUTE_COLOR,
        };
        const hasCompleted = Boolean(journeyProgress?.completedGeometry);
        const hasRemaining = Boolean(journeyProgress?.remainingGeometry);
        const canSplit =
          Boolean(selectedTrain) &&
          !isCompletedGreen &&
          !isPlannedWhite &&
          Boolean(journeyProgress?.isSplitEligible) &&
          (hasCompleted || hasRemaining);
        const features = canSplit
          ? [
              ...(hasRemaining
                ? [
                    {
                      type: "Feature",
                      geometry: journeyProgress.remainingGeometry,
                      properties: { ...baseProps, segment: "remaining" },
                    },
                  ]
                : []),
              ...(hasCompleted
                ? [
                    {
                      type: "Feature",
                      geometry: journeyProgress.completedGeometry,
                      properties: { ...baseProps, segment: "completed" },
                    },
                  ]
                : []),
            ]
          : [
              {
                type: "Feature",
                geometry: activeRouteSource.geometry,
                properties: {
                  ...baseProps,
                  segment: isCompletedGreen
                    ? "completed"
                    : isPlannedWhite
                    ? "remaining"
                    : "full",
                },
              },
            ];
        src.setData({
          type: "FeatureCollection",
          features,
        });
      } else {
        src.setData(EMPTY_FEATURE_COLLECTION);
      }
    };

    if (map.getSource("selected-train-route")) {
      updateRoute();
    } else {
      map.once("load", updateRoute);
    }
  }, [selectedTrain, selectedRoute, journeyProgress, routeIntelligence, filters.showRoutes, infraNetworkReady]);

  // Sync Route Intelligence origin / destination / stops & frame route once on initial open
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !infraNetworkReady) return;

    const applyEndpoints = () => {
      const src = map.getSource("selected-route-endpoints");
      if (!src) return;

      if (!routeIntelligence || selectedTrain) {
        src.setData(EMPTY_FEATURE_COLLECTION);
        return;
      }

      const stops = Array.isArray(routeIntelligence.stops) ? routeIntelligence.stops : [];
      const located = stops.filter((s) =>
        isValidCoordinatePair(s.latitude, s.longitude)
      );

      src.setData({
        type: "FeatureCollection",
        features: located.map((s) => ({
          type: "Feature",
          geometry: {
            type: "Point",
            coordinates: [s.longitude, s.latitude],
          },
          properties: {
            station_code: s.station_code || "",
            station_name: s.station_name || "",
            is_origin: Boolean(s.is_origin),
            is_destination: Boolean(s.is_destination),
            is_junction: Boolean(s.is_junction),
          },
        })),
      });

      const routeSelKey = `route:${routeIntelligence?.basic?.train_number || ""}`;
      if (
        located.length >= 2 &&
        lastFramedSelectionKeyRef.current !== routeSelKey
      ) {
        lastFramedSelectionKeyRef.current = routeSelKey;
        const bounds = new maplibregl.LngLatBounds();
        located.forEach((s) => bounds.extend([s.longitude, s.latitude]));
        map.fitBounds(bounds, {
          padding: { top: 80, bottom: 80, left: 60, right: 60 },
          maxZoom: 10,
          duration: 850,
        });
      }
    };

    if (map.getSource("selected-route-endpoints")) {
      applyEndpoints();
    } else {
      map.once("load", applyEndpoints);
    }
  }, [routeIntelligence, selectedTrain, infraNetworkReady]);

  // Frame camera ONCE on initial train selection (never on routine feed refreshes)
  useEffect(() => {
    const map = mapRef.current;
    const selectionKey = selectedTrain
      ? `${selectedTrain.train_number}:${selectedTrain.journey_date || ""}`
      : null;
    activeSelectionKeyRef.current = selectionKey;

    if (!selectedTrain) {
      lastFramedSelectionKeyRef.current = null;
      return;
    }

    if (!map) return;

    if (
      selectedTrain?.data_mode === "HISTORICAL" ||
      selectedTrain?.data_mode === "FUTURE"
    ) {
      const geom = selectedRoute?.geometry;
      if (
        geom &&
        (geom.type === "LineString" || geom.type === "MultiLineString") &&
        selectionKey &&
        lastFramedSelectionKeyRef.current !== selectionKey
      ) {
        const pts =
          geom.type === "LineString"
            ? geom.coordinates
            : (geom.coordinates || []).flat();
        if (Array.isArray(pts) && pts.length >= 2) {
          lastFramedSelectionKeyRef.current = selectionKey;
          const bounds = new maplibregl.LngLatBounds();
          pts.forEach((pt) => {
            if (Array.isArray(pt) && pt.length >= 2) bounds.extend([pt[0], pt[1]]);
          });
          map.fitBounds(bounds, {
            padding: { top: 80, bottom: 80, left: 60, right: 60 },
            maxZoom: 8.5,
            duration: 850,
          });
        }
      }
      return;
    }

    if (!hasValidTrainCoords) return;

    if (selectionKey && lastFramedSelectionKeyRef.current !== selectionKey) {
      lastFramedSelectionKeyRef.current = selectionKey;
      const vw = typeof window !== "undefined" ? window.innerWidth : 1440;
      const vh = typeof window !== "undefined" ? window.innerHeight : 900;
      const framePadding =
        vw <= 960
          ? { top: 96, bottom: Math.round(vh * 0.44), left: 24, right: 24 }
          : { top: 80, bottom: 80, left: 60, right: Math.min(440, Math.round(vw * 0.31)) };
      map.flyTo({
        center: [selectedPosition.longitude, selectedPosition.latitude],
        zoom: 7.8,
        padding: framePadding,
        duration: 900,
      });
    }
  }, [hasValidTrainCoords, selectedPosition, selectedTrain, selectedRoute]);

  useEffect(() => {
    onSelectStationRef.current = onSelectStation;
  }, [onSelectStation]);

  useEffect(() => {
    onSelectLiveTrainRef.current = onSelectLiveTrain;
  }, [onSelectLiveTrain]);

  useEffect(() => {
    onRequestTrainEnrichmentRef.current = onRequestTrainEnrichment;
  }, [onRequestTrainEnrichment]);

  // Single authoritative train marker pipeline in WebGL ("live-map-trains")
  useEffect(() => {
    liveTrainsRef.current = liveTrains;
    const map = mapRef.current;
    if (!map || !infraNetworkReady) return;

    const isHistoricalSelected =
      appMode === "HISTORICAL_MODE" ||
      appMode === "FUTURE_MODE" ||
      selectedTrain?.data_mode === "HISTORICAL" ||
      selectedTrain?.data_mode === "FUTURE";
    const selectedNumber =
      selectedTrain && trainMatchesFilters && !isHistoricalSelected
        ? String(selectedTrain.train_number || "").trim()
        : "";
    const selectedDate = selectedTrain
      ? String(selectedTrain.journey_date || "").trim()
      : "";

    const updateSource = () => {
      const source = map.getSource("live-map-trains");
      if (!source) return;

      // Never publish a partially classified initial dataset to MapLibre.
      if (!classificationReady && !hasPublishedTrainsRef.current) {
        return;
      }

      if (isHistoricalSelected) {
        if (lastLiveTrainsSigRef.current !== "HISTORICAL_OR_FUTURE_EMPTY") {
          lastLiveTrainsSigRef.current = "HISTORICAL_OR_FUTURE_EMPTY";
          source.setData({ type: "FeatureCollection", features: [] });
        }
        return;
      }

      const list = Array.isArray(liveTrainsRef.current)
        ? liveTrainsRef.current
        : [];
      const validRows = list.filter((t) =>
        isValidCoordinatePair(t.latitude, t.longitude)
      );

      // Count how many live rows share the selected train number
      const matchingByNumber = selectedNumber
        ? validRows.filter(
            (t) => String(t.train_number || "").trim() === selectedNumber
          )
        : [];

      let matchedSelectedInFeed = false;
      const dedupedById = new Map();
      for (let i = 0; i < validRows.length; i += 1) {
        const t = validRows[i];
        const tn = String(t.train_number || "").trim();
        const lockedColor = t.train_category ? getTrainCategoryColor(t.train_category)?.color : null;
        const isProvisionalTrain =
          Boolean(t.is_provisional) &&
          t.enrichment_status === "PROVISIONAL_UNVERIFIED" &&
          t.train_category === "Others" &&
          t.train_color === getTrainCategoryColor("Others")?.color;
        const hasImmutableGateCls =
          !isProvisionalTrain &&
          t.enrichment_status === "RESOLVED" &&
          Boolean(t.train_category) &&
          APPROVED_TRAIN_CATEGORIES.includes(t.train_category) &&
          Boolean(t.train_color) &&
          t.train_color === lockedColor &&
          t.train_color !== UNRESOLVED_TRAIN_COLOR;

        // Read immutable gate-approved classification (or explicit provisional Others)
        // directly; never re-classify on render, hover, click, or selection.
        const cls = hasImmutableGateCls
          ? {
              category: t.train_category,
              color: t.train_color,
              label: t.train_category,
              isResolved: true,
              isProvisional: false,
              source: t.classification_source || "VERIFIED",
            }
          : isProvisionalTrain
          ? {
              category: "Others",
              color: t.train_color,
              label: "Others",
              isResolved: true,
              isProvisional: true,
              source: "PROVISIONAL_UNVERIFIED",
            }
          : {
              category: null,
              color: UNRESOLVED_TRAIN_COLOR,
              label: "",
              isResolved: false,
              isProvisional: false,
              source: "UNRESOLVED",
            };

        if (!isTrainVisibleForCategories(cls, activeCategorySet)) {
          continue;
        }
        const instanceId = computeLiveTrainInstanceId(t);
        const existing = dedupedById.get(instanceId);
        if (!existing || (!existing.t.is_live && t.is_live)) {
          dedupedById.set(instanceId, { t, cls, tn, instanceId });
        }
      }

      const features = Array.from(dedupedById.values()).map(({ t, cls, tn, instanceId }) => {
        const jd =
          String(t.journey_date || "").trim() ||
          resolveJourneyDate(t).resolvedJourneyDate ||
          "";

        let hash = 2166136261;
        for (let c = 0; c < instanceId.length; c += 1) {
          hash ^= instanceId.charCodeAt(c);
          hash = Math.imul(hash, 16777619);
        }
        const u1 = ((hash >>> 0) % 1000) / 1000;
        const u2 = (((hash >>> 10) >>> 0) % 1000) / 1000;
        const twinklePhase = Number((u1 * Math.PI * 2).toFixed(3));
        const twinkleSpeed = Number((0.85 + u2 * 0.4).toFixed(3));

        let isSelected = false;
        if (selectedNumber && tn === selectedNumber && trainMatchesFilters) {
          if (selectedDate && jd) {
            isSelected = jd === selectedDate;
          } else if (!selectedDate && matchingByNumber.length === 1) {
            isSelected = true;
          }
        }
        if (isSelected) matchedSelectedInFeed = true;

        const isUnresolved = !cls.isResolved;
        const resolvedCat = cls.isResolved ? cls.category : "";
        const catColor = cls.color;

        return {
          type: "Feature",
          geometry: {
            type: "Point",
            coordinates: [Number(t.longitude), Number(t.latitude)],
          },
          properties: {
            instance_id: instanceId,
            is_selected: isSelected,
            train_number: tn,
            train_name: t.train_name || (isSelected ? selectedTrain?.train_name || "" : ""),
            source_station_name:
              t.source_station_name ||
              (isSelected ? selectedTrain?.origin?.station_name || "" : ""),
            destination_station_name:
              t.destination_station_name ||
              (isSelected ? selectedTrain?.destination?.station_name || "" : ""),
            train_category: resolvedCat,
            display_category: cls.isResolved ? t.display_category || cls.category : "",
            service_type: cls.isResolved ? t.service_type || cls.category : "",
            classification_source: t.classification_source || cls.source,
            enrichment_status: t.enrichment_status || (isUnresolved ? "PENDING" : "RESOLVED"),
            is_provisional: Boolean(cls.isProvisional),
            train_color: catColor,
            journey_date: jd,
            day_offset: t.day_offset ?? "",
            departed: Boolean(t.departed),
            is_live: Boolean(t.is_live),
            provider: t.provider || "LOKO",
            freshness_status: t.is_stale
              ? "STALE"
              : (t.freshness_status || "FRESH").toUpperCase(),
            is_estimated: t.is_estimated == null ? true : Boolean(t.is_estimated),
            feed_timestamp: t.feed_timestamp || "",
            observation_timestamp: t.observation_timestamp || "",
            current_station: t.current_station || "",
            current_kilometre: t.current_kilometre ?? "",
            next_station: t.next_station || "",
            next_kilometre: t.next_kilometre ?? "",
            delay_minutes: t.delay_minutes ?? "",
            speed: t.speed ?? "",
            bearing: t.bearing ?? "",
            twinkle_phase: twinklePhase,
            twinkle_speed: twinkleSpeed,
          },
        };
      });

      // Fallback ONLY when selected train is absent from liveTrains in LIVE mode
      // AND has a verified approved category + exact palette color (never publish grey!).
      if (
        selectedNumber &&
        !isHistoricalSelected &&
        !matchedSelectedInFeed &&
        hasValidTrainCoords &&
        selectedTrainCls?.isResolved &&
        APPROVED_TRAIN_CATEGORIES.includes(selectedTrainCls.category) &&
        selectedTrainCls.color === getTrainCategoryColor(selectedTrainCls.category)?.color &&
        selectedTrainCls.color !== UNRESOLVED_TRAIN_COLOR
      ) {
        const fallbackId = `${selectedNumber}:${selectedDate || "active"}`;
        const fbCls = selectedTrainCls;
        features.push({
          type: "Feature",
          geometry: {
            type: "Point",
            coordinates: [
              Number(selectedPosition.longitude),
              Number(selectedPosition.latitude),
            ],
          },
          properties: {
            instance_id: fallbackId,
            is_selected: true,
            train_number: selectedNumber,
            train_name: selectedTrain?.train_name || "",
            source_station_name: selectedTrain?.origin?.station_name || "",
            destination_station_name: selectedTrain?.destination?.station_name || "",
            train_category: fbCls.category,
            display_category: fbCls.category,
            service_type: fbCls.category,
            classification_source: fbCls.source || "VERIFIED",
            enrichment_status: "RESOLVED",
            train_color: fbCls.color,
            journey_date: selectedDate,
            day_offset: "",
            departed: true,
            is_live: false,
            provider: selectedPosition?.source || "TRAINTRACK",
            freshness_status:
              selectedPosition?.position_status === "POSITION_STALE"
                ? "STALE"
                : "FRESH",
            is_estimated: true,
            feed_timestamp: "",
            observation_timestamp: selectedPosition?.source_updated_at || "",
            current_station:
              selectedPosition?.last_departed_station?.station_code || "",
            current_kilometre: "",
            next_station:
              selectedPosition?.upcoming_station?.station_code || "",
            next_kilometre: "",
            delay_minutes: selectedTrain?.delay_minutes ?? "",
            speed: selectedTrain?.speed_kmph ?? "",
            bearing: selectedTrain?.bearing ?? "",
          },
        });
      }

      // Hard atomic publication barrier: allow strictly verified features OR
      // explicit provisional Others (#FF7043). Never allow grey or color-mismatched features.
      let greyFeatureCount = 0;
      let colorMismatchCount = 0;
      let unresolvedFeatureCount = 0;
      for (let i = 0; i < features.length; i += 1) {
        const p = features[i].properties || {};
        const cat = p.train_category;
        const expected = cat ? getTrainCategoryColor(cat)?.color : null;
        const isValidProvisional =
          p.enrichment_status === "PROVISIONAL_UNVERIFIED" &&
          p.is_provisional === true &&
          cat === "Others" &&
          p.train_color === getTrainCategoryColor("Others")?.color;
        if (
          !isValidProvisional &&
          (p.enrichment_status !== "RESOLVED" || !cat || !APPROVED_TRAIN_CATEGORIES.includes(cat))
        ) {
          unresolvedFeatureCount += 1;
        }
        if (!p.train_color || p.train_color === UNRESOLVED_TRAIN_COLOR) {
          greyFeatureCount += 1;
        }
        if (!expected || p.train_color !== expected) {
          colorMismatchCount += 1;
        }
      }
      const pubDiag =
        typeof window !== "undefined"
          ? (window.__traintrackMapPublishDiag ||= {
              publishedBeforeReadyCount: 0,
              totalPublishes: 0,
              lastPublishedCount: 0,
              lastGreyCount: 0,
              lastMismatchCount: 0,
              blockedInvalidPublishCount: 0,
            })
          : null;
      if (greyFeatureCount > 0 || colorMismatchCount > 0 || unresolvedFeatureCount > 0) {
        if (pubDiag) {
          pubDiag.blockedInvalidPublishCount += 1;
          pubDiag.lastGreyCount = greyFeatureCount;
          pubDiag.lastMismatchCount = colorMismatchCount;
        }
        return;
      }

      let hash = 2166136261;
      for (let i = 0; i < features.length; i += 1) {
        const f = features[i];
        const c = f.geometry.coordinates;
        const p = f.properties;
        const latQ = Math.round(c[1] * 10000);
        const lngQ = Math.round(c[0] * 10000);
        hash = Math.imul(hash ^ latQ, 16777619);
        hash = Math.imul(hash ^ lngQ, 16777619);
        hash = Math.imul(hash ^ (p.is_selected ? 1 : 0), 16777619);
        hash = Math.imul(hash ^ (p.freshness_status === "STALE" ? 2 : 1), 16777619);
        hash = Math.imul(hash ^ ((p.train_name ? 1 : 0) | (p.source_station_name ? 2 : 0)), 16777619);
        const statusCode =
          p.enrichment_status === "RESOLVED"
            ? 1
            : p.enrichment_status === "UNKNOWN"
            ? 2
            : p.enrichment_status === "FAILED"
            ? 3
            : 4;
        hash = Math.imul(hash ^ statusCode, 16777619);
        const sigStr = `${p.instance_id}|${p.train_category || ""}|${p.train_color || ""}|${p.train_name || ""}|${p.source_station_name || ""}|${p.destination_station_name || ""}|${p.delay_minutes ?? ""}|${p.speed ?? ""}|${p.is_live ? 1 : 0}`;
        for (let ci = 0; ci < sigStr.length; ci += 1) {
          hash = Math.imul(hash ^ sigStr.charCodeAt(ci), 16777619);
        }
      }
      const nextSig = `${features.length}:${selectedNumber}:${selectedDate}:${activeCategoryList.join(",")}:${hash >>> 0}`;
      if (lastLiveTrainsSigRef.current !== nextSig) {
        lastLiveTrainsSigRef.current = nextSig;
        lifecycleDiagRef.current.liveTrainsSetDataCount += 1;
        if (lifecycleDiagRef.current.liveTrainsRevealedAt == null && features.length > 0) {
          lifecycleDiagRef.current.liveTrainsRevealedAt = performance.now();
        }
        if (!classificationReady && features.length > 0 && pubDiag) {
          pubDiag.publishedBeforeReadyCount += features.length;
        }
        source.setData({ type: "FeatureCollection", features });
        if (pubDiag) {
          pubDiag.totalPublishes += 1;
          pubDiag.lastPublishedCount = features.length;
          pubDiag.lastGreyCount = 0;
          pubDiag.lastMismatchCount = 0;
        }
        if (features.length > 0) {
          hasPublishedTrainsRef.current = true;
        }
        if (hoveredInstanceIdRef.current && liveHoverPopupRef.current) {
          const hoveredFeature = features.find(
            (f) => f.properties.instance_id === hoveredInstanceIdRef.current
          );
          if (hoveredFeature) {
            liveHoverPopupRef.current
              .setLngLat(hoveredFeature.geometry.coordinates)
              .setHTML(buildHoverCardHtml(hoveredFeature.properties));
          }
        }
      }

      if (containerRef.current) {
        const selectedMatches = selectedNumber
          ? features.filter((f) => f.properties.train_number === selectedNumber)
          : [];
        containerRef.current._ttMarkerDiagnostics = {
          selectedInstanceKey: selectedNumber
            ? `${selectedNumber}:${selectedDate}`
            : null,
          liveFeatureCount: features.length,
          matchingTrainFeatures: selectedMatches.map((f) => ({
            instanceId: f.properties.instance_id,
            isSelected: f.properties.is_selected,
            coordinates: f.geometry.coordinates,
            freshness: f.properties.freshness_status,
          })),
          domTrainMarkers: document.querySelectorAll(".tt-train-marker").length,
        };
      }
    };

    if (map.getSource("live-map-trains")) {
      updateSource();
      return undefined;
    }
    map.once("load", updateSource);
    map.once("style.load", updateSource);
    map.once("styledata", updateSource);
      return () => {
      map.off("load", updateSource);
      map.off("style.load", updateSource);
      map.off("styledata", updateSource);
    };
  }, [appMode, liveTrains, classificationReady, selectedTrain, selectedPosition, hasValidTrainCoords, trainMatchesFilters, selectedCategories, infraNetworkReady]);

  // Synchronized GPU WebGL ripple animation for Live Map train markers
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return undefined;

    const BASELINE_HALO_OPACITY = [
      "interpolate",
      ["linear"],
      ["zoom"],
      3.5, 0.24,
      6.0, 0.28,
      6.6, 0.26,
      7.2, 0.22,
      8.36, 0.22,
      11.0, 0.25,
      14.0, 0.27,
    ];
    const BASELINE_HIGHLIGHT_OPACITY = [
      "interpolate",
      ["linear"],
      ["zoom"],
      3.5, 0.32,
      5.15, 0.36,
      5.65, 0.0,
    ];

    const resetPulse = () => {
      if (
        mapRef.current === map &&
        map.style &&
        typeof map.getLayer === "function"
      ) {
        if (map.getLayer("live-map-trains-pulse")) {
          map.setPaintProperty("live-map-trains-pulse", "circle-stroke-opacity", 0);
        }
        if (map.getLayer("live-map-trains-halo")) {
          map.setPaintProperty("live-map-trains-halo", "circle-opacity", BASELINE_HALO_OPACITY);
        }
        if (map.getLayer("live-map-trains-core-highlight")) {
          map.setPaintProperty(
            "live-map-trains-core-highlight",
            "circle-opacity",
            BASELINE_HIGHLIGHT_OPACITY
          );
        }
      }
    };

    const motionQuery =
      typeof window !== "undefined" && window.matchMedia
        ? window.matchMedia("(prefers-reduced-motion: reduce)")
        : null;

    const shouldRun = () =>
      Boolean(
        animateLiveMarkers &&
          layers.trainMarkers &&
          liveTrains.length > 0 &&
          document.visibilityState !== "hidden" &&
          !motionQuery?.matches
      );

    if (!shouldRun()) {
      resetPulse();
      return undefined;
    }

    const baseStops = [
      [3.5, 1.4],
      [6.0, 1.8],
      [7.2, 2.5],
      [7.8, 3.1],
      [8.36, 4.1],
      [9.0, 4.6],
      [9.95, 5.2],
      [11.27, 6.0],
      [13.27, 7.3],
      [14.27, 8.0],
      [17.0, 8.8],
    ];
    const radiusExpr = ["interpolate", ["linear"], ["zoom"]];
    for (let i = 0; i < baseStops.length; i += 1) {
      radiusExpr.push(baseStops[i][0], baseStops[i][1]);
    }

    const FRAME_INTERVAL_MS = 33;
    let rafId = null;
    let lastPaintAt = 0;
    let lastFrameAt = performance.now();
    let phase = 0;
    let elapsedSec = 0;
    let shimmerModeActive = false;

    const getZoomPulseParams = (zoom) => {
      if (zoom <= 5.15) {
        return {
          cycleMs: 2800,
          maxScale: 1.5,
          maxOpacity: 0.14,
          pulseWeight: 0,
          shimmerWeight: 1,
        };
      }
      if (zoom < 5.65) {
        const t = (zoom - 5.15) / 0.5;
        return {
          cycleMs: 2800 - t * 400,
          maxScale: 1.5 + t * 0.1,
          maxOpacity: 0.14 + t * 0.02,
          pulseWeight: t,
          shimmerWeight: 1 - t,
        };
      }
      if (zoom < 9.0) {
        const t = (zoom - 5.65) / 3.35;
        return {
          cycleMs: 2400 - t * 700,
          maxScale: 1.6 + t * 0.5,
          maxOpacity: 0.16 + t * 0.14,
          pulseWeight: 1,
          shimmerWeight: 0,
        };
      }
      return {
        cycleMs: 1700,
        maxScale: 2.1,
        maxOpacity: 0.30,
        pulseWeight: 1,
        shimmerWeight: 0,
      };
    };

    const step = (now) => {
      if (!shouldRun()) {
        rafId = null;
        resetPulse();
        return;
      }

      const dt = Math.min(100, Math.max(0, now - lastFrameAt));
      lastFrameAt = now;
      elapsedSec = (elapsedSec + dt / 1000) % 3600;
      const zoom = typeof map.getZoom === "function" ? map.getZoom() : 5;
      const {
        cycleMs,
        maxScale,
        maxOpacity,
        pulseWeight,
        shimmerWeight,
      } = getZoomPulseParams(zoom);
      phase = (phase + dt / cycleMs) % 1;

      if (now - lastPaintAt >= FRAME_INTERVAL_MS) {
        lastPaintAt = now;
        if (
          mapRef.current === map &&
          map.style &&
          map.isStyleLoaded() &&
          map.getLayer("live-map-trains-pulse")
        ) {
          if (pulseWeight > 0.005) {
            // Smooth sinusoidal envelope: 0 at phase=0, peak at phase=0.5, 0 at phase=1.0
            const envelope = Math.sin(phase * Math.PI);
            const scale = 1.0 + phase * (maxScale - 1.0);
            const opacity = Number((envelope * maxOpacity * pulseWeight).toFixed(3));

            for (let i = 0; i < baseStops.length; i += 1) {
              radiusExpr[4 + i * 2] = Number((baseStops[i][1] * scale).toFixed(2));
            }

            map.setPaintProperty("live-map-trains-pulse", "circle-radius", radiusExpr);
            map.setPaintProperty("live-map-trains-pulse", "circle-stroke-opacity", opacity);
          } else {
            map.setPaintProperty("live-map-trains-pulse", "circle-stroke-opacity", 0);
          }

          if (shimmerWeight > 0.005) {
            shimmerModeActive = true;
            const tAngle = Number((elapsedSec * 2.1).toFixed(3));
            const localAngle = [
              "+",
              ["*", tAngle, ["coalesce", ["get", "twinkle_speed"], 1.0]],
              ["coalesce", ["get", "twinkle_phase"], 0],
            ];
            const wave1 = ["*", 0.5, ["+", 1, ["sin", localAngle]]];
            const sparkleBase = [
              "*",
              0.5,
              ["+", 1, ["sin", ["+", ["*", localAngle, 1.73], 1.3]]],
            ];
            const sparkle = [
              "*",
              sparkleBase,
              ["*", sparkleBase, sparkleBase],
            ];
            const targetHalo = [
              "+",
              0.34,
              ["+", ["*", 0.16, wave1], ["*", 0.10, sparkle]],
            ];
            const targetHighlight = [
              "+",
              0.24,
              ["+", ["*", 0.16, wave1], ["*", 0.14, sparkle]],
            ];
            const haloOpacity =
              shimmerWeight >= 0.995
                ? targetHalo
                : [
                    "+",
                    Number((0.25 * (1 - shimmerWeight)).toFixed(3)),
                    ["*", Number(shimmerWeight.toFixed(3)), targetHalo],
                  ];
            const highlightOpacity =
              shimmerWeight >= 0.995
                ? targetHighlight
                : ["*", Number(shimmerWeight.toFixed(3)), targetHighlight];
            if (map.getLayer("live-map-trains-halo")) {
              map.setPaintProperty("live-map-trains-halo", "circle-opacity", haloOpacity);
            }
            if (map.getLayer("live-map-trains-core-highlight")) {
              map.setPaintProperty(
                "live-map-trains-core-highlight",
                "circle-opacity",
                highlightOpacity
              );
            }
          } else if (shimmerModeActive) {
            shimmerModeActive = false;
            if (map.getLayer("live-map-trains-halo")) {
              map.setPaintProperty(
                "live-map-trains-halo",
                "circle-opacity",
                BASELINE_HALO_OPACITY
              );
            }
            if (map.getLayer("live-map-trains-core-highlight")) {
              map.setPaintProperty(
                "live-map-trains-core-highlight",
                "circle-opacity",
                BASELINE_HIGHLIGHT_OPACITY
              );
            }
          }
        }
      }

      rafId = requestAnimationFrame(step);
    };

    const startLoop = () => {
      if (rafId !== null || !shouldRun()) return;
      lastFrameAt = performance.now();
      lastPaintAt = 0;
      rafId = requestAnimationFrame(step);
    };

    const stopLoop = () => {
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
      resetPulse();
    };

    const handleVisibilityOrMotion = () => {
      if (shouldRun()) {
        startLoop();
      } else {
        stopLoop();
      }
    };

    document.addEventListener("visibilitychange", handleVisibilityOrMotion);
    motionQuery?.addEventListener?.("change", handleVisibilityOrMotion);
    startLoop();

      return () => {
      document.removeEventListener("visibilitychange", handleVisibilityOrMotion);
      motionQuery?.removeEventListener?.("change", handleVisibilityOrMotion);
      stopLoop();
    };
  }, [animateLiveMarkers, layers.trainMarkers, liveTrains.length]);

  // Sync selected station highlight ring (never resets camera on map click)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !infraNetworkReady) return;

    const applySelectedStation = () => {
      const src = map.getSource("selected-station");
      if (!src) return;
      const lat = Number(selectedStation?.latitude);
      const lon = Number(selectedStation?.longitude);
      if (!selectedStation || !Number.isFinite(lat) || !Number.isFinite(lon)) {
        src.setData({ type: "FeatureCollection", features: [] });
        return;
      }
      src.setData({
        type: "FeatureCollection",
        features: [
          {
            type: "Feature",
            geometry: { type: "Point", coordinates: [lon, lat] },
            properties: {
              station_code: selectedStation.station_code || "",
              station_name: selectedStation.station_name || "",
            },
          },
        ],
      });
    };

    if (map.getSource("selected-station")) {
      applySelectedStation();
    } else {
      map.once("load", applySelectedStation);
        return () => map.off("load", applySelectedStation);
    }
  }, [selectedStation]);

  // Fly to selected station ONLY when explicitly triggered from Station Search
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !stationFocusNonce || stationFocusNonce === lastStationFocusNonceRef.current) {
      return;
    }
    const lat = Number(selectedStation?.latitude);
    const lon = Number(selectedStation?.longitude);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
    lastStationFocusNonceRef.current = stationFocusNonce;
    map.flyTo({
      center: [lon, lat],
      zoom: Math.max(map.getZoom(), 11),
      duration: 700,
    });
  }, [stationFocusNonce, selectedStation]);

  // Retry mandatory railway-network load when requested by user
  useEffect(() => {
    if (!infraRetryNonce || infraNetworkReadyRef.current) return;
    emitBoundsRef.current?.();
  }, [infraRetryNonce]);

  // Reset camera to default India-wide view whenever switching between Live Map and Station Explorer
  // (preserves existing markers, layers, filters, caches, and map instance — camera only)
  const latestStationFocusNonceRef = useRef(stationFocusNonce);
  latestStationFocusNonceRef.current = stationFocusNonce;

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (prevModeRef.current === mode) return;
    prevModeRef.current = mode;
    lastFramedSelectionKeyRef.current = null;
    lastStationFocusNonceRef.current = latestStationFocusNonceRef.current;
    resetCameraToIndia(map, { animate: true });
  }, [mode]);

  // Sync layer visibility toggles
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return undefined;

    const applyVisibility = () => {
      const isStationMode = mode === "station";
      for (const [key, layerIds] of Object.entries(LAYER_ID_MAP)) {
        let visible =
          key === "railwayStations"
            ? Boolean(layers[key]) && Boolean(filters.showStations)
            : Boolean(layers[key]);
        if (
          key === "trainMarkers" &&
          (isStationMode ||
            !infraNetworkReady ||
            (!classificationReady && !hasPublishedTrainsRef.current))
        ) {
          visible = false;
        }
        for (const lid of layerIds) {
          if (map.getLayer(lid)) {
            let layerVisible = visible;
            if (key === "railwayStations" && layerVisible) {
              if (lid === "traintrack-stations-circle") {
                layerVisible = visible && !isStationMode;
              } else if (lid === "station-explorer-hubs-pin" || lid === "station-explorer-hubs-label") {
                const activeHubs = selectedStationCategories.filter(
                  (c) => c === "capital_hub" || c === "tier_1_hub"
                );
                layerVisible = visible && isStationMode && activeHubs.length > 0;
                map.setFilter(
                  lid,
                  activeHubs.length > 0
                    ? ["match", ["get", "station_category"], activeHubs, true, false]
                    : ["==", ["get", "station_category"], "__NONE__"]
                );
              } else if (lid === "station-explorer-tier2-pin" || lid === "station-explorer-tier2-label") {
                const showTier2 = selectedStationCategories.includes("tier_2_hub");
                layerVisible = visible && isStationMode && showTier2;
              } else if (lid === "station-explorer-regional-pin") {
                const showRegional =
                  selectedStationCategories.includes("regional_station");
                layerVisible = visible && isStationMode && showRegional;
              } else if (lid === "traintrack-stations-label") {
                const showRegional =
                  selectedStationCategories.includes("regional_station");
                layerVisible = visible && (!isStationMode || showRegional);
                map.setFilter(
                  lid,
                  isStationMode
                    ? ["==", ["get", "station_category"], "regional_station"]
                    : null
                );
              }
            }
            map.setLayoutProperty(
              lid,
              "visibility",
              layerVisible ? "visible" : "none"
            );
            if (key === "trainMarkers") {
              const isSelLayer = lid.startsWith("live-map-trains-selected-");
              map.setFilter(
                lid,
                isSelLayer ? ["==", ["get", "is_selected"], true] : null
              );
            }
          }
        }
      }
      if (typeof window !== "undefined") {
        window.__traintrackMapPublishDiag = {
          ...(window.__traintrackMapPublishDiag || {
            publishedBeforeReadyCount: 0,
            totalPublishes: 0,
            lastPublishedCount: 0,
            lastGreyCount: 0,
            lastMismatchCount: 0,
            blockedInvalidPublishCount: 0,
          }),
          trainLayersVisible:
            !isStationMode &&
            Boolean(layers.trainMarkers) &&
            infraNetworkReady &&
            (classificationReady || hasPublishedTrainsRef.current),
        };
      }
      if (map.getLayer("traintrack-junctions-circle")) {
        const juncVisible =
          !isStationMode &&
          layers.majorJunctions !== false &&
          Boolean(filters.showStations);
        map.setLayoutProperty(
          "traintrack-junctions-circle",
          "visibility",
          juncVisible ? "visible" : "none"
        );
      }
    };

    if (map.isStyleLoaded() || map.getLayer("station-explorer-hubs-pin")) {
      applyVisibility();
      return undefined;
    }
    map.once("load", applyVisibility);
      return () => map.off("load", applyVisibility);
  }, [mode, layers, filters.showStations, infraNetworkReady, classificationReady, selectedStationCategories]);

  // Lightweight shared WebGL floating animation for HoloStation markers (Station Explorer only)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return undefined;

    const HOLO_PIN_LAYERS = [
      "station-explorer-hubs-pin",
      "station-explorer-tier2-pin",
      "station-explorer-regional-pin",
    ];

    const resetTranslate = () => {
      try {
        for (const lid of HOLO_PIN_LAYERS) {
          if (map.getLayer(lid)) {
            map.setPaintProperty(lid, "icon-translate", [0, 0]);
          }
        }
      } catch {
        // Ignore if style is mid-teardown
      }
    };

    const reducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;

    if (
      mode !== "station" ||
      !layers.railwayStations ||
      !filters.showStations ||
      reducedMotion
    ) {
      resetTranslate();
      return undefined;
    }

    let rafId = null;
    let lastFrameMs = 0;
    const startMs = performance.now();

    const tick = (now) => {
      if (document.visibilityState !== "visible") {
        rafId = null;
        return;
      }
      if (now - lastFrameMs >= 33) {
        lastFrameMs = now;
        const t = (now - startMs) / 1000;
        const floatY = Number((-0.9 + Math.sin(t * 1.6) * 0.9).toFixed(2));
        try {
          for (const lid of HOLO_PIN_LAYERS) {
            if (map.getLayer(lid)) {
              map.setPaintProperty(lid, "icon-translate", [0, floatY]);
            }
          }
        } catch {
          // Ignore transient style load states
        }
      }
      rafId = requestAnimationFrame(tick);
    };

    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") {
        if (rafId == null) rafId = requestAnimationFrame(tick);
      } else if (rafId != null) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
    };

    document.addEventListener("visibilitychange", onVisibilityChange);
    if (document.visibilityState === "visible") {
      rafId = requestAnimationFrame(tick);
    }

    return () => {
      document.removeEventListener("visibilitychange", onVisibilityChange);
      if (rafId != null) cancelAnimationFrame(rafId);
      resetTranslate();
    };
  }, [mode, layers.railwayStations, filters.showStations]);

  return (
    <div
      className="tt-map-container"
      data-scale-km={currentScaleKm ?? ""}
    >
      <div ref={containerRef} className="tt-leaflet-map" />

      {selectedTrain &&
        selectedPosition &&
        !hasValidTrainCoords &&
        trainMatchesFilters &&
        (!selectedTrain?.lifecycle ||
          selectedTrain.lifecycle.lifecycle_state === "RUNNING") && (
          <div className="tt-geo-notice tt-geo-notice-warn">
            <AlertTriangle size={14} />
            <span>
              Train {selectedTrain.train_number} marker hidden:{" "}
              {selectedPosition.approximation_method?.replaceAll("_", " ") ||
                "coordinates unavailable"}
              .
            </span>
          </div>
        )}

      <MapLegend
        mode={mode}
        stationCategoryCounts={stationCategoryCounts}
        selectedStationCategories={selectedStationCategories}
        onToggleStationCategory={(catKey) =>
          setSelectedStationCategories((prev) =>
            prev.includes(catKey)
              ? prev.filter((k) => k !== catKey)
              : [...prev, catKey]
          )
        }
        onResetStationCategories={() =>
          setSelectedStationCategories([
            "capital_hub",
            "tier_1_hub",
            "tier_2_hub",
            "regional_station",
          ])
        }
        onHideAllStationCategories={() => setSelectedStationCategories([])}
        selectedCategories={selectedCategories}
        onToggleCategory={onToggleCategory}
        onResetCategories={onResetCategories}
        onHideAllCategories={onHideAllCategories}
        selectedTrain={selectedTrain}
        selectedPosition={selectedPosition}
      />

      <div className="tt-map-attribution-control" ref={attributionControlRef}>
        {attributionOpen && (
          <div
            className="tt-attribution-popover"
            role="dialog"
            aria-label="Map attribution and data sources"
          >
            <div className="tt-attribution-title">Map Data &amp; Attribution</div>
            <ul className="tt-attribution-list">
              <li>
                <a
                  href="https://maplibre.org/"
                  target="_blank"
                  rel="noreferrer"
                >
                  MapLibre GL JS
                </a>{" "}
                — Vector map rendering (BSD-3-Clause)
              </li>
              <li>
                <a
                  href="https://www.openstreetmap.org/copyright"
                  target="_blank"
                  rel="noreferrer"
                >
                  &copy; OpenStreetMap contributors
                </a>{" "}
                (ODbL 1.0)
              </li>
              <li>
                <a
                  href="https://openfreemap.org/"
                  target="_blank"
                  rel="noreferrer"
                >
                  OpenFreeMap
                </a>{" "}
                — Vector tile hosting
              </li>
              <li>
                <a
                  href="https://github.com/datameet/railways"
                  target="_blank"
                  rel="noreferrer"
                >
                  DataMeet
                </a>{" "}
                — Indian Railways stations (CC-BY-4.0)
              </li>
              <li>
                <a
                  href="https://loko.devh.in"
                  target="_blank"
                  rel="noreferrer"
                >
                  Loko
                </a>{" "}
                — Live railway positions &amp; schedules
              </li>
              <li>
                Indian Railways / NTES — Recorded actual arrival &amp; departure timings
              </li>
            </ul>
          </div>
        )}
        <button
          type="button"
          className={`tt-attribution-eye-btn ${attributionOpen ? "is-open" : ""}`}
          onClick={() => setAttributionOpen((o) => !o)}
          aria-label="Map information & attribution"
          aria-expanded={attributionOpen}
          title="Map information & attribution"
        >
          <Info size={15} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
