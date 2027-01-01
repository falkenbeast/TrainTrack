import { useCallback, useEffect, useRef, useState } from "react";

import {
  getLokoTrainLiveStatus,
  getLokoTrainNoStop,
  getLokoTrainRouteGeo,
  getLokoTrainSchedule,
} from "../services/lokoApiService";
import { getCatalogueRoute } from "../services/routeApi";
import {
  getRouteGeometry,
  getRoutesInBounds,
  getStationsInBounds,
} from "../services/stationApi";
import { getSchedulerStatus, getSystemHealth } from "../services/systemApi";
import {
  getTrainLifecycle,
  getTrainPosition,
  getTrainRouteGeometry,
  searchTrain,
} from "../services/trainApi";
import {
  buildUnifiedTrainIntelligence,
  computeTrainTimingsFingerprint,
  finalizeUnresolvedStations,
  mergeLiveStatusActuals,
  mergeNtesActualTimes,
  mergeNoStopSegment,
  needsNtesActualFallback,
  normalizeLokoLiveStatus,
  normalizeLokoNoStop,
  normalizeLokoRouteGeoJSON,
  normalizeLokoSchedule,
} from "../utils/lokoNormalizer";
import {
  classifyJourneyDateRelation,
  getTodayISTDate,
  resolveJourneyDate,
} from "../utils/journeyDateResolver";
import {
  getLocalDate,
  isValidCoordinatePair,
} from "../utils/trainUtils";

export const TRACKING_MODES = {
  LIVE: "LIVE_MODE",
  HISTORICAL: "HISTORICAL_MODE",
  FUTURE: "FUTURE_MODE",
};

export const SELECTION_SOURCES = {
  LIVE_MAP: "LIVE_MAP",
  LIVE_SEARCH: "LIVE_SEARCH",
  MANUAL_SEARCH: "MANUAL_SEARCH",
};

function evaluateNtesActualStatus(ntesStations) {
  const list = Array.isArray(ntesStations) ? ntesStations : [];
  if (list.length === 0) return "UNAVAILABLE";
  const stopping = list.filter((st) => st?.is_stopping !== false && !st?.is_non_stopping);
  const target = stopping.length > 0 ? stopping : list;
  const recordedCount = target.filter(
    (st) =>
      (st?.arrival?.actual?.time && !st.arrival.actual.is_dynamic) ||
      (st?.departure?.actual?.time && !st.departure.actual.is_dynamic)
  ).length;
  if (recordedCount === 0) return "UNAVAILABLE";
  return recordedCount >= target.length ? "SUCCESS" : "PARTIAL";
}

const NTES_TIMEOUT_MS = 20000;
const LOKO_REFRESH_TIMEOUT_MS = 10000;
const LIVE_STATUS_POLL_INTERVAL_MS = 60000;

const INITIAL_REFRESH_STATE = {
  status: "IDLE", // IDLE | REFRESHING | UPDATED | UNCHANGED | TIMEOUT | ERROR
  message: "",
  lastCheckedAt: null,
  lastUpdatedAt: null,
};

export function useTrainTracking() {
  const [backendStatus, setBackendStatus] = useState("Checking");
  const [schedulerStatus, setSchedulerStatus] = useState(null);
  const [lastSystemCheckAt, setLastSystemCheckAt] = useState(null);

  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [selectedTrain, setSelectedTrain] = useState(null);
  const [selectedPosition, setSelectedPosition] = useState(null);
  const [selectedRouteGeometry, setSelectedRouteGeometry] = useState(null);
  const [positionLoading, setPositionLoading] = useState(false);
  const [lifecycleLoading, setLifecycleLoading] = useState(false);
  const [ntesActualStatus, setNtesActualStatus] = useState("IDLE");
  const [refreshState, setRefreshState] = useState(INITIAL_REFRESH_STATE);
  const [segmentStates, setSegmentStates] = useState({});
  const [appMode, setAppMode] = useState(TRACKING_MODES.LIVE);
  const [selectionContext, setSelectionContext] = useState(null);

  const [visibleStations, setVisibleStations] = useState([]);
  const [visibleRoutes, setVisibleRoutes] = useState([]);
  const [routeGeometries, setRouteGeometries] = useState({});
  const [mapLoading, setMapLoading] = useState(false);

  const searchAbortRef = useRef(null);
  const posAbortRef = useRef(null);
  const ntesAbortRef = useRef(null);
  const refreshAbortRef = useRef(null);
  const mapAbortRef = useRef(null);
  const activeSearchSeqRef = useRef(0);
  const selectionContextRef = useRef(null);
  const selectedTrainRef = useRef(null);
  const routeGeometriesRef = useRef({});
  const visibleRoutesRef = useRef([]);
  const selectedPositionSourceRef = useRef(null);
  const segmentCacheRef = useRef(new Map());
  const segmentInFlightRef = useRef(new Set());
  const ntesCacheRef = useRef(new Map());
  const ntesInFlightMapRef = useRef(new Map());
  const ntesInFlightRef = useRef(null);
  const refreshInFlightRef = useRef(null);
  const loadedStationRegionsRef = useRef([]);
  const stationsCacheRef = useRef(new Map());

  useEffect(() => {
    selectedTrainRef.current = selectedTrain;
  }, [selectedTrain]);

  useEffect(() => {
    return () => {
      searchAbortRef.current?.abort();
      posAbortRef.current?.abort();
      ntesAbortRef.current?.abort();
      refreshAbortRef.current?.abort();
      mapAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    routeGeometriesRef.current = routeGeometries;
  }, [routeGeometries]);

  useEffect(() => {
    visibleRoutesRef.current = visibleRoutes;
  }, [visibleRoutes]);

  useEffect(() => {
    selectedPositionSourceRef.current = selectedPosition?.source || null;
  }, [selectedPosition]);

  const refreshSystem = useCallback(async ({ includeScheduler = false } = {}) => {
    const controller = new AbortController();
    try {
      const healthRes = await getSystemHealth(controller.signal);
      setBackendStatus(
        healthRes?.status === "operational" ? "Connected" : "Unavailable"
      );
      if (includeScheduler) {
        const schedRes = await getSchedulerStatus(controller.signal).catch(() => null);
        if (schedRes?.scheduler) {
          setSchedulerStatus(schedRes.scheduler);
        }
      }
      setLastSystemCheckAt(new Date().toISOString());
    } catch (err) {
      if (err.name !== "CanceledError" && err.name !== "AbortError") {
        setBackendStatus("Disconnected");
      }
    }
  }, []);

  useEffect(() => {
    refreshSystem({ includeScheduler: true });
    // Poll lightweight health status every 2 min (instead of 30s) when tab is visible.
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") {
        refreshSystem({ includeScheduler: false });
      }
    }, 120000);
    return () => clearInterval(timer);
  }, [refreshSystem]);

  const fetchPositionReadOnly = useCallback(
    async (trainNumber, journeyDate, expectedSeq = activeSearchSeqRef.current) => {
      if (!trainNumber) return null;
      if (posAbortRef.current) posAbortRef.current.abort();
      const controller = new AbortController();
      posAbortRef.current = controller;

      setPositionLoading(true);
      try {
        const res = await getTrainPosition(
          trainNumber,
          journeyDate,
          controller.signal
        );
        if (expectedSeq !== activeSearchSeqRef.current) {
          return null;
        }
        if (res?.success && res?.data) {
          setSelectedPosition((prev) => {
            if (
              prev?.source === "LOKO" ||
              prev?.source === "HISTORICAL" ||
              prev?.source === "FUTURE"
            ) {
              return prev;
            }
            return res.data;
          });
          return res.data;
        }
        return null;
      } catch (err) {
        if (err.name !== "CanceledError" && err.name !== "AbortError") {
          if (expectedSeq === activeSearchSeqRef.current) {
            setSelectedPosition(null);
          }
        }
        return null;
      } finally {
        if (expectedSeq === activeSearchSeqRef.current) {
          setPositionLoading(false);
        }
      }
    },
    []
  );

  // Periodic read-only polling of selected train position (LIVE mode only, never historical, future, or LOKO-owned)
  useEffect(() => {
    if (
      !selectedTrain?.train_number ||
      selectedTrain?.data_mode === "HISTORICAL" ||
      selectedTrain?.data_mode === "FUTURE"
    ) {
      return undefined;
    }
    const seqAtMount = activeSearchSeqRef.current;
    const timer = setInterval(() => {
      if (
        document.visibilityState === "visible" &&
        selectedPositionSourceRef.current !== "LOKO" &&
        selectedPositionSourceRef.current !== "HISTORICAL" &&
        selectedPositionSourceRef.current !== "FUTURE"
      ) {
        fetchPositionReadOnly(
          selectedTrain.train_number,
          selectedTrain.journey_date,
          seqAtMount
        );
      }
    }, 60000);
    return () => clearInterval(timer);
  }, [selectedTrain, fetchPositionReadOnly]);

  const resolveSelectedRouteGeometry = useCallback(
    async (trainData, expectedSeq, signal) => {
      if (!trainData?.train_number) {
        if (expectedSeq === activeSearchSeqRef.current) {
          setSelectedRouteGeometry(null);
        }
        return;
      }

      try {
        const res = await getTrainRouteGeometry(
          trainData.train_number,
          trainData.journey_date,
          signal
        );
        if (
          expectedSeq === activeSearchSeqRef.current &&
          res?.data?.geometry_available
        ) {
          setSelectedRouteGeometry(res.data);
          return;
        }
      } catch {
        // Fallback to route_id geometry if available
      }

      const matchingRoute = visibleRoutesRef.current.find(
        (r) =>
          r.is_active &&
          trainData.route &&
          r.route_name &&
          r.route_name.toUpperCase() === trainData.route.toUpperCase()
      );
      if (!matchingRoute) {
        if (expectedSeq === activeSearchSeqRef.current) {
          setSelectedRouteGeometry(null);
        }
        return;
      }

      const cached = routeGeometriesRef.current[matchingRoute.route_id];
      if (cached) {
        if (expectedSeq === activeSearchSeqRef.current) {
          setSelectedRouteGeometry(cached);
        }
        return;
      }

      try {
        const res = await getRouteGeometry(matchingRoute.route_id, signal);
        if (
          expectedSeq === activeSearchSeqRef.current &&
          res?.data?.geometry_available
        ) {
          setSelectedRouteGeometry(res.data);
        }
      } catch {
        if (expectedSeq === activeSearchSeqRef.current) {
          setSelectedRouteGeometry(null);
        }
      }
    },
    []
  );

  const executeTrainSearch = useCallback(
    async (trainNumberInput, journeyDateInput, liveRecord = null, options = {}) => {
      const trainNumber = (trainNumberInput || "").trim();
      const todayDate = getTodayISTDate() || getLocalDate();
      const journeyDate = journeyDateInput || todayDate;
      const selectionSource =
        options?.selectionSource ||
        (liveRecord ? SELECTION_SOURCES.LIVE_MAP : SELECTION_SOURCES.MANUAL_SEARCH);

      let mode = options?.mode || null;
      const dateRelation = classifyJourneyDateRelation(journeyDate);
      if (
        mode !== TRACKING_MODES.LIVE &&
        mode !== TRACKING_MODES.HISTORICAL &&
        mode !== TRACKING_MODES.FUTURE
      ) {
        if (dateRelation === "FUTURE") {
          mode = TRACKING_MODES.FUTURE;
        } else if (
          (selectionSource === SELECTION_SOURCES.LIVE_MAP ||
            selectionSource === SELECTION_SOURCES.LIVE_SEARCH ||
            Boolean(liveRecord)) &&
          dateRelation !== "FUTURE"
        ) {
          mode = TRACKING_MODES.LIVE;
        } else if (dateRelation === "PAST") {
          mode = TRACKING_MODES.HISTORICAL;
        } else {
          mode = TRACKING_MODES.LIVE;
        }
      }

      const dataMode =
        mode === TRACKING_MODES.FUTURE
          ? "FUTURE"
          : mode === TRACKING_MODES.HISTORICAL
          ? "HISTORICAL"
          : "LIVE";
      const effectiveLiveRecord = mode === TRACKING_MODES.LIVE ? liveRecord : null;

      if (!/^\d{4,6}$/.test(trainNumber)) {
        setSearchError("Enter a valid 4–6 digit train number.");
        return null;
      }

      const searchSeq = ++activeSearchSeqRef.current;
      const nextContext = {
        trainNumber,
        journeyDate,
        mode,
        selectionSource,
        selectionId: searchSeq,
      };
      selectionContextRef.current = nextContext;
      setSelectionContext(nextContext);
      setAppMode(mode);

      if (searchAbortRef.current) searchAbortRef.current.abort();
      if (posAbortRef.current) posAbortRef.current.abort();
      if (ntesAbortRef.current) ntesAbortRef.current.abort();
      if (refreshAbortRef.current) refreshAbortRef.current.abort();
      refreshInFlightRef.current = null;

      const controller = new AbortController();
      searchAbortRef.current = controller;

      // Immediately clear previous train selection, marker, and route overlay
      setSelectedTrain(null);
      setSelectedPosition(null);
      setSelectedRouteGeometry(null);
      setNtesActualStatus("IDLE");
      setRefreshState(INITIAL_REFRESH_STATE);
      setSegmentStates({});
      setSearchLoading(true);
      setLifecycleLoading(true);
      setSearchError("");

      try {
        // 1. Primary Loko requests + local catalogue route in parallel
        // In HISTORICAL_MODE, never reuse live status or today's liveRecord
        const [schedSettled, statusSettled, geoSettled, catSettled] = await Promise.allSettled([
          getLokoTrainSchedule(trainNumber, { signal: controller.signal }),
          mode === TRACKING_MODES.LIVE
            ? getLokoTrainLiveStatus(trainNumber, journeyDate, {
                signal: controller.signal,
              })
            : Promise.resolve(null),
          getLokoTrainRouteGeo(trainNumber, { signal: controller.signal }),
          getCatalogueRoute(trainNumber, controller.signal),
        ]);

        if (searchSeq !== activeSearchSeqRef.current) return null;

        const schedule =
          schedSettled.status === "fulfilled"
            ? normalizeLokoSchedule(schedSettled.value, trainNumber)
            : null;
        const liveStatus =
          mode === TRACKING_MODES.LIVE && statusSettled.status === "fulfilled"
            ? normalizeLokoLiveStatus(statusSettled.value, trainNumber, journeyDate)
            : null;
        const lokoGeo =
          geoSettled.status === "fulfilled"
            ? normalizeLokoRouteGeoJSON(geoSettled.value)
            : null;
        const fallbackRouteData =
          catSettled.status === "fulfilled" ? catSettled.value?.data || null : null;

        if (searchSeq !== activeSearchSeqRef.current) return null;

        const { train, position } = buildUnifiedTrainIntelligence({
          trainNumber,
          journeyDate,
          dataMode,
          liveRecord: effectiveLiveRecord,
          liveStatus,
          schedule,
          fallbackRouteData,
        });

        if (
          !train.stations.length &&
          !liveStatus &&
          !liveRecord
        ) {
          throw new Error("No train information was returned from Loko or local catalogue.");
        }

        // Apply any already-cached nostop segments for this (trainNumber, journeyDate)
        let hydratedTrain = train;
        const cachePrefix = `${trainNumber}::${journeyDate}::`;
        const restoredSegmentStates = {};
        for (const [ck, entry] of segmentCacheRef.current.entries()) {
          if (!ck.startsWith(cachePrefix)) continue;
          const segKey = ck.slice(cachePrefix.length);
          if (entry.status === "loaded" && Array.isArray(entry.stops) && entry.stops.length > 0) {
            hydratedTrain = mergeNoStopSegment(
              hydratedTrain,
              {
                stopFrom: entry.fromCode,
                fromOcc: entry.fromOcc,
                stopTo: entry.toCode,
                toOcc: entry.toOcc,
              },
              entry.stops
            );
            restoredSegmentStates[segKey] = { status: "loaded" };
          } else if (entry.status === "empty") {
            restoredSegmentStates[segKey] = { status: "empty" };
          }
        }
        setSegmentStates(restoredSegmentStates);

        const resolveLifecycleForTrain = async (
          trainObj,
          posObj,
          liveRec,
          signal
        ) => {
          const stList = Array.isArray(trainObj?.stations) ? trainObj.stations : [];
          const originStop = stList.length > 0 ? stList[0] : null;
          const destStop = stList.length > 0 ? stList[stList.length - 1] : null;
          const hasLiveCoords = Boolean(
            posObj &&
              Number.isFinite(Number(posObj.latitude)) &&
              Number.isFinite(Number(posObj.longitude)) &&
              posObj.position_status !== "POSITION_UNAVAILABLE"
          );
          const rawStatusUpper = String(trainObj?.journey_status || "").toUpperCase();
          const hasVerifiedOriginDep = Boolean(
            originStop?.departure?.actual &&
              (typeof originStop.departure.actual === "object"
                ? originStop.departure.actual.time
                : originStop.departure.actual)
          );
          const rawProvStatus =
            dataMode === "FUTURE"
              ? "YET_TO_START"
              : rawStatusUpper &&
                !["SCHEDULED", "HISTORICAL", "NOT_SCHEDULED", "YET_TO_START"].includes(
                  rawStatusUpper
                )
              ? rawStatusUpper
              : undefined;
          const actualDepIso =
            hasVerifiedOriginDep && typeof originStop?.departure?.actual === "object"
              ? originStop.departure.actual.date && originStop.departure.actual.time
                ? `${originStop.departure.actual.date}T${originStop.departure.actual.time}:00+05:30`
                : originStop.departure.actual.time || undefined
              : hasVerifiedOriginDep
              ? originStop?.departure?.actual || undefined
              : undefined;
          const actualArrIso =
            typeof destStop?.arrival?.actual === "object" && destStop?.arrival?.actual?.time
              ? destStop.arrival.actual.date
                ? `${destStop.arrival.actual.date}T${destStop.arrival.actual.time}:00+05:30`
                : destStop.arrival.actual.time
              : typeof destStop?.arrival?.actual === "string"
              ? destStop.arrival.actual
              : undefined;
          try {
            return await getTrainLifecycle(
              trainNumber,
              {
                journey_date: trainObj?.journey_date || journeyDate,
                provider_status: rawProvStatus,
                loco_status: rawProvStatus,
                has_live_position: hasLiveCoords,
                actual_departure_at: actualDepIso,
                actual_final_arrival_at: actualArrIso,
                provider_reported_completed: rawStatusUpper === "COMPLETED",
                cancelled: rawStatusUpper === "CANCELLED",
                not_operated: rawStatusUpper === "NOT_OPERATED",
                observation_timestamp:
                  posObj?.source_updated_at ||
                  liveRec?.observation_timestamp ||
                  undefined,
                delay_minutes:
                  typeof trainObj?.delay_minutes === "number"
                    ? trainObj.delay_minutes
                    : undefined,
              },
              signal
            );
          } catch {
            return null;
          }
        };

        // Resolve canonical journey lifecycle from backend
        const lifecycleData = await resolveLifecycleForTrain(
          hydratedTrain,
          position,
          effectiveLiveRecord,
          controller.signal
        );
        if (searchSeq !== activeSearchSeqRef.current) return null;

        if (lifecycleData) {
          hydratedTrain = { ...hydratedTrain, lifecycle: lifecycleData };
        }
        const lifecycleAllowsActivePosition =
          !lifecycleData ||
          lifecycleData.operational_status === "RUNNING" ||
          Boolean(lifecycleData.show_estimated_marker);
        const effectivePosition =
          dataMode === "FUTURE" ||
          dataMode === "HISTORICAL" ||
          !lifecycleAllowsActivePosition ||
          (lifecycleData && !lifecycleData.show_estimated_marker)
            ? null
            : position;
        setSelectedTrain(hydratedTrain);
        setSelectedPosition(effectivePosition);

        if (lokoGeo?.geometry_available) {
          setSelectedRouteGeometry(lokoGeo);
        } else {
          resolveSelectedRouteGeometry(train, searchSeq, controller.signal);
        }

        if (searchSeq === activeSearchSeqRef.current) {
          setSearchLoading(false);
          setLifecycleLoading(false);
        }

        // Future journeys display scheduled route & timeline with "Yet to start" — never fetch live/NTES actuals
        if (dataMode === "FUTURE") {
          setNtesActualStatus("IDLE");
          return searchSeq === activeSearchSeqRef.current ? hydratedTrain : null;
        }

        // 2. Atomic Loko -> NTES fallback (ONLY when at least one stopping station lacks a complete actual pair)
        const applyNtesAndReconcileLifecycle = async (ntesData, signal) => {
          const mergedTrain = finalizeUnresolvedStations(
            mergeNtesActualTimes(hydratedTrain, ntesData)
          );
          if (searchSeq !== activeSearchSeqRef.current) return;
          setSelectedTrain((prev) =>
            prev && searchSeq === activeSearchSeqRef.current
              ? finalizeUnresolvedStations(mergeNtesActualTimes(prev, ntesData))
              : prev
          );
          setNtesActualStatus(evaluateNtesActualStatus(ntesData.stations));
          const updatedLifecycle = await resolveLifecycleForTrain(
            mergedTrain,
            position,
            effectiveLiveRecord,
            signal
          );
          if (searchSeq !== activeSearchSeqRef.current) return;
          if (updatedLifecycle) {
            setSelectedTrain((prev) =>
              prev ? { ...prev, lifecycle: updatedLifecycle } : prev
            );
            if (!updatedLifecycle.show_estimated_marker) {
              setSelectedPosition(null);
            }
          }
          setLifecycleLoading(false);
        };

        // Fast path: if every stopping station already has a complete valid Loko pair, skip NTES entirely
        if (!needsNtesActualFallback(hydratedTrain)) {
          setNtesActualStatus("SUCCESS");
          setLifecycleLoading(false);
          return searchSeq === activeSearchSeqRef.current ? hydratedTrain : null;
        }

        const ntesKey = `${mode}::${trainNumber}::${journeyDate}`;
        const cacheTtlMs = mode === TRACKING_MODES.HISTORICAL ? 10 * 60 * 1000 : 45 * 1000;
        const cachedEntry = ntesCacheRef.current.get(ntesKey);
        if (cachedEntry && cachedEntry.expiresAt > Date.now() && cachedEntry.data) {
          await applyNtesAndReconcileLifecycle(cachedEntry.data, controller.signal);
          return searchSeq === activeSearchSeqRef.current ? hydratedTrain : null;
        }
        if (cachedEntry) {
          ntesCacheRef.current.delete(ntesKey);
        }

        const ntesReqKey = `${trainNumber}::${journeyDate}`;
        ntesInFlightRef.current = ntesReqKey;
        setNtesActualStatus("LOADING");

        let ntesPromise = ntesInFlightMapRef.current.get(ntesReqKey);
        if (!ntesPromise) {
          // Use a dedicated controller for the shared promise so cancelling one caller
          // never poisons another caller awaiting the same NTES request.
          const sharedController = new AbortController();
          const sharedTimeoutId = setTimeout(() => {
            sharedController.abort();
          }, NTES_TIMEOUT_MS);
          ntesPromise = searchTrain(trainNumber, journeyDate, sharedController.signal).finally(() => {
            clearTimeout(sharedTimeoutId);
            ntesInFlightMapRef.current.delete(ntesReqKey);
          });
          ntesInFlightMapRef.current.set(ntesReqKey, ntesPromise);
        }

        ntesPromise
          .then(async (ntesRes) => {
            if (searchSeq !== activeSearchSeqRef.current) return;
            if (ntesRes?.success && ntesRes?.data?.stations) {
              ntesCacheRef.current.set(ntesKey, {
                data: ntesRes.data,
                expiresAt: Date.now() + cacheTtlMs,
              });
              await applyNtesAndReconcileLifecycle(ntesRes.data, controller.signal);
            } else {
              setSelectedTrain((prev) =>
                prev && searchSeq === activeSearchSeqRef.current
                  ? finalizeUnresolvedStations(prev)
                  : prev
              );
              setNtesActualStatus("UNAVAILABLE");
              setLifecycleLoading(false);
            }
          })
          .catch((ntesErr) => {
            if (ntesErr?.name === "CanceledError" || ntesErr?.name === "AbortError") {
              if (searchSeq === activeSearchSeqRef.current) {
                setSelectedTrain((prev) =>
                  prev && searchSeq === activeSearchSeqRef.current
                    ? finalizeUnresolvedStations(prev)
                    : prev
                );
                setNtesActualStatus("UNAVAILABLE");
                setLifecycleLoading(false);
              }
              return;
            }
            if (searchSeq !== activeSearchSeqRef.current) {
              return;
            }
            setSelectedTrain((prev) => {
              if (!prev || searchSeq !== activeSearchSeqRef.current) return prev;
              const finalized = finalizeUnresolvedStations(prev);
              if (dataMode === "HISTORICAL") {
                const detailMsg = String(ntesErr?.response?.data?.detail || "").toLowerCase();
                const isNoPanel =
                  ntesErr?.response?.status === 502 &&
                  (detailMsg.includes("journey panel") || detailMsg.includes("not found"));
                if (finalized.historical_status === "NOT_SCHEDULED") return finalized;
                if (finalized.historical_status === "UNAVAILABLE") {
                  if (finalized.schedule_source !== "UNAVAILABLE" || isNoPanel) {
                    return {
                      ...finalized,
                      historical_status: "UNAVAILABLE",
                      historical_status_label: "Historical records not available",
                    };
                  }
                  return {
                    ...finalized,
                    historical_status: "SOURCE_UNAVAILABLE",
                    historical_status_label: "Data source temporarily unavailable",
                  };
                }
              }
              return finalized;
            });
            setNtesActualStatus("ERROR");
            setLifecycleLoading(false);
          })
          .finally(() => {
            if (ntesInFlightRef.current === ntesReqKey) {
              ntesInFlightRef.current = null;
            }
          });

        return searchSeq === activeSearchSeqRef.current ? train : null;
      } catch (err) {
        if (
          err.name === "CanceledError" ||
          err.name === "AbortError" ||
          searchSeq !== activeSearchSeqRef.current
        ) {
          return null;
        }
        setSearchError(
          err.response?.data?.detail ||
            err.message ||
            "Unable to retrieve train information."
        );
        setLifecycleLoading(false);
        return null;
      } finally {
        if (searchSeq === activeSearchSeqRef.current) {
          setSearchLoading(false);
          setLifecycleLoading(false);
        }
      }
    },
    [resolveSelectedRouteGeometry]
  );

  const loadBoundsData = useCallback(async (bounds) => {
    if (!bounds) return;
    const isCovered = loadedStationRegionsRef.current.some(
      (r) =>
        bounds.minLon >= r.minLon &&
        bounds.minLat >= r.minLat &&
        bounds.maxLon <= r.maxLon &&
        bounds.maxLat <= r.maxLat
    );
    if (isCovered) return;

    if (mapAbortRef.current) mapAbortRef.current.abort();
    const controller = new AbortController();
    mapAbortRef.current = controller;

    const lonSpan = Math.max(0.5, bounds.maxLon - bounds.minLon);
    const latSpan = Math.max(0.5, bounds.maxLat - bounds.minLat);
    const padded = {
      minLon: Math.max(-180, bounds.minLon - lonSpan * 0.35),
      minLat: Math.max(-90, bounds.minLat - latSpan * 0.35),
      maxLon: Math.min(180, bounds.maxLon + lonSpan * 0.35),
      maxLat: Math.min(90, bounds.maxLat + latSpan * 0.35),
    };

    try {
      const stRes = await getStationsInBounds({
        ...padded,
        limit: 9000,
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;

      loadedStationRegionsRef.current.push(padded);
      if (loadedStationRegionsRef.current.length > 16) {
        loadedStationRegionsRef.current.shift();
      }

      const incoming = (stRes?.data || []).filter((s) =>
        isValidCoordinatePair(s.latitude, s.longitude)
      );
      let added = 0;
      for (const s of incoming) {
        const key = String(s.station_code || `${s.latitude},${s.longitude}`);
        if (!stationsCacheRef.current.has(key)) {
          stationsCacheRef.current.set(key, s);
          added += 1;
        }
      }
      if (added > 0) {
        setVisibleStations(Array.from(stationsCacheRef.current.values()));
      }
    } catch (err) {
      if (err.name !== "CanceledError" && err.name !== "AbortError") {
        // Non-fatal: keep existing map state
      }
    }
  }, []);

  const syncSelectedFromLiveFeed = useCallback((liveRecord) => {
    if (!liveRecord) return;
    const ctx = selectionContextRef.current;
    if (
      !ctx ||
      ctx.mode === TRACKING_MODES.HISTORICAL ||
      ctx.mode === TRACKING_MODES.FUTURE
    ) {
      return;
    }

    const liveResolvedDate =
      resolveJourneyDate(liveRecord)?.resolvedJourneyDate ||
      String(liveRecord.journey_date || "").trim() ||
      null;
    if (
      !liveResolvedDate ||
      !ctx.journeyDate ||
      liveResolvedDate !== String(ctx.journeyDate).trim()
    ) {
      return;
    }

    const lat = Number(liveRecord.latitude);
    const lng = Number(liveRecord.longitude);
    const hasCoords = isValidCoordinatePair(lat, lng);
    const curKm =
      typeof liveRecord.current_kilometre === "number" &&
      Number.isFinite(liveRecord.current_kilometre)
        ? liveRecord.current_kilometre
        : null;
    const curCode = liveRecord.current_station || null;
    const nextCode = liveRecord.next_station || null;
    const isStale = Boolean(liveRecord.is_stale);

    setSelectedPosition((prev) => {
      if (!prev || prev.source === "HISTORICAL" || prev.source === "FUTURE") return prev;
      const curMode = selectionContextRef.current?.mode;
      if (curMode === TRACKING_MODES.HISTORICAL || curMode === TRACKING_MODES.FUTURE) {
        return prev;
      }
      if (
        prev.journey_date &&
        liveResolvedDate !== String(prev.journey_date).trim()
      ) {
        return prev;
      }
      const sameCoords =
        (!hasCoords && prev.latitude == null && prev.longitude == null) ||
        (hasCoords &&
          prev.latitude === lat &&
          prev.longitude === lng);
      const sameMeta =
        (prev.last_departed_station?.station_code || null) === curCode &&
        (prev.upcoming_station?.station_code || null) === nextCode &&
        (prev.distance_covered_km ?? null) === (curKm ?? prev.distance_covered_km ?? null) &&
        Boolean(prev.is_stale) === isStale;
      if (sameCoords && sameMeta) return prev;

      return {
        ...prev,
        latitude: hasCoords ? lat : prev.latitude,
        longitude: hasCoords ? lng : prev.longitude,
        is_stale: isStale,
        position_status: isStale
          ? "POSITION_STALE"
          : hasCoords
          ? "ESTIMATED_IN_TRANSIT"
          : prev.position_status,
        distance_covered_km: curKm ?? prev.distance_covered_km,
        source_updated_at:
          liveRecord.observation_timestamp || prev.source_updated_at,
        calculated_at: new Date().toISOString(),
        last_departed_station: curCode
          ? {
              ...(prev.last_departed_station || {}),
              station_code: curCode,
              station_name:
                prev.last_departed_station?.station_code === curCode
                  ? prev.last_departed_station.station_name
                  : curCode,
            }
          : prev.last_departed_station,
        upcoming_station: nextCode
          ? {
              ...(prev.upcoming_station || {}),
              station_code: nextCode,
              station_name:
                prev.upcoming_station?.station_code === nextCode
                  ? prev.upcoming_station.station_name
                  : nextCode,
            }
          : prev.upcoming_station,
      };
    });

    setSelectedTrain((prev) => {
      if (!prev || prev.data_mode === "HISTORICAL" || prev.data_mode === "FUTURE") return prev;
      const curMode = selectionContextRef.current?.mode;
      if (curMode === TRACKING_MODES.HISTORICAL || curMode === TRACKING_MODES.FUTURE) return prev;
      if (
        prev.journey_date &&
        liveResolvedDate !== String(prev.journey_date).trim()
      ) {
        return prev;
      }
      const totalDist = prev.total_distance_km;
      const nextCovered = curKm ?? prev.current_distance_km;
      const nextPct =
        typeof totalDist === "number" &&
        totalDist > 0 &&
        typeof nextCovered === "number"
          ? Math.max(0, Math.min(100, Math.round((nextCovered / totalDist) * 100)))
          : prev.progress_percentage;
      const nextDelay =
        typeof liveRecord.delay_minutes === "number"
          ? liveRecord.delay_minutes
          : prev.delay_minutes;
      const nextSpeed =
        typeof liveRecord.speed === "number" ? liveRecord.speed : prev.speed_kmph;

      if (
        prev.current_distance_km === nextCovered &&
        prev.progress_percentage === nextPct &&
        prev.delay_minutes === nextDelay &&
        prev.speed_kmph === nextSpeed &&
        (prev.current_position?.station_code || null) ===
          (curCode || prev.current_position?.station_code || null)
      ) {
        return prev;
      }

      return {
        ...prev,
        current_distance_km: nextCovered,
        progress_percentage: nextPct,
        delay_minutes: nextDelay,
        speed_kmph: nextSpeed,
        current_position: curCode
          ? {
              ...(prev.current_position || {}),
              station_code: curCode,
            }
          : prev.current_position,
        upcoming_station: nextCode
          ? {
              ...(prev.upcoming_station || {}),
              station_code: nextCode,
            }
          : prev.upcoming_station,
      };
    });
  }, []);

  const loadSegmentPassThroughs = useCallback(
    async ({ trainNumber, journeyDate, segmentKey, fromCode, fromOcc = 1, toCode, toOcc = 1 }) => {
      const tn = String(trainNumber || "").trim();
      const jd = String(journeyDate || "").trim();
      const sf = String(fromCode || "").trim().toUpperCase();
      const st = String(toCode || "").trim().toUpperCase();
      if (!tn || !segmentKey || !sf || !st || sf === st) return;

      const cacheKey = `${tn}::${jd}::${segmentKey}`;
      const cached = segmentCacheRef.current.get(cacheKey);
      if (cached) {
        if (cached.status === "loaded" && Array.isArray(cached.stops) && cached.stops.length > 0) {
          setSelectedTrain((prev) => {
            if (!prev || String(prev.train_number || "").trim() !== tn) return prev;
            return mergeNoStopSegment(prev, { stopFrom: sf, fromOcc, stopTo: st, toOcc }, cached.stops);
          });
        }
        setSegmentStates((prev) => ({
          ...prev,
          [segmentKey]: { status: cached.status },
        }));
        return;
      }

      if (segmentInFlightRef.current.has(cacheKey)) return;
      segmentInFlightRef.current.add(cacheKey);
      const seqAtRequest = activeSearchSeqRef.current;

      setSegmentStates((prev) => ({
        ...prev,
        [segmentKey]: { status: "loading" },
      }));

      try {
        const res = await getLokoTrainNoStop({ train: tn, stopFrom: sf, stopTo: st });
        if (seqAtRequest !== activeSearchSeqRef.current) return;

        const stops = normalizeLokoNoStop(res, jd);
        const status = stops.length > 0 ? "loaded" : "empty";
        segmentCacheRef.current.set(cacheKey, {
          status,
          stops,
          fromCode: sf,
          fromOcc,
          toCode: st,
          toOcc,
        });

        if (stops.length > 0) {
          setSelectedTrain((prev) => {
            if (!prev || String(prev.train_number || "").trim() !== tn) return prev;
            return mergeNoStopSegment(prev, { stopFrom: sf, fromOcc, stopTo: st, toOcc }, stops);
          });
        }

        setSegmentStates((prev) => ({
          ...prev,
          [segmentKey]: { status },
        }));
      } catch (err) {
        if (seqAtRequest !== activeSearchSeqRef.current) return;
        setSegmentStates((prev) => ({
          ...prev,
          [segmentKey]: {
            status: "error",
            error: err?.message || "Unable to load intermediate stations from Loko.",
          },
        }));
      } finally {
        segmentInFlightRef.current.delete(cacheKey);
      }
    },
    []
  );

  const refreshNtesActuals = useCallback(
    async (trainNumber, journeyDate, { silent = false } = {}) => {
      const cleanedTrain = String(trainNumber || "").trim();
      const cleanedDate = String(journeyDate || "").trim() || getTodayISTDate();
      if (!cleanedTrain) return null;

      const reqKey = `${cleanedTrain}::${cleanedDate}`;
      // Deduplicate concurrent refreshes for the same active train/date
      if (refreshInFlightRef.current === reqKey) {
        return null;
      }

      if (refreshAbortRef.current) {
        refreshAbortRef.current.abort();
      }
      const controller = new AbortController();
      refreshAbortRef.current = controller;
      refreshInFlightRef.current = reqKey;

      const seq = activeSearchSeqRef.current;
      const mode = selectionContextRef.current?.mode || TRACKING_MODES.LIVE;
      if (mode === TRACKING_MODES.FUTURE) {
        refreshInFlightRef.current = null;
        return null;
      }
      const ntesKey = `${mode}::${cleanedTrain}::${cleanedDate}`;
      const cacheTtlMs = mode === TRACKING_MODES.HISTORICAL ? 10 * 60 * 1000 : 45 * 1000;
      const beforeFingerprint = computeTrainTimingsFingerprint(selectedTrainRef.current);
      const checkedAt = new Date().toISOString();

      if (!silent) {
        setRefreshState((prev) => ({
          ...prev,
          status: "REFRESHING",
          message: "Checking latest timings…",
          lastCheckedAt: checkedAt,
        }));
      }

      let lokoSucceeded = false;
      let lokoTimedOut = false;
      let ntesSucceeded = false;
      let ntesTimedOut = false;
      let ntesErrored = false;
      let workingTrain = selectedTrainRef.current;
      let returnData = null;

      try {
        // Step 1: Fast Loko live/status refresh (bypass cache on manual refresh)
        if (mode === TRACKING_MODES.LIVE) {
          const lokoTimer = setTimeout(() => {
            if (!controller.signal.aborted) {
              lokoTimedOut = true;
              controller.abort();
            }
          }, LOKO_REFRESH_TIMEOUT_MS);
          try {
            const rawLoko = await getLokoTrainLiveStatus(cleanedTrain, cleanedDate, {
              signal: controller.signal,
              bypassCache: !silent,
            });
            clearTimeout(lokoTimer);
            if (seq !== activeSearchSeqRef.current) return null;
            const liveStatus = normalizeLokoLiveStatus(rawLoko, cleanedTrain, cleanedDate);
            if (liveStatus) {
              lokoSucceeded = true;
              returnData = liveStatus;
              if (workingTrain) {
                workingTrain = mergeLiveStatusActuals(workingTrain, liveStatus);
                setSelectedTrain((prev) =>
                  prev && seq === activeSearchSeqRef.current
                    ? mergeLiveStatusActuals(prev, liveStatus)
                    : prev
                );
              } else {
                setSelectedTrain((prev) => {
                  if (!prev || seq !== activeSearchSeqRef.current) return prev;
                  return mergeLiveStatusActuals(prev, liveStatus);
                });
              }
              if (
                typeof liveStatus.latitude === "number" &&
                typeof liveStatus.longitude === "number" &&
                isValidCoordinatePair(liveStatus.latitude, liveStatus.longitude)
              ) {
                setSelectedPosition((prev) => {
                  if (!prev || prev.source === "HISTORICAL") return prev;
                  return {
                    ...prev,
                    latitude: liveStatus.latitude,
                    longitude: liveStatus.longitude,
                    is_stale: false,
                    source: "LOKO",
                    position_status:
                      liveStatus.departed_cur_stn === false
                        ? "CONFIRMED_AT_STATION"
                        : "ESTIMATED_IN_TRANSIT",
                    source_updated_at:
                      liveStatus.source_updated_at || prev.source_updated_at,
                    calculated_at: new Date().toISOString(),
                    last_departed_station: liveStatus.current_station_code
                      ? {
                          ...(prev.last_departed_station || {}),
                          station_code: liveStatus.current_station_code,
                          station_name:
                            liveStatus.current_station_name ||
                            prev.last_departed_station?.station_name ||
                            liveStatus.current_station_code,
                        }
                      : prev.last_departed_station,
                    upcoming_station: liveStatus.next_station_code
                      ? {
                          ...(prev.upcoming_station || {}),
                          station_code: liveStatus.next_station_code,
                          station_name:
                            liveStatus.next_station_name ||
                            prev.upcoming_station?.station_name ||
                            liveStatus.next_station_code,
                        }
                      : prev.upcoming_station,
                  };
                });
              }
            }
          } catch (lokoErr) {
            clearTimeout(lokoTimer);
            if (seq !== activeSearchSeqRef.current) return null;
            if (lokoErr?.name === "AbortError" && !lokoTimedOut) {
              return null;
            }
          }
        }

        // For silent background auto-updates, stop after Loko to avoid heavy NTES Playwright polling
        if (silent) {
          if (seq === activeSearchSeqRef.current && lokoSucceeded) {
            const afterFp = computeTrainTimingsFingerprint(workingTrain);
            if (afterFp && afterFp !== beforeFingerprint) {
              setRefreshState((prev) =>
                prev.status === "REFRESHING"
                  ? prev
                  : {
                      ...prev,
                      lastCheckedAt: checkedAt,
                      lastUpdatedAt: new Date().toISOString(),
                    }
              );
            }
          }
          return returnData;
        }

        // Step 2: Run NTES fallback ONLY if stopping stations still lack complete actual pairs
        const stillNeedsNtes = !workingTrain || needsNtesActualFallback(workingTrain);
        if (stillNeedsNtes && ntesInFlightRef.current !== reqKey) {
          const ntesController = new AbortController();
          const onOuterAbort = () => ntesController.abort();
          // Only cascade manual cancellation if user switched/closed train (not Loko timeout)
          if (controller.signal.aborted && lokoTimedOut) {
            // Do not block NTES fallback just because Loko timed out
          } else {
            controller.signal.addEventListener("abort", onOuterAbort, { once: true });
          }

          ntesInFlightRef.current = reqKey;
          setNtesActualStatus("LOADING");
          let sharedTimeoutId = null;
          try {
            let reqPromise = ntesInFlightMapRef.current.get(reqKey);
            if (!reqPromise) {
              sharedTimeoutId = setTimeout(() => {
                ntesTimedOut = true;
                ntesController.abort();
              }, NTES_TIMEOUT_MS);
              reqPromise = searchTrain(cleanedTrain, cleanedDate, ntesController.signal).finally(() => {
                if (sharedTimeoutId) clearTimeout(sharedTimeoutId);
                ntesInFlightMapRef.current.delete(reqKey);
              });
              ntesInFlightMapRef.current.set(reqKey, reqPromise);
            }
            const ntesRes = await reqPromise;
            if (seq !== activeSearchSeqRef.current) return null;
            if (ntesRes?.success && Array.isArray(ntesRes?.data?.stations)) {
              ntesSucceeded = true;
              returnData = ntesRes.data;
              ntesCacheRef.current.set(ntesKey, {
                data: ntesRes.data,
                expiresAt: Date.now() + cacheTtlMs,
              });
              if (workingTrain) {
                workingTrain = finalizeUnresolvedStations(
                  mergeNtesActualTimes(workingTrain, ntesRes.data)
                );
              }
              setSelectedTrain((prev) =>
                prev && seq === activeSearchSeqRef.current
                  ? finalizeUnresolvedStations(mergeNtesActualTimes(prev, ntesRes.data))
                  : prev
              );
              setNtesActualStatus(evaluateNtesActualStatus(ntesRes.data.stations));
            } else {
              setSelectedTrain((prev) =>
                prev && seq === activeSearchSeqRef.current
                  ? finalizeUnresolvedStations(prev)
                  : prev
              );
              setNtesActualStatus("UNAVAILABLE");
            }
          } catch (ntesErr) {
            if (seq !== activeSearchSeqRef.current) return null;
            if (ntesErr?.name === "CanceledError" || ntesErr?.name === "AbortError") {
              setSelectedTrain((prev) =>
                prev && seq === activeSearchSeqRef.current
                  ? finalizeUnresolvedStations(prev)
                  : prev
              );
              setNtesActualStatus("UNAVAILABLE");
              if (!ntesTimedOut && controller.signal.aborted && !lokoTimedOut) {
                return null;
              }
            } else {
              ntesErrored = true;
              setSelectedTrain((prev) =>
                prev && seq === activeSearchSeqRef.current
                  ? finalizeUnresolvedStations(prev)
                  : prev
              );
              setNtesActualStatus("ERROR");
            }
          } finally {
            if (sharedTimeoutId) clearTimeout(sharedTimeoutId);
            controller.signal.removeEventListener("abort", onOuterAbort);
            if (ntesInFlightRef.current === reqKey) {
              ntesInFlightRef.current = null;
            }
          }
        } else if (!stillNeedsNtes) {
          setNtesActualStatus("SUCCESS");
        }

        if (seq !== activeSearchSeqRef.current) return null;

        const afterFingerprint = computeTrainTimingsFingerprint(workingTrain);
        const nowIso = new Date().toISOString();
        const hasAnySuccess = lokoSucceeded || ntesSucceeded;
        const hasChanged = Boolean(afterFingerprint && afterFingerprint !== beforeFingerprint);

        if (hasAnySuccess && hasChanged) {
          setRefreshState({
            status: "UPDATED",
            message: "Updated with latest timings",
            lastCheckedAt: nowIso,
            lastUpdatedAt: nowIso,
          });
        } else if (hasAnySuccess) {
          setRefreshState((prev) => ({
            status: "UNCHANGED",
            message: "Up to date · no newer timings",
            lastCheckedAt: nowIso,
            lastUpdatedAt: prev.lastUpdatedAt || nowIso,
          }));
        } else if (lokoTimedOut || ntesTimedOut) {
          setRefreshState((prev) => ({
            ...prev,
            status: "TIMEOUT",
            message: "Refresh timed out · showing last known data",
            lastCheckedAt: nowIso,
          }));
        } else if (ntesErrored || !hasAnySuccess) {
          setRefreshState((prev) => ({
            ...prev,
            status: "ERROR",
            message: "Unable to refresh · showing last known data",
            lastCheckedAt: nowIso,
          }));
        }

        return returnData;
      } finally {
        if (refreshInFlightRef.current === reqKey) {
          refreshInFlightRef.current = null;
        }
        if (refreshAbortRef.current === controller) {
          refreshAbortRef.current = null;
        }
      }
    },
    []
  );

  // Single deduplicated background live-status polling loop for the open LIVE train
  useEffect(() => {
    if (
      !selectedTrain?.train_number ||
      selectedTrain?.data_mode === "HISTORICAL" ||
      selectedTrain?.data_mode === "FUTURE" ||
      appMode === TRACKING_MODES.HISTORICAL ||
      appMode === TRACKING_MODES.FUTURE
    ) {
      return undefined;
    }
    const tn = selectedTrain.train_number;
    const jd = selectedTrain.journey_date;
    const timer = setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") {
        return;
      }
      refreshNtesActuals(tn, jd, { silent: true });
    }, LIVE_STATUS_POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [selectedTrain?.train_number, selectedTrain?.journey_date, selectedTrain?.data_mode, appMode, refreshNtesActuals]);

  const clearSelectedTrain = useCallback(() => {
    activeSearchSeqRef.current += 1;
    selectionContextRef.current = null;
    setSelectionContext(null);
    setAppMode(TRACKING_MODES.LIVE);
    if (searchAbortRef.current) searchAbortRef.current.abort();
    if (posAbortRef.current) posAbortRef.current.abort();
    if (ntesAbortRef.current) ntesAbortRef.current.abort();
    if (refreshAbortRef.current) refreshAbortRef.current.abort();
    ntesInFlightRef.current = null;
    refreshInFlightRef.current = null;

    setSelectedTrain(null);
    setSelectedPosition(null);
    setSelectedRouteGeometry(null);
    setNtesActualStatus("IDLE");
    setRefreshState(INITIAL_REFRESH_STATE);
    setSegmentStates({});
    setSearchLoading(false);
    setLifecycleLoading(false);
    setPositionLoading(false);
    setSearchError("");
  }, []);

  return {
    backendStatus,
    schedulerStatus,
    lastSystemCheckAt,
    refreshSystem,
    searchLoading,
    searchError,
    setSearchError,
    appMode,
    selectionContext,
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
    mapLoading,
    executeTrainSearch,
    fetchPositionReadOnly,
    refreshNtesActuals,
    syncSelectedFromLiveFeed,
    loadSegmentPassThroughs,
    loadBoundsData,
    clearSelectedTrain,
  };
}
