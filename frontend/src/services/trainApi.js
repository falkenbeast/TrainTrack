import api from "./api";
import { searchLokoTrains } from "./lokoApiService";
import { normalizeLokoTrainSearch } from "../utils/lokoNormalizer";
import { resolveTrainCategory } from "../utils/trainColors";

import { mergeCategoryMaps } from "../utils/classificationGate";
import { APPROVED_TRAIN_CATEGORIES, TRAIN_CATEGORY_COLORS } from "../utils/trainColors";

const CATEGORY_MAP_STORAGE_KEY = "tt_verified_cat_map_v12";
const CATEGORY_MAP_MIN_VERIFIED_COUNT = 16051;
const CATEGORY_MAP_MIN_VERSION = "2027.01.6";
const CATEGORY_MAP_TTL_MS = 24 * 60 * 60 * 1000;

const CAT_TO_IDX = Object.fromEntries(APPROVED_TRAIN_CATEGORIES.map((c, i) => [c, i]));
const STATUS_LIST = ["VERIFIED", "CORROBORATED", "CONFLICT_RESOLVED"];
const CONF_LIST = ["HIGH", "MEDIUM", "LOW"];

function compactMapForStorage(map) {
  const srcTable = [];
  const srcIdxMap = new Map();
  const svcTable = [];
  const svcIdxMap = new Map();
  const rows = {};
  for (const [tn, e] of Object.entries(map || {})) {
    if (!e || typeof e !== "object") continue;
    const catIdx = CAT_TO_IDX[e.category];
    if (catIdx === undefined) continue;
    const src = e.classification_source || e.evidence_source || "VERIFIED_REGISTRY";
    let si = srcIdxMap.get(src);
    if (si === undefined) {
      si = srcTable.length;
      srcIdxMap.set(src, si);
      srcTable.push(src);
    }
    const svc = e.service_type || e.category;
    let vi = svcIdxMap.get(svc);
    if (vi === undefined) {
      vi = svcTable.length;
      svcIdxMap.set(svc, vi);
      svcTable.push(svc);
    }
    const stIdx = Math.max(0, STATUS_LIST.indexOf(String(e.verification_status || "VERIFIED").toUpperCase()));
    const cfIdx = Math.max(0, CONF_LIST.indexOf(String(e.confidence || "MEDIUM").toUpperCase()));
    const nm = e.train_name || "";
    const o = e.source_station_name || "";
    const d = e.destination_station_name || "";
    rows[tn] = o || d ? [catIdx, vi, si, stIdx, cfIdx, nm, o, d] : nm ? [catIdx, vi, si, stIdx, cfIdx, nm] : [catIdx, vi, si, stIdx, cfIdx];
  }
  return { srcTable, svcTable, rows };
}

function hydrateMapFromStorage(packed, registryVersion) {
  if (!packed || !Array.isArray(packed.srcTable) || !Array.isArray(packed.svcTable) || !packed.rows) {
    return null;
  }
  const out = {};
  for (const [tn, row] of Object.entries(packed.rows)) {
    if (!Array.isArray(row) || row.length < 5) continue;
    const cat = APPROVED_TRAIN_CATEGORIES[row[0]];
    if (!cat) continue;
    const svc = packed.svcTable[row[1]] || cat;
    const src = packed.srcTable[row[2]] || "VERIFIED_REGISTRY";
    const status = STATUS_LIST[row[3]] || "VERIFIED";
    const conf = CONF_LIST[row[4]] || "MEDIUM";
    out[tn] = {
      category: cat,
      category_color: TRAIN_CATEGORY_COLORS[cat].color,
      display_category: cat,
      service_type: svc,
      train_name: row[5] || "",
      source_station_name: row[6] || "",
      destination_station_name: row[7] || "",
      classification_source: src,
      evidence_source: src,
      verification_status: status,
      confidence: conf,
      registry_version: registryVersion,
    };
  }
  return out;
}

function isVersionAtLeast(version, minVersion) {
  const pa = String(version || "").split(".").map((n) => Number(n) || 0);
  const pb = String(minVersion || "").split(".").map((n) => Number(n) || 0);
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i += 1) {
    const da = pa[i] || 0;
    const db = pb[i] || 0;
    if (da !== db) return da > db;
  }
  return true;
}

let verifiedCategoryMapCache = null;
let verifiedCategoryMetaCache = null;
let verifiedCategoryMapPromise = null;
let registryOverlayPromise = null;

async function loadRegistryOverlayWithMeta() {
  if (!registryOverlayPromise) {
    registryOverlayPromise = import("../data/verifiedRegistryOverlay.json")
      .then((mod) => {
        const root = mod?.default ?? mod ?? {};
        const data = root?.data && typeof root.data === "object" ? root.data : {};
        return {
          data,
          version: String(root?.version || "").trim() || "unknown",
          count: Object.keys(data).length,
          generatedAt: root?.generated_at || null,
        };
      })
      .catch(() => ({
        data: {},
        version: "unavailable",
        count: 0,
        generatedAt: null,
      }));
  }
  return registryOverlayPromise;
}

function readCategoryMapStorage() {
  for (const store of [
    typeof localStorage !== "undefined" ? localStorage : null,
    typeof sessionStorage !== "undefined" ? sessionStorage : null,
  ]) {
    if (!store) continue;
    try {
      const raw = store.getItem(CATEGORY_MAP_STORAGE_KEY);
      if (!raw) continue;
      const parsed = JSON.parse(raw);
      const savedAt = Number(parsed?.savedAt || 0);
      const versionStr = String(parsed?.registryVersion || "").trim();
      const hasValidVersion = Boolean(versionStr) && isVersionAtLeast(versionStr, CATEGORY_MAP_MIN_VERSION);
      if (hasValidVersion && Date.now() - savedAt < CATEGORY_MAP_TTL_MS) {
        const hydrated = parsed?.packed
          ? hydrateMapFromStorage(parsed.packed, versionStr)
          : parsed?.data && typeof parsed.data === "object"
          ? parsed.data
          : null;
        const count = hydrated ? Object.keys(hydrated).length : 0;
        if (hydrated && count >= CATEGORY_MAP_MIN_VERIFIED_COUNT) {
          const sampleKeys = Object.keys(hydrated).slice(0, 5);
          const sampleValid = sampleKeys.every((k) => {
            const e = hydrated[k];
            return e && typeof e === "object" && Boolean(e.category) && Boolean(e.display_category) && Boolean(e.service_type) && Boolean(e.category_color);
          });
          if (sampleValid) {
            return {
              data: hydrated,
              meta: {
                ...(parsed.meta || {}),
                fromCache: true,
                registryVersion: versionStr,
                mergedCount: count,
              },
            };
          }
        }
      }
    } catch {
      // Ignore storage parse/access errors
    }
  }
  return null;
}

function writeCategoryMapStorage(map, meta) {
  const payload = JSON.stringify({
    savedAt: Date.now(),
    registryVersion: meta?.registryVersion || "unknown",
    meta: {
      backendOk: Boolean(meta?.backendOk),
      backendCount: Number(meta?.backendCount || 0),
      backendVersion: meta?.backendVersion || null,
      backendSource: meta?.backendSource || null,
      overlayCount: Number(meta?.overlayCount || 0),
      overlayVersion: meta?.overlayVersion || null,
      mergedCount: Number(meta?.mergedCount || Object.keys(map).length),
      consistencyMismatchCount: Number(meta?.consistencyMismatchCount || 0),
    },
    packed: compactMapForStorage(map),
  });
  try {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(CATEGORY_MAP_STORAGE_KEY, payload);
      return;
    }
  } catch {
    // Fall back to sessionStorage if localStorage quota is exceeded
  }
  try {
    if (typeof sessionStorage !== "undefined") {
      sessionStorage.setItem(CATEGORY_MAP_STORAGE_KEY, payload);
    }
  } catch {
    // Ignore storage quota issues
  }
}

export function getCachedVerifiedCategoryMapSync() {
  if (verifiedCategoryMapCache) {
    return verifiedCategoryMapCache;
  }
  const stored = readCategoryMapStorage();
  if (stored) {
    verifiedCategoryMapCache = stored.data;
    verifiedCategoryMetaCache = stored.meta;
    return verifiedCategoryMapCache;
  }
  return null;
}

export const getVerifiedCategoryMapWithMeta = async (signalOrOptions) => {
  const isOpts =
    signalOrOptions &&
    typeof signalOrOptions === "object" &&
    !(typeof AbortSignal !== "undefined" && signalOrOptions instanceof AbortSignal) &&
    !("aborted" in signalOrOptions);
  const signal = isOpts ? signalOrOptions.signal : signalOrOptions;
  const forceRefresh = isOpts ? Boolean(signalOrOptions.forceRefresh) : false;

  if (!forceRefresh) {
    const cached = getCachedVerifiedCategoryMapSync();
    if (
      cached &&
      Object.keys(cached).length >= CATEGORY_MAP_MIN_VERIFIED_COUNT &&
      verifiedCategoryMetaCache?.registryVersion &&
      verifiedCategoryMetaCache?.backendOk
    ) {
      return { map: cached, meta: verifiedCategoryMetaCache };
    }
  }
  if (forceRefresh) {
    verifiedCategoryMapCache = null;
    verifiedCategoryMetaCache = null;
    verifiedCategoryMapPromise = null;
  }
  if (!verifiedCategoryMapPromise) {
    verifiedCategoryMapPromise = Promise.all([
      api
        .get("/trains/categories/map", {
          params: { compact: true },
          timeout: 8000,
          signal,
        })
        .then((res) => {
          const body = res?.data || {};
          const mapData = body?.data && typeof body.data === "object" ? body.data : {};
          const readyFlag = body?.registry_ready !== false;
          return {
            ok: Boolean(body?.success && readyFlag && Object.keys(mapData).length > 0),
            map: mapData,
            version: String(body?.registry_version || "").trim() || null,
            source: body?.source || null,
            readiness: body?.readiness || null,
            error: null,
          };
        })
        .catch((err) => ({
          ok: false,
          map: {},
          version: null,
          source: null,
          readiness: null,
          error: err?.message || "Backend category map request failed",
        })),
      loadRegistryOverlayWithMeta(),
    ])
      .then(([backendRes, overlay]) => {
        const mergedResult = mergeCategoryMaps(backendRes.map, overlay.data, {
          backendVersion: backendRes.version,
          overlayVersion: overlay.version,
          backendOk: backendRes.ok,
          returnMeta: true,
        });
        const mergedMap = mergedResult.map;
        const mergedCount = Object.keys(mergedMap).length;
        const meta = {
          backendOk: backendRes.ok,
          backendError: backendRes.error,
          backendCount: Object.keys(backendRes.map).length,
          backendVersion: backendRes.version,
          backendSource: backendRes.source,
          overlayCount: overlay.count,
          overlayVersion: overlay.version,
          registryVersion:
            mergedResult.registryVersion || backendRes.version || overlay.version || "unknown",
          mergedCount,
          sourceByTrain: mergedResult.sourceByTrain,
          consistencyMismatches: mergedResult.consistencyMismatches,
          consistencyMismatchCount: mergedResult.consistencyMismatches.length,
          fromCache: false,
        };
        // Persist only complete maps matching current version
        if (mergedCount >= CATEGORY_MAP_MIN_VERIFIED_COUNT && meta.registryVersion !== "unavailable") {
          verifiedCategoryMapCache = mergedMap;
          verifiedCategoryMetaCache = meta;
          writeCategoryMapStorage(mergedMap, meta);
        }
        return { map: mergedMap, meta };
      })
      .finally(() => {
        verifiedCategoryMapPromise = null;
      });
  }
  return verifiedCategoryMapPromise;
};

export const getVerifiedCategoryMap = async (signalOrOptions) => {
  const { map } = await getVerifiedCategoryMapWithMeta(signalOrOptions);
  return map;
};

export const classifyTrainsBatch = async (
  trainNumbers,
  { signal, observations = null, asOfDate = null } = {}
) => {
  const list = Array.isArray(trainNumbers) ? trainNumbers : [];
  if (!list.length) {
    return {
      ok: true,
      classifications: {},
      unresolved_train_numbers: [],
      ambiguous_train_numbers: [],
      pending_verification_train_numbers: [],
      excluded_non_standard_train_numbers: [],
      statuses: {},
      detected_changes: [],
      all_resolved: true,
      can_publish_verified: true,
    };
  }
  try {
    const payload = { train_numbers: list };
    if (asOfDate) payload.as_of_date = asOfDate;
    if (Array.isArray(observations) && observations.length > 0) {
      payload.observations = observations;
    }
    const res = await api.post("/trains/classify/batch", payload, {
      timeout: 8000,
      signal,
    });
    const body = res?.data || {};
    return {
      ok: Boolean(body?.success && body?.registry_ready !== false),
      ...body,
    };
  } catch (err) {
    return {
      ok: false,
      error: err?.message || "Batch classification request failed",
      classifications: {},
      unresolved_train_numbers: list,
      ambiguous_train_numbers: [],
      pending_verification_train_numbers: [],
      excluded_non_standard_train_numbers: [],
      statuses: {},
      detected_changes: [],
      all_resolved: false,
      can_publish_verified: false,
    };
  }
};

export const getClassificationUpdates = async (sinceSeq = 0, signal) => {
  try {
    const res = await api.get("/trains/classification/updates", {
      params: { since_seq: sinceSeq },
      timeout: 8000,
      signal,
    });
    const body = res?.data || {};
    return {
      ok: Boolean(body?.success),
      since_seq: Number(body?.since_seq || sinceSeq),
      current_seq: Number(body?.current_seq || sinceSeq),
      count: Number(body?.count || 0),
      updates: body?.updates && typeof body.updates === "object" ? body.updates : {},
    };
  } catch (err) {
    return {
      ok: false,
      error: err?.message || "Classification updates unavailable",
      since_seq: sinceSeq,
      current_seq: sinceSeq,
      count: 0,
      updates: {},
    };
  }
};

export const getClassificationDiagnostics = async (signal) => {
  try {
    const res = await api.get("/trains/classification/diagnostics", {
      timeout: 8000,
      signal,
    });
    return { ok: Boolean(res?.data?.success), ...(res?.data || {}) };
  } catch (err) {
    return { ok: false, error: err?.message || "Diagnostics unavailable" };
  }
};

export function invalidateVerifiedCategoryMapCache() {
  verifiedCategoryMapCache = null;
  verifiedCategoryMetaCache = null;
  verifiedCategoryMapPromise = null;
  for (const store of [
    typeof localStorage !== "undefined" ? localStorage : null,
    typeof sessionStorage !== "undefined" ? sessionStorage : null,
  ]) {
    if (!store) continue;
    try {
      store.removeItem(CATEGORY_MAP_STORAGE_KEY);
    } catch {
      // Ignore storage access errors
    }
  }
}

export const searchTrain = async (trainNumber, journeyDate, signal) => {
  const response = await api.post(
    "/trains/search",
    {
      train_number: trainNumber,
      journey_date: journeyDate,
    },
    { signal }
  );
  return response.data;
};

export const getActiveJourneyDate = async (trainNumber, signal) => {
  const response = await api.get(
    `/trains/${encodeURIComponent(trainNumber)}/active-journey-date`,
    { timeout: 8000, signal }
  );
  return response.data;
};

export const getTrainPosition = async (trainNumber, journeyDate, signal) => {
  const params = journeyDate ? { journey_date: journeyDate } : {};
  const response = await api.get(`/trains/${encodeURIComponent(trainNumber)}/position`, {
    params,
    timeout: 10000,
    signal,
  });
  return response.data;
};

const LOKO_SEARCH_CACHE_TTL_MS = 2 * 60 * 1000;
const lokoSearchCache = new Map();
const lokoSearchInFlight = new Map();

function normalizeDiscoveryQuery(raw) {
  return String(raw || "")
    .replace(/\s+/g, " ")
    .trim();
}

function mergeUniqueTrains(localList, remoteList, limit) {
  const seen = new Set();
  const merged = [];
  for (const item of [...localList, ...remoteList]) {
    const key = String(item?.train_number || "").trim();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    merged.push(item);
    if (merged.length >= limit) break;
  }
  return merged;
}

function fetchLokoDiscoveryDeduplicated(query, enrichCategory, signal) {
  const key = query.toLowerCase();
  const cached = lokoSearchCache.get(key);
  if (cached && cached.expiresAt > Date.now()) {
    return Promise.resolve(cached.items);
  }
  if (cached) lokoSearchCache.delete(key);

  let promise = lokoSearchInFlight.get(key);
  if (!promise) {
    promise = searchLokoTrains(query, { signal })
      .then((payload) => {
        const normalized = normalizeLokoTrainSearch(payload).map((item) =>
          enrichCategory({
            ...item,
            source: "PROVIDER_DISCOVERY",
          })
        );
        if (lokoSearchCache.size > 120) {
          const oldest = lokoSearchCache.keys().next().value;
          if (oldest) lokoSearchCache.delete(oldest);
        }
        lokoSearchCache.set(key, {
          items: normalized,
          expiresAt: Date.now() + LOKO_SEARCH_CACHE_TTL_MS,
        });
        return normalized;
      })
      .finally(() => {
        lokoSearchInFlight.delete(key);
      });
    lokoSearchInFlight.set(key, promise);
  }
  return promise;
}

export const autocompleteTrains = async (query, limit = 200, signal, options = {}) => {
  const safeLimit = Math.max(1, Math.min(Number(limit) || 200, 200));
  const cleaned = normalizeDiscoveryQuery(query);
  if (!cleaned) return { success: true, data: [] };

  const categoryMap = await getVerifiedCategoryMap(signal).catch(() => ({}));
  const enrichCategory = (item) => {
    const tn = String(item?.train_number || "").trim();
    const verified = tn ? categoryMap[tn] : null;
    const resolvedCategory = resolveTrainCategory({
      verifiedEntry: verified,
      trainName: verified?.train_name || item?.train_name,
      explicitCategory: item?.train_type || item?.train_category,
    });
    return {
      ...item,
      train_number: tn,
      train_type: resolvedCategory,
      classification_confidence: verified?.confidence || "UNVERIFIED",
    };
  };

  let localItems = [];
  try {
    const response = await api.get("/trains/catalogue/search", {
      params: { q: cleaned, limit: safeLimit },
      timeout: 8000,
      signal,
    });
    const rows = Array.isArray(response.data?.data) ? response.data.data : [];
    localItems = rows.slice(0, safeLimit).map(enrichCategory);
  } catch (err) {
    if (err?.name === "CanceledError" || err?.name === "AbortError") {
      throw err;
    }
    localItems = [];
  }

  // Decide if provider discovery fallback is needed:
  // - No local matches
  // - Query is a 4-6 digit train number (incl. leading-zero like "04214") missing exact local match
  // - Query has fewer than 5 local matches (e.g., partial special train number or name)
  const isTrainNumQuery = /^\d{4,6}$/.test(cleaned);
  const hasExactLocal =
    isTrainNumQuery &&
    localItems.some((item) => String(item.train_number || "").trim() === cleaned);
  const shouldDiscover =
    cleaned.length >= 3 &&
    (localItems.length === 0 || (isTrainNumQuery && !hasExactLocal) || localItems.length < 5);

  const onRemoteResults =
    typeof options?.onRemoteResults === "function" ? options.onRemoteResults : null;

  if (shouldDiscover && !signal?.aborted) {
    const runDiscovery = fetchLokoDiscoveryDeduplicated(cleaned, enrichCategory, signal)
      .then((remoteItems) => {
        if (signal?.aborted || !remoteItems.length) return localItems;
        const merged = mergeUniqueTrains(localItems, remoteItems, safeLimit);
        if (onRemoteResults) {
          onRemoteResults(merged);
        }
        return merged;
      })
      .catch(() => localItems);

    // Non-blocking when local results already exist; wait only if local returned empty
    if (localItems.length === 0) {
      const merged = await runDiscovery;
      return { success: true, data: merged };
    }
    if (onRemoteResults) {
      void runDiscovery;
      return { success: true, data: localItems };
    }
    const merged = await runDiscovery;
    return { success: true, data: merged };
  }

  return {
    success: true,
    data: localItems,
  };
};

export const getTrainRouteGeometry = async (trainNumber, journeyDate, signal) => {
  const params = journeyDate ? { journey_date: journeyDate } : {};
  const response = await api.get(
    `/trains/${encodeURIComponent(trainNumber)}/route-geometry`,
    {
      params,
      timeout: 15000,
      signal,
    }
  );
  return response.data;
};

export const getTrainLifecycle = async (trainNumber, params = {}, signal) => {
  const cleanParams = {};
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== undefined && v !== null && v !== "") {
      cleanParams[k] = v;
    }
  }
  const response = await api.get(
    `/trains/${encodeURIComponent(trainNumber)}/lifecycle`,
    {
      params: cleanParams,
      timeout: 8000,
      signal,
    }
  );
  return response.data?.data || null;
};
