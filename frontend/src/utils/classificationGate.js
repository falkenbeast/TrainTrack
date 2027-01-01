import {
  APPROVED_TRAIN_CATEGORIES,
  computeLiveTrainInstanceId,
  mergeLiveTrainMetadata,
  TRAIN_CATEGORY_COLORS,
  UNRESOLVED_TRAIN_COLOR,
} from "./trainColors.js";
import { resolveJourneyDate } from "./journeyDateResolver.js";

export const GATE_STATES = {
  INITIALIZING: "INITIALIZING",
  FETCHING_LIVE_FEED: "FETCHING_LIVE_FEED",
  LOADING_CLASSIFICATION_REGISTRY: "LOADING_CLASSIFICATION_REGISTRY",
  CLASSIFYING_TRAINS: "CLASSIFYING_TRAINS",
  VALIDATING_CLASSIFICATIONS: "VALIDATING_CLASSIFICATIONS",
  READY: "READY",
  CLASSIFICATION_INCOMPLETE: "CLASSIFICATION_INCOMPLETE",
  ERROR: "ERROR",
};

export const RECORD_STATUSES = {
  VERIFIED: "VERIFIED",
  VERIFIED_WITH_UPDATED_METADATA: "VERIFIED_WITH_UPDATED_METADATA",
  PROVISIONAL_UNVERIFIED: "PROVISIONAL_UNVERIFIED",
  UNRESOLVED: "UNRESOLVED",
  INVALID_IDENTIFIER: "INVALID_IDENTIFIER",
  AMBIGUOUS_IDENTITY: "AMBIGUOUS_IDENTITY",
  NON_STANDARD_EXCLUDED: "NON_STANDARD_EXCLUDED",
  PENDING_VERIFICATION: "PENDING_VERIFICATION",
};

export const PROVISIONAL_OTHERS_COLOR = TRAIN_CATEGORY_COLORS.Others.color; // "#FF7043"

function buildProvisionalRecord(rawTrain, tn, instanceKey, resolvedDate, eligibility, reason, baseName = "") {
  return {
    provider: "LOKO",
    instance_id: instanceKey,
    train_number: tn,
    train_name: baseName || rawTrain?.trainName || rawTrain?.train_name || "",
    source_station_name: rawTrain?.sourceStationName || rawTrain?.source_station_name || "",
    destination_station_name: rawTrain?.destinationStationName || rawTrain?.destination_station_name || "",
    train_category: "Others",
    display_category: "Others",
    service_type: "Provisional Unverified",
    train_color: PROVISIONAL_OTHERS_COLOR,
    classification_source: RECORD_STATUSES.PROVISIONAL_UNVERIFIED,
    enrichment_status: RECORD_STATUSES.PROVISIONAL_UNVERIFIED,
    record_status: RECORD_STATUSES.PROVISIONAL_UNVERIFIED,
    verification_status: RECORD_STATUSES.PROVISIONAL_UNVERIFIED,
    is_provisional: true,
    provisional_reason: reason,
    tracking_eligibility: eligibility.state,
    journey_date: resolvedDate,
    day_offset: rawTrain?.dayOffset ?? rawTrain?.day_offset ?? null,
    feed_timestamp: rawTrain?.feedTimestamp ?? rawTrain?.feed_timestamp ?? null,
    observation_timestamp: rawTrain?.observationTimestamp ?? rawTrain?.observation_timestamp ?? null,
    departed: rawTrain?.departed ?? null,
    latitude: rawTrain?.latitude,
    longitude: rawTrain?.longitude,
    bearing: rawTrain?.bearing ?? null,
    delay_minutes: rawTrain?.delayMinutes ?? rawTrain?.delay_minutes ?? null,
    is_live: rawTrain?.isLive ?? rawTrain?.is_live ?? null,
    current_station: rawTrain?.currentStation ?? rawTrain?.current_station ?? null,
    current_kilometre: rawTrain?.currentKilometre ?? rawTrain?.current_kilometre ?? null,
    next_station: rawTrain?.nextStation ?? rawTrain?.next_station ?? null,
    next_kilometre: rawTrain?.nextKilometre ?? rawTrain?.next_kilometre ?? null,
    speed: rawTrain?.speed ?? null,
    provider_type_id: rawTrain?.typeId ?? rawTrain?.type_id ?? null,
    is_stale: false,
  };
}

/**
 * Safely merge verified background classification updates into the active
 * category map while rejecting stale responses (`verification_seq` lower than
 * the already-applied sequence for a train) and rejecting provisional records.
 */
export function mergeVerifiedUpdatesSafely(currentMap, updates, seqByTrain = new Map()) {
  const nextMap = { ...(currentMap || {}) };
  const appliedTrainNumbers = [];
  const rejectedStaleTrainNumbers = [];
  let maxSeq = 0;

  for (const [rawKey, entry] of Object.entries(updates || {})) {
    const tn = normalizeTrainNumberKey(rawKey);
    if (!tn || !entry || typeof entry !== "object") continue;
    if (entry.is_provisional === true) continue;
    if (!entry.category || !APPROVED_SET.has(entry.category)) continue;
    const st = String(entry.verification_status || "").toUpperCase();
    if (st === RECORD_STATUSES.PROVISIONAL_UNVERIFIED || st === "UNVERIFIED" || st === RECORD_STATUSES.PENDING_VERIFICATION) {
      continue;
    }

    const incomingSeq = Number(entry.verification_seq || 0);
    const existingSeq = Number(seqByTrain.get(tn) ?? nextMap[tn]?.verification_seq ?? 0);
    if (existingSeq > 0 && incomingSeq > 0 && incomingSeq < existingSeq) {
      rejectedStaleTrainNumbers.push(tn);
      continue;
    }

    const expectedColor = TRAIN_CATEGORY_COLORS[entry.category].color;
    nextMap[tn] = {
      ...(nextMap[tn] || {}),
      ...entry,
      category: entry.category,
      category_color: expectedColor,
      display_category: entry.display_category || entry.category,
      service_type: entry.service_type || entry.category,
      is_provisional: false,
      verification_seq: incomingSeq || existingSeq,
    };
    if (incomingSeq > 0) {
      seqByTrain.set(tn, incomingSeq);
      if (incomingSeq > maxSeq) maxSeq = incomingSeq;
    }
    appliedTrainNumbers.push(tn);
  }

  return {
    map: nextMap,
    appliedTrainNumbers,
    rejectedStaleTrainNumbers,
    maxSeq,
  };
}

export const CHANGE_EVENT_TYPES = {
  IDENTITY_CHANGE: "IDENTITY_CHANGE",
  NUMBER_CHANGE: "NUMBER_CHANGE",
  CATEGORY_CHANGE: "CATEGORY_CHANGE",
  SERVICE_TYPE_CHANGE: "SERVICE_TYPE_CHANGE",
  ROUTE_CHANGE: "ROUTE_CHANGE",
};

// Controlled backoff intervals (ms) for rechecking unresolved identifiers
export const RECHECK_BACKOFF_MS = [30_000, 120_000, 300_000, 900_000, 1_800_000];
const MAX_UNRESOLVED_QUEUE_SIZE = 500;

// Live Map tracking eligibility constants (prioritizes currently operating trains)
export const STALE_FEED_THRESHOLD_MS = 2 * 60 * 60 * 1000; // 2 hours
export const MAX_ACTIVE_MULTI_DAY_AGE_DAYS = 3;

export const TRACKING_ELIGIBILITY = {
  ACTIVE_LIVE: "ACTIVE_LIVE",
  STATIONARY_ACTIVE: "STATIONARY_ACTIVE",
  INACTIVE_NON_LIVE: "INACTIVE_NON_LIVE",
  HISTORICAL_OR_COMPLETED: "HISTORICAL_OR_COMPLETED",
};

const ACTIVE_JOURNEY_STATUSES = new Set([
  "RUNNING",
  "IN_TRANSIT",
  "DELAYED",
  "AT_STATION",
  "HALTED",
  "ON_TIME",
  "LIVE",
  "EN_ROUTE",
]);

const INACTIVE_JOURNEY_STATUSES = new Set([
  "COMPLETED",
  "CANCELLED",
  "HISTORICAL",
  "PAST",
  "FUTURE",
  "INACTIVE",
  "NOT_RUNNING",
  "YET_TO_START",
  "TERMINATED",
  "DIVERTED_CANCELLED",
]);

function parseOptionalBool(val) {
  if (val === null || val === undefined) return null;
  if (typeof val === "boolean") return val;
  if (val === 1 || val === "1" || val === "true") return true;
  if (val === 0 || val === "0" || val === "false") return false;
  return null;
}

function parseTimestampMs(ts) {
  if (ts === null || ts === undefined || ts === "") return null;
  if (typeof ts === "number" && Number.isFinite(ts)) {
    return ts > 1e12 ? ts : ts * 1000;
  }
  const parsed = Date.parse(String(ts).trim());
  return Number.isFinite(parsed) ? parsed : null;
}

function getTodayIstIso(nowMs = Date.now()) {
  const ist = new Date(nowMs + 5.5 * 60 * 60 * 1000);
  return ist.toISOString().slice(0, 10);
}

function diffDaysIso(todayIso, targetIso) {
  const a = Date.parse(`${todayIso}T00:00:00Z`);
  const b = Date.parse(`${String(targetIso).slice(0, 10)}T00:00:00Z`);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  return Math.round((a - b) / 86_400_000);
}

/**
 * Determine whether a live-feed record is eligible for Live Map tracking and
 * active classification verification.
 *
 * Rules (NEVER uses `speed > 0` or `isLive === true` alone):
 * - Historical / completed / cancelled / future / >3-day-old journeys are excluded
 *   from active verification (`HISTORICAL_OR_COMPLETED`).
 * - Explicitly stale observations or timestamps older than `staleThresholdMs`
 *   are excluded (`INACTIVE_NON_LIVE` / `STALE_FEED_OBSERVATION`).
 * - Stationary active trains (`speed === 0`) or en-route trains awaiting GPS
 *   (`isLive: false` with `departed: true` and fresh feed) REMAIN ELIGIBLE (`STATIONARY_ACTIVE`).
 * - Records with `isLive: false` AND `departed: false` AND no active journey status
 *   are excluded as `INACTIVE_NON_LIVE` so they never block readiness or pollute
 *   the active unresolved verification queue.
 * - Fresh records with omitted flags fail-safe as `ACTIVE_LIVE`.
 */
export function evaluateLiveTrackingEligibility(
  record,
  {
    nowMs = Date.now(),
    todayIst = null,
    staleThresholdMs = STALE_FEED_THRESHOLD_MS,
  } = {}
) {
  if (!record || typeof record !== "object") {
    return {
      state: TRACKING_ELIGIBILITY.ACTIVE_LIVE,
      isEligibleForLiveMap: true,
      requiresActiveVerification: true,
      isStationaryActive: false,
      reason: "NO_OPERATIONAL_FLAGS_FAIL_SAFE_ACTIVE",
    };
  }

  // 1. Explicit data mode / journey status / lifecycle check
  const dataMode = String(record.data_mode ?? record.dataMode ?? "").trim().toUpperCase();
  if (dataMode === "HISTORICAL" || dataMode === "FUTURE") {
    return {
      state: TRACKING_ELIGIBILITY.HISTORICAL_OR_COMPLETED,
      isEligibleForLiveMap: false,
      requiresActiveVerification: false,
      isStationaryActive: false,
      reason: `DATA_MODE_${dataMode}`,
    };
  }

  let activeStatus = null;
  for (const rawSt of [
    record.journey_status ?? record.journeyStatus,
    record.operational_status ?? record.operationalStatus,
    record.lifecycle_state ?? record.lifecycleState,
    record.status,
  ]) {
    const st = String(rawSt ?? "").trim().toUpperCase();
    if (!st) continue;
    if (INACTIVE_JOURNEY_STATUSES.has(st)) {
      return {
        state: TRACKING_ELIGIBILITY.HISTORICAL_OR_COMPLETED,
        isEligibleForLiveMap: false,
        requiresActiveVerification: false,
        isStationaryActive: false,
        reason: `STATUS_${st}`,
      };
    }
    if (ACTIVE_JOURNEY_STATUSES.has(st)) {
      activeStatus = st;
      break;
    }
  }

  // 2. Journey date recency check (multi-day overnight trains <= 3 days stay eligible)
  const jdRaw = String(record.journey_date ?? record.journeyDate ?? "").trim();
  if (jdRaw && /^\d{4}-\d{2}-\d{2}/.test(jdRaw)) {
    const refToday = todayIst || getTodayIstIso(nowMs);
    const ageDays = diffDaysIso(refToday, jdRaw);
    if (ageDays !== null && ageDays > MAX_ACTIVE_MULTI_DAY_AGE_DAYS) {
      return {
        state: TRACKING_ELIGIBILITY.HISTORICAL_OR_COMPLETED,
        isEligibleForLiveMap: false,
        requiresActiveVerification: false,
        isStationaryActive: false,
        reason: `HISTORICAL_JOURNEY_DATE_AGE_${ageDays}D`,
      };
    }
  }

  // 3. Feed / observation freshness check
  const isStaleFlag = parseOptionalBool(record.is_stale ?? record.isStale);
  const freshness = String(record.freshness_status ?? record.freshnessStatus ?? "").trim().toUpperCase();
  if (isStaleFlag === true || freshness === "STALE") {
    return {
      state: TRACKING_ELIGIBILITY.INACTIVE_NON_LIVE,
      isEligibleForLiveMap: false,
      requiresActiveVerification: false,
      isStationaryActive: false,
      reason: "EXPLICIT_STALE_FLAG",
    };
  }

  const obsMs = parseTimestampMs(
    record.observationTimestamp ??
      record.observation_timestamp ??
      record.feedTimestamp ??
      record.feed_timestamp
  );
  if (obsMs !== null && nowMs - obsMs > staleThresholdMs) {
    return {
      state: TRACKING_ELIGIBILITY.INACTIVE_NON_LIVE,
      isEligibleForLiveMap: false,
      requiresActiveVerification: false,
      isStationaryActive: false,
      reason: "STALE_FEED_OBSERVATION",
    };
  }

  // 4. Operational flags (NEVER rely on speed > 0 or isLive === true alone)
  const isLive = parseOptionalBool(record.isLive ?? record.is_live);
  const departed = parseOptionalBool(record.departed);
  const rawSpeed = record.speed;
  const speed = rawSpeed === null || rawSpeed === undefined || rawSpeed === "" ? null : Number(rawSpeed);
  const isStopped = speed === null || !Number.isFinite(speed) || speed <= 0;

  if (activeStatus !== null) {
    return {
      state: isStopped ? TRACKING_ELIGIBILITY.STATIONARY_ACTIVE : TRACKING_ELIGIBILITY.ACTIVE_LIVE,
      isEligibleForLiveMap: true,
      requiresActiveVerification: true,
      isStationaryActive: isStopped,
      reason: `ACTIVE_STATUS_${activeStatus}`,
    };
  }

  if (isLive === true) {
    return {
      state: isStopped ? TRACKING_ELIGIBILITY.STATIONARY_ACTIVE : TRACKING_ELIGIBILITY.ACTIVE_LIVE,
      isEligibleForLiveMap: true,
      requiresActiveVerification: true,
      isStationaryActive: isStopped,
      reason: isStopped ? "STATIONARY_LIVE_AT_HALT" : "LIVE_MOVING",
    };
  }

  if (isLive === false && departed === true) {
    return {
      state: TRACKING_ELIGIBILITY.STATIONARY_ACTIVE,
      isEligibleForLiveMap: true,
      requiresActiveVerification: true,
      isStationaryActive: true,
      reason: "DEPARTED_AWAITING_GPS_UPDATE",
    };
  }

  if (isLive === false && departed === false) {
    return {
      state: TRACKING_ELIGIBILITY.INACTIVE_NON_LIVE,
      isEligibleForLiveMap: false,
      requiresActiveVerification: false,
      isStationaryActive: false,
      reason: "NOT_LIVE_AND_NOT_DEPARTED",
    };
  }

  return {
    state: isStopped && departed === true
      ? TRACKING_ELIGIBILITY.STATIONARY_ACTIVE
      : TRACKING_ELIGIBILITY.ACTIVE_LIVE,
    isEligibleForLiveMap: true,
    requiresActiveVerification: true,
    isStationaryActive: isStopped && departed !== null,
    reason: "FRESH_RECORD_FAIL_SAFE_ACTIVE",
  };
}

const APPROVED_SET = new Set(APPROVED_TRAIN_CATEGORIES);

// Explicit, evidence-backed non-standard heritage/narrow-gauge shuttle pattern
// observed in Loko live feeds (e.g. "7-SPL 3" on Matheran Hill Railway ANLG<->MAE,
// Loko type_id=9). Does NOT weaken /^\d{4,6}$/ validation for conventional trains
// or malformed identifiers, and never assigns a guessed category or train number.
const NON_STANDARD_SHUTTLE_RE = /^\d{1,2}-SPL\s+\d{1,3}$/i;

export function isNonStandardShuttleRecord(rawTrainNo, record) {
  const trimmed = String(rawTrainNo ?? "").trim();
  if (!NON_STANDARD_SHUTTLE_RE.test(trimmed)) return false;
  const cur = String(record?.currentStation ?? record?.current_station ?? "").trim().toUpperCase();
  const nxt = String(record?.nextStation ?? record?.next_station ?? "").trim().toUpperCase();
  const rawTypeId = record?.typeId ?? record?.type_id;
  const typeId = rawTypeId === null || rawTypeId === undefined || rawTypeId === "" ? NaN : Number(rawTypeId);
  const isMatheranCorridor =
    (cur === "ANLG" && nxt === "MAE") ||
    (cur === "MAE" && nxt === "ANLG");
  return typeId === 9 || isMatheranCorridor;
}

/**
 * Normalize a train number key while strictly preserving leading zeros.
 * Returns "" for invalid/empty values.
 */
export function normalizeTrainNumberKey(raw) {
  const s = String(raw ?? "").trim();
  return /^\d{4,6}$/.test(s) ? s : "";
}

function compareRegistryVersions(a, b) {
  const pa = String(a || "").split(".").map((n) => Number(n) || 0);
  const pb = String(b || "").split(".").map((n) => Number(n) || 0);
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i += 1) {
    const da = pa[i] || 0;
    const db = pb[i] || 0;
    if (da !== db) return da > db ? 1 : -1;
  }
  return 0;
}

function isValidVerifiedEntry(entry) {
  return Boolean(
    entry &&
      typeof entry === "object" &&
      entry.category &&
      APPROVED_SET.has(entry.category)
  );
}

function isHigherPrecedenceEntry(candidate, baseline, candVersion, baseVersion) {
  if (!isValidVerifiedEntry(candidate)) return false;
  if (!isValidVerifiedEntry(baseline)) return true;

  // Prefer newer classification_version when explicitly present on both.
  const cVer = candidate.registry_version || candVersion;
  const bVer = baseline.registry_version || baseVersion;
  if (cVer && bVer && cVer !== bVer) {
    return compareRegistryVersions(cVer, bVer) > 0;
  }

  // Within the same version, prefer entries marked CONFLICT_RESOLVED or HIGH confidence.
  const statusRank = (s) => {
    const u = String(s || "").toUpperCase();
    if (u === "CONFLICT_RESOLVED") return 3;
    if (u === "VERIFIED") return 2;
    if (u === "CORROBORATED") return 1;
    return 0;
  };
  const cs = statusRank(candidate.verification_status);
  const bs = statusRank(baseline.verification_status);
  if (cs !== bs) return cs > bs;

  const confRank = (c) => {
    const u = String(c || "").toUpperCase();
    if (u === "HIGH") return 3;
    if (u === "MEDIUM") return 2;
    if (u === "LOW") return 1;
    return 0;
  };
  return confRank(candidate.confidence) > confRank(baseline.confidence);
}

function mergeTwoVerifiedEntries(primary, secondary, defaultVersion) {
  const cat = primary.category;
  const expectedColor = TRAIN_CATEGORY_COLORS[cat]?.color || null;
  const disp = primary.display_category || cat;
  const svc = primary.service_type || disp;
  const src =
    primary.classification_source ||
    primary.evidence_source ||
    secondary?.classification_source ||
    secondary?.evidence_source ||
    "VERIFIED_REGISTRY";
  return {
    ...(secondary || {}),
    ...primary,
    category: cat,
    category_color: expectedColor,
    display_category: disp,
    service_type: svc,
    train_name: primary.train_name || secondary?.train_name || "",
    source_station_name: primary.source_station_name || secondary?.source_station_name || "",
    destination_station_name:
      primary.destination_station_name || secondary?.destination_station_name || "",
    classification_source: src,
    evidence_source: primary.evidence_source || secondary?.evidence_source || src,
    verification_status:
      primary.verification_status || secondary?.verification_status || "VERIFIED",
    confidence: primary.confidence || secondary?.confidence || "MEDIUM",
    registry_version:
      primary.registry_version || secondary?.registry_version || defaultVersion || "unknown",
  };
}

/**
 * Merge a backend category map with the bundled verified registry overlay.
 *
 * Unlike a naive overwrite, this:
 * - Strictly preserves leading-zero train numbers.
 * - Prefers valid verified entries with newer classification_version,
 *   CONFLICT_RESOLVED status, or higher confidence (so neither stale backend
 *   rows nor stale overlay rows can silently downgrade verified records).
 * - Fills missing descriptive fields (names/stations/source) from the partner.
 * - Tracks per-train provenance and explicit backend-vs-overlay mismatches.
 */
export function mergeCategoryMaps(
  backendMap,
  overlayMap,
  {
    backendVersion = null,
    overlayVersion = null,
    backendOk = true,
    returnMeta = false,
  } = {}
) {
  const b = backendMap && typeof backendMap === "object" ? backendMap : {};
  const o = overlayMap && typeof overlayMap === "object" ? overlayMap : {};
  const out = {};
  const sourceByTrain = {};
  const consistencyMismatches = [];

  const allKeys = new Set([...Object.keys(b), ...Object.keys(o)]);
  for (const rawKey of allKeys) {
    const tn = normalizeTrainNumberKey(rawKey);
    if (!tn) continue;
    const bEntry = b[rawKey];
    const oEntry = o[rawKey];
    const bValid = isValidVerifiedEntry(bEntry);
    const oValid = isValidVerifiedEntry(oEntry);

    if (!bValid && !oValid) continue;

    if (bValid && !oValid) {
      out[tn] = mergeTwoVerifiedEntries(bEntry, oEntry, backendVersion);
      sourceByTrain[tn] = "BACKEND";
      continue;
    }

    if (!bValid && oValid) {
      out[tn] = mergeTwoVerifiedEntries(oEntry, bEntry, overlayVersion);
      sourceByTrain[tn] = backendOk ? "LOCAL_FALLBACK" : "LOCAL_OFFLINE";
      continue;
    }

    // Both valid — check for consistency mismatch
    if (bEntry.category !== oEntry.category) {
      consistencyMismatches.push({
        train_number: tn,
        backend_category: bEntry.category,
        overlay_category: oEntry.category,
        backend_status: bEntry.verification_status || null,
        overlay_status: oEntry.verification_status || null,
      });
    }

    if (isHigherPrecedenceEntry(oEntry, bEntry, overlayVersion, backendVersion)) {
      out[tn] = mergeTwoVerifiedEntries(oEntry, bEntry, overlayVersion || backendVersion);
      sourceByTrain[tn] = bEntry.category === oEntry.category ? "BACKEND_AND_LOCAL" : "LOCAL_PREFERRED";
    } else {
      out[tn] = mergeTwoVerifiedEntries(bEntry, oEntry, backendVersion || overlayVersion);
      sourceByTrain[tn] = bEntry.category === oEntry.category ? "BACKEND_AND_LOCAL" : "BACKEND_PREFERRED";
    }
  }

  const registryVersion =
    backendVersion && overlayVersion
      ? compareRegistryVersions(backendVersion, overlayVersion) >= 0
        ? backendVersion
        : overlayVersion
      : backendVersion || overlayVersion || "unknown";

  if (!returnMeta) {
    return out;
  }
  return {
    map: out,
    sourceByTrain,
    consistencyMismatches,
    registryVersion,
  };
}

/**
 * Create an empty in-memory unresolved-record queue map.
 * Entries are keyed by `instance_id` (or `raw_train_number:active`) to
 * deduplicate repeated live-feed ticks without spamming backend rechecks.
 */
export function createUnresolvedQueueState() {
  return new Map();
}

/**
 * Update the bounded unresolved-record queue with the latest cycle's
 * non-published records and remove any identifiers that have since resolved.
 */
export function updateUnresolvedQueue(
  queueMap,
  nonPublishedRecords,
  verifiedTrainNumbers = new Set(),
  nowMs = Date.now()
) {
  const queue = queueMap instanceof Map ? queueMap : new Map();
  const resolvedSet =
    verifiedTrainNumbers instanceof Set
      ? verifiedTrainNumbers
      : new Set(verifiedTrainNumbers || []);
  const nowIso = new Date(nowMs).toISOString();

  // Remove any previously queued records that are now verified
  for (const [k, rec] of queue.entries()) {
    const tn = String(rec?.train_number || "").trim();
    if (tn && resolvedSet.has(tn)) {
      queue.delete(k);
    }
  }

  for (const item of Array.isArray(nonPublishedRecords) ? nonPublishedRecords : []) {
    const tn = String(item?.train_number ?? item?.raw_train_number ?? "").trim();
    const jd = String(item?.journey_date || "").trim() || "active";
    const key = item?.instance_id || (tn ? `${tn}:${jd}` : `invalid_${queue.size}`);
    const existing = queue.get(key);
    if (existing) {
      existing.last_seen_at = nowIso;
      existing.observation_count = (existing.observation_count || 1) + 1;
      existing.verification_status = item.record_status || item.verification_status || existing.verification_status;
      existing.reason = item.reason || existing.reason;
      if (item.train_name) existing.train_name = item.train_name;
      if (item.type_id !== undefined && item.type_id !== null) existing.type_id = item.type_id;
      if (item.current_station) existing.current_station = item.current_station;
      if (item.next_station) existing.next_station = item.next_station;
      if (item.latitude !== undefined && item.latitude !== null) existing.latitude = item.latitude;
      if (item.longitude !== undefined && item.longitude !== null) existing.longitude = item.longitude;
      if (item.feed_timestamp) existing.feed_timestamp = item.feed_timestamp;
      if (Array.isArray(item.candidate_identities) && item.candidate_identities.length > 0) {
        existing.candidate_identities = item.candidate_identities;
      }
      if (Array.isArray(item.candidate_categories) && item.candidate_categories.length > 0) {
        existing.candidate_categories = item.candidate_categories;
      }
      // Refresh LRU order
      queue.delete(key);
      queue.set(key, existing);
    } else {
      queue.set(key, {
        train_number: tn,
        instance_id: key,
        train_name: item.train_name || null,
        type_id: item.type_id ?? null,
        source_station: item.source_station_name || item.source_station || null,
        destination_station: item.destination_station_name || item.destination_station || null,
        current_station: item.current_station || null,
        next_station: item.next_station || null,
        latitude: item.latitude ?? null,
        longitude: item.longitude ?? null,
        feed_timestamp: item.feed_timestamp || null,
        first_seen_at: nowIso,
        last_seen_at: nowIso,
        observation_count: 1,
        recheck_attempts: 0,
        next_recheck_after: nowMs,
        candidate_identities: item.candidate_identities || [],
        candidate_categories: item.candidate_categories || [],
        verification_status: item.record_status || item.verification_status || RECORD_STATUSES.UNRESOLVED,
        reason: item.reason || item.validation_error || "NOT_FOUND_IN_VERIFIED_REGISTRY",
      });
    }
  }

  while (queue.size > MAX_UNRESOLVED_QUEUE_SIZE) {
    const oldestKey = queue.keys().next().value;
    queue.delete(oldestKey);
  }
  return queue;
}

/**
 * Return unique numeric unresolved/pending train numbers eligible for a
 * background recheck right now (respecting stepped retry backoff).
 */
export function getDueRecheckTrainNumbers(queueMap, nowMs = Date.now()) {
  if (!(queueMap instanceof Map)) return [];
  const due = new Set();
  for (const rec of queueMap.values()) {
    const st = rec?.verification_status;
    if (
      st !== RECORD_STATUSES.PROVISIONAL_UNVERIFIED &&
      st !== RECORD_STATUSES.UNRESOLVED &&
      st !== RECORD_STATUSES.PENDING_VERIFICATION
    ) {
      continue;
    }
    const tn = normalizeTrainNumberKey(rec?.train_number);
    if (!tn) continue;
    if ((rec.next_recheck_after || 0) <= nowMs) {
      due.add(tn);
    }
  }
  return Array.from(due);
}

/**
 * Advance retry backoff counters for train numbers just rechecked.
 */
export function markRecheckAttempted(queueMap, trainNumbers, nowMs = Date.now()) {
  if (!(queueMap instanceof Map)) return;
  const targets = new Set((trainNumbers || []).map((t) => String(t).trim()));
  for (const rec of queueMap.values()) {
    if (!targets.has(String(rec?.train_number || "").trim())) continue;
    const nextAttempts = (rec.recheck_attempts || 0) + 1;
    const delayIdx = Math.min(nextAttempts - 1, RECHECK_BACKOFF_MS.length - 1);
    rec.recheck_attempts = nextAttempts;
    rec.next_recheck_after = nowMs + RECHECK_BACKOFF_MS[delayIdx];
  }
}

/**
 * Format a compact, non-blocking Live Map readiness status string.
 */
export function formatResilientStatusLabel(summary) {
  const verified = Number(summary?.verifiedCount ?? summary?.classifiedCount ?? 0);
  const pending =
    Number(summary?.unresolvedCount || 0) +
    Number(summary?.ambiguousCount || 0) +
    Number(summary?.pendingVerificationCount || 0) +
    Number(summary?.invalidNumberCount || 0);
  if (pending > 0) {
    return `Live Map Ready | ${verified.toLocaleString()} verified trains | ${pending.toLocaleString()} pending verification`;
  }
  return `Live Map Ready | ${verified.toLocaleString()} verified trains`;
}

/**
 * Atomically classify and validate every active live train instance against
 * the merged verified classification registry under the resilient
 * verified-publication model.
 *
 * Guarantees:
 * - Zero guessing for unknown trains (never silently assigns Express or Others).
 * - Zero grey markers: `verifiedTrains` / `classifiedTrains` contain ONLY
 *   verified, palette-matched trains (`VERIFIED` or `VERIFIED_WITH_UPDATED_METADATA`).
 * - A single unknown, invalid, ambiguous, or pending record NEVER blocks
 *   publication of independently verified trains (`canPublishVerified: true`).
 * - `allValid` remains strictly `true` only when every eligible record resolves cleanly.
 * - Preserves leading-zero train numbers, concurrent multi-day instances,
 *   exact `7-SPL 3` Matheran shuttle exclusion, and session immutability
 *   unless `allowReclassify: true` is passed for a verified registry refresh.
 * - Never auto-changes a verified category solely from Loko `typeId`.
 */
export function classifyAndValidateLiveSnapshot(
  normalizedTrains,
  categoryMap,
  {
    prevByInstanceId = new Map(),
    stableCache = new Map(),
    sourceByTrain = {},
    allowReclassify = false,
    nowMs = Date.now(),
    todayIst = null,
    staleThresholdMs = STALE_FEED_THRESHOLD_MS,
  } = {}
) {
  const list = Array.isArray(normalizedTrains) ? normalizedTrains : [];
  const catMap = categoryMap && typeof categoryMap === "object" ? categoryMap : {};

  const verifiedTrains = [];
  const provisionalTrains = [];
  const updatedMetadataTrains = [];
  const unresolvedTrains = [];
  const ambiguousTrains = [];
  const pendingVerificationRecords = [];
  const inactiveExcludedRecords = [];
  const duplicateIds = [];
  const colorMismatches = [];
  const invalidNumbers = [];
  const excludedNonStandardRecords = [];
  const detectedChanges = [];
  const seenInstanceIds = new Set();
  const categoryCounts = {};

  let backendClassifiedCount = 0;
  let localFallbackCount = 0;
  let sessionPreservedCount = 0;
  let stationaryActiveCount = 0;
  let detectedRenumberingCount = 0;
  let detectedCategoryChangeCount = 0;

  for (let i = 0; i < list.length; i += 1) {
    const t = list[i];
    const rawTrainNo = t?.trainNumber ?? t?.train_number ?? null;
    const tn = normalizeTrainNumberKey(rawTrainNo);
    if (!tn) {
      const rawTrimmed = String(rawTrainNo ?? "").trim();
      const rawDate =
        t?.journeyDate ||
        t?.journey_date ||
        resolveJourneyDate({
          journey_date: t?.journeyDate ?? t?.journey_date,
          day_offset: t?.dayOffset ?? t?.day_offset,
          observation_timestamp: t?.observationTimestamp ?? t?.observation_timestamp,
          feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp,
        }).resolvedJourneyDate ||
        null;
      const rawInstanceId = rawTrimmed
        ? computeLiveTrainInstanceId({
            train_number: rawTrimmed,
            journey_date: rawDate,
            day_offset: t?.dayOffset ?? t?.day_offset,
          })
        : `invalid_index_${i}`;
      const normCopy = t && typeof t === "object" ? { ...t } : null;
      if (normCopy && "rawRecord" in normCopy) {
        delete normCopy.rawRecord;
      }

      // Explicitly exclude verified non-standard heritage shuttle identifiers
      // (e.g. "7-SPL 3", ANLG<->MAE, type_id=9) from conventional numeric
      // validation while retaining complete untruncated diagnostics.
      if (isNonStandardShuttleRecord(rawTrainNo, t)) {
        excludedNonStandardRecords.push({
          index: i,
          raw_train_number: rawTrainNo,
          train_number: rawTrimmed,
          instance_id: rawInstanceId,
          record_status: RECORD_STATUSES.NON_STANDARD_EXCLUDED,
          verification_status: RECORD_STATUSES.NON_STANDARD_EXCLUDED,
          type_id: t?.typeId ?? t?.type_id ?? null,
          current_station: t?.currentStation ?? t?.current_station ?? null,
          next_station: t?.nextStation ?? t?.next_station ?? null,
          journey_date: rawDate,
          day_offset: t?.dayOffset ?? t?.day_offset ?? null,
          latitude: t?.latitude ?? null,
          longitude: t?.longitude ?? null,
          speed: t?.speed ?? null,
          bearing: t?.bearing ?? null,
          delay_minutes: t?.delayMinutes ?? t?.delay_minutes ?? null,
          is_live: t?.isLive ?? t?.is_live ?? null,
          departed: t?.departed ?? null,
          feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp ?? null,
          raw_loko_record: t?.rawRecord ?? null,
          normalized_record: normCopy,
          exclusion_reason: "NON_STANDARD_HERITAGE_SHUTTLE_IDENTIFIER",
          reason: "NON_STANDARD_HERITAGE_SHUTTLE_IDENTIFIER",
        });
        continue;
      }

      const regExact = rawTrimmed && catMap[rawTrimmed] ? catMap[rawTrimmed] : null;
      invalidNumbers.push({
        index: i,
        raw: rawTrainNo,
        raw_train_number: rawTrainNo,
        train_number: rawTrimmed,
        normalized_train_number: "",
        instance_id: rawInstanceId,
        record_status: RECORD_STATUSES.INVALID_IDENTIFIER,
        verification_status: RECORD_STATUSES.INVALID_IDENTIFIER,
        train_name: t?.trainName ?? t?.train_name ?? regExact?.train_name ?? null,
        train_type: t?.trainType ?? t?.train_type ?? t?.trainCategory ?? t?.train_category ?? null,
        type_id: t?.typeId ?? t?.type_id ?? null,
        source_station_name: t?.sourceStationName ?? t?.source_station_name ?? regExact?.source_station_name ?? null,
        destination_station_name: t?.destinationStationName ?? t?.destination_station_name ?? regExact?.destination_station_name ?? null,
        current_station: t?.currentStation ?? t?.current_station ?? null,
        next_station: t?.nextStation ?? t?.next_station ?? null,
        journey_date: rawDate,
        day_offset: t?.dayOffset ?? t?.day_offset ?? null,
        latitude: t?.latitude ?? null,
        longitude: t?.longitude ?? null,
        speed: t?.speed ?? null,
        bearing: t?.bearing ?? null,
        delay_minutes: t?.delayMinutes ?? t?.delay_minutes ?? null,
        is_live: t?.isLive ?? t?.is_live ?? null,
        departed: t?.departed ?? null,
        feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp ?? null,
        raw_loko_record: t?.rawRecord ?? null,
        normalized_record: normCopy,
        registry_lookup_result: regExact,
        service_identity: regExact?.service_identity ?? null,
        alias_info: regExact?.current_train_number
          ? {
              current_train_number: regExact.current_train_number,
              is_historical_alias: Boolean(regExact.is_historical_alias),
            }
          : null,
        display_category: regExact?.display_category ?? null,
        service_type: regExact?.service_type ?? null,
        train_color: regExact?.category_color ?? null,
        failing_field: "train_number",
        reason: "FAILED_NUMERIC_TRAIN_NUMBER_FORMAT",
        validation_error: `Train number "${rawTrainNo ?? ""}" failed /^\\d{4,6}$/ format validation`,
      });
      continue;
    }

    const resolvedDate =
      t?.journeyDate ||
      t?.journey_date ||
      resolveJourneyDate({
        journey_date: t?.journeyDate ?? t?.journey_date,
        day_offset: t?.dayOffset ?? t?.day_offset,
        observation_timestamp: t?.observationTimestamp ?? t?.observation_timestamp,
        feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp,
      }).resolvedJourneyDate ||
      null;

    const instanceKey = computeLiveTrainInstanceId({
      train_number: tn,
      journey_date: resolvedDate,
      day_offset: t?.dayOffset ?? t?.day_offset,
    });

    if (seenInstanceIds.has(instanceKey)) {
      duplicateIds.push(instanceKey);
      continue;
    }
    seenInstanceIds.add(instanceKey);

    // Live Map Tracking Eligibility check:
    // Prioritize ONLY currently operating / stationary-active trains for
    // Live Map publication and active unresolved verification.
    // Inactive, stale, completed, cancelled, or historical records NEVER
    // block readiness and NEVER enter the active unresolved verification queue.
    const eligibility = evaluateLiveTrackingEligibility(
      {
        ...t,
        journey_date: resolvedDate,
      },
      { nowMs, todayIst, staleThresholdMs }
    );
    if (!eligibility.isEligibleForLiveMap) {
      inactiveExcludedRecords.push({
        train_number: tn,
        instance_id: instanceKey,
        journey_date: resolvedDate,
        eligibility_state: eligibility.state,
        reason: eligibility.reason,
        is_live: t?.isLive ?? t?.is_live ?? null,
        departed: t?.departed ?? null,
        speed: t?.speed ?? null,
        current_station: t?.currentStation ?? t?.current_station ?? null,
        next_station: t?.nextStation ?? t?.next_station ?? null,
        feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp ?? null,
        observation_timestamp: t?.observationTimestamp ?? t?.observation_timestamp ?? null,
      });
      continue;
    }
    if (eligibility.isStationaryActive) {
      stationaryActiveCount += 1;
    }

    const prevItem = prevByInstanceId.get(instanceKey) || null;
    const stableCached = stableCache.get(tn) || null;
    const verified = catMap[tn] || null;
    const srcTag = sourceByTrain[tn] || (verified ? "REGISTRY" : "NONE");

    // Isolate ambiguous identities explicitly — never guess or render grey
    if (
      verified &&
      (verified.is_ambiguous === true ||
        verified.allow_classification_inheritance === false ||
        String(verified.verification_status || "").toUpperCase() === RECORD_STATUSES.AMBIGUOUS_IDENTITY)
    ) {
      ambiguousTrains.push({
        train_number: tn,
        instance_id: instanceKey,
        journey_date: resolvedDate,
        record_status: RECORD_STATUSES.AMBIGUOUS_IDENTITY,
        verification_status: RECORD_STATUSES.AMBIGUOUS_IDENTITY,
        reason: verified.ambiguity_reason || "AMBIGUOUS_SERVICE_IDENTITY",
        train_name: verified.train_name || t?.trainName || "",
        type_id: t?.typeId ?? t?.type_id ?? null,
        current_station: t?.currentStation ?? t?.current_station ?? null,
        next_station: t?.nextStation ?? t?.next_station ?? null,
        latitude: t?.latitude ?? null,
        longitude: t?.longitude ?? null,
        feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp ?? null,
        candidate_identities: verified.service_identity
          ? [{ service_identity: verified.service_identity }]
          : [],
      });
      continue;
    }

    // Isolate entries explicitly marked PENDING_VERIFICATION or UNVERIFIED
    const vStatusUpper = String(verified?.verification_status || "").toUpperCase();
    if (
      verified &&
      (vStatusUpper === RECORD_STATUSES.PENDING_VERIFICATION || vStatusUpper === "UNVERIFIED")
    ) {
      pendingVerificationRecords.push({
        train_number: tn,
        instance_id: instanceKey,
        journey_date: resolvedDate,
        record_status: RECORD_STATUSES.PENDING_VERIFICATION,
        verification_status: RECORD_STATUSES.PENDING_VERIFICATION,
        reason: verified.pending_reason || "AWAITING_AUTHORITATIVE_VERIFICATION",
        train_name: verified.train_name || t?.trainName || "",
        type_id: t?.typeId ?? t?.type_id ?? null,
        current_station: t?.currentStation ?? t?.current_station ?? null,
        next_station: t?.nextStation ?? t?.next_station ?? null,
        latitude: t?.latitude ?? null,
        longitude: t?.longitude ?? null,
        feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp ?? null,
        candidate_categories: verified.category ? [verified.category] : [],
      });
      continue;
    }

    const hasLockedPrev =
      !allowReclassify &&
      prevItem &&
      prevItem.enrichment_status === "RESOLVED" &&
      prevItem.train_category &&
      APPROVED_SET.has(prevItem.train_category) &&
      prevItem.train_color === TRAIN_CATEGORY_COLORS[prevItem.train_category]?.color;

    let merged;
    let metadataChangedReason = null;
    if (hasLockedPrev) {
      // Session immutability: keep exact previously verified classification & color,
      // updating ONLY live positional/operational telemetry.
      sessionPreservedCount += 1;
      const incomingTypeId = t?.typeId ?? t?.type_id ?? null;
      if (
        prevItem.provider_type_id != null &&
        incomingTypeId != null &&
        String(prevItem.provider_type_id) !== String(incomingTypeId)
      ) {
        metadataChangedReason = "FEED_TYPE_ID_CHANGED_NEEDS_CORROBORATION";
        detectedCategoryChangeCount += 1;
        detectedChanges.push({
          event_type: CHANGE_EVENT_TYPES.CATEGORY_CHANGE,
          train_number: tn,
          instance_id: instanceKey,
          service_identity: prevItem.service_identity || tn,
          current_verified_category: prevItem.train_category,
          previous_type_id: prevItem.provider_type_id,
          observed_type_id: incomingTypeId,
          auto_reclassified: false,
          verification_status: RECORD_STATUSES.PENDING_VERIFICATION,
          reason: metadataChangedReason,
        });
      }
      merged = {
        ...prevItem,
        instance_id: instanceKey,
        train_number: tn,
        journey_date: resolvedDate || prevItem.journey_date,
        day_offset: t?.dayOffset ?? t?.day_offset ?? prevItem.day_offset ?? null,
        feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp ?? prevItem.feed_timestamp ?? null,
        observation_timestamp:
          t?.observationTimestamp ?? t?.observation_timestamp ?? prevItem.observation_timestamp ?? null,
        departed: t?.departed ?? prevItem.departed ?? null,
        latitude: t?.latitude,
        longitude: t?.longitude,
        bearing: t?.bearing ?? prevItem.bearing ?? null,
        delay_minutes: t?.delayMinutes ?? t?.delay_minutes ?? prevItem.delay_minutes ?? null,
        is_live: t?.isLive ?? t?.is_live ?? prevItem.is_live ?? null,
        current_station: t?.currentStation ?? t?.current_station ?? prevItem.current_station ?? null,
        current_kilometre:
          t?.currentKilometre ?? t?.current_kilometre ?? prevItem.current_kilometre ?? null,
        next_station: t?.nextStation ?? t?.next_station ?? prevItem.next_station ?? null,
        next_kilometre: t?.nextKilometre ?? t?.next_kilometre ?? prevItem.next_kilometre ?? null,
        speed: t?.speed ?? prevItem.speed ?? null,
        provider_type_id: prevItem.provider_type_id ?? incomingTypeId,
        is_stale: false,
      };
    } else {
      const nextRaw = {
        provider: "LOKO",
        instance_id: instanceKey,
        train_number: tn,
        train_name: "",
        source_station_name: "",
        destination_station_name: "",
        train_category: null,
        journey_date: resolvedDate,
        day_offset: t?.dayOffset ?? t?.day_offset ?? null,
        feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp ?? null,
        observation_timestamp: t?.observationTimestamp ?? t?.observation_timestamp ?? null,
        departed: t?.departed ?? null,
        latitude: t?.latitude,
        longitude: t?.longitude,
        bearing: t?.bearing ?? null,
        delay_minutes: t?.delayMinutes ?? t?.delay_minutes ?? null,
        is_live: t?.isLive ?? t?.is_live ?? null,
        current_station: t?.currentStation ?? t?.current_station ?? null,
        current_kilometre: t?.currentKilometre ?? t?.current_kilometre ?? null,
        next_station: t?.nextStation ?? t?.next_station ?? null,
        next_kilometre: t?.nextKilometre ?? t?.next_kilometre ?? null,
        speed: t?.speed ?? null,
        provider_type_id: t?.typeId ?? t?.type_id ?? null,
        is_stale: false,
      };

      merged = mergeLiveTrainMetadata(prevItem, nextRaw, {
        verifiedEntry: verified,
        cachedEntry: stableCached,
        catStatus: "READY",
      });

      // Preserve exact provenance and durable service-identity metadata
      if (verified?.service_identity) {
        merged.service_identity = verified.service_identity;
      }
      if (verified?.current_train_number) {
        merged.current_train_number = verified.current_train_number;
      }
      if (typeof verified?.is_historical_alias === "boolean") {
        merged.is_historical_alias = verified.is_historical_alias;
        if (verified.is_historical_alias) {
          detectedRenumberingCount += 1;
          detectedChanges.push({
            event_type: CHANGE_EVENT_TYPES.NUMBER_CHANGE,
            train_number: tn,
            service_identity: verified.service_identity || tn,
            from_train_number: tn,
            to_train_number: verified.current_train_number || tn,
            verification_status: verified.verification_status || "VERIFIED",
          });
        }
      }
      if (verified?.classification_source) {
        merged.classification_source = verified.classification_source;
      }
      if (verified?.verification_status) {
        merged.verification_status = verified.verification_status;
      }
      if (verified?.confidence) {
        merged.confidence = verified.confidence;
      }
      if (Number(verified?.pending_update_count || 0) > 0) {
        metadataChangedReason = "PENDING_VERIFICATION_UPDATE_AVAILABLE";
      }

      // Detect controlled verified category/service-type changes across refreshes
      if (
        allowReclassify &&
        prevItem &&
        prevItem.enrichment_status === "RESOLVED" &&
        merged.enrichment_status === "RESOLVED"
      ) {
        if (prevItem.train_category && merged.train_category && prevItem.train_category !== merged.train_category) {
          detectedCategoryChangeCount += 1;
          detectedChanges.push({
            event_type: CHANGE_EVENT_TYPES.CATEGORY_CHANGE,
            train_number: tn,
            service_identity: merged.service_identity || tn,
            from_category: prevItem.train_category,
            to_category: merged.train_category,
            from_service_type: prevItem.service_type || null,
            to_service_type: merged.service_type || null,
            auto_reclassified: true,
            verification_status: merged.verification_status || "VERIFIED",
          });
        } else if (prevItem.service_type && merged.service_type && prevItem.service_type !== merged.service_type) {
          detectedCategoryChangeCount += 1;
          detectedChanges.push({
            event_type: CHANGE_EVENT_TYPES.SERVICE_TYPE_CHANGE,
            train_number: tn,
            service_identity: merged.service_identity || tn,
            from_service_type: prevItem.service_type,
            to_service_type: merged.service_type,
            auto_reclassified: true,
            verification_status: merged.verification_status || "VERIFIED",
          });
        }
      }

      // Enforce canonical color match strictly from approved palette
      if (
        verified?.category_color &&
        merged.train_category &&
        verified.category_color.toUpperCase() !== TRAIN_CATEGORY_COLORS[merged.train_category]?.color?.toUpperCase()
      ) {
        colorMismatches.push({
          train_number: tn,
          instance_id: instanceKey,
          category: merged.train_category,
          expected_color: TRAIN_CATEGORY_COLORS[merged.train_category]?.color,
          actual_color: verified.category_color,
        });
      }
    }

    const cat = merged.train_category;
    const expectedColor = cat && TRAIN_CATEGORY_COLORS[cat]?.color;
    // When session immutability kept the previously verified category/color,
    // do NOT flag the incoming mutated map's color as a mismatch against the locked color.
    const hasColorMismatch = Boolean(
      !hasLockedPrev &&
        verified?.category_color &&
        cat &&
        expectedColor &&
        verified.category_color.toUpperCase() !== expectedColor.toUpperCase()
    );
    const isResolvedValid =
      !hasColorMismatch &&
      merged.enrichment_status === "RESOLVED" &&
      Boolean(cat) &&
      APPROVED_SET.has(cat) &&
      Boolean(merged.display_category) &&
      Boolean(merged.service_type) &&
      Boolean(merged.classification_source) &&
      merged.train_color === expectedColor &&
      merged.train_color !== UNRESOLVED_TRAIN_COLOR;

    if (!isResolvedValid) {
      if (!hasColorMismatch && expectedColor && merged.train_color !== expectedColor) {
        colorMismatches.push({
          train_number: tn,
          instance_id: instanceKey,
          category: cat,
          expected_color: expectedColor,
          actual_color: merged.train_color,
        });
      }
      unresolvedTrains.push({
        train_number: tn,
        instance_id: instanceKey,
        journey_date: resolvedDate,
        record_status: RECORD_STATUSES.PROVISIONAL_UNVERIFIED,
        verification_status: RECORD_STATUSES.PROVISIONAL_UNVERIFIED,
        train_name: merged.train_name || "",
        train_category: cat || null,
        train_color: merged.train_color || UNRESOLVED_TRAIN_COLOR,
        enrichment_status: merged.enrichment_status || "UNKNOWN",
        type_id: t?.typeId ?? t?.type_id ?? null,
        current_station: t?.currentStation ?? t?.current_station ?? null,
        next_station: t?.nextStation ?? t?.next_station ?? null,
        latitude: t?.latitude ?? null,
        longitude: t?.longitude ?? null,
        feed_timestamp: t?.feedTimestamp ?? t?.feed_timestamp ?? null,
        reason: hasColorMismatch
          ? "CATEGORY_COLOR_MISMATCH"
          : "NOT_FOUND_IN_VERIFIED_REGISTRY_OR_ALIASES",
        eligibility_state: eligibility.state,
        eligibility_reason: eligibility.reason,
        is_live: t?.isLive ?? t?.is_live ?? null,
        departed: t?.departed ?? null,
        speed: t?.speed ?? null,
        observation_timestamp: t?.observationTimestamp ?? t?.observation_timestamp ?? null,
      });
      // Immediately render eligible live trains provisionally as Others (#FF7043)
      // so trackable trains never disappear while awaiting background verification.
      // Never falsely marked as verified; never inserted into canonical registry.
      provisionalTrains.push(
        buildProvisionalRecord(
          t,
          tn,
          instanceKey,
          resolvedDate,
          eligibility,
          hasColorMismatch ? "CATEGORY_COLOR_MISMATCH" : "NOT_FOUND_IN_VERIFIED_REGISTRY_OR_ALIASES",
          merged.train_name || ""
        )
      );
      categoryCounts.Others = (categoryCounts.Others || 0) + 1;
      continue;
    }

    const recordStatus = metadataChangedReason
      ? RECORD_STATUSES.VERIFIED_WITH_UPDATED_METADATA
      : RECORD_STATUSES.VERIFIED;
    merged.record_status = recordStatus;
    merged.tracking_eligibility = eligibility.state;
    if (metadataChangedReason) {
      merged.metadata_update_reason = metadataChangedReason;
      updatedMetadataTrains.push({
        train_number: tn,
        instance_id: instanceKey,
        reason: metadataChangedReason,
        verified_category: cat,
      });
    }

    categoryCounts[cat] = (categoryCounts[cat] || 0) + 1;
    if (srcTag === "BACKEND" || srcTag === "BACKEND_AND_LOCAL" || srcTag === "BACKEND_PREFERRED") {
      backendClassifiedCount += 1;
    } else if (srcTag === "LOCAL_FALLBACK" || srcTag === "LOCAL_OFFLINE" || srcTag === "LOCAL_PREFERRED") {
      localFallbackCount += 1;
    }
    if (!stableCache.has(tn) || allowReclassify) {
      stableCache.set(tn, {
        train_name: merged.train_name,
        source_station_name: merged.source_station_name,
        destination_station_name: merged.destination_station_name,
        train_category: merged.train_category,
        display_category: merged.display_category,
        service_type: merged.service_type,
      });
    }

    // ONLY verified, palette-matched trains enter verifiedTrains / classifiedTrains
    verifiedTrains.push(merged);
  }

  const allValid =
    invalidNumbers.length === 0 &&
    duplicateIds.length === 0 &&
    colorMismatches.length === 0 &&
    unresolvedTrains.length === 0 &&
    ambiguousTrains.length === 0 &&
    pendingVerificationRecords.length === 0;

  // Resilient non-blocking publication model:
  // Verified trains render with verified colors; eligible unverified live trains
  // render immediately as provisional Others (#FF7043) pending background verification.
  const publishableTrains = [...verifiedTrains, ...provisionalTrains];
  const eligibleCount =
    list.length - excludedNonStandardRecords.length - inactiveExcludedRecords.length;
  const canPublishVerified =
    publishableTrains.length > 0 || (eligibleCount === 0 && allValid);

  const diagnosticQueue = [
    ...unresolvedTrains,
    ...ambiguousTrains,
    ...pendingVerificationRecords,
    ...invalidNumbers,
  ];

  const summary = {
    totalInstances: list.length,
    eligibleInstances: eligibleCount,
    excludedNonStandardCount: excludedNonStandardRecords.length,
    inactiveExcludedCount: inactiveExcludedRecords.length,
    stationaryActiveCount,
    classifiedCount: verifiedTrains.length,
    verifiedCount: verifiedTrains.length,
    provisionalCount: provisionalTrains.length,
    publishedTotalCount: publishableTrains.length,
    updatedMetadataCount: updatedMetadataTrains.length,
    backendClassifiedCount,
    localFallbackCount,
    sessionPreservedCount,
    unresolvedCount: unresolvedTrains.length,
    ambiguousCount: ambiguousTrains.length,
    pendingVerificationCount: pendingVerificationRecords.length,
    duplicateCount: duplicateIds.length,
    colorMismatchCount: colorMismatches.length,
    invalidNumberCount: invalidNumbers.length,
    detectedChangesCount: detectedChanges.length,
    detectedRenumberingCount,
    detectedCategoryChangeCount,
    categoryCounts,
  };

  return {
    allValid,
    canPublishVerified,
    statusLabel: formatResilientStatusLabel(summary),
    verifiedTrains,
    provisionalTrains,
    publishableTrains,
    classifiedTrains: publishableTrains,
    updatedMetadataTrains,
    unresolvedTrains,
    ambiguousTrains,
    pendingVerificationRecords,
    inactiveExcludedRecords,
    duplicateIds,
    colorMismatches,
    invalidNumbers,
    excludedNonStandardRecords,
    diagnosticQueue,
    detectedChanges,
    summary,
  };
}
