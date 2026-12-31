import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BarChart3 } from "lucide-react";

import AppLayout from "./components/layout/AppLayout";
import NetworkCoveragePanel from "./components/coverage/NetworkCoveragePanel";
import TrainMap, { DEFAULT_LAYERS } from "./components/map/TrainMap";
import RouteDetailsPanel from "./components/routes/RouteDetailsPanel";
import SpotlightSearchIsland from "./components/search/SpotlightSearchIsland";
import StationDetailsPanel from "./components/stations/StationDetailsPanel";
import TrainDetailsPanel from "./components/trains/TrainDetailsPanel";
import { FEATURE_FLAGS } from "./config/featureFlags";
import {
  SELECTION_SOURCES,
  TRACKING_MODES,
  useTrainTracking,
} from "./hooks/useTrainTracking";
import {
  fetchLokoLiveMap,
  LOKO_REFRESH_INTERVAL_MS,
} from "./services/lokoLiveMapService";
import { getRouteIntelligence } from "./services/routeApi";
import {
  getLokoTrainRouteGeo,
  getLokoTrainSchedule,
} from "./services/lokoApiService";
import {
  normalizeLokoRouteGeoJSON,
  normalizeLokoSchedule,
} from "./utils/lokoNormalizer";
import {
  getActiveJourneyDate,
  getCachedVerifiedCategoryMapSync,
  getVerifiedCategoryMap,
} from "./services/trainApi";
import {
  getTodayISTDate,
  resolveJourneyDate,
} from "./utils/journeyDateResolver";
import { getStationIntelligence } from "./services/stationApi";
import { getLocalDate } from "./utils/trainUtils";
import { buildJourneyProgress } from "./utils/journeyProgress";
import {
  APPROVED_TRAIN_CATEGORIES,
  resolveTrainCategory,
  resolveTrainClassification,
} from "./utils/trainColors";
import { buildPageUrl, parseLocation, pushAppUrl } from "./utils/appRouter";
import { applyRouteSeo } from "./utils/seoManager";

const AboutPage = lazy(() => import("./pages/AboutPage"));
const TravelToolsPage = lazy(() => import("./pages/TravelToolsPage"));

function getInitialPage() {
  if (typeof window !== "undefined") {
    return parseLocation(window.location).page;
  }
  return "Live Map";
}

export default function App() {
  const [activePage, setActivePage] = useState(getInitialPage);
  const [isTrainPanelMinimized, setIsTrainPanelMinimized] = useState(false);
  const [initialMinElapsed, setInitialMinElapsed] = useState(false);
  const [initialMapReady, setInitialMapReady] = useState(false);
  const [initialMapError, setInitialMapError] = useState(null);
  const [infraRetryNonce, setInfraRetryNonce] = useState(0);
  const [initialLoaderDismissed, setInitialLoaderDismissed] = useState(false);
  const [tabLoaderVisible, setTabLoaderVisible] = useState(false);
  const [tabLoaderFading, setTabLoaderFading] = useState(false);
  const tabLoaderTimerRef = useRef(null);
  const tabFadeTimerRef = useRef(null);
  const [filters] = useState({
    showStations: true,
    showRoutes: true,
  });

  const [selectedStation, setSelectedStation] = useState(null);
  const [stationIntelligence, setStationIntelligence] = useState(null);
  const [stationLoading, setStationLoading] = useState(false);
  const [stationError, setStationError] = useState(null);
  const [stationFocusNonce, setStationFocusNonce] = useState(0);
  const stationAbortRef = useRef(null);

  const [routeIntelligence, setRouteIntelligence] = useState(null);
  const [routeLoading, setRouteLoading] = useState(false);
  const [routeError, setRouteError] = useState(null);
  const routeAbortRef = useRef(null);

  const [coverageOpen, setCoverageOpen] = useState(false);
  const [coverageData, setCoverageData] = useState(null);
  const [coverageLoading, setCoverageLoading] = useState(false);
  const [coverageError, setCoverageError] = useState(null);
  const coverageAbortRef = useRef(null);

  const [liveTrains, setLiveTrains] = useState([]);
  const [lokoMeta, setLokoMeta] = useState({
    status: "CONNECTING",
    totalReturned: 0,
    validCount: 0,
    lastFetchAt: null,
    errorMessage: null,
  });
  const [prefillTrainNumber, setPrefillTrainNumber] = useState("");
  const [journeyDateOverride, setJourneyDateOverride] = useState(undefined);
  const [journeyDateUnavailable, setJourneyDateUnavailable] = useState(false);
  const [liveSelectionTarget, setLiveSelectionTarget] = useState(null);
  const [atlasLayers, setAtlasLayers] = useState(DEFAULT_LAYERS);
  const [atlasLayersOpen, setAtlasLayersOpen] = useState(false);
  const [selectedCategories, setSelectedCategories] = useState(
    APPROVED_TRAIN_CATEGORIES
  );
  const liveTrainsAbortRef = useRef(null);
  const liveTrainsInFlightRef = useRef(false);
  const hasLiveDataRef = useRef(false);
  const selectedTrainNumberRef = useRef("");
  const initialCatMap = getCachedVerifiedCategoryMapSync();
  const verifiedCategoryMapRef = useRef(initialCatMap || {});
  const verifiedCategoryStatusRef = useRef(
    initialCatMap && Object.keys(initialCatMap).length > 0 ? "READY" : "LOADING"
  );
  const stableTrainCacheRef = useRef(new Map());
  const hoverEnrichmentCacheRef = useRef(new Map());
  const hoverEnrichmentInFlightRef = useRef(new Set());

  useEffect(() => {
    let active = true;
    if (verifiedCategoryStatusRef.current === "READY") {
      return undefined;
    }
    verifiedCategoryStatusRef.current = "LOADING";
    getVerifiedCategoryMap()
      .then((catMap) => {
        if (!active || !catMap || typeof catMap !== "object") return;
        verifiedCategoryMapRef.current = catMap;
        verifiedCategoryStatusRef.current = "READY";
        setLiveTrains((prev) =>
          prev.map((item) => {
            const tn = String(item?.train_number || "").trim();
            const verified = tn ? catMap[tn] : null;
            const hoverCached = tn ? hoverEnrichmentCacheRef.current.get(tn) : null;
            const stableCached = tn ? stableTrainCacheRef.current.get(tn) : null;
            const nextName =
              verified?.train_name ||
              hoverCached?.train_name ||
              stableCached?.train_name ||
              item.train_name ||
              "";
            const nextSrc =
              verified?.source_station_name ||
              hoverCached?.source_station_name ||
              stableCached?.source_station_name ||
              item.source_station_name ||
              "";
            const nextDst =
              verified?.destination_station_name ||
              hoverCached?.destination_station_name ||
              stableCached?.destination_station_name ||
              item.destination_station_name ||
              "";
            const cls = resolveTrainClassification({
              verifiedEntry: verified,
              trainName: nextName,
              explicitCategory:
                hoverCached?.train_category ||
                stableCached?.train_category ||
                item.train_category,
            });
            const nextCat = cls.isResolved ? cls.category : null;
            const nextStatus = cls.isResolved ? "RESOLVED" : "UNKNOWN";
            if (cls.isResolved && tn) {
              stableTrainCacheRef.current.set(tn, {
                train_name: nextName,
                source_station_name: nextSrc,
                destination_station_name: nextDst,
                train_category: nextCat,
              });
            }
            return nextCat !== item.train_category ||
              nextName !== item.train_name ||
              nextSrc !== item.source_station_name ||
              nextDst !== item.destination_station_name ||
              nextStatus !== item.enrichment_status
              ? {
                  ...item,
                  train_category: nextCat,
                  train_name: nextName,
                  source_station_name: nextSrc,
                  destination_station_name: nextDst,
                  enrichment_status: nextStatus,
                }
              : item;
          })
        );
      })
      .catch(() => {
        if (!active) return;
        verifiedCategoryStatusRef.current = "ERROR";
        setLiveTrains((prev) =>
          prev.map((item) => {
            if (item.enrichment_status === "RESOLVED") return item;
            const tn = String(item?.train_number || "").trim();
            const stableCached = tn ? stableTrainCacheRef.current.get(tn) : null;
            if (stableCached) {
              return {
                ...item,
                ...stableCached,
                enrichment_status: "RESOLVED",
              };
            }
            return item.enrichment_status === "PENDING"
              ? { ...item, enrichment_status: "FAILED", train_category: null }
              : item;
          })
        );
      });
    return () => {
      active = false;
    };
  }, []);
  const journeyDateResolutionAbortRef = useRef(null);

  const atlasPanelProps = {
    layers: atlasLayers,
    onToggleLayer: (key) =>
      setAtlasLayers((prev) => ({ ...prev, [key]: !prev[key] })),
    open: atlasLayersOpen,
    onToggleOpen: () => setAtlasLayersOpen((o) => !o),
  };

  const loadLiveMapTrains = useCallback(async () => {
    if (liveTrainsInFlightRef.current) return;
    if (
      typeof document !== "undefined" &&
      document.visibilityState === "hidden"
    ) {
      return;
    }

    if (liveTrainsAbortRef.current) {
      liveTrainsAbortRef.current.abort();
    }
    const controller = new AbortController();
    liveTrainsAbortRef.current = controller;
    liveTrainsInFlightRef.current = true;

    setLokoMeta((prev) => ({
      ...prev,
      status: hasLiveDataRef.current ? "UPDATING" : "CONNECTING",
      errorMessage: null,
    }));

    try {
      const result = await fetchLokoLiveMap({ signal: controller.signal });
      if (controller.signal.aborted) return;

      const catMap = verifiedCategoryMapRef.current || {};
      const catStatus = verifiedCategoryStatusRef.current;
      const hoverCache = hoverEnrichmentCacheRef.current;
      const stableCache = stableTrainCacheRef.current;
      const mapped = result.trains.map((t) => {
        const tn = String(t.trainNumber || "").trim();
        const verified = tn ? catMap[tn] : null;
        const enriched = tn ? hoverCache.get(tn) : null;
        const stable = tn ? stableCache.get(tn) : null;
        const trainName =
          verified?.train_name || enriched?.train_name || stable?.train_name || "";
        const sourceStation =
          verified?.source_station_name ||
          enriched?.source_station_name ||
          stable?.source_station_name ||
          "";
        const destStation =
          verified?.destination_station_name ||
          enriched?.destination_station_name ||
          stable?.destination_station_name ||
          "";

        const cls = resolveTrainClassification({
          verifiedEntry: verified,
          trainName,
          explicitCategory: enriched?.train_category || stable?.train_category,
        });
        let enrichmentStatus = "PENDING";
        let resolvedCategory = null;
        if (cls.isResolved) {
          enrichmentStatus = "RESOLVED";
          resolvedCategory = cls.category;
          if (tn) {
            stableCache.set(tn, {
              train_name: trainName,
              source_station_name: sourceStation,
              destination_station_name: destStation,
              train_category: resolvedCategory,
            });
          }
        } else if (catStatus === "READY") {
          enrichmentStatus = "UNKNOWN";
          resolvedCategory = null;
        } else if (catStatus === "ERROR") {
          enrichmentStatus = "FAILED";
          resolvedCategory = null;
        }

        return {
          provider: "LOKO",
          train_number: t.trainNumber,
          train_name: trainName,
          source_station_name: sourceStation,
          destination_station_name: destStation,
          train_category: resolvedCategory,
          enrichment_status: enrichmentStatus,
        journey_date: t.journeyDate,
        day_offset: t.dayOffset,
        feed_timestamp: t.feedTimestamp,
        observation_timestamp: t.observationTimestamp,
        departed: t.departed,
        latitude: t.latitude,
        longitude: t.longitude,
        bearing: t.bearing,
        delay_minutes: t.delayMinutes,
        is_live: t.isLive,
        current_station: t.currentStation,
        current_kilometre: t.currentKilometre,
        next_station: t.nextStation,
        next_kilometre: t.nextKilometre,
        speed: t.speed,
        is_stale: false,
      };
      });

      hasLiveDataRef.current = mapped.length > 0;
      setLiveTrains((prev) => {
        const activeTn = selectedTrainNumberRef.current;
        if (!activeTn) return mapped;
        const stillPresent = mapped.some(
          (item) => String(item.train_number || "").trim() === activeTn
        );
        if (stillPresent) return mapped;
        const prevMatch = prev.find(
          (item) => String(item.train_number || "").trim() === activeTn
        );
        return prevMatch ? [...mapped, { ...prevMatch, is_stale: true }] : mapped;
      });
      setLokoMeta({
        status: mapped.length > 0 ? "LIVE" : "DATA_UNAVAILABLE",
        totalReturned: result.totalReturned,
        validCount: result.validCount,
        lastFetchAt: new Date().toISOString(),
        errorMessage: null,
      });
    } catch (err) {
      if (err?.name === "AbortError" || err?.code === "ERR_CANCELED") {
        return;
      }
      // Preserve last successful positions temporarily, marked stale
      setLiveTrains((prev) =>
        prev.map((item) => ({ ...item, is_stale: true }))
      );
      setLokoMeta((prev) => ({
        ...prev,
        status: "CONNECTION_ERROR",
        errorMessage: err?.message || "Unable to reach Loko Live Map",
      }));
    } finally {
      if (liveTrainsAbortRef.current === controller) {
        liveTrainsInFlightRef.current = false;
      }
    }
  }, []);

  useEffect(() => {
    if (!FEATURE_FLAGS.LIVE_MAP_ENABLED || activePage !== "Live Map") {
      if (liveTrainsAbortRef.current) {
        liveTrainsAbortRef.current.abort();
        liveTrainsAbortRef.current = null;
      }
      return undefined;
    }

    loadLiveMapTrains();

    const intervalId = setInterval(() => {
      if (
        typeof document === "undefined" ||
        document.visibilityState === "visible"
      ) {
        loadLiveMapTrains();
      }
    }, LOKO_REFRESH_INTERVAL_MS);

    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        loadLiveMapTrains();
      }
    };
    const handleOnline = () => {
      loadLiveMapTrains();
    };
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", handleVisibility);
    }
    if (typeof window !== "undefined") {
      window.addEventListener("online", handleOnline);
    }

    return () => {
      clearInterval(intervalId);
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", handleVisibility);
      }
      if (typeof window !== "undefined") {
        window.removeEventListener("online", handleOnline);
      }
      if (liveTrainsAbortRef.current) {
        liveTrainsAbortRef.current.abort();
        liveTrainsAbortRef.current = null;
      }
      liveTrainsInFlightRef.current = false;
    };
  }, [activePage, loadLiveMapTrains]);

  const loadCoverageSummary = useCallback(async () => {
    if (coverageAbortRef.current) {
      coverageAbortRef.current.abort();
    }
    const controller = new AbortController();
    coverageAbortRef.current = controller;

    setCoverageLoading(true);
    setCoverageError(null);
    try {
      const res = await getNetworkCoverageSummary(controller.signal);
      if (!controller.signal.aborted) {
        setCoverageData(res?.data || null);
      }
    } catch (err) {
      if (err?.name !== "AbortError" && err?.code !== "ERR_CANCELED") {
        setCoverageError(
          err?.response?.data?.detail || err?.message || "Failed to load network coverage"
        );
      }
    } finally {
      if (!controller.signal.aborted) {
        setCoverageLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (
      FEATURE_FLAGS.LIVE_MAP_ENABLED &&
      activePage === "Live Map" &&
      coverageOpen &&
      !coverageData &&
      !coverageLoading
    ) {
      loadCoverageSummary();
    }
  }, [activePage, coverageOpen, coverageData, coverageLoading, loadCoverageSummary]);

  const {
    backendStatus,
    schedulerStatus,
    lastSystemCheckAt,
    refreshSystem,
    searchLoading,
    searchError,
    appMode,
    selectedTrain,
    selectedPosition,
    selectedRouteGeometry,
    positionLoading,
    lifecycleLoading,
    ntesActualStatus,
    refreshState,
    segmentStates,
    visibleStations,
    visibleRoutes,
    routeGeometries,
    executeTrainSearch,
    fetchPositionReadOnly,
    refreshNtesActuals,
    syncSelectedFromLiveFeed,
    loadSegmentPassThroughs,
    loadBoundsData,
    clearSelectedTrain,
  } = useTrainTracking();

  useEffect(() => {
    selectedTrainNumberRef.current = String(selectedTrain?.train_number || "").trim();
  }, [selectedTrain?.train_number]);

  const clearSelectedStation = useCallback(() => {
    if (stationAbortRef.current) {
      stationAbortRef.current.abort();
      stationAbortRef.current = null;
    }
    setSelectedStation(null);
    setStationIntelligence(null);
    setStationLoading(false);
    setStationError(null);
  }, []);

  const handleSelectStation = useCallback(async (station, options = {}) => {
    const code = String(station?.station_code || "").trim().toUpperCase();
    if (!code) return;

    if (stationAbortRef.current) {
      stationAbortRef.current.abort();
    }
    const controller = new AbortController();
    stationAbortRef.current = controller;

    setSelectedStation({
      ...station,
      station_code: code,
    });
    setStationIntelligence(null);
    setStationError(null);
    setStationLoading(true);
    if (options.focus) {
      setStationFocusNonce((prev) => prev + 1);
    }

    try {
      const res = await getStationIntelligence(code, controller.signal);
      if (!controller.signal.aborted) {
        const intel = res?.data || null;
        setStationIntelligence(intel);
        if (intel?.basic) {
          setSelectedStation((prev) => ({
            ...prev,
            ...intel.basic,
          }));
        }
      }
    } catch (err) {
      if (err?.name !== "AbortError" && err?.code !== "ERR_CANCELED") {
        setStationError(
          err?.response?.data?.detail || err?.message || "Failed to load station intelligence"
        );
      }
    } finally {
      if (!controller.signal.aborted) {
        setStationLoading(false);
      }
    }
  }, []);

  const clearRouteIntelligence = useCallback(() => {
    if (routeAbortRef.current) {
      routeAbortRef.current.abort();
      routeAbortRef.current = null;
    }
    setRouteIntelligence(null);
    setRouteLoading(false);
    setRouteError(null);
  }, []);

  const handleInspectRoute = useCallback(async (trainNumber) => {
    const cleaned = String(trainNumber || "").trim();
    if (!/^\d{4,6}$/.test(cleaned)) return;

    if (routeAbortRef.current) {
      routeAbortRef.current.abort();
    }
    const controller = new AbortController();
    routeAbortRef.current = controller;

    clearSelectedStation();
    clearSelectedTrain();
    setRouteIntelligence(null);
    setRouteError(null);
    setRouteLoading(true);
    if (activePage !== "Live Map" && activePage !== "Station Explorer") {
      setActivePage("Live Map");
    }

    try {
      const [dbSettled, lokoGeoSettled] = await Promise.allSettled([
        getRouteIntelligence(cleaned, controller.signal),
        getLokoTrainRouteGeo(cleaned, { signal: controller.signal }),
      ]);
      if (controller.signal.aborted) return;

      const dbData =
        dbSettled.status === "fulfilled" ? dbSettled.value?.data || null : null;
      const lokoGeo =
        lokoGeoSettled.status === "fulfilled"
          ? normalizeLokoRouteGeoJSON(lokoGeoSettled.value)
          : null;

      if (dbData) {
        const merged =
          !dbData.geometry?.geometry_available && lokoGeo?.geometry_available
            ? { ...dbData, geometry: lokoGeo }
            : dbData;
        setRouteIntelligence(merged);
        return;
      }

      // Fallback to Loko schedule when local catalogue record is absent
      const schedRaw = await getLokoTrainSchedule(cleaned, {
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      const sched = normalizeLokoSchedule(schedRaw, cleaned);
      if (sched?.stations?.length) {
        const stops = sched.stations.map((s, idx) => ({
          sequence: s.sequence ?? idx + 1,
          station_code: s.station_code || "",
          station_name: s.station_name || s.station_code || "",
          distance_km: s.distance_km ?? null,
          scheduled_arrival: s.arrival?.scheduled?.time || null,
          scheduled_departure: s.departure?.scheduled?.time || null,
          is_origin: idx === 0,
          is_destination: idx === sched.stations.length - 1,
          is_stopping: s.is_stopping !== false,
          halt_minutes: s.halt_minutes ?? null,
          platform: s.platform || null,
        }));
        setRouteIntelligence({
          basic: {
            train_number: cleaned,
            train_name: sched.train_name || `Train ${cleaned}`,
            train_type: sched.category || "Express",
            total_distance_km: sched.total_distance_km ?? null,
            origin_station_code: stops[0]?.station_code || null,
            origin_station_name: stops[0]?.station_name || null,
            destination_station_code: stops[stops.length - 1]?.station_code || null,
            destination_station_name: stops[stops.length - 1]?.station_name || null,
          },
          stops,
          geometry: lokoGeo || { geometry_available: false, geometry: null },
          coverage: {
            mapped_stations: 0,
            total_stations: stops.length,
            geometry_source: lokoGeo?.geometry_available ? "LOKO" : "UNAVAILABLE",
          },
        });
      } else {
        setRouteError("Route information is not available for this train.");
      }
    } catch (err) {
      if (err?.name !== "AbortError" && err?.code !== "ERR_CANCELED") {
        setRouteError(
          err?.response?.data?.detail || err?.message || "Failed to load route intelligence"
        );
      }
    } finally {
      if (!controller.signal.aborted) {
        setRouteLoading(false);
      }
    }
  }, [activePage, clearSelectedStation, clearSelectedTrain]);

  const handleRequestTrainEnrichment = useCallback(async (trainNumber) => {
    const tn = String(trainNumber || "").trim();
    if (!tn) return;
    if (hoverEnrichmentCacheRef.current.has(tn)) return;
    if (hoverEnrichmentInFlightRef.current.has(tn)) return;

    const verified = verifiedCategoryMapRef.current?.[tn];
    if (
      verified?.train_name &&
      verified?.source_station_name &&
      verified?.destination_station_name
    ) {
      return;
    }

    hoverEnrichmentInFlightRef.current.add(tn);
    try {
      const raw = await getLokoTrainSchedule(tn);
      const sched = normalizeLokoSchedule(raw, tn);
      if (sched) {
        const resolvedName = sched.train_name || verified?.train_name || "";
        const resolvedSrc =
          sched.origin?.station_name || verified?.source_station_name || "";
        const resolvedDst =
          sched.destination?.station_name ||
          verified?.destination_station_name ||
          "";
        const cls = resolveTrainClassification({
          verifiedEntry: verified,
          trainName: resolvedName,
          explicitCategory: sched.train_category,
        });
        const resolvedCat = cls.isResolved ? cls.category : null;
        const entry = {
          train_name: resolvedName,
          source_station_name: resolvedSrc,
          destination_station_name: resolvedDst,
          train_category: resolvedCat,
        };
        if (cls.isResolved) {
          hoverEnrichmentCacheRef.current.set(tn, entry);
          stableTrainCacheRef.current.set(tn, entry);
        } else {
          hoverEnrichmentCacheRef.current.set(tn, null);
        }
        setLiveTrains((prev) =>
          prev.map((item) => {
            if (String(item?.train_number || "").trim() !== tn) return item;
            const mergedName = resolvedName || item.train_name;
            const mergedCls = resolveTrainClassification({
              verifiedEntry: verified,
              trainName: mergedName,
              explicitCategory: resolvedCat || item.train_category,
            });
            return {
              ...item,
              train_name: mergedName,
              source_station_name: resolvedSrc || item.source_station_name,
              destination_station_name:
                resolvedDst || item.destination_station_name,
              train_category: mergedCls.isResolved ? mergedCls.category : null,
              enrichment_status: mergedCls.isResolved ? "RESOLVED" : "UNKNOWN",
            };
          })
        );
      } else {
        hoverEnrichmentCacheRef.current.set(tn, null);
        setLiveTrains((prev) =>
          prev.map((item) =>
            String(item?.train_number || "").trim() === tn &&
            item.enrichment_status !== "RESOLVED"
              ? {
                  ...item,
                  enrichment_status: "UNKNOWN",
                  train_category: item.train_category || null,
                }
              : item
          )
        );
      }
    } catch {
      hoverEnrichmentCacheRef.current.set(tn, null);
      setLiveTrains((prev) =>
        prev.map((item) =>
          String(item?.train_number || "").trim() === tn &&
          item.enrichment_status !== "RESOLVED"
            ? { ...item, enrichment_status: "FAILED" }
            : item
        )
      );
    } finally {
      hoverEnrichmentInFlightRef.current.delete(tn);
    }
  }, []);

  const handleClearLiveTracking = useCallback(() => {
    journeyDateResolutionAbortRef.current?.abort();
    journeyDateResolutionAbortRef.current = null;
    setLiveSelectionTarget(null);
    setJourneyDateUnavailable(false);
    setJourneyDateOverride(undefined);
    setIsTrainPanelMinimized(false);
    clearSelectedTrain();
  }, [clearSelectedTrain]);

  useEffect(() => {
    if (!selectedTrain && !liveSelectionTarget) return;
    const activeTn = String(
      selectedTrain?.train_number || liveSelectionTarget?.trainNumber || ""
    ).trim();
    const verified = activeTn ? verifiedCategoryMapRef.current?.[activeTn] : null;
    const activeCat = resolveTrainCategory({
      verifiedEntry: verified,
      trainName: selectedTrain?.train_name || liveSelectionTarget?.trainName || "",
      explicitCategory: selectedTrain?.category || liveSelectionTarget?.category,
    });
    if (!selectedCategories.includes(activeCat)) {
      handleClearLiveTracking();
    }
  }, [selectedCategories, selectedTrain, liveSelectionTarget, handleClearLiveTracking]);

  const journeyProgress = useMemo(
    () =>
      buildJourneyProgress({
        train: selectedTrain,
        position: selectedPosition,
        routeGeometry: selectedRouteGeometry,
      }),
    [selectedTrain, selectedPosition, selectedRouteGeometry]
  );

  // Sync selected train position, progress, and route split ONLY in LIVE_MODE for matching journey date
  useEffect(() => {
    if (
      appMode === TRACKING_MODES.HISTORICAL ||
      !selectedTrain?.train_number ||
      selectedTrain?.data_mode === "HISTORICAL" ||
      !Array.isArray(liveTrains) ||
      liveTrains.length === 0
    ) {
      return;
    }
    const tn = String(selectedTrain.train_number).trim();
    const selDate = String(selectedTrain.journey_date || "").trim();
    const matched = liveTrains.find((t) => {
      if (String(t.train_number || "").trim() !== tn) return false;
      if (!selDate) return true;
      const liveDate =
        String(t.journey_date || "").trim() ||
        resolveJourneyDate(t).resolvedJourneyDate ||
        "";
      return !liveDate || liveDate === selDate;
    });
    if (matched) {
      syncSelectedFromLiveFeed(matched);
    }
  }, [appMode, liveTrains, selectedTrain?.train_number, selectedTrain?.journey_date, selectedTrain?.data_mode, syncSelectedFromLiveFeed]);

  // Initial full-screen loader: minimum 950ms + wait for mandatory railway network readiness
  useEffect(() => {
    const minT = window.setTimeout(() => setInitialMinElapsed(true), 950);
    return () => {
      window.clearTimeout(minT);
    };
  }, []);

  const needsInitialMap =
    activePage === "Station Explorer" ||
    (activePage === "Live Map" && FEATURE_FLAGS.LIVE_MAP_ENABLED);
  const initialReadyToFade = initialMinElapsed && (!needsInitialMap || initialMapReady);
  useEffect(() => {
    if (!initialReadyToFade || initialLoaderDismissed) return undefined;
    const fadeT = window.setTimeout(() => setInitialLoaderDismissed(true), 260);
    return () => window.clearTimeout(fadeT);
  }, [initialReadyToFade, initialLoaderDismissed]);

  useEffect(() => {
    return () => {
      if (tabLoaderTimerRef.current) window.clearTimeout(tabLoaderTimerRef.current);
      if (tabFadeTimerRef.current) window.clearTimeout(tabFadeTimerRef.current);
    };
  }, []);

  const applyPageTransition = useCallback(
    (nextPage, { pushHistory = true } = {}) => {
      if (nextPage === activePage) return;
      if (tabLoaderTimerRef.current) window.clearTimeout(tabLoaderTimerRef.current);
      if (tabFadeTimerRef.current) window.clearTimeout(tabFadeTimerRef.current);

      setTabLoaderFading(false);
      setTabLoaderVisible(true);

      journeyDateResolutionAbortRef.current?.abort();
      journeyDateResolutionAbortRef.current = null;
      setLiveSelectionTarget(null);
      setIsTrainPanelMinimized(false);
      if (activePage === "Live Map" || selectedTrain) {
        clearSelectedTrain();
      }
      clearSelectedStation();
      clearRouteIntelligence();
      setCoverageOpen(false);

      if (pushHistory && typeof window !== "undefined") {
        const targetUrl = buildPageUrl(nextPage);
        pushAppUrl(targetUrl, { page: nextPage });
        applyRouteSeo(targetUrl);
      }
      setActivePage(nextPage);

      tabLoaderTimerRef.current = window.setTimeout(() => {
        setTabLoaderFading(true);
        tabFadeTimerRef.current = window.setTimeout(() => {
          setTabLoaderVisible(false);
          setTabLoaderFading(false);
        }, 200);
      }, 400);
    },
    [
      activePage,
      selectedTrain,
      clearSelectedTrain,
      clearSelectedStation,
      clearRouteIntelligence,
    ]
  );

  const handleSelectPage = useCallback(
    (nextPage) => {
      applyPageTransition(nextPage, { pushHistory: true });
    },
    [applyPageTransition]
  );

  useEffect(() => {
    applyRouteSeo(window.location.pathname);
    const onPopState = () => {
      const parsed = parseLocation(window.location);
      applyRouteSeo(window.location.pathname);
      if (parsed.page !== activePage) {
        applyPageTransition(parsed.page, { pushHistory: false });
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [activePage, applyPageTransition]);

  const handleJourneyDateChange = useCallback((journeyDate) => {
    const nextDate = String(journeyDate || "");
    setJourneyDateOverride(nextDate);
    if (nextDate) setJourneyDateUnavailable(false);
  }, []);

  const handleSearch = async (trainNumber, optionsOrDate = {}) => {
    const tn = String(trainNumber || "").trim();
    if (!tn) return null;
    const options =
      typeof optionsOrDate === "object" && optionsOrDate !== null
        ? optionsOrDate
        : {};
    const selectionSource =
      options?.selectionSource || SELECTION_SOURCES.MANUAL_SEARCH;

    setIsTrainPanelMinimized(false);
    setJourneyDateUnavailable(false);
    clearSelectedStation();
    clearRouteIntelligence();
    setPrefillTrainNumber(tn);

    const matchedLive =
      liveTrains.find((t) => String(t.train_number || "").trim() === tn) || null;
    let resolvedSearchDate = matchedLive
      ? resolveJourneyDate(matchedLive).resolvedJourneyDate
      : null;

    setLiveSelectionTarget({
      trainNumber: tn,
      category: matchedLive?.train_category || "",
      journeyDate: resolvedSearchDate || "",
      loading: true,
      error: "",
    });

    if (!resolvedSearchDate) {
      try {
        const op = await getActiveJourneyDate(tn);
        if (op?.data?.journey_date) {
          resolvedSearchDate = String(op.data.journey_date).trim();
        }
      } catch {
        // Fallback to today IST below
      }
    }

    if (!resolvedSearchDate) {
      resolvedSearchDate = getTodayISTDate() || getLocalDate();
    }

    setJourneyDateOverride(resolvedSearchDate);

    const result = await executeTrainSearch(
      tn,
      resolvedSearchDate,
      matchedLive,
      {
        mode: TRACKING_MODES.LIVE,
        selectionSource: matchedLive
          ? SELECTION_SOURCES.LIVE_SEARCH
          : selectionSource,
      }
    );
    setLiveSelectionTarget((prev) =>
      result
        ? null
        : prev
        ? {
            ...prev,
            loading: false,
            error: "Unable to retrieve train information.",
          }
        : null
    );
    if (result && activePage !== "Live Map") {
      setActivePage("Live Map");
    }
    return result;
  };

  const handleSelectLiveTrain = useCallback(
    async (trainItem) => {
      const tn = String(trainItem?.train_number || "").trim();
      if (!tn) return;

      journeyDateResolutionAbortRef.current?.abort();
      const controller = new AbortController();
      journeyDateResolutionAbortRef.current = controller;
      const signal = controller.signal;

      clearSelectedStation();
      clearRouteIntelligence();
      setCoverageOpen(false);
      setJourneyDateUnavailable(false);
      setIsTrainPanelMinimized(false);
      setPrefillTrainNumber(tn);

      // Priority 1 & 2: Provider explicit date or documented Loko dayOffset
      let resolution = resolveJourneyDate(trainItem);

      setJourneyDateOverride(resolution.resolvedJourneyDate || "");
      const catMap = verifiedCategoryMapRef.current || {};
      const verified = catMap[tn] || null;
      const resolvedCat = resolveTrainCategory({
        verifiedEntry: verified,
        trainName: trainItem?.train_name || verified?.train_name || "",
        explicitCategory: trainItem?.train_category,
      });
      setLiveSelectionTarget({
        trainNumber: tn,
        category: resolvedCat,
        journeyDate: resolution.resolvedJourneyDate || "",
        resolutionSource: resolution.resolutionSource,
        confidence: resolution.confidence,
        loading: true,
        error: "",
      });

      // Priority 3: Operational journey record in TrainTrack DB
      if (!resolution.resolvedJourneyDate && !signal.aborted) {
        try {
          const operational = await getActiveJourneyDate(tn, signal);
          if (!signal.aborted && operational?.data) {
            resolution = resolveJourneyDate(trainItem, {
              operationalRecord: operational.data,
            });
          }
        } catch {
          if (signal.aborted) return;
        }
      }

      // Priority 4: Timetable-based operational journey inference
      if (!resolution.resolvedJourneyDate && !signal.aborted) {
        try {
          const route = await getRouteIntelligence(tn, signal);
          if (!signal.aborted) {
            resolution = resolveJourneyDate(trainItem, {
              routeIntelligence: route?.data || null,
            });
          }
        } catch {
          if (signal.aborted) return;
        }
      }
      if (signal.aborted) return;

      const resolvedDate = resolution.resolvedJourneyDate || "";
      setJourneyDateOverride(resolvedDate);
      setJourneyDateUnavailable(!resolvedDate);

      if (!resolvedDate) {
        clearSelectedTrain();
        const manualMsg =
          resolution.resolutionStatus === "AMBIGUOUS"
            ? "Multiple journey-start dates are plausible from current operational evidence. Confirm the journey date using the date picker above."
            : "Journey-start date could not be reliably determined from live or timetable evidence. Confirm the journey date using the date picker above.";
        setLiveSelectionTarget({
          trainNumber: tn,
          category: trainItem?.train_category || "Express",
          journeyDate: "",
          resolutionSource: resolution.resolutionSource,
          confidence: resolution.confidence,
          loading: false,
          error: manualMsg,
        });
        return;
      }

      setLiveSelectionTarget({
        trainNumber: tn,
        category: resolvedCat,
        journeyDate: resolvedDate,
        resolutionSource: resolution.resolutionSource,
        confidence: resolution.confidence,
        loading: true,
        error: "",
      });

      const result = await executeTrainSearch(tn, resolvedDate, trainItem, {
        mode: TRACKING_MODES.LIVE,
        selectionSource: SELECTION_SOURCES.LIVE_MAP,
      });
      if (signal.aborted) return;

      if (result) {
        setLiveSelectionTarget(null);
      } else {
        setLiveSelectionTarget((prev) =>
          prev
            ? {
                ...prev,
                loading: false,
                error: "Unable to retrieve train information.",
              }
            : null
        );
      }
    },
    [clearSelectedStation, clearRouteIntelligence, clearSelectedTrain, executeTrainSearch]
  );

  const showFullScreenLoader = !initialLoaderDismissed || tabLoaderVisible;
  const loaderFading =
    (!initialLoaderDismissed && initialReadyToFade) ||
    (tabLoaderVisible && tabLoaderFading);

  return (
    <>
      {showFullScreenLoader && (
        <div
          className={`tt-fullscreen-loader ${loaderFading ? "is-ready" : ""}`}
          role="status"
          aria-live="polite"
          aria-label="TrainTrack loading"
        >
          <div className="tt-loader-brand-block">
            <div className="tt-init-brand">TrainTrack</div>
            <div className="tt-init-tagline">
              Your Interface to Indian Railways.
            </div>
          </div>
          <div className="tt-init-rail">
            <span className="tt-init-signal tt-init-signal-left" />
            <span className="tt-init-progress" />
            <span className="tt-init-train" />
            <span className="tt-init-signal tt-init-signal-right" />
          </div>
          <div className="tt-init-by">by Falkenbeast Labs</div>
          {initialMapError && !initialLoaderDismissed && (
            <div
              role="alert"
              style={{
                marginTop: 18,
                padding: "12px 16px",
                borderRadius: 12,
                background: "rgba(18, 25, 42, 0.92)",
                border: "1px solid rgba(214, 83, 112, 0.55)",
                color: "#E2E8F0",
                maxWidth: 360,
                textAlign: "center",
                fontSize: 13,
                lineHeight: 1.45,
                boxShadow: "0 12px 32px rgba(2, 6, 23, 0.65)",
              }}
            >
              <div style={{ fontWeight: 600, color: "#FCA5A5", marginBottom: 4 }}>
                Railway Network Unavailable
              </div>
              <div style={{ color: "#94A3B8", marginBottom: 10 }}>
                {initialMapError}
              </div>
              <button
                type="button"
                onClick={() => {
                  setInitialMapError(null);
                  setInfraRetryNonce((n) => n + 1);
                }}
                style={{
                  padding: "6px 16px",
                  borderRadius: 8,
                  border: "1px solid rgba(117, 188, 229, 0.55)",
                  background: "rgba(117, 188, 229, 0.16)",
                  color: "#E0F2FE",
                  fontWeight: 600,
                  fontSize: 12.5,
                  cursor: "pointer",
                }}
              >
                Retry
              </button>
            </div>
          )}
        </div>
      )}
      <AppLayout
      activePage={activePage}
      onSelectPage={handleSelectPage}
      lastRefreshAt={lastSystemCheckAt}
      onRefreshSystem={refreshSystem}
    >
      {((activePage === "Live Map" && FEATURE_FLAGS.LIVE_MAP_ENABLED) ||
        activePage === "Station Explorer") && (
        <div
          className={`tt-map-workspace${
            selectedStation ||
            routeIntelligence ||
            routeLoading ||
            routeError ||
            ((selectedTrain || liveSelectionTarget) && !isTrainPanelMinimized)
              ? " has-side-drawer-open"
              : ""
          }`}
        >
          <div className="tt-map-stage">
            <SpotlightSearchIsland
              mode={activePage === "Station Explorer" ? "station" : "train"}
              onSearch={handleSearch}
              searchLoading={searchLoading}
              searchError={searchError}
              selectedTrain={selectedTrain}
              loadingTarget={liveSelectionTarget}
              onClearTracking={handleClearLiveTracking}
              onSelectStation={handleSelectStation}
              onInspectRoute={handleInspectRoute}
              routeLoading={routeLoading}
              activeRouteBasic={routeIntelligence?.basic || null}
              onClearRoute={clearRouteIntelligence}
              prefillTrainNumber={prefillTrainNumber}
              atlasPanelProps={atlasPanelProps}
              liveTrains={liveTrains}
              lokoMeta={lokoMeta}
            />

            <TrainMap
              mode={activePage === "Station Explorer" ? "station" : "live"}
              appMode={appMode}
              onMapReady={() => {
                setInitialMapError(null);
                setInitialMapReady(true);
              }}
              onMapError={(msg) => setInitialMapError(msg)}
              infraRetryNonce={infraRetryNonce}
              selectedTrain={selectedTrain}
              selectedPosition={selectedPosition}
              selectedRoute={selectedRouteGeometry}
              journeyProgress={journeyProgress}
              routeIntelligence={routeIntelligence}
              liveTrains={liveTrains}
              onSelectLiveTrain={handleSelectLiveTrain}
              onRequestTrainEnrichment={handleRequestTrainEnrichment}
              selectedStation={selectedStation}
              onSelectStation={handleSelectStation}
              stationFocusNonce={stationFocusNonce}
              visibleStations={visibleStations}
              visibleRoutes={visibleRoutes}
              routeGeometries={routeGeometries}
              onBoundsChange={loadBoundsData}
              onSelectTrain={() => {}}
              filters={filters}
              layers={atlasLayers}
              selectedCategories={selectedCategories}
              onToggleCategory={(category) => {
                setSelectedCategories((prev) => {
                  const next = prev.includes(category)
                    ? prev.filter((c) => c !== category)
                    : [...prev, category];
                  return next;
                });
              }}
              onResetCategories={() =>
                setSelectedCategories(APPROVED_TRAIN_CATEGORIES)
              }
              onHideAllCategories={() => setSelectedCategories([])}
              animateLiveMarkers={activePage === "Live Map"}
            />

            <a
              href="https://loko.devh.in"
              target="_blank"
              rel="noopener noreferrer"
              className={`tt-loko-watermark ${
                (selectedTrain || liveSelectionTarget || selectedStation || routeIntelligence) &&
                !isTrainPanelMinimized
                  ? "is-shifted"
                  : ""
              }`}
              aria-label="Loko and NTES data attribution"
            >
              LOKO · NTES
            </a>

          </div>

          {selectedStation ? (
            <StationDetailsPanel
              selectedStation={selectedStation}
              intelligence={stationIntelligence}
              loading={stationLoading}
              error={stationError}
              onClose={clearSelectedStation}
              onRetry={() => handleSelectStation(selectedStation, { focus: false })}
              onSelectTrain={(tn) => handleSearch(tn, getLocalDate())}
              onInspectRoute={handleInspectRoute}
              onSelectStation={(st) => handleSelectStation(st, { focus: true })}
            />
          ) : routeIntelligence || routeLoading || routeError ? (
            <RouteDetailsPanel
              routeIntelligence={routeIntelligence}
              loading={routeLoading}
              error={routeError}
              onClose={clearRouteIntelligence}
              onRetry={() =>
                routeIntelligence?.basic?.train_number &&
                handleInspectRoute(routeIntelligence.basic.train_number)
              }
              onSelectStation={handleSelectStation}
            />
          ) : (
            (selectedTrain || liveSelectionTarget) && (
              <TrainDetailsPanel
                train={selectedTrain}
                position={selectedPosition}
                journeyProgress={journeyProgress}
                positionLoading={positionLoading}
                lifecycleLoading={lifecycleLoading}
                ntesActualStatus={ntesActualStatus}
                refreshState={refreshState}
                segmentStates={segmentStates}
                onLoadSegmentPassThroughs={loadSegmentPassThroughs}
                loadingTarget={liveSelectionTarget}
                searchError={searchError}
                isMinimized={isTrainPanelMinimized}
                onMinimize={() => setIsTrainPanelMinimized(true)}
                onRestore={() => setIsTrainPanelMinimized(false)}
                onRefreshPosition={() =>
                  selectedTrain &&
                  refreshNtesActuals(
                    selectedTrain.train_number,
                    selectedTrain.journey_date
                  )
                }
                onRetry={() =>
                  liveSelectionTarget?.trainNumber &&
                  executeTrainSearch(
                    liveSelectionTarget.trainNumber,
                    liveSelectionTarget.journeyDate || getLocalDate()
                  )
                }
                onInspectRoute={handleInspectRoute}
                onClose={handleClearLiveTracking}
              />
            )
          )}
        </div>
      )}

      {activePage === "Travel Tools" && (
        <Suspense
          fallback={
            <div className="tt-page-surface tt-tab-transition">
              <div className="tt-about-card">Loading Travel Tools...</div>
            </div>
          }
        >
          <div key="Travel Tools" className="tt-tab-transition" style={{ height: "100%", width: "100%" }}>
            <TravelToolsPage />
          </div>
        </Suspense>
      )}

      {activePage === "About" && (
        <Suspense
          fallback={
            <div className="tt-page-surface tt-tab-transition">
              <div className="tt-about-card">Loading About...</div>
            </div>
          }
        >
          <div key="About" className="tt-tab-transition" style={{ height: "100%", width: "100%" }}>
            <AboutPage
              backendStatus={backendStatus}
              schedulerStatus={schedulerStatus}
              lastSystemCheckAt={lastSystemCheckAt}
              lokoStatus={lokoMeta.status}
              onSelectPage={handleSelectPage}
            />
          </div>
        </Suspense>
      )}
    </AppLayout>
    </>
  );
}
