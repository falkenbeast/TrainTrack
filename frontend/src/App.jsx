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
  classifyTrainsBatch,
  getActiveJourneyDate,
  getCachedVerifiedCategoryMapSync,
  getClassificationUpdates,
  getVerifiedCategoryMapWithMeta,
} from "./services/trainApi";
import {
  classifyJourneyDateRelation,
  getTodayISTDate,
  resolveJourneyDate,
} from "./utils/journeyDateResolver";
import { getStationIntelligence } from "./services/stationApi";
import { getLocalDate } from "./utils/trainUtils";
import { buildJourneyProgress } from "./utils/journeyProgress";
import {
  classifyAndValidateLiveSnapshot,
  createUnresolvedQueueState,
  GATE_STATES,
  getDueRecheckTrainNumbers,
  markRecheckAttempted,
  mergeVerifiedUpdatesSafely,
  updateUnresolvedQueue,
} from "./utils/classificationGate";
import {
  APPROVED_TRAIN_CATEGORIES,
  computeLiveTrainInstanceId,
  isTrainVisibleForCategories,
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
  const [isTrainPanelOpen, setIsTrainPanelOpen] = useState(false);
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
  const [gateState, setGateState] = useState(GATE_STATES.INITIALIZING);
  const [gateError, setGateError] = useState(null);
  const [gateProgress, setGateProgress] = useState({
    total: 0,
    processed: 0,
    resolved: 0,
    unresolved: 0,
  });
  const gateStateRef = useRef(GATE_STATES.INITIALIZING);
  const unresolvedQueueRef = useRef(createUnresolvedQueueState());
  const detectedChangesRef = useRef([]);
  const verificationSeqByTrainRef = useRef(new Map());
  const lastVerificationSeqRef = useRef(0);
  const gateStartedAtRef = useRef(typeof performance !== "undefined" ? performance.now() : Date.now());
  const liveTrainsSnapshotRef = useRef([]);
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
  const liveTrainsSeqRef = useRef(0);
  const hasLiveDataRef = useRef(false);
  const selectedTrainNumberRef = useRef("");
  const selectedTrainDateRef = useRef("");
  const initialCatMap = getCachedVerifiedCategoryMapSync();
  const verifiedCategoryMapRef = useRef(initialCatMap || {});
  const verifiedCategorySourceRef = useRef({});
  const verifiedCategoryStatusRef = useRef(
    initialCatMap && Object.keys(initialCatMap).length >= 16051 ? "READY" : "LOADING"
  );
  const stableTrainCacheRef = useRef(new Map());

  const sleepWithAbort = (ms, signal) =>
    new Promise((resolve) => {
      if (signal?.aborted) {
        resolve();
        return;
      }
      const timer = setTimeout(resolve, ms);
      signal?.addEventListener(
        "abort",
        () => {
          clearTimeout(timer);
          resolve();
        },
        { once: true }
      );
    });

  const updateGateState = useCallback((nextState, extraDiag = {}) => {
    gateStateRef.current = nextState;
    setGateState(nextState);
    if (typeof window !== "undefined") {
      const prev = window.__traintrackGateDiag || {};
      const nowMs = typeof performance !== "undefined" ? performance.now() : Date.now();
      window.__traintrackGateDiag = {
        ...prev,
        state: nextState,
        publishedBeforeReadyCount:
          window.__traintrackMapPublishDiag?.publishedBeforeReadyCount ??
          prev.publishedBeforeReadyCount ??
          0,
        durationMs:
          nextState === GATE_STATES.READY
            ? Number((nowMs - gateStartedAtRef.current).toFixed(1))
            : prev.durationMs ?? null,
        ...extraDiag,
      };
    }
  }, []);

  useEffect(() => {
    liveTrainsSnapshotRef.current = liveTrains;
  }, [liveTrains]);

  const loadLiveMapTrains = useCallback(async ({ isRetry = false } = {}) => {
    if (liveTrainsInFlightRef.current) return;
    if (
      !isRetry &&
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
    const reqSeq = liveTrainsSeqRef.current + 1;
    liveTrainsSeqRef.current = reqSeq;

    const isInitialGate = gateStateRef.current !== GATE_STATES.READY;
    if (isInitialGate) {
      gateStartedAtRef.current = typeof performance !== "undefined" ? performance.now() : Date.now();
      setGateError(null);
      updateGateState(GATE_STATES.FETCHING_LIVE_FEED, {
        errorMessage: null,
        unresolvedCount: 0,
        unresolvedSample: [],
        retryCount: 0,
      });
    }

    setLokoMeta((prev) => ({
      ...prev,
      status: hasLiveDataRef.current ? "UPDATING" : "CONNECTING",
      errorMessage: null,
    }));

    try {
      // Fetch live feed and full verified registry in parallel (deduplicated).
      const livePromise = fetchLokoLiveMap({ signal: controller.signal });
      const catPromise = getVerifiedCategoryMapWithMeta({
        signal: controller.signal,
        forceRefresh: isRetry,
      });

      const [result, catBundle] = await Promise.all([livePromise, catPromise]);
      if (controller.signal.aborted || reqSeq !== liveTrainsSeqRef.current) return;

      let catMap = catBundle?.map || {};
      let catMeta = catBundle?.meta || {};
      let sourceByTrain = catMeta.sourceByTrain || {};
      verifiedCategoryMapRef.current = catMap;
      verifiedCategorySourceRef.current = sourceByTrain;
      verifiedCategoryStatusRef.current =
        Object.keys(catMap).length >= 16051 ? "READY" : "ERROR";

      if (isInitialGate) {
        updateGateState(GATE_STATES.LOADING_CLASSIFICATION_REGISTRY, {
          registryCount: Object.keys(catMap).length,
          registryVersion: catMeta.registryVersion || "unknown",
          backendOk: Boolean(catMeta.backendOk),
          backendCount: Number(catMeta.backendCount || 0),
          overlayCount: Number(catMeta.overlayCount || 0),
          consistencyMismatchCount: Number(catMeta.consistencyMismatchCount || 0),
        });
        setGateProgress({
          total: result.trains.length,
          processed: 0,
          resolved: 0,
          unresolved: 0,
        });
      }

      // Guard against transient empty payload wiping valid on-screen markers
      if (result.trains.length === 0 && hasLiveDataRef.current) {
        setLiveTrains((prev) => prev.map((item) => ({ ...item, is_stale: true })));
        setLokoMeta({
          status: "DATA_UNAVAILABLE",
          totalReturned: result.totalReturned,
          validCount: 0,
          lastFetchAt: new Date().toISOString(),
          errorMessage: null,
        });
        return;
      }

      if (isInitialGate) {
        updateGateState(GATE_STATES.CLASSIFYING_TRAINS);
      }

      const prevByInstanceId = new Map();
      for (const pItem of liveTrainsSnapshotRef.current) {
        const pId = computeLiveTrainInstanceId(pItem);
        if (pId) prevByInstanceId.set(pId, pItem);
      }

      let validation = classifyAndValidateLiveSnapshot(result.trains, catMap, {
        prevByInstanceId,
        stableCache: stableTrainCacheRef.current,
        sourceByTrain,
        allowReclassify: isRetry,
      });

      if (isInitialGate) {
        updateGateState(GATE_STATES.VALIDATING_CLASSIFICATIONS, {
          summary: validation.summary,
          retryCount: 0,
        });
        setGateProgress({
          total: validation.summary.totalInstances,
          processed: validation.summary.totalInstances,
          resolved: validation.summary.verifiedCount,
          unresolved: validation.diagnosticQueue.length,
        });
      }

      const verifiedTnSet = new Set(
        validation.verifiedTrains.map((t) => String(t.train_number || "").trim()).filter(Boolean)
      );
      const nowMs = Date.now();
      updateUnresolvedQueue(
        unresolvedQueueRef.current,
        validation.diagnosticQueue,
        verifiedTnSet,
        nowMs
      );
      if (validation.detectedChanges.length > 0) {
        detectedChangesRef.current = [
          ...detectedChangesRef.current,
          ...validation.detectedChanges,
        ].slice(-100);
      }

      const applyPublishedSnapshot = (activeValidation, activeCatMap, activeCatMeta, extraDiag = {}) => {
        // Publish ALL eligible live trains (verified + provisional Others #FF7043)
        // so trackable trains never disappear while background verification runs.
        const finalList = activeValidation.publishableTrains || activeValidation.classifiedTrains;
        const activeTn = selectedTrainNumberRef.current;
        const activeDate = selectedTrainDateRef.current;
        let published = finalList;
        if (activeTn && activeDate) {
          const activeKey = `${activeTn}:${activeDate}`;
          const stillPresent = finalList.some(
            (item) =>
              String(item.train_number || "").trim() === activeTn &&
              String(item.journey_date || "").trim() === activeDate
          );
          if (!stillPresent) {
            const prevMatch = prevByInstanceId.get(activeKey);
            if (prevMatch && (prevMatch.enrichment_status === "RESOLVED" || prevMatch.is_provisional)) {
              published = [...finalList, { ...prevMatch, is_stale: true }];
            }
          }
        }

        const fetchedIso = new Date().toISOString();
        const queueSnapshot = Array.from(unresolvedQueueRef.current.values()).map((r) => ({ ...r }));
        const pendingCount =
          Number(activeValidation.summary.unresolvedCount || 0) +
          Number(activeValidation.summary.ambiguousCount || 0) +
          Number(activeValidation.summary.pendingVerificationCount || 0) +
          Number(activeValidation.summary.invalidNumberCount || 0);

        hasLiveDataRef.current = published.length > 0;
        setLiveTrains(published);
        setGateError(null);
        setGateProgress({
          total: activeValidation.summary.totalInstances,
          processed: activeValidation.summary.totalInstances,
          resolved: activeValidation.summary.verifiedCount,
          unresolved: pendingCount,
        });
        updateGateState(GATE_STATES.READY, {
          summary: activeValidation.summary,
          statusLabel: activeValidation.statusLabel,
          registryCount: Object.keys(activeCatMap).length,
          registryVersion: activeCatMeta.registryVersion || "unknown",
          backendOk: Boolean(activeCatMeta.backendOk),
          backendCount: Number(activeCatMeta.backendCount || 0),
          overlayCount: Number(activeCatMeta.overlayCount || 0),
          consistencyMismatchCount: Number(activeCatMeta.consistencyMismatchCount || 0),
          excludedNonStandardCount: activeValidation.excludedNonStandardRecords?.length || 0,
          excludedNonStandardRecords: activeValidation.excludedNonStandardRecords || [],
          inactiveExcludedCount: activeValidation.inactiveExcludedRecords?.length || 0,
          inactiveExcludedRecords: activeValidation.inactiveExcludedRecords || [],
          stationaryActiveCount: activeValidation.summary.stationaryActiveCount || 0,
          provisionalCount: activeValidation.provisionalTrains?.length || 0,
          provisionalIds: (activeValidation.provisionalTrains || []).map((p) => p.train_number),
          unresolvedCount: activeValidation.summary.unresolvedCount,
          unresolvedAll: activeValidation.unresolvedTrains.map((u) => ({
            train_number: u.train_number,
            instance_id: u.instance_id,
          })),
          unresolvedSample: activeValidation.unresolvedTrains.slice(0, 25).map((u) => ({
            train_number: u.train_number,
            instance_id: u.instance_id,
          })),
          ambiguousCount: activeValidation.summary.ambiguousCount,
          pendingVerificationCount: activeValidation.summary.pendingVerificationCount,
          updatedMetadataCount: activeValidation.summary.updatedMetadataCount,
          invalidNumbers: activeValidation.invalidNumbers,
          unresolvedQueueCount: queueSnapshot.length,
          detectedChangesCount: detectedChangesRef.current.length,
          lastVerificationSeq: lastVerificationSeqRef.current,
          lastSuccessfulRefreshAt: fetchedIso,
          errorMessage: null,
          lastRefreshBlocked: false,
          ...extraDiag,
        });
        setLokoMeta({
          status: published.length > 0 ? "LIVE" : "DATA_UNAVAILABLE",
          totalReturned: result.totalReturned,
          validCount: result.validCount,
          lastFetchAt: fetchedIso,
          errorMessage: null,
        });
      };

      // Resilient verified-publication model:
      // Publish verified trains IMMEDIATELY even when some records are unresolved,
      // invalid, ambiguous, or pending verification. Zero grey markers ever publish.
      if (validation.canPublishVerified) {
        applyPublishedSnapshot(validation, catMap, catMeta, { retryCount: 0 });

        // Controlled, backoff-gated non-blocking recheck for due unresolved/pending IDs.
        const dueNums = isRetry
          ? Array.from(
              new Set(
                [...validation.unresolvedTrains, ...validation.pendingVerificationRecords].map(
                  (u) => u.train_number
                )
              )
            )
          : getDueRecheckTrainNumbers(unresolvedQueueRef.current, nowMs);

        if (dueNums.length > 0) {
          markRecheckAttempted(unresolvedQueueRef.current, dueNums, nowMs);
          const obsList = [...validation.unresolvedTrains, ...validation.pendingVerificationRecords]
            .filter((u) => dueNums.includes(u.train_number))
            .map((u) => ({
              train_number: u.train_number,
              journey_date: u.journey_date,
              train_name: u.train_name,
              type_id: u.type_id,
              current_station: u.current_station,
              next_station: u.next_station,
              latitude: u.latitude,
              longitude: u.longitude,
              is_live: u.is_live,
              departed: u.departed,
              speed: u.speed,
              feed_timestamp: u.feed_timestamp,
              observation_timestamp: u.observation_timestamp,
            }));

          // Run asynchronously without blocking initial READY reveal
          Promise.resolve()
            .then(() =>
              classifyTrainsBatch(dueNums, {
                signal: controller.signal,
                observations: obsList,
                asOfDate: getTodayISTDate(),
              })
            )
            .then((batchRes) => {
              if (controller.signal.aborted || reqSeq !== liveTrainsSeqRef.current) return;
              if (
                batchRes?.ok &&
                batchRes.classifications &&
                Object.keys(batchRes.classifications).length > 0
              ) {
                const safeMerge = mergeVerifiedUpdatesSafely(
                  catMap,
                  batchRes.classifications,
                  verificationSeqByTrainRef.current
                );
                if (safeMerge.maxSeq > lastVerificationSeqRef.current) {
                  lastVerificationSeqRef.current = safeMerge.maxSeq;
                }
                if (safeMerge.appliedTrainNumbers.length === 0) return;
                const nextCatMap = safeMerge.map;
                const nextSourceByTrain = { ...sourceByTrain };
                for (const k of safeMerge.appliedTrainNumbers) {
                  nextSourceByTrain[k] = "BACKEND";
                }
                verifiedCategoryMapRef.current = nextCatMap;
                verifiedCategorySourceRef.current = nextSourceByTrain;
                const revalidated = classifyAndValidateLiveSnapshot(result.trains, nextCatMap, {
                  prevByInstanceId,
                  stableCache: stableTrainCacheRef.current,
                  sourceByTrain: nextSourceByTrain,
                  allowReclassify: true,
                });
                const nowResolved = new Set(
                  revalidated.verifiedTrains.map((t) => String(t.train_number || "").trim())
                );
                updateUnresolvedQueue(
                  unresolvedQueueRef.current,
                  revalidated.diagnosticQueue,
                  nowResolved,
                  Date.now()
                );
                if (revalidated.detectedChanges.length > 0) {
                  detectedChangesRef.current = [
                    ...detectedChangesRef.current,
                    ...revalidated.detectedChanges,
                  ].slice(-100);
                }
                if (revalidated.canPublishVerified) {
                  applyPublishedSnapshot(revalidated, nextCatMap, catMeta, {
                    retryCount: 1,
                  });
                }
              }
            })
            .catch(() => {
              // Non-blocking background recheck failure must never disrupt live map
            });
        }
        return;
      }

      // Only block READY when ZERO verified trains can be published for a non-empty feed
      // (e.g., missing/corrupt registry or total classification outage).
      const retryDelays = [350, 850];
      let retryAttempt = 0;
      while (!validation.canPublishVerified && retryAttempt < retryDelays.length) {
        await sleepWithAbort(retryDelays[retryAttempt], controller.signal);
        if (controller.signal.aborted || reqSeq !== liveTrainsSeqRef.current) return;
        retryAttempt += 1;

        const refreshedBundle = await getVerifiedCategoryMapWithMeta({
          signal: controller.signal,
          forceRefresh: true,
        });
        if (controller.signal.aborted || reqSeq !== liveTrainsSeqRef.current) return;
        catMap = refreshedBundle?.map || catMap;
        catMeta = refreshedBundle?.meta || catMeta;
        sourceByTrain = catMeta.sourceByTrain || sourceByTrain;
        verifiedCategoryMapRef.current = catMap;
        verifiedCategorySourceRef.current = sourceByTrain;
        verifiedCategoryStatusRef.current =
          Object.keys(catMap).length >= 16051 ? "READY" : "ERROR";

        validation = classifyAndValidateLiveSnapshot(result.trains, catMap, {
          prevByInstanceId,
          stableCache: stableTrainCacheRef.current,
          sourceByTrain,
          allowReclassify: isRetry,
        });
        if (validation.canPublishVerified) {
          applyPublishedSnapshot(validation, catMap, catMeta, { retryCount: retryAttempt });
          return;
        }
      }

      const unresolvedAll = validation.unresolvedTrains.map((u) => ({
        train_number: u.train_number,
        instance_id: u.instance_id,
      }));
      const unresolvedSample = unresolvedAll.slice(0, 25);
      const invalidNumbersAll = Array.isArray(validation.invalidNumbers)
        ? validation.invalidNumbers
        : [];
      const msg =
        validation.unresolvedTrains.length > 0
          ? `${validation.unresolvedTrains.length} active train${validation.unresolvedTrains.length === 1 ? "" : "s"} could not be verified in the classification registry.`
          : `Classification validation failed (${validation.duplicateIds.length} duplicate, ${validation.colorMismatches.length} color mismatch, ${validation.invalidNumbers.length} invalid).`;

      if (isInitialGate) {
        setGateProgress({
          total: validation.summary.totalInstances,
          processed: validation.summary.totalInstances,
          resolved: validation.summary.verifiedCount,
          unresolved: validation.diagnosticQueue.length,
        });
        setGateError({
          message: msg,
          unresolvedCount: validation.unresolvedTrains.length,
          unresolvedAll,
          unresolvedSample,
          invalidNumbers: invalidNumbersAll,
          duplicateCount: validation.duplicateIds.length,
          colorMismatchCount: validation.colorMismatches.length,
        });
        updateGateState(GATE_STATES.CLASSIFICATION_INCOMPLETE, {
          summary: validation.summary,
          errorMessage: msg,
          unresolvedCount: validation.unresolvedTrains.length,
          unresolvedAll,
          unresolvedSample,
          invalidNumbers: invalidNumbersAll,
          duplicateIds: validation.duplicateIds,
          colorMismatches: validation.colorMismatches,
          retryCount: retryAttempt,
        });
      } else if (typeof window !== "undefined") {
        window.__traintrackGateDiag = {
          ...(window.__traintrackGateDiag || {}),
          lastRefreshBlocked: true,
          lastRefreshUnresolvedCount: validation.unresolvedTrains.length,
          lastRefreshUnresolvedAll: unresolvedAll,
          lastRefreshUnresolvedSample: unresolvedSample,
          lastRefreshInvalidNumbers: invalidNumbersAll,
          invalidNumbers: invalidNumbersAll,
        };
      }
      setLokoMeta({
        status: result.trains.length > 0 ? "LIVE" : "DATA_UNAVAILABLE",
        totalReturned: result.totalReturned,
        validCount: result.validCount,
        lastFetchAt: new Date().toISOString(),
        errorMessage: msg,
      });
      return;
    } catch (err) {
      if (err?.name === "AbortError" || err?.code === "ERR_CANCELED") {
        return;
      }
      const errMsg = err?.message || "Unable to reach Loko Live Map";
      if (isInitialGate) {
        setGateError({
          message: errMsg,
          unresolvedCount: 0,
          unresolvedSample: [],
        });
        updateGateState(GATE_STATES.ERROR, { errorMessage: errMsg });
      } else {
        setLiveTrains((prev) => prev.map((item) => ({ ...item, is_stale: true })));
      }
      setLokoMeta((prev) => ({
        ...prev,
        status: "CONNECTION_ERROR",
        errorMessage: errMsg,
      }));
    } finally {
      if (liveTrainsAbortRef.current === controller) {
        liveTrainsInFlightRef.current = false;
      }
    }
  }, [updateGateState]);

  const journeyDateResolutionAbortRef = useRef(null);

  const atlasPanelProps = {
    layers: atlasLayers,
    onToggleLayer: (key) =>
      setAtlasLayers((prev) => ({ ...prev, [key]: !prev[key] })),
    open: atlasLayersOpen,
    onToggleOpen: () => setAtlasLayersOpen((o) => !o),
  };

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

    // Lightweight background delta sync: pulls newly verified classifications
    // from the backend verifier worker so provisional Others markers upgrade
    // automatically across multiple open clients without manual refresh.
    const updatesTimerId = setInterval(async () => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") {
        return;
      }
      if (gateStateRef.current !== GATE_STATES.READY) return;
      const res = await getClassificationUpdates(lastVerificationSeqRef.current);
      if (!res?.ok || !res.count) return;
      const safeMerge = mergeVerifiedUpdatesSafely(
        verifiedCategoryMapRef.current,
        res.updates,
        verificationSeqByTrainRef.current
      );
      if (res.current_seq > lastVerificationSeqRef.current) {
        lastVerificationSeqRef.current = res.current_seq;
      }
      if (safeMerge.appliedTrainNumbers.length === 0) return;
      verifiedCategoryMapRef.current = safeMerge.map;
      const upgradedSet = new Set(safeMerge.appliedTrainNumbers);
      setLiveTrains((prev) =>
        prev.map((item) => {
          const tn = String(item?.train_number || "").trim();
          if (!upgradedSet.has(tn)) return item;
          const upd = safeMerge.map[tn];
          if (!upd) return item;
          return {
            ...item,
            train_category: upd.category,
            display_category: upd.display_category || upd.category,
            service_type: upd.service_type || upd.category,
            train_color: upd.category_color,
            train_name: upd.train_name || item.train_name,
            classification_source: upd.classification_source || item.classification_source,
            enrichment_status: "RESOLVED",
            record_status: "VERIFIED",
            verification_status: upd.verification_status || "VERIFIED",
            is_provisional: false,
            provisional_reason: null,
          };
        })
      );
    }, 30_000);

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
      clearInterval(updatesTimerId);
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
    selectedTrainDateRef.current = String(selectedTrain?.journey_date || "").trim();
  }, [selectedTrain?.train_number, selectedTrain?.journey_date]);

  const syncTrainDateUrl = useCallback((trainNumber, journeyDate) => {
    if (typeof window === "undefined") return;
    const parsed = parseLocation(window.location);
    const params = new URLSearchParams(parsed.params || "");
    if (trainNumber && /^\d{4,6}$/.test(String(trainNumber).trim())) {
      params.set("train", String(trainNumber).trim());
      if (journeyDate && /^\d{4}-\d{2}-\d{2}$/.test(String(journeyDate).trim())) {
        params.set("date", String(journeyDate).trim());
      } else {
        params.delete("date");
      }
    } else {
      params.delete("train");
      params.delete("date");
    }
    const qs = params.toString();
    const nextUrl = `${window.location.pathname}${qs ? `?${qs}` : ""}`;
    if (`${window.location.pathname}${window.location.search}` !== nextUrl) {
      window.history.replaceState(window.history.state, "", nextUrl);
    }
  }, []);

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
    setIsTrainPanelOpen(false);
    setIsTrainPanelMinimized(false);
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
            train_type:
              verifiedCategoryMapRef.current?.[cleaned]?.category ||
              sched.category ||
              "",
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

  // Classification happens exclusively inside the atomic initialization/refresh gate.
  // Hover must never trigger API classification or mutate a train's category/color.
  const handleRequestTrainEnrichment = useCallback(() => {}, []);

  const handleClearLiveTracking = useCallback(() => {
    journeyDateResolutionAbortRef.current?.abort();
    journeyDateResolutionAbortRef.current = null;
    setLiveSelectionTarget(null);
    setJourneyDateUnavailable(false);
    setJourneyDateOverride(undefined);
    setIsTrainPanelOpen(false);
    setIsTrainPanelMinimized(false);
    syncTrainDateUrl(null, null);
    clearSelectedTrain();
  }, [clearSelectedTrain, syncTrainDateUrl]);

  useEffect(() => {
    if (!selectedTrain && !liveSelectionTarget) return;
    const activeTn = String(
      selectedTrain?.train_number || liveSelectionTarget?.trainNumber || ""
    ).trim();
    const verified = activeTn ? verifiedCategoryMapRef.current?.[activeTn] : null;
    const activeCls = resolveTrainClassification({
      verifiedEntry: verified,
      trainName: selectedTrain?.train_name || liveSelectionTarget?.trainName || "",
      explicitCategory: selectedTrain?.category || liveSelectionTarget?.category,
    });
    if (!isTrainVisibleForCategories(activeCls, new Set(selectedCategories))) {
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

  // Sync selected train position, progress, and route split ONLY in LIVE_MODE for exact matching journey instance
  useEffect(() => {
    if (
      appMode === TRACKING_MODES.HISTORICAL ||
      appMode === TRACKING_MODES.FUTURE ||
      !selectedTrain?.train_number ||
      selectedTrain?.data_mode === "HISTORICAL" ||
      selectedTrain?.data_mode === "FUTURE" ||
      !Array.isArray(liveTrains) ||
      liveTrains.length === 0
    ) {
      return;
    }
    const tn = String(selectedTrain.train_number).trim();
    const selDate = String(selectedTrain.journey_date || "").trim();
    if (!selDate) return;
    const matched = liveTrains.find((t) => {
      if (String(t.train_number || "").trim() !== tn) return false;
      const liveDate =
        String(t.journey_date || "").trim() ||
        resolveJourneyDate(t).resolvedJourneyDate ||
        "";
      return Boolean(liveDate) && liveDate === selDate;
    });
    if (matched) {
      syncSelectedFromLiveFeed(matched);
    }
  }, [appMode, liveTrains, selectedTrain?.train_number, selectedTrain?.journey_date, selectedTrain?.data_mode, syncSelectedFromLiveFeed]);

  // All live feed instances currently running for the active train number (e.g. concurrent multi-day runs)
  const concurrentLiveInstances = useMemo(() => {
    const activeTn = String(
      selectedTrain?.train_number || liveSelectionTarget?.trainNumber || ""
    ).trim();
    if (!activeTn || !Array.isArray(liveTrains)) return [];
    const byDate = new Map();
    for (const item of liveTrains) {
      if (String(item?.train_number || "").trim() !== activeTn) continue;
      const resolvedDate =
        String(item?.journey_date || "").trim() ||
        resolveJourneyDate(item).resolvedJourneyDate ||
        "";
      if (!resolvedDate) continue;
      const prev = byDate.get(resolvedDate);
      if (!prev || (!prev.is_live && item.is_live)) {
        byDate.set(resolvedDate, {
          journey_date: resolvedDate,
          day_offset: item.day_offset ?? null,
          is_live: Boolean(item.is_live),
          current_station: item.current_station || null,
          delay_minutes: item.delay_minutes ?? null,
          record: item,
        });
      }
    }
    return Array.from(byDate.values()).sort((a, b) =>
      b.journey_date.localeCompare(a.journey_date)
    );
  }, [liveTrains, selectedTrain?.train_number, liveSelectionTarget?.trainNumber]);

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
  const needsLiveClassificationGate =
    activePage === "Live Map" && FEATURE_FLAGS.LIVE_MAP_ENABLED;
  // Reveal map & infrastructure immediately when ready — never block unrelated map
  // features behind train classification (train-marker layers remain hidden until READY).
  const initialReadyToFade =
    initialMinElapsed && (!needsInitialMap || initialMapReady);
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
      setIsTrainPanelOpen(false);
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

  const findLiveInstanceForDate = useCallback(
    (trainNumber, targetDate) => {
      const tn = String(trainNumber || "").trim();
      const td = String(targetDate || "").trim();
      if (!tn || !td || !Array.isArray(liveTrains)) return null;
      return (
        liveTrains.find((t) => {
          if (String(t?.train_number || "").trim() !== tn) return false;
          const liveDate =
            String(t?.journey_date || "").trim() ||
            resolveJourneyDate(t).resolvedJourneyDate ||
            "";
          return liveDate === td;
        }) || null
      );
    },
    [liveTrains]
  );

  const handleSelectJourneyDate = useCallback(
    async (nextDateInput) => {
      const nextDate = String(nextDateInput || "").trim();
      const activeTn = String(
        selectedTrain?.train_number || liveSelectionTarget?.trainNumber || ""
      ).trim();
      if (!activeTn || !/^\d{4}-\d{2}-\d{2}$/.test(nextDate)) return null;

      setJourneyDateOverride(nextDate);
      setJourneyDateUnavailable(false);
      syncTrainDateUrl(activeTn, nextDate);

      const relation = classifyJourneyDateRelation(nextDate);
      const matchedLive =
        relation === "FUTURE" ? null : findLiveInstanceForDate(activeTn, nextDate);
      const targetMode =
        relation === "FUTURE"
          ? TRACKING_MODES.FUTURE
          : matchedLive
          ? TRACKING_MODES.LIVE
          : relation === "PAST"
          ? TRACKING_MODES.HISTORICAL
          : TRACKING_MODES.LIVE;

      const catMap = verifiedCategoryMapRef.current || {};
      const verified = catMap[activeTn] || null;
      const resolvedCat =
        verified?.category ||
        matchedLive?.train_category ||
        selectedTrain?.category ||
        liveSelectionTarget?.category ||
        "";

      setLiveSelectionTarget({
        trainNumber: activeTn,
        trainName: selectedTrain?.train_name || liveSelectionTarget?.trainName || "",
        category: resolvedCat,
        journeyDate: nextDate,
        loading: true,
        error: "",
      });

      const result = await executeTrainSearch(activeTn, nextDate, matchedLive, {
        mode: targetMode,
        manualDateSelection: true,
        selectionSource: matchedLive
          ? SELECTION_SOURCES.LIVE_MAP
          : SELECTION_SOURCES.MANUAL_SEARCH,
      });

      setLiveSelectionTarget((prev) =>
        result
          ? null
          : prev
          ? {
              ...prev,
              loading: false,
              error: "Unable to retrieve train information for the selected date.",
            }
          : null
      );
      return result;
    },
    [
      selectedTrain,
      liveSelectionTarget,
      findLiveInstanceForDate,
      executeTrainSearch,
      syncTrainDateUrl,
    ]
  );

  const handleSearch = async (trainNumber, optionsOrDate = {}) => {
    const tn = String(trainNumber || "").trim();
    if (!tn) return null;
    const explicitDateStr =
      typeof optionsOrDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(optionsOrDate)
        ? optionsOrDate
        : "";
    const options =
      typeof optionsOrDate === "object" && optionsOrDate !== null
        ? optionsOrDate
        : {};
    const selectionSource =
      options?.selectionSource || SELECTION_SOURCES.MANUAL_SEARCH;
    const requestedDate =
      options?.journeyDate && /^\d{4}-\d{2}-\d{2}$/.test(options.journeyDate)
        ? options.journeyDate
        : explicitDateStr || "";

    setIsTrainPanelOpen(true);
    setIsTrainPanelMinimized(false);
    setJourneyDateUnavailable(false);
    clearSelectedStation();
    clearRouteIntelligence();
    setPrefillTrainNumber(tn);

    const todayIST = getTodayISTDate() || getLocalDate();
    let matchedLive = null;
    let resolvedSearchDate = requestedDate || null;

    if (resolvedSearchDate) {
      const relation = classifyJourneyDateRelation(resolvedSearchDate);
      matchedLive =
        relation === "FUTURE"
          ? null
          : findLiveInstanceForDate(tn, resolvedSearchDate);
    } else {
      // Default to Today IST; if the train is currently running today or started overnight, prefer matching live instance
      const todayLive = findLiveInstanceForDate(tn, todayIST);
      const anyLive =
        todayLive ||
        liveTrains.find((t) => String(t.train_number || "").trim() === tn) ||
        null;
      matchedLive = anyLive;
      if (matchedLive) {
        resolvedSearchDate =
          String(matchedLive.journey_date || "").trim() ||
          resolveJourneyDate(matchedLive).resolvedJourneyDate ||
          todayIST;
      } else {
        resolvedSearchDate = todayIST;
      }
    }

    const searchRelation = classifyJourneyDateRelation(resolvedSearchDate);
    const searchMode =
      searchRelation === "FUTURE"
        ? TRACKING_MODES.FUTURE
        : matchedLive
        ? TRACKING_MODES.LIVE
        : searchRelation === "PAST"
        ? TRACKING_MODES.HISTORICAL
        : TRACKING_MODES.LIVE;

    setLiveSelectionTarget({
      trainNumber: tn,
      category: matchedLive?.train_category || "",
      journeyDate: resolvedSearchDate || "",
      loading: true,
      error: "",
    });

    if (!requestedDate && !matchedLive) {
      try {
        const op = await getActiveJourneyDate(tn);
        if (op?.data?.journey_date) {
          const opDate = String(op.data.journey_date).trim();
          const opLive = findLiveInstanceForDate(tn, opDate);
          if (opLive || opDate === todayIST) {
            resolvedSearchDate = opDate;
            matchedLive = opLive;
          }
        }
      } catch {
        // Fallback to today IST
      }
    }

    setJourneyDateOverride(resolvedSearchDate);
    syncTrainDateUrl(tn, resolvedSearchDate);

    const result = await executeTrainSearch(
      tn,
      resolvedSearchDate,
      matchedLive,
      {
        mode: matchedLive ? TRACKING_MODES.LIVE : searchMode,
        manualDateSelection: Boolean(requestedDate),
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

  // Do not auto-restore or reopen the Train Details panel after a full page reload.
  // URL query parameters (?train=...&date=...) must never automatically open the panel on mount.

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
      setIsTrainPanelOpen(true);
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
          category: resolvedCat || trainItem?.train_category || "",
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
      syncTrainDateUrl(tn, resolvedDate);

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
    [
      clearSelectedStation,
      clearRouteIntelligence,
      clearSelectedTrain,
      executeTrainSearch,
      syncTrainDateUrl,
    ]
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
              data-testid="initial-map-error"
              data-gate-state="MAP_ERROR"
              style={{
                marginTop: 18,
                padding: "12px 16px",
                borderRadius: 12,
                background: "rgba(18, 25, 42, 0.92)",
                border: "1px solid rgba(214, 83, 112, 0.55)",
                color: "#E2E8F0",
                maxWidth: 380,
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
            ((isTrainPanelOpen && (selectedTrain || liveSelectionTarget)) && !isTrainPanelMinimized)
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
              classificationReady={gateState === GATE_STATES.READY}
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

            {needsLiveClassificationGate && gateState !== GATE_STATES.READY && (
              gateState === GATE_STATES.CLASSIFICATION_INCOMPLETE || gateState === GATE_STATES.ERROR ? (
                <div
                  className="tt-classification-pill is-error"
                  role="alert"
                  data-testid="classification-gate-error"
                  data-gate-state={gateState}
                >
                  <div className="tt-classification-pill-title">
                    {gateState === GATE_STATES.CLASSIFICATION_INCOMPLETE
                      ? "Train Classification Incomplete"
                      : "Live Train Feed Unavailable"}
                  </div>
                  <div className="tt-classification-pill-body">
                    {gateError?.message || "Unable to verify active train classifications."}
                    {gateProgress.total > 0 ? (
                      <div className="tt-classification-pill-meta">
                        Resolved {gateProgress.resolved.toLocaleString()} / {gateProgress.total.toLocaleString()} trains
                      </div>
                    ) : null}
                    {gateError?.unresolvedSample?.length > 0 ? (
                      <div className="tt-classification-pill-meta">
                        Unresolved:{" "}
                        {gateError.unresolvedSample
                          .slice(0, 8)
                          .map((u) => u.train_number)
                          .join(", ")}
                        {gateError.unresolvedCount > 8
                          ? ` (+${gateError.unresolvedCount - 8} more)`
                          : ""}
                      </div>
                    ) : null}
                    {gateError?.invalidNumbers?.length > 0 ? (
                      <div
                        className="tt-classification-pill-meta"
                        data-testid="classification-gate-invalid-list"
                      >
                        Invalid ({gateError.invalidNumbers.length}):{" "}
                        {gateError.invalidNumbers
                          .map(
                            (inv) =>
                              `${String(inv.raw_train_number ?? inv.raw ?? "")} [${
                                inv.current_station || "—"
                              }→${inv.next_station || "—"}, type=${
                                inv.type_id ?? "—"
                              }]`
                          )
                          .join("; ")}
                      </div>
                    ) : null}
                  </div>
                  <div style={{ display: "flex", gap: 8, marginTop: 4, flexWrap: "wrap", justifyContent: "center" }}>
                    <button
                      type="button"
                      className="tt-classification-pill-retry"
                      data-testid="classification-gate-retry"
                      onClick={() => loadLiveMapTrains({ isRetry: true })}
                    >
                      Retry
                    </button>
                    {gateError?.invalidNumbers?.length > 0 ? (
                      <button
                        type="button"
                        className="tt-classification-pill-retry"
                        data-testid="classification-gate-copy-invalid"
                        onClick={() => {
                          const jsonText = JSON.stringify(
                            gateError.invalidNumbers,
                            null,
                            2
                          );
                          navigator.clipboard?.writeText?.(jsonText).catch(() => {});
                        }}
                      >
                        Copy Invalid Diagnostics ({gateError.invalidNumbers.length})
                      </button>
                    ) : null}
                    {gateError?.unresolvedAll?.length > 0 ? (
                      <button
                        type="button"
                        className="tt-classification-pill-retry"
                        data-testid="classification-gate-copy"
                        onClick={() => {
                          const text = gateError.unresolvedAll
                            .map((u) => u.train_number)
                            .join(", ");
                          navigator.clipboard?.writeText?.(text).catch(() => {});
                        }}
                      >
                        Copy IDs ({gateError.unresolvedAll.length})
                      </button>
                    ) : null}
                  </div>
                </div>
              ) : (
                <div
                  className="tt-classification-pill"
                  role="status"
                  aria-live="polite"
                  data-testid="classification-gate-status"
                  data-gate-state={gateState}
                >
                  <span className="tt-classification-pill-spinner" aria-hidden="true" />
                  <span className="tt-classification-pill-label">
                    {gateState === GATE_STATES.FETCHING_LIVE_FEED
                      ? "Fetching live trains…"
                      : gateState === GATE_STATES.LOADING_CLASSIFICATION_REGISTRY
                      ? gateProgress.total > 0
                        ? `Loading registry · ${gateProgress.total.toLocaleString()} trains`
                        : "Loading classification registry…"
                      : gateState === GATE_STATES.CLASSIFYING_TRAINS
                      ? gateProgress.total > 0
                        ? `Classifying trains · ${gateProgress.resolved.toLocaleString()} / ${gateProgress.total.toLocaleString()}`
                        : "Classifying trains…"
                      : gateState === GATE_STATES.VALIDATING_CLASSIFICATIONS
                      ? gateProgress.total > 0
                        ? `Validating · ${gateProgress.resolved.toLocaleString()} / ${gateProgress.total.toLocaleString()}`
                        : "Validating classifications…"
                      : "Preparing live trains…"}
                  </span>
                </div>
              )
            )}

            <a
              href="https://loko.devh.in"
              target="_blank"
              rel="noopener noreferrer"
              className={`tt-loko-watermark ${
                ((isTrainPanelOpen && (selectedTrain || liveSelectionTarget)) || selectedStation || routeIntelligence) &&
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
            isTrainPanelOpen &&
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
                selectedJourneyDate={
                  selectedTrain?.journey_date ||
                  liveSelectionTarget?.journeyDate ||
                  journeyDateOverride ||
                  getTodayISTDate()
                }
                concurrentLiveInstances={concurrentLiveInstances}
                onSelectJourneyDate={handleSelectJourneyDate}
                isMinimized={isTrainPanelMinimized}
                onMinimize={() => setIsTrainPanelMinimized(true)}
                onRestore={() => setIsTrainPanelMinimized(false)}
                onRefreshPosition={() =>
                  selectedTrain &&
                  selectedTrain.data_mode !== "FUTURE" &&
                  refreshNtesActuals(
                    selectedTrain.train_number,
                    selectedTrain.journey_date
                  )
                }
                onRetry={() =>
                  liveSelectionTarget?.trainNumber &&
                  executeTrainSearch(
                    liveSelectionTarget.trainNumber,
                    liveSelectionTarget.journeyDate || getTodayISTDate() || getLocalDate()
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
