import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ChevronDown,
  ChevronLeft,
  ChevronUp,
  Clock3,
  Info,
  MapPin,
  Minimize2,
  Navigation,
  PanelRightClose,
  RefreshCw,
  Route,
  TrainFront,
  X,
} from "lucide-react";

import {
  areActualTimingsChronologicallyValid,
  buildTimelineGroups,
  isAtomicActualPairComplete,
  isValidActualTimingBlock,
} from "../../utils/lokoNormalizer";
import { getTrainCategoryColor, resolveTrainCategory } from "../../utils/trainColors";
import { formatCompactDelay, getDelayDisplayMeta } from "../../utils/delayFormatter";

import {
  addCalendarDays,
  getTodayISTDate,
} from "../../utils/journeyDateResolver";
import {
  formatDate,
  formatTimestampIST,
  isValidCoordinatePair,
} from "../../utils/trainUtils";
import PositionConfidenceBadge from "../common/PositionConfidenceBadge";
import CircularTrainLoader from "../common/CircularTrainLoader";
import TrainStatusBadge from "../common/TrainStatusBadge";

function formatDistanceKm(val) {
  if (typeof val !== "number" || !Number.isFinite(val)) return null;
  const rounded = Math.round(val * 10) / 10;
  return Number.isInteger(rounded) ? `${rounded} km` : `${rounded.toFixed(1)} km`;
}

function formatStationTime(block) {
  if (!block) return "Unavailable";
  if (block.actual?.time) {
    const dateSuffix = block.actual.date ? ` (${block.actual.date})` : "";
    return `${block.actual.time}${block.actual.is_dynamic ? "*" : ""}${dateSuffix}`;
  }
  if (block.scheduled?.time) {
    const dateSuffix = block.scheduled.date ? ` (${block.scheduled.date})` : "";
    return `${block.scheduled.time}${dateSuffix}`;
  }
  return "Unavailable";
}

function formatCompactTime(block, journeyShortDate) {
  if (!block?.time) return null;
  const disp = block.display_date || null;
  if (disp && journeyShortDate && disp !== journeyShortDate) {
    return `${block.time} (${disp})`;
  }
  return block.time;
}

function getJourneyShortDate(journeyDate) {
  if (!journeyDate || !/^\d{4}-\d{2}-\d{2}$/.test(journeyDate)) return null;
  const months = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const m = Number(journeyDate.slice(5, 7));
  const d = Number(journeyDate.slice(8, 10));
  return months[m] ? `${d}-${months[m]}` : null;
}

function getActualTimingHeaderLabel(stations, ntesActualStatus) {
  const hasComplete = (stations || []).some((st, idx, arr) =>
    isAtomicActualPairComplete(st, {
      isOrigin: Boolean(st?.is_origin) || idx === 0,
      isDest: Boolean(st?.is_destination) || idx === arr.length - 1,
    })
  );
  if (ntesActualStatus === "LOADING") {
    return "Updating actual timings…";
  }
  return hasComplete ? "Schedule & recorded timings" : "Scheduled timings";
}

function formatDelayInfo(block) {
  if (!block) return null;
  const meta = getDelayDisplayMeta(block.delay_minutes);
  if (meta) return meta;
  const raw = (block.delay || "").trim();
  if (!raw) return null;
  if (raw.toLowerCase() === "on time") {
    return { text: "On time", tone: "on-time" };
  }
  return { text: raw, tone: "delayed" };
}

export default function TrainDetailsPanel({
  train,
  position,
  journeyProgress = null,
  positionLoading,
  lifecycleLoading = false,
  ntesActualStatus = "IDLE",
  refreshState = null,
  segmentStates = {},
  onLoadSegmentPassThroughs = null,
  loadingTarget = null,
  searchError = "",
  selectedJourneyDate = "",
  concurrentLiveInstances = [],
  onSelectJourneyDate = null,
  isMinimized = false,
  onMinimize,
  onRestore,
  onRefreshPosition,
  onRetry,
  onInspectRoute,
  onClose,
}) {
  const [guideOpen, setGuideOpen] = useState(false);
  const [expandedGroups, setExpandedGroups] = useState({});
  const [isClosing, setIsClosing] = useState(false);
  const [isPhoneViewport, setIsPhoneViewport] = useState(() => {
    if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
      return window.matchMedia("(max-width: 640px)").matches;
    }
    return false;
  });
  const drawerBodyRef = useRef(null);
  const savedScrollTopRef = useRef(0);
  const closeTimerRef = useRef(null);
  const autoScrolledKeyRef = useRef(null);
  const userInteractedRef = useRef(false);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return undefined;
    }
    const mq = window.matchMedia("(max-width: 640px)");
    const sync = () => setIsPhoneViewport(mq.matches);
    sync();
    if (typeof mq.addEventListener === "function") {
      mq.addEventListener("change", sync);
      return () => mq.removeEventListener("change", sync);
    }
    mq.addListener?.(sync);
    return () => mq.removeListener?.(sync);
  }, []);

  const hasPanelContent = Boolean(train || loadingTarget);
  useEffect(() => {
    if (typeof document === "undefined") return undefined;
    const shouldLock = isPhoneViewport && hasPanelContent && !isMinimized && !isClosing;
    document.body.classList.toggle("tt-mobile-panel-open", shouldLock);
    return () => {
      document.body.classList.remove("tt-mobile-panel-open");
    };
  }, [isPhoneViewport, hasPanelContent, isMinimized, isClosing]);

  useEffect(() => {
    setExpandedGroups({});
    setIsClosing(false);
    savedScrollTopRef.current = 0;
    autoScrolledKeyRef.current = null;
    userInteractedRef.current = false;
  }, [train?.train_number, train?.journey_date]);

  useEffect(() => {
    setIsClosing(false);
  }, [loadingTarget?.trainNumber]);

  useEffect(() => {
    return () => {
      if (closeTimerRef.current) {
        window.clearTimeout(closeTimerRef.current);
      }
    };
  }, []);

  const handleCloseClick = () => {
    if (isClosing) return;
    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
    if (reduced) {
      onClose?.();
      return;
    }
    setIsClosing(true);
    if (closeTimerRef.current) window.clearTimeout(closeTimerRef.current);
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      onClose?.();
    }, 280);
  };

  useEffect(() => {
    if (!isMinimized && drawerBodyRef.current && savedScrollTopRef.current > 0) {
      drawerBodyRef.current.scrollTop = savedScrollTopRef.current;
    }
  }, [isMinimized]);

  const handleMinimizeClick = () => {
    if (drawerBodyRef.current) {
      savedScrollTopRef.current = drawerBodyRef.current.scrollTop;
    }
    onMinimize?.();
  };

  const {
    items: timelineGroups,
    hasPassThroughStations,
  } = useMemo(() => {
    const list = train?.stations || [];
    const currentCode =
      position?.last_departed_station?.station_code ||
      train?.current_position?.station_code;
    const currentName =
      position?.last_departed_station?.station_name ||
      train?.current_position?.station_name;
    const nextCode =
      position?.upcoming_station?.station_code ||
      train?.upcoming_station?.station_code;
    return buildTimelineGroups(list, {
      currentCode,
      currentName,
      nextCode,
      currentDistanceKm: train?.current_distance_km,
      allowLazySegments:
        Boolean(onLoadSegmentPassThroughs) &&
        train?.catalogue_has_passthroughs !== true,
      resolvedDepartedIdx:
        typeof journeyProgress?.currentStationIdx === "number" &&
        journeyProgress.currentStationIdx >= 0
          ? journeyProgress.currentStationIdx
          : null,
    });
  }, [train, position, journeyProgress?.currentStationIdx, onLoadSegmentPassThroughs]);

  // Determine the single best data-driven timeline target index for one-shot auto-scroll
  const timelineAutoScrollInfo = useMemo(() => {
    const list = train?.stations || [];
    if (!train || list.length === 0) {
      return { key: null, targetIdx: -1, hasPosition: false };
    }
    const key = `${train.train_number || ""}:${train.journey_date || ""}`;
    const progIdx =
      typeof journeyProgress?.currentStationIdx === "number" &&
      journeyProgress.currentStationIdx >= 0
        ? journeyProgress.currentStationIdx
        : -1;
    if (progIdx >= 0) {
      return { key, targetIdx: progIdx, hasPosition: true };
    }
    const curCode = String(
      position?.last_departed_station?.station_code ||
        train?.current_position?.station_code ||
        ""
    )
      .trim()
      .toUpperCase();
    if (curCode) {
      const codeIdx = list.findIndex(
        (s) => String(s?.station_code || "").trim().toUpperCase() === curCode
      );
      if (codeIdx >= 0) {
        return { key, targetIdx: codeIdx, hasPosition: true };
      }
    }
    // Fallback: latest station with a recorded actual arrival/departure event (never invent a position)
    for (let i = list.length - 1; i >= 0; i -= 1) {
      const s = list[i];
      if (s?.arrival?.actual?.time || s?.departure?.actual?.time) {
        return { key, targetIdx: i, hasPosition: true };
      }
    }
    return { key, targetIdx: -1, hasPosition: false };
  }, [train, position, journeyProgress?.currentStationIdx]);

  // One-shot smooth scroll inside the details drawer to the current live/latest journey event
  useEffect(() => {
    if (isMinimized || !timelineAutoScrollInfo.hasPosition || !timelineAutoScrollInfo.key) {
      return undefined;
    }
    if (autoScrolledKeyRef.current === timelineAutoScrollInfo.key) {
      return undefined;
    }
    if (userInteractedRef.current) {
      autoScrolledKeyRef.current = timelineAutoScrollInfo.key;
      return undefined;
    }
    const container = drawerBodyRef.current;
    if (!container) return undefined;

    let innerRaf = null;
    const outerRaf = requestAnimationFrame(() => {
      innerRaf = requestAnimationFrame(() => {
        if (userInteractedRef.current || !drawerBodyRef.current) return;
        const targetEl = drawerBodyRef.current.querySelector('[data-timeline-focus="true"]');
        if (!targetEl) return;

        autoScrolledKeyRef.current = timelineAutoScrollInfo.key;
        const bodyRect = drawerBodyRef.current.getBoundingClientRect();
        const targetRect = targetEl.getBoundingClientRect();
        const offset = Math.max(48, drawerBodyRef.current.clientHeight * 0.28);
        const desiredTop =
          drawerBodyRef.current.scrollTop + (targetRect.top - bodyRect.top) - offset;
        const maxTop = Math.max(
          0,
          drawerBodyRef.current.scrollHeight - drawerBodyRef.current.clientHeight
        );
        const clampedTop = Math.max(0, Math.min(desiredTop, maxTop));
        const reduced =
          typeof window !== "undefined" &&
          window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;

        drawerBodyRef.current.scrollTo({
          top: clampedTop,
          behavior: reduced ? "auto" : "smooth",
        });
      });
    });

    return () => {
      cancelAnimationFrame(outerRaf);
      if (innerRaf !== null) cancelAnimationFrame(innerRaf);
    };
  }, [isMinimized, timelineAutoScrollInfo, timelineGroups.length]);

  const todayIST = getTodayISTDate();
  const yesterdayIST = addCalendarDays(todayIST, -1);
  const tomorrowIST = addCalendarDays(todayIST, 1);
  const effectiveSelectedDate =
    selectedJourneyDate || train?.journey_date || loadingTarget?.journeyDate || todayIST;
  const dateSelectorDisabled = Boolean(loadingTarget?.loading);

  const renderJourneyDateSelector = () => {
    if (!onSelectJourneyDate) return null;
    const quickOptions = [
      { label: "Yesterday", value: yesterdayIST },
      { label: "Today", value: todayIST },
      { label: "Tomorrow", value: tomorrowIST },
    ];
    const liveDateSet = new Set(
      (concurrentLiveInstances || []).map((i) => i.journey_date)
    );
    return (
      <div
        className="tt-journey-date-bar"
        data-testid="journey-date-selector"
        role="group"
        aria-label="Originating service date"
      >
        <div className="tt-journey-date-head">
          <span className="tt-journey-date-label">Originating Date</span>
          <strong className="tt-journey-date-current" data-testid="selected-origin-date">
            {formatDate(effectiveSelectedDate)}
          </strong>
        </div>
        <div className="tt-journey-date-controls">
          <div className="tt-journey-date-quick">
            {quickOptions.map((opt) => {
              const isActive = effectiveSelectedDate === opt.value;
              const isLiveOnOpt = liveDateSet.has(opt.value);
              return (
                <button
                  key={opt.label}
                  type="button"
                  disabled={dateSelectorDisabled}
                  className={`tt-date-quick-btn${isActive ? " is-active" : ""}${
                    isLiveOnOpt ? " is-live-date" : ""
                  }`}
                  data-testid={`date-quick-${opt.label.toLowerCase()}`}
                  data-date-value={opt.value}
                  aria-pressed={isActive}
                  onClick={() => onSelectJourneyDate(opt.value)}
                >
                  <span>{opt.label}</span>
                  {isLiveOnOpt ? (
                    <span className="tt-date-live-dot" aria-label="Live instance" />
                  ) : null}
                </button>
              );
            })}
          </div>
          <label className="tt-date-calendar-wrap" title="Choose custom originating date">
            <input
              type="date"
              className="tt-date-calendar-input"
              data-testid="date-custom-input"
              aria-label="Custom originating service date"
              value={effectiveSelectedDate}
              disabled={dateSelectorDisabled}
              onChange={(e) => {
                const v = e.target.value;
                if (v && /^\d{4}-\d{2}-\d{2}$/.test(v)) {
                  onSelectJourneyDate(v);
                }
              }}
            />
          </label>
        </div>
        {concurrentLiveInstances && concurrentLiveInstances.length > 1 && (
          <div className="tt-concurrent-runs" data-testid="concurrent-live-instances">
            <span className="tt-concurrent-label">Active runs:</span>
            {concurrentLiveInstances.map((inst) => {
              const isActive = effectiveSelectedDate === inst.journey_date;
              const offsetLabel =
                inst.day_offset === 0
                  ? "Today"
                  : inst.day_offset === 1
                  ? "Yesterday"
                  : inst.day_offset != null
                  ? `D-${inst.day_offset}`
                  : formatDate(inst.journey_date);
              return (
                <button
                  key={inst.journey_date}
                  type="button"
                  disabled={dateSelectorDisabled}
                  className={`tt-concurrent-chip${isActive ? " is-active" : ""}`}
                  data-testid={`concurrent-run-${inst.journey_date}`}
                  onClick={() => onSelectJourneyDate(inst.journey_date)}
                >
                  <span className="tt-date-live-dot" aria-hidden="true" />
                  <span>
                    {offsetLabel} ({formatDate(inst.journey_date)})
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    );
  };

  if (!train && !loadingTarget) return null;

  if (!train && loadingTarget) {
    const isLoading = Boolean(loadingTarget.loading);
    const errorMsg = loadingTarget.error || searchError;
    const activeLabel = loadingTarget.trainNumber || "Train";
    const resolvedCat = resolveTrainCategory({
      trainName: loadingTarget.trainName,
      explicitCategory: loadingTarget.category,
    });
    const catColor = getTrainCategoryColor(resolvedCat);
    const catStyle = {
      "--tt-selected-cat-color": catColor.color,
      "--tt-selected-cat-glow": catColor.glow,
    };
    return (
      <>
        <aside
          className={`tt-details-drawer tt-details-drawer-anim ${
            isMinimized ? "is-minimized" : "is-open"
          }`}
          style={catStyle}
          aria-label="Train details"
          aria-hidden={isMinimized}
        >
          <div className="tt-drawer-header">
            <div className="tt-drawer-title-group">
              <div>
                <div className="tt-eyebrow">TRAIN DETAILS</div>
                <div className="tt-drawer-title">
                  <TrainFront size={22} className="tt-train-identity-icon" aria-hidden="true" />
                  <div className="tt-drawer-identity-text">
                    <h2 className="tt-drawer-train-name">
                      {loadingTarget.trainName || `Train ${loadingTarget.trainNumber}`}
                    </h2>
                    <span className="tt-drawer-train-num">
                      {loadingTarget.trainNumber}
                      {loadingTarget.category ? ` · ${loadingTarget.category}` : ""}
                    </span>
                  </div>
                </div>
              </div>
            </div>

            <div className="tt-drawer-actions">
              {onMinimize && (
                <button
                  type="button"
                  className="tt-icon-btn tt-minimize-btn"
                  onClick={handleMinimizeClick}
                  title="Minimize to map"
                  aria-label="Minimize train details panel to map"
                >
                  {isPhoneViewport ? (
                    <Minimize2 size={16} aria-hidden="true" />
                  ) : (
                    <PanelRightClose size={15} aria-hidden="true" />
                  )}
                </button>
              )}
              <button
                type="button"
                className="tt-icon-btn"
                onClick={onClose}
                title="Close details"
                aria-label="Close details"
              >
                <X size={16} />
              </button>
            </div>
          </div>

          <div
        className="tt-drawer-body"
        ref={drawerBodyRef}
        onWheel={() => {
          if (timelineAutoScrollInfo.hasPosition) userInteractedRef.current = true;
        }}
        onTouchMove={() => {
          if (timelineAutoScrollInfo.hasPosition) userInteractedRef.current = true;
        }}
        onPointerDown={() => {
          if (timelineAutoScrollInfo.hasPosition) userInteractedRef.current = true;
        }}
      >
            {renderJourneyDateSelector()}
            {isLoading ? (
              <div className="tt-drawer-loader-stage" data-testid="train-details-initial-loader">
                <CircularTrainLoader
                  size={56}
                  iconSize={22}
                  ariaLabel="Loading train details"
                />
              </div>
            ) : errorMsg ? (
              <section className="tt-panel-section">
                <div className="tt-stale-alert" role="alert">
                  <AlertTriangle size={15} />
                  <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                    <span>{errorMsg}</span>
                    {onRetry && loadingTarget.journeyDate ? (
                      <button
                        type="button"
                        className="tt-btn tt-btn-sm"
                        onClick={onRetry}
                        style={{ alignSelf: "flex-start" }}
                      >
                        Retry
                      </button>
                    ) : null}
                  </div>
                </div>
              </section>
            ) : null}
          </div>
        </aside>
        {onRestore && (
          <button
            type="button"
            className={`tt-drawer-minimized-pill ${
              isMinimized ? "is-visible" : ""
            }`}
            style={catStyle}
            onClick={onRestore}
            title={`Restore train ${activeLabel} details`}
            aria-label={`Restore train ${activeLabel} details panel`}
            aria-hidden={!isMinimized}
            tabIndex={isMinimized ? 0 : -1}
          >
            <ChevronLeft size={14} className="tt-minimized-chevron" aria-hidden="true" />
            <TrainFront size={15} className="tt-accent-text" aria-hidden="true" />
            <span className="tt-minimized-number">{activeLabel}</span>
            <span className="tt-minimized-dot" aria-hidden="true" />
          </button>
        )}
      </>
    );
  }

  const stations = train.stations || [];
  const isFutureMode = train.data_mode === "FUTURE";
  const isHistoricalMode = train.data_mode === "HISTORICAL";
  const isOvernightActiveRun =
    train.data_mode === "LIVE" &&
    Boolean(train.journey_date) &&
    train.journey_date < todayIST;
  const journeyShortDate = getJourneyShortDate(train.journey_date);
  const sourceStatusLabel = isFutureMode
    ? "Scheduled timetable"
    : getActualTimingHeaderLabel(stations, ntesActualStatus);
  const originStation = stations[0] || null;
  const destinationStation =
    stations.length > 0 ? stations[stations.length - 1] : null;

  const totalDist =
    typeof journeyProgress?.totalDistanceKm === "number"
      ? journeyProgress.totalDistanceKm
      : train.total_distance_km;
  const coveredDist =
    !isFutureMode && typeof journeyProgress?.coveredDistanceKm === "number"
      ? journeyProgress.coveredDistanceKm
      : !isFutureMode
      ? train.current_distance_km
      : null;
  const remainingDist =
    !isFutureMode && typeof journeyProgress?.remainingDistanceKm === "number"
      ? journeyProgress.remainingDistanceKm
      : !isFutureMode && typeof totalDist === "number" && typeof coveredDist === "number"
      ? Math.max(0, totalDist - coveredDist)
      : null;

  const lifecycle = train?.lifecycle || null;
  const lifecycleState = lifecycle?.lifecycle_state || null;
  const operationalStatus = String(
    lifecycle?.operational_status ||
      (isFutureMode ? "YET_TO_START" : "") ||
      train.journey_status ||
      ""
  )
    .trim()
    .toUpperCase();
  const isCancelledLifecycle =
    !isFutureMode &&
    (operationalStatus === "CANCELLED" || lifecycleState === "CANCELLED");
  const isNotOperatedLifecycle =
    !isFutureMode &&
    (operationalStatus === "NOT_OPERATED" || lifecycleState === "NOT_OPERATED");
  const isDelayedLifecycle =
    !isFutureMode && operationalStatus === "DELAYED";
  const isStatusUnavailableLifecycle =
    !isFutureMode && operationalStatus === "STATUS_UNAVAILABLE";
  const isScheduledUnconfirmedLifecycle =
    !isFutureMode && operationalStatus === "SCHEDULED";
  const isRunningLifecycle =
    !isFutureMode &&
    !isHistoricalMode &&
    !isCancelledLifecycle &&
    !isNotOperatedLifecycle &&
    (operationalStatus === "RUNNING" || lifecycleState === "RUNNING");
  const isCompletedLifecycle =
    !isFutureMode &&
    (operationalStatus === "COMPLETED" ||
      lifecycleState === "RECENTLY_COMPLETED" ||
      (isHistoricalMode && train.historical_status === "COMPLETED"));
  const isUpcomingLifecycle =
    isFutureMode ||
    (!isHistoricalMode &&
      !isCancelledLifecycle &&
      !isNotOperatedLifecycle &&
      !isRunningLifecycle &&
      (operationalStatus === "YET_TO_START" ||
        lifecycleState === "UPCOMING" ||
        (lifecycleState === "COMPLETED_EXPIRED" && lifecycle?.next_service_known)));

  const progressPct =
    isFutureMode || isCancelledLifecycle || isNotOperatedLifecycle
      ? 0
      : isCompletedLifecycle
      ? 100
      : isUpcomingLifecycle
      ? 0
      : isRunningLifecycle && typeof journeyProgress?.progressPercentage === "number"
      ? journeyProgress.progressPercentage
      : isRunningLifecycle && typeof train.progress_percentage === "number"
      ? train.progress_percentage
      : null;

  const currentCode =
    position?.last_departed_station?.station_code ||
    train.current_position?.station_code;
  const upcomingCode =
    position?.upcoming_station?.station_code ||
    train.upcoming_station?.station_code;

  const upcomingStationObj = stations.find(
    (s) => s.station_code && s.station_code === upcomingCode
  );
  const currentDelay =
    upcomingStationObj?.arrival?.delay ||
    upcomingStationObj?.departure?.delay ||
    originStation?.departure?.delay ||
    null;

  const hasCoords =
    position &&
    isValidCoordinatePair(position.latitude, position.longitude);

  const resolvedCategory = resolveTrainCategory({
    trainName: train.train_name,
    explicitCategory: train.category,
  });
  const catColor = getTrainCategoryColor(resolvedCategory);
  const catStyle = {
    "--tt-selected-cat-color": catColor.color,
    "--tt-selected-cat-glow": catColor.glow,
  };

  const isRefreshing =
    refreshState?.status === "REFRESHING" || ntesActualStatus === "LOADING";
  const refreshTone =
    refreshState?.status === "UPDATED"
      ? "is-updated"
      : refreshState?.status === "UNCHANGED"
      ? "is-unchanged"
      : refreshState?.status === "TIMEOUT" || refreshState?.status === "ERROR"
      ? "is-error"
      : "";
  const refreshFeedbackText =
    refreshState?.status && refreshState.status !== "IDLE"
      ? refreshState.message
      : "";

  return (
    <>
      <aside
        className={`tt-details-drawer tt-details-drawer-anim ${
          isClosing
            ? "is-closing"
            : isMinimized
            ? "is-minimized"
            : "is-open"
        }`}
        style={catStyle}
        data-panel-mode={isPhoneViewport ? "mobile-overlay" : "desktop-drawer"}
        aria-label="Train details"
        aria-hidden={isMinimized}
      >
        <div className="tt-drawer-header">
          <div className="tt-drawer-title-group">
            <div>
              <div className="tt-eyebrow">TRAIN DETAILS</div>
              <div className="tt-drawer-title">
                <TrainFront size={22} className="tt-train-identity-icon" aria-hidden="true" />
                <div className="tt-drawer-identity-text">
                  <h2 className="tt-drawer-train-name">
                    {train.train_name || `Train ${train.train_number}`}
                  </h2>
                  <span className="tt-drawer-train-num">
                    {train.train_number}
                  </span>
                </div>
              </div>
              <div className="tt-header-source-status" data-testid="ntes-header-status">
                {sourceStatusLabel}
              </div>
              {refreshFeedbackText ? (
                <div
                  className={`tt-refresh-feedback ${refreshTone}`}
                  data-testid="refresh-status-feedback"
                  data-refresh-status={refreshState?.status || "IDLE"}
                  role="status"
                  aria-live="polite"
                >
                  {refreshFeedbackText}
                </div>
              ) : null}
            </div>
          </div>

          <div className="tt-drawer-actions">
            {onMinimize && (
              <button
                type="button"
                className="tt-icon-btn tt-minimize-btn"
                onClick={handleMinimizeClick}
                title="Minimize to map"
                aria-label="Minimize train details panel to map"
              >
                {isPhoneViewport ? (
                  <Minimize2 size={16} aria-hidden="true" />
                ) : (
                  <PanelRightClose size={15} aria-hidden="true" />
                )}
              </button>
            )}
            <button
              type="button"
              className={`tt-icon-btn${isRefreshing ? " is-syncing" : ""}`}
              onClick={onRefreshPosition}
              disabled={isRefreshing || positionLoading}
              title={
                isRefreshing
                  ? "Checking latest train timings"
                  : "Refresh actual train timings"
              }
              aria-label={
                isRefreshing
                  ? "Checking latest train timings"
                  : "Refresh actual train timings"
              }
              aria-busy={isRefreshing}
            >
              {isRefreshing ? (
                <CircularTrainLoader
                  size={20}
                  iconSize={10}
                  className="tt-ntes-railway-loader"
                  ariaLabel="Checking latest train timings"
                />
              ) : (
                <RefreshCw size={15} className={positionLoading ? "spin" : ""} />
              )}
            </button>
            <button
              type="button"
              className="tt-icon-btn"
              onClick={handleCloseClick}
              title="Close details"
              aria-label="Close details"
            >
              <X size={16} />
            </button>
          </div>
        </div>

        <div
        className="tt-drawer-body"
        ref={drawerBodyRef}
        onWheel={() => {
          if (timelineAutoScrollInfo.hasPosition) userInteractedRef.current = true;
        }}
        onTouchMove={() => {
          if (timelineAutoScrollInfo.hasPosition) userInteractedRef.current = true;
        }}
        onPointerDown={() => {
          if (timelineAutoScrollInfo.hasPosition) userInteractedRef.current = true;
        }}
      >
        {loadingTarget?.loading ? (
          <div
            className="tt-loading-banner"
            role="status"
            aria-live="polite"
            style={{
              display: "flex",
              alignItems: "center",
              gap: "10px",
              padding: "10px 12px",
              borderRadius: "10px",
              border: "1px solid rgba(101, 185, 244, 0.25)",
              background: "rgba(101, 185, 244, 0.08)",
              color: "#e2e8f0",
              fontSize: "12.5px",
            }}
          >
            <RefreshCw size={15} className="spin tt-accent-text" />
            <span>
              Loading train <strong>{loadingTarget.trainNumber}</strong>...
            </span>
          </div>
        ) : null}
        {/* A + B. Compact Journey Overview Dashboard */}
        <section className="tt-journey-overview" aria-label="Journey overview">
          <div className="tt-jo-top-row">
            <div className="tt-jo-badges">
              <span className="tt-jo-date" data-testid="jo-origin-date">
                {formatDate(train.journey_date || lifecycle?.service_date)}
                {isOvernightActiveRun ? " · Overnight" : ""}
              </span>
              <TrainStatusBadge
                status={
                  isFutureMode
                    ? train.scheduled_on_date === false
                      ? "NOT SCHEDULED"
                      : "YET TO START"
                    : isHistoricalMode
                    ? train.historical_status === "COMPLETED"
                      ? "COMPLETED"
                      : train.historical_status === "NOT_SCHEDULED"
                      ? "NOT SCHEDULED"
                      : train.historical_status === "CANCELLED"
                      ? "CANCELLED"
                      : "HISTORICAL"
                    : lifecycle?.operational_status ||
                      lifecycle?.passenger_status ||
                      lifecycle?.display_status ||
                      train.journey_status
                }
              />
              <span className="tt-badge tt-badge-outline">
                {resolvedCategory}
              </span>
            </div>
            <a
              href="https://loko.devh.in"
              target="_blank"
              rel="noopener noreferrer"
              className="tt-loko-attribution tt-loko-attribution-panel"
            >
              Train data by Loko
            </a>
          </div>

          {renderJourneyDateSelector()}

          <div className="tt-jo-route-strip">
            <span className="tt-jo-endpoint">
              {originStation
                ? `${originStation.station_name} (${originStation.station_code || "—"})`
                : train.route?.split("→")?.[0]?.trim() || "Origin unavailable"}
            </span>
            <span className="tt-jo-arrow" aria-hidden="true">→</span>
            <span className="tt-jo-endpoint">
              {destinationStation
                ? `${destinationStation.station_name} (${destinationStation.station_code || "—"})`
                : train.route?.split("→")?.[1]?.trim() || "Destination unavailable"}
            </span>
          </div>

          {((typeof totalDist === "number" && totalDist > 0) ||
            (isRunningLifecycle && typeof coveredDist === "number")) && (
            <div className="tt-jo-metrics" data-testid="journey-summary-metrics">
              {typeof totalDist === "number" && totalDist > 0 && (
                <div className="tt-jo-metric">
                  <span>Total Distance</span>
                  <strong>{formatDistanceKm(totalDist)}</strong>
                </div>
              )}
              {isCompletedLifecycle && typeof totalDist === "number" && totalDist > 0 && (
                <div className="tt-jo-metric">
                  <span>Covered</span>
                  <strong className="is-mint">{formatDistanceKm(totalDist)}</strong>
                </div>
              )}
              {isRunningLifecycle && typeof coveredDist === "number" && (
                <div className="tt-jo-metric">
                  <span>Covered</span>
                  <strong className="is-mint">{formatDistanceKm(coveredDist)}</strong>
                </div>
              )}
              {isRunningLifecycle && remainingDist !== null && (
                <div className="tt-jo-metric">
                  <span>Remaining</span>
                  <strong className="is-amber">{formatDistanceKm(remainingDist)}</strong>
                </div>
              )}
            </div>
          )}

          {isFutureMode && (
            <div
              className="tt-historical-banner tt-future-banner"
              data-testid="future-journey-banner"
              role="status"
            >
              <span className="tt-historical-pill">FUTURE JOURNEY</span>
              <strong>
                {train.scheduled_on_date === false
                  ? `Not scheduled to run on ${formatDate(train.journey_date)} (reference timetable shown)`
                  : `Yet to start · Scheduled for ${formatDate(train.journey_date)}`}
              </strong>
            </div>
          )}

          {isHistoricalMode && (
            <div
              className={`tt-historical-banner is-${(
                train.historical_status || "UNAVAILABLE"
              ).toLowerCase()}`}
              data-testid="historical-journey-banner"
              role="status"
            >
              <span className="tt-historical-pill">HISTORICAL JOURNEY</span>
              <strong>
                {train.historical_status === "CANCELLED"
                  ? `CANCELLED ON ${formatDate(train.journey_date).toUpperCase()}`
                  : train.historical_status_label || "Historical journey status unavailable"}
              </strong>
            </div>
          )}

          {lifecycle && !isHistoricalMode && !isFutureMode && (
            <div
              className="tt-lifecycle-summary"
              data-testid="train-lifecycle-banner"
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "4px",
                padding: "8px 10px",
                borderRadius: "8px",
                marginBottom: "8px",
                  border:
                  isCancelledLifecycle
                    ? "1px solid rgba(248, 113, 113, 0.45)"
                    : isDelayedLifecycle
                    ? "1px solid rgba(251, 191, 36, 0.45)"
                    : lifecycleState === "RECENTLY_COMPLETED"
                    ? "1px solid rgba(85, 223, 165, 0.45)"
                    : isRunningLifecycle
                    ? "1px solid rgba(102, 191, 255, 0.45)"
                    : "1px solid rgba(148, 163, 184, 0.30)",
                background:
                  isCancelledLifecycle
                    ? "rgba(239, 68, 68, 0.10)"
                    : isDelayedLifecycle
                    ? "rgba(245, 158, 11, 0.10)"
                    : lifecycleState === "RECENTLY_COMPLETED"
                    ? "rgba(85, 223, 165, 0.10)"
                    : isRunningLifecycle
                    ? "rgba(102, 191, 255, 0.08)"
                    : "rgba(15, 23, 42, 0.55)",
                fontSize: "12px",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                <span
                  data-testid="train-lifecycle-badge"
                  style={{
                    fontWeight: 700,
                    letterSpacing: "0.04em",
                    fontSize: "11px",
                    color:
                      lifecycleState === "RECENTLY_COMPLETED"
                        ? "#55DFA5"
                        : isRunningLifecycle
                        ? "#66BFFF"
                        : isDelayedLifecycle
                        ? "#FCD34D"
                        : isCancelledLifecycle
                        ? "#FCA5A5"
                        : "#E2E8F0",
                  }}
                >
                  {String(
                    lifecycle.operational_status ||
                      lifecycle.passenger_status ||
                      lifecycle.display_status ||
                      "YET TO START"
                  )
                    .toUpperCase()
                    .replace(/_/g, " ")}
                </span>
                {lifecycleLoading ? (
                  <span style={{ color: "#94A3B8", fontSize: "11px", display: "inline-flex", alignItems: "center", gap: "5px" }}>
                    <span className="tt-timing-loading-dot" aria-hidden="true" />
                    Verifying status…
                  </span>
                ) : isCompletedLifecycle ? (
                  <span style={{ color: "#55DFA5", fontWeight: 600 }}>
                    TRIP COMPLETED · 100%
                  </span>
                ) : isRunningLifecycle && !hasCoords ? (
                  <span style={{ color: "#94A3B8", fontSize: "11px", display: "inline-flex", alignItems: "center", gap: "5px" }}>
                    <span className="tt-timing-loading-dot" aria-hidden="true" />
                    Refreshing position…
                  </span>
                ) : lifecycle.next_service_date ? (
                  <span style={{ color: "#CBD5E1" }}>
                    Next: {formatDate(lifecycle.next_service_date)}
                  </span>
                ) : null}
              </div>
              {isCompletedLifecycle && (
                <div style={{ color: "#CBD5E1", fontSize: "11.5px" }}>
                  Final arrival at{" "}
                  <strong>
                    {lifecycle.final_arrival_station?.station_name ||
                      destinationStation?.station_name ||
                      "Destination"}
                  </strong>
                  {lifecycle.actual_arrival_available && lifecycle.actual_final_arrival
                    ? ` (Actual: ${lifecycle.actual_final_arrival.slice(11, 16)} IST)`
                    : lifecycle.scheduled_arrival
                    ? ` (Scheduled: ${lifecycle.scheduled_arrival.slice(11, 16)} IST)`
                    : ""}
                </div>
              )}
              {(isUpcomingLifecycle ||
                isDelayedLifecycle ||
                isCancelledLifecycle ||
                isNotOperatedLifecycle ||
                isScheduledUnconfirmedLifecycle ||
                isStatusUnavailableLifecycle) && (
                <div style={{ color: "#CBD5E1", fontSize: "11.5px" }} data-testid="train-lifecycle-message">
                  {lifecycle.status_message
                    ? lifecycle.status_message
                    : isCancelledLifecycle
                    ? `This train has been cancelled for ${formatDate(lifecycle.service_date)}.`
                    : isNotOperatedLifecycle
                    ? `This service did not operate on ${formatDate(lifecycle.service_date)}.`
                    : isStatusUnavailableLifecycle
                    ? "Live running status is currently unavailable. This does not confirm cancellation."
                    : `Scheduled departure ${
                        lifecycle.next_scheduled_departure
                          ? `${lifecycle.next_scheduled_departure.slice(11, 16)} IST (${formatDate(lifecycle.next_service_date)})`
                          : lifecycle.scheduled_departure
                          ? `${lifecycle.scheduled_departure.slice(11, 16)} IST (${formatDate(lifecycle.service_date)})`
                          : formatDate(lifecycle.next_service_date || lifecycle.service_date)
                      }`}
                </div>
              )}
            </div>
          )}

          {(isCompletedLifecycle || isUpcomingLifecycle || (isRunningLifecycle && progressPct !== null)) && (
            <div className="tt-progress-wrap tt-jo-progress">
              <div className="tt-progress-meta">
                <span>Journey Progress</span>
                <strong className="is-ice">{`${progressPct}%`}</strong>
              </div>
              <div className="tt-progress-track">
                <div
                  className="tt-progress-fill"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </div>
          )}
        </section>

        {/* C. Primary Route Station Timeline */}
        <section className="tt-panel-section tt-timeline-primary-section">
          <div className="tt-section-label tt-section-label-between tt-timeline-hero-header">
            <span className="tt-section-label-left">
              <MapPin size={15} className="tt-accent-text" />
              <span className="tt-timeline-hero-title">Route Timeline</span>
              <span className="tt-timeline-count-pill">{stations.length}</span>
            </span>
            <span className="tt-route-source-label">
              {sourceStatusLabel}
            </span>
          </div>

          <div className="tt-timing-guide">
            <button
              type="button"
              className="tt-timing-guide-toggle"
              onClick={() => setGuideOpen((o) => !o)}
              aria-expanded={guideOpen}
            >
              <span className="tt-timing-guide-title">
                <Info size={13} />
                <span>TIMING GUIDE</span>
              </span>
              {guideOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
            {guideOpen && (
              <div className="tt-timing-guide-grid">
                <div>
                  <strong>Scheduled:</strong> Original timetable time.
                </div>
                <div>
                  <strong>Actual:</strong> Recorded operational time.
                </div>
                <div>
                  <strong>Expected:</strong> Predicted arrival or departure time.
                </div>
                <div>
                  <strong>Delay:</strong> Difference from scheduled time.
                </div>
              </div>
            )}
          </div>

          {stations.length > 0 &&
          !hasPassThroughStations &&
          !onLoadSegmentPassThroughs ? (
            <div className="tt-muted-text" style={{ fontSize: "11.5px" }}>
              Intermediate pass-through station data unavailable for this route.
            </div>
          ) : null}

          {stations.length === 0 ? (
            <div className="tt-empty-inline">
              <Clock3 size={16} />
              <span>Station schedule unavailable.</span>
            </div>
          ) : (
            <div className="tt-vtimeline">
              {timelineGroups.map((item) => {
                const sharedCurrentIdx =
                  typeof journeyProgress?.currentStationIdx === "number" &&
                  journeyProgress.currentStationIdx >= 0
                    ? journeyProgress.currentStationIdx
                    : -1;

                if (item.type === "passthrough-segment") {
                  const isExpanded = Boolean(expandedGroups[item.key]);
                  const segState = segmentStates?.[item.key] || { status: "idle" };
                  if (segState.status === "empty" || segState.status === "loaded") {
                    return null;
                  }
                  const isCompletedSeg =
                    train.journey_status === "COMPLETED" ||
                    (sharedCurrentIdx >= 0 && item.toIdx <= sharedCurrentIdx);
                  const isInProgressSeg =
                    !isCompletedSeg &&
                    sharedCurrentIdx >= 0 &&
                    item.fromIdx <= sharedCurrentIdx;

                  const handleSegmentToggle = () => {
                    const nextOpen = !isExpanded;
                    setExpandedGroups((prev) => ({
                      ...prev,
                      [item.key]: nextOpen,
                    }));
                    if (
                      nextOpen &&
                      segState.status !== "loading" &&
                      segState.status !== "loaded" &&
                      segState.status !== "empty"
                    ) {
                      onLoadSegmentPassThroughs?.({
                        trainNumber: train.train_number,
                        journeyDate: train.journey_date,
                        segmentKey: item.key,
                        fromCode: item.fromCode,
                        fromOcc: item.fromOcc,
                        toCode: item.toCode,
                        toOcc: item.toOcc,
                      });
                    }
                  };

                  return (
                    <div
                      key={item.key}
                      className={`tt-vtimeline-group ${
                        isCompletedSeg
                          ? "is-completed"
                          : isInProgressSeg
                          ? "is-in-progress"
                          : "is-remaining"
                      }`}
                    >
                      <button
                        type="button"
                        className="tt-vtimeline-collapse-btn"
                        aria-expanded={isExpanded}
                        data-segment-key={item.key}
                        onClick={handleSegmentToggle}
                      >
                        <span className="tt-vtimeline-dot is-group" />
                        <span>
                          {isExpanded
                            ? `Hide stations between (${item.fromCode} → ${item.toCode})`
                            : `Show stations between (${item.fromCode} → ${item.toCode})`}
                        </span>
                        {isExpanded ? (
                          <ChevronUp size={14} />
                        ) : (
                          <ChevronDown size={14} />
                        )}
                      </button>

                      {isExpanded && (
                        <div className="tt-vtimeline-sublist">
                          {segState.status === "loading" && (
                            <div className="tt-segment-status" role="status">
                              <RefreshCw size={12} className="spin" />
                              <span>Loading intermediate stations from Loko...</span>
                            </div>
                          )}
                          {segState.status === "error" && (
                            <div className="tt-segment-status is-error">
                              <span>
                                {segState.error || "Failed to load intermediate stations."}
                              </span>
                              <button
                                type="button"
                                className="tt-segment-retry-btn"
                                onClick={() =>
                                  onLoadSegmentPassThroughs?.({
                                    trainNumber: train.train_number,
                                    journeyDate: train.journey_date,
                                    segmentKey: item.key,
                                    fromCode: item.fromCode,
                                    fromOcc: item.fromOcc,
                                    toCode: item.toCode,
                                    toOcc: item.toOcc,
                                  })
                                }
                              >
                                Retry
                              </button>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                }

                if (item.type === "passthrough-group") {
                  const isExpanded = Boolean(expandedGroups[item.key]);
                  const lastGroupIdx =
                    item.stations[item.stations.length - 1]?.idx ?? -1;
                  const firstGroupIdx = item.stations[0]?.idx ?? -1;
                  const isCompletedGroup =
                    train.journey_status === "COMPLETED" ||
                    (sharedCurrentIdx >= 0 && lastGroupIdx >= 0 && lastGroupIdx <= sharedCurrentIdx);
                  const isInProgressGroup =
                    !isCompletedGroup &&
                    sharedCurrentIdx >= 0 &&
                    firstGroupIdx >= 0 &&
                    firstGroupIdx <= sharedCurrentIdx;
                  return (
                    <div
                      key={item.key}
                      className={`tt-vtimeline-group ${
                        isCompletedGroup
                          ? "is-completed"
                          : isInProgressGroup
                          ? "is-in-progress"
                          : "is-remaining"
                      }`}
                    >
                      <button
                        type="button"
                        className="tt-vtimeline-collapse-btn"
                        aria-expanded={isExpanded}
                        data-segment-key={item.key}
                        onClick={() =>
                          setExpandedGroups((prev) => ({
                            ...prev,
                            [item.key]: !prev[item.key],
                          }))
                        }
                      >
                        <span className="tt-vtimeline-dot is-group" />
                        <span>
                          {isExpanded
                            ? `Hide ${item.stations.length} ${
                                item.stations.length === 1 ? "station" : "stations"
                              } between`
                            : `Show ${item.stations.length} ${
                                item.stations.length === 1 ? "station" : "stations"
                              } between`}
                        </span>
                        {isExpanded ? (
                          <ChevronUp size={14} />
                        ) : (
                          <ChevronDown size={14} />
                        )}
                      </button>

                      {isExpanded && (
                        <div className="tt-vtimeline-sublist">
                          {item.stations.map(({ st, idx }) => {
                            const arrSched = st.arrival?.scheduled?.time || null;
                            const depSched = st.departure?.scheduled?.time || null;
                            const isSubCompleted =
                              train.journey_status === "COMPLETED" ||
                              (sharedCurrentIdx >= 0 && idx < sharedCurrentIdx);
                            const isSubCurrent =
                              sharedCurrentIdx >= 0 && idx === sharedCurrentIdx;
                            return (
                              <div
                                key={`${st.station_code || st.station_name}-${idx}`}
                                className={`tt-vtimeline-item is-passthrough ${
                                  isSubCompleted ? "is-completed" : isSubCurrent ? "is-departed" : "is-remaining"
                                }`}
                              >
                                <div className="tt-vtimeline-marker-col">
                                  <span
                                    className={`tt-vtimeline-node is-passthrough ${
                                      isSubCompleted ? "is-completed" : isSubCurrent ? "is-departed" : ""
                                    }`}
                                  />
                                </div>
                                <div className="tt-vtimeline-content">
                                  <div className="tt-vtimeline-row-top">
                                    <div className="tt-stop-title">
                                      <strong>{st.station_name}</strong>
                                      {st.station_code && (
                                        <span className="tt-code-tag">
                                          {st.station_code}
                                        </span>
                                      )}
                                      <span className="tt-pass-tag">Pass-through</span>
                                    </div>
                                    <div className="tt-stop-meta">
                                      {typeof st.distance_km === "number" &&
                                        st.distance_km > 0 && (
                                          <span>{formatDistanceKm(st.distance_km)} from origin</span>
                                        )}
                                      {st.platform && <span>PF {st.platform}</span>}
                                    </div>
                                  </div>
                                  {(arrSched || depSched) && (
                                    <div className="tt-vtimeline-times-compact">
                                      <span>Arr: {arrSched || "—"}</span>
                                      <span>Dep: {depSched || "—"}</span>
                                    </div>
                                  )}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                }

                const {
                  st,
                  idx,
                  isOrigin,
                  isDestination,
                  isDeparted,
                  departedIdx,
                } = item;
                const effectiveCurrentIdx =
                  sharedCurrentIdx >= 0 ? sharedCurrentIdx : departedIdx;
                const isCompletedStation =
                  isCompletedLifecycle ||
                  train.journey_status === "COMPLETED" ||
                  (isRunningLifecycle && effectiveCurrentIdx >= 0 && idx <= effectiveCurrentIdx) ||
                  (!lifecycleState && effectiveCurrentIdx >= 0 && idx <= effectiveCurrentIdx);

                const hasCoords =
                  Boolean(journeyProgress?.currentCoordinates) &&
                  journeyProgress?.positionStatus !== "POSITION_UNAVAILABLE";
                const hasStationPair =
                  Boolean(
                    position?.last_departed_station?.station_code ||
                      train?.current_position?.station_code
                  ) &&
                  Boolean(
                    position?.upcoming_station?.station_code ||
                      train?.upcoming_station?.station_code
                  );
                const hasLiveMarker =
                  !isHistoricalMode &&
                  !isFutureMode &&
                  (!lifecycleState || isRunningLifecycle) &&
                  idx === effectiveCurrentIdx &&
                  (hasCoords || hasStationPair);
                const isAtStation =
                  hasLiveMarker &&
                  position?.position_status === "CONFIRMED_AT_STATION";
                const isLive = hasCoords && !position?.is_stale;

                const arrSched = formatCompactTime(st.arrival?.scheduled, journeyShortDate);
                const depSched = formatCompactTime(st.departure?.scheduled, journeyShortDate);

                // Station-state classification for strict Actual vs Estimated separation
                const isPassedStation =
                  !isFutureMode &&
                  (isCompletedLifecycle ||
                    train.journey_status === "COMPLETED" ||
                    st.departed === true ||
                    (isRunningLifecycle && effectiveCurrentIdx >= 0 && idx < effectiveCurrentIdx));
                const isUpcomingStation =
                  !isFutureMode &&
                  !isCompletedLifecycle &&
                  !isUpcomingLifecycle &&
                  !isHistoricalMode &&
                  (isRunningLifecycle || !lifecycleState) &&
                  effectiveCurrentIdx >= 0 &&
                  idx > effectiveCurrentIdx &&
                  st.departed !== true &&
                  !isAtStation;

                // Preserve each genuine verified actual event independently (e.g., arrived at station, departure pending);
                // only reject if both exist and conflict chronologically (departure before arrival).
                const isAtomicComplete =
                  !isFutureMode &&
                  isAtomicActualPairComplete(st, {
                    isOrigin,
                    isDest: isDestination,
                  });
                const pairChronValid =
                  !isFutureMode &&
                  areActualTimingsChronologicallyValid(
                    st.arrival?.actual,
                    st.departure?.actual
                  );
                const hasValidArrActual =
                  !isFutureMode && !isOrigin && pairChronValid && isValidActualTimingBlock(st.arrival?.actual);
                const hasValidDepActual =
                  !isFutureMode && !isDestination && pairChronValid && isValidActualTimingBlock(st.departure?.actual);

                const isStationResolving =
                  !isFutureMode &&
                  !isAtomicComplete &&
                  !isUpcomingStation &&
                  st.is_stopping !== false &&
                  ntesActualStatus === "LOADING" &&
                  st.actual_timing_status !== "UNRESOLVED";

                const arrActual = hasValidArrActual
                  ? formatCompactTime(st.arrival?.actual, journeyShortDate)
                  : null;
                const depActual = hasValidDepActual
                  ? formatCompactTime(st.departure?.actual, journeyShortDate)
                  : null;

                // Estimated timings EXCLUSIVELY for upcoming stations (never on passed/current stations!)
                const arrEstimated =
                  isUpcomingStation && !isOrigin && !arrActual
                    ? formatCompactTime(st.arrival?.expected, journeyShortDate)
                    : null;
                const depEstimated =
                  isUpcomingStation && !isDestination && !depActual
                    ? formatCompactTime(st.departure?.expected, journeyShortDate)
                    : null;

                const arrDelay = arrActual ? formatDelayInfo(st.arrival) : null;
                const depDelay = depActual ? formatDelayInfo(st.departure) : null;
                const arrEstDelayMins =
                  arrEstimated && typeof st.arrival?.expected_delay_minutes === "number" && Number.isFinite(st.arrival.expected_delay_minutes)
                    ? st.arrival.expected_delay_minutes
                    : null;
                const depEstDelayMins =
                  depEstimated && typeof st.departure?.expected_delay_minutes === "number" && Number.isFinite(st.departure.expected_delay_minutes)
                    ? st.departure.expected_delay_minutes
                    : null;

                const haltMinutes =
                  !isOrigin && !isDestination && st.is_stopping !== false && typeof st.halt_minutes === "number"
                    ? st.halt_minutes
                    : null;

                const hasValidDistance =
                  typeof st.distance_km === "number" &&
                  (st.distance_km > 0 || isOrigin);
                const diffFromCurrentKm =
                  isDeparted &&
                  hasValidDistance &&
                  typeof coveredDist === "number" &&
                  coveredDist > 0
                    ? Math.abs(Math.round(coveredDist - st.distance_km))
                    : null;

                const hasArrivalTiming = Boolean(
                  arrSched || arrActual || arrEstimated || arrDelay || (!isOrigin && isStationResolving)
                );
                const hasDepartureTiming = Boolean(
                  depSched || depActual || depEstimated || depDelay || (!isDestination && isStationResolving)
                );
                const showTimingGrid = hasArrivalTiming || hasDepartureTiming;

                const classification = isOrigin
                  ? "Origin"
                  : isDestination
                  ? "Destination"
                  : st.is_stopping === false
                  ? "Pass-through"
                  : "Halt";

                return (
                  <Fragment key={`${st.station_code || st.station_name}-${idx}`}>
                  <div
                    data-timeline-focus={
                      !(hasLiveMarker && !isAtStation) && idx === timelineAutoScrollInfo.targetIdx
                        ? "true"
                        : undefined
                    }
                    className={`tt-vtimeline-item ${
                      isAtStation
                        ? "is-at-station"
                        : isCompletedStation
                        ? "is-completed"
                        : "is-remaining"
                    }`}
                  >
                    <div className="tt-vtimeline-marker-col">
                      {isAtStation ? (
                        <span
                          className="tt-vtimeline-live-icon-wrap"
                          role="status"
                          aria-label={`Current train position (${isLive ? "LIVE" : "ESTIMATED"})`}
                        >
                          <TrainFront size={13} aria-hidden="true" />
                        </span>
                      ) : (
                        <span
                          className={`tt-vtimeline-node ${
                            isCompletedStation
                              ? "is-completed"
                              : st.is_stopping === false
                              ? "is-passthrough"
                              : isOrigin
                              ? "is-origin"
                              : isDestination
                              ? "is-destination"
                              : ""
                          }`}
                        />
                      )}
                    </div>

                    <div className="tt-vtimeline-content">
                      <div className="tt-vtimeline-row-top">
                        <div className="tt-stop-title">
                          <strong>{st.station_name}</strong>
                          {st.station_code && (
                            <span className="tt-code-tag">{st.station_code}</span>
                          )}
                          <span className="tt-pass-tag">{classification}</span>
                          {isAtStation && (
                            <span
                              className={`tt-vtimeline-live-badge ${
                                isLive ? "is-live" : "is-estimated"
                              }`}
                            >
                              {isLive ? "LIVE · At station" : "ESTIMATED · At station"}
                            </span>
                          )}
                        </div>
                        {(hasValidDistance || st.platform || haltMinutes !== null || (typeof st.journey_day === "number" && st.journey_day > 1)) && (
                          <div className="tt-stop-meta">
                            {typeof st.journey_day === "number" && st.journey_day > 1 && (
                              <span className="tt-day-badge">Day {st.journey_day}</span>
                            )}
                            {hasValidDistance && (
                              <span>{formatDistanceKm(st.distance_km)} from origin</span>
                            )}
                            {haltMinutes !== null && (
                              <span
                                className={`tt-halt-badge${st.halt_is_actual ? " is-actual" : ""}`}
                                title={st.halt_is_actual ? "Actual halt duration" : "Scheduled halt duration"}
                              >
                                {haltMinutes === 0 ? "0m halt" : `Halt ${haltMinutes}m`}
                              </span>
                            )}
                            {st.platform && <span>PF {st.platform}</span>}
                          </div>
                        )}
                      </div>

                      {showTimingGrid ? (
                        <div className="tt-stop-timings-grid">
                          {hasArrivalTiming && (
                            <div className="tt-timing-col">
                              {arrSched && (
                                <div className="tt-timing-row is-scheduled">
                                  <span>Sch Arr</span>
                                  <strong>{arrSched}</strong>
                                </div>
                              )}
                              {!isOrigin && arrActual && (
                                <div
                                  className={`tt-timing-row is-actual${
                                    st.arrival?.actual?.retained_unconfirmed
                                      ? " is-retained-unconfirmed"
                                      : ""
                                  }`}
                                  data-testid="station-actual-arr"
                                  title={
                                    st.arrival?.actual?.retained_unconfirmed
                                      ? "Last recorded actual arrival (not confirmed in latest refresh)"
                                      : "Recorded actual arrival"
                                  }
                                >
                                  <span>
                                    Act Arr
                                    {st.arrival?.actual?.retained_unconfirmed ? "*" : ""}
                                  </span>
                                  <strong>{arrActual}</strong>
                                </div>
                              )}
                              {!isOrigin && !arrActual && isStationResolving && (
                                <div
                                  className="tt-timing-row is-actual-loading"
                                  data-testid="station-actual-arr-loading"
                                  aria-busy="true"
                                >
                                  <span>Act Arr</span>
                                  <span className="tt-actual-skeleton" aria-hidden="true" />
                                </div>
                              )}
                              {!isOrigin && arrEstimated && (
                                <div
                                  className="tt-timing-row is-estimated"
                                  data-testid="station-estimated-arr"
                                  title="Estimated arrival"
                                >
                                  <span>Est Arr</span>
                                  <strong>~{arrEstimated}</strong>
                                </div>
                              )}
                              {!isOrigin && !arrActual && !arrEstimated && !isStationResolving && isPassedStation && (
                                <div className="tt-timing-row is-unreported" data-testid="station-actual-arr-missing">
                                  <span>Act Arr</span>
                                  <span>—</span>
                                </div>
                              )}
                              {arrDelay && (
                                <div className="tt-timing-row">
                                  <span>Arr Delay</span>
                                  <strong className={`tt-delay-val ${arrDelay.tone}`}>
                                    {arrDelay.text}
                                  </strong>
                                </div>
                              )}
                              {arrEstDelayMins !== null && (
                                <div className="tt-timing-row is-estimated" data-testid="station-est-arr-delay">
                                  <span>EST ARR DELAY</span>
                                  <strong>{formatCompactDelay(arrEstDelayMins)}</strong>
                                </div>
                              )}
                            </div>
                          )}

                          {hasDepartureTiming && (
                            <div className="tt-timing-col">
                              {depSched && (
                                <div className="tt-timing-row is-scheduled">
                                  <span>Sch Dep</span>
                                  <strong>{depSched}</strong>
                                </div>
                              )}
                              {!isDestination && depActual && (
                                <div
                                  className={`tt-timing-row is-actual${
                                    st.departure?.actual?.retained_unconfirmed
                                      ? " is-retained-unconfirmed"
                                      : ""
                                  }`}
                                  data-testid="station-actual-dep"
                                  title={
                                    st.departure?.actual?.retained_unconfirmed
                                      ? "Last recorded actual departure (not confirmed in latest refresh)"
                                      : "Recorded actual departure"
                                  }
                                >
                                  <span>
                                    Act Dep
                                    {st.departure?.actual?.retained_unconfirmed ? "*" : ""}
                                  </span>
                                  <strong>{depActual}</strong>
                                </div>
                              )}
                              {!isDestination && !depActual && isStationResolving && (
                                <div
                                  className="tt-timing-row is-actual-loading"
                                  data-testid="station-actual-dep-loading"
                                  aria-busy="true"
                                >
                                  <span>Act Dep</span>
                                  <span className="tt-actual-skeleton" aria-hidden="true" />
                                </div>
                              )}
                              {!isDestination && depEstimated && (
                                <div
                                  className="tt-timing-row is-estimated"
                                  data-testid="station-estimated-dep"
                                  title="Estimated departure"
                                >
                                  <span>Est Dep</span>
                                  <strong>~{depEstimated}</strong>
                                </div>
                              )}
                              {!isDestination && !depActual && !depEstimated && !isStationResolving && !isAtStation && isPassedStation && (
                                <div className="tt-timing-row is-unreported" data-testid="station-actual-dep-missing">
                                  <span>Act Dep</span>
                                  <span>—</span>
                                </div>
                              )}
                              {depDelay && (
                                <div className="tt-timing-row">
                                  <span>Dep Delay</span>
                                  <strong className={`tt-delay-val ${depDelay.tone}`}>
                                    {depDelay.text}
                                  </strong>
                                </div>
                              )}
                              {depEstDelayMins !== null && (
                                <div className="tt-timing-row is-estimated" data-testid="station-est-dep-delay">
                                  <span>EST DEP DELAY</span>
                                  <strong>{formatCompactDelay(depEstDelayMins)}</strong>
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      ) : null}
                    </div>
                  </div>
                  {isRunningLifecycle &&
                    hasLiveMarker &&
                    !isAtStation &&
                    (() => {
                      const statusLabel = isLive ? "LIVE" : "ESTIMATED";
                      const rawNextCode =
                        train.upcoming_station?.station_code ||
                        position?.upcoming_station?.station_code ||
                        null;
                      const rawNextName =
                        train.upcoming_station?.station_name ||
                        position?.upcoming_station?.station_name ||
                        rawNextCode ||
                        null;
                      const curCodeU = String(st.station_code || "").trim().toUpperCase();
                      const nextCodeU = String(rawNextCode || "").trim().toUpperCase();
                      const fallbackNext =
                        idx + 1 < stations.length ? stations[idx + 1] : null;
                      const resolvedNextLabel =
                        rawNextName && (!curCodeU || nextCodeU !== curCodeU)
                          ? rawNextName
                          : fallbackNext?.station_name || fallbackNext?.station_code || null;
                      const resolvedNextCode =
                        rawNextCode && (!curCodeU || nextCodeU !== curCodeU)
                          ? rawNextCode
                          : fallbackNext?.station_code || fallbackNext?.station_name || "next";
                      const departedStationName =
                        st.station_name ||
                        st.station_code ||
                        position?.last_departed_station?.station_name ||
                        position?.last_departed_station?.station_code ||
                        train.current_position?.station_name ||
                        train.current_position?.station_code ||
                        null;
                      const metaParts = [];
                      if (departedStationName) {
                        metaParts.push(`Departed from ${departedStationName}`);
                      } else if (hasCoords) {
                        metaParts.push("Position active");
                      } else {
                        metaParts.push("Estimated from station pair");
                      }
                      if (resolvedNextLabel) {
                        metaParts.push(`Next: ${resolvedNextLabel}`);
                      }
                      return (
                        <div
                          key="live-position-marker"
                          data-timeline-focus={
                            idx === timelineAutoScrollInfo.targetIdx ? "true" : undefined
                          }
                          className={`tt-vtimeline-live-marker is-in-transit ${
                            isLive ? "is-live" : "is-estimated"
                          }`}
                          role="status"
                          aria-label={`Current train position (${statusLabel})`}
                        >
                          <div className="tt-vtimeline-marker-col">
                            <span className="tt-vtimeline-live-icon-wrap">
                              <TrainFront size={13} aria-hidden="true" />
                            </span>
                          </div>
                          <div className="tt-vtimeline-live-pill">
                            <div className="tt-vtimeline-live-head">
                              <span
                                className={`tt-vtimeline-live-badge ${
                                  isLive ? "is-live" : "is-estimated"
                                }`}
                              >
                                {statusLabel}
                              </span>
                              <span className="tt-vtimeline-live-title">
                                In transit
                              </span>
                            </div>
                            <span className="tt-vtimeline-live-meta">
                              {metaParts.join(" · ")}
                            </span>
                          </div>
                        </div>
                      );
                    })()}
                </Fragment>
                );
              })}
            </div>
          )}
        </section>
      </div>
      </aside>
      {onRestore && (
        <button
          type="button"
          className={`tt-drawer-minimized-pill ${
            isMinimized ? "is-visible" : ""
          }`}
          style={catStyle}
          onClick={onRestore}
          title={`Restore train ${train.train_number} details`}
          aria-label={`Restore train ${train.train_number} details panel`}
          aria-hidden={!isMinimized}
          tabIndex={isMinimized ? 0 : -1}
        >
          <ChevronLeft size={14} className="tt-minimized-chevron" aria-hidden="true" />
          <TrainFront size={15} className="tt-accent-text" aria-hidden="true" />
          <span className="tt-minimized-number">{train.train_number}</span>
          <span className="tt-minimized-dot" aria-hidden="true" />
        </button>
      )}
    </>
  );
}
