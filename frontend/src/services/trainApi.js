import api from "./api";
import { searchLokoTrains } from "./lokoApiService";
import { normalizeLokoTrainSearch } from "../utils/lokoNormalizer";
import { resolveTrainCategory } from "../utils/trainColors";

const CATEGORY_MAP_STORAGE_KEY = "tt_verified_cat_map_v3";
const CATEGORY_MAP_TTL_MS = 24 * 60 * 60 * 1000;

let verifiedCategoryMapCache = null;
let verifiedCategoryMapPromise = null;
let registryOverlayPromise = null;

async function loadRegistryOverlay() {
  if (!registryOverlayPromise) {
    registryOverlayPromise = import("../data/verifiedRegistryOverlay.json")
      .then((mod) => {
        const data = mod?.default?.data ?? mod?.data ?? {};
        return data && typeof data === "object" ? data : {};
      })
      .catch(() => ({}));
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
      if (
        parsed &&
        typeof parsed.data === "object" &&
        parsed.data !== null &&
        Date.now() - Number(parsed.savedAt || 0) < CATEGORY_MAP_TTL_MS
      ) {
        return parsed.data;
      }
    } catch {
      // Ignore storage parse/access errors
    }
  }
  return null;
}

function writeCategoryMapStorage(map) {
  const payload = JSON.stringify({ savedAt: Date.now(), data: map });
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
    verifiedCategoryMapCache = stored;
    return verifiedCategoryMapCache;
  }
  return null;
}

export const getVerifiedCategoryMap = async (signal) => {
  const cached = getCachedVerifiedCategoryMapSync();
  if (cached) {
    return cached;
  }
  if (!verifiedCategoryMapPromise) {
    verifiedCategoryMapPromise = Promise.all([
      api
        .get("/trains/categories/map", {
          params: { compact: true },
          timeout: 10000,
          signal,
        })
        .then((res) => ({ ok: true, map: res?.data?.data || {} }))
        .catch(() => ({ ok: false, map: {} })),
      loadRegistryOverlay(),
    ])
      .then(([backendRes, overlayMap]) => {
        const backendMap = backendRes.map;
        const merged = {
          ...(backendMap && typeof backendMap === "object" ? backendMap : {}),
          ...(overlayMap && typeof overlayMap === "object" ? overlayMap : {}),
        };
        if (backendRes.ok && Object.keys(backendMap).length > 0) {
          verifiedCategoryMapCache = merged;
          writeCategoryMapStorage(merged);
        }
        return merged;
      })
      .finally(() => {
        verifiedCategoryMapPromise = null;
      });
  }
  return verifiedCategoryMapPromise;
};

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
