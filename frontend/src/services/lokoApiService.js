export const LOKO_API_BASE = "https://lokox.devh.in/api/v1";

const DEFAULT_TTL_MS = 45 * 1000;
const SCHEDULE_TTL_MS = 10 * 60 * 1000;
const SEARCH_TTL_MS = 60 * 1000;

const responseCache = new Map();
const inFlightRequests = new Map();

export class LokoApiError extends Error {
  constructor(message, { status = null, blocked = false } = {}) {
    super(message);
    this.name = "LokoApiError";
    this.status = status;
    this.blocked = blocked;
  }
}

function getCached(key) {
  const entry = responseCache.get(key);
  if (!entry) return null;
  if (Date.now() > entry.expiresAt) {
    responseCache.delete(key);
    return null;
  }
  return entry.data;
}

function setCached(key, data, ttlMs) {
  if (responseCache.size > 250) {
    const oldestKey = responseCache.keys().next().value;
    if (oldestKey) responseCache.delete(oldestKey);
  }
  responseCache.set(key, { data, expiresAt: Date.now() + ttlMs });
}

async function lokoRequest(path, { method = "GET", body = null, ttlMs = DEFAULT_TTL_MS, bypassCache = false, signal } = {}) {
  const url = `${LOKO_API_BASE}${path}`;
  const cacheKey = `${method}:${url}:${body ? JSON.stringify(body) : ""}`;

  if (!bypassCache) {
    const cached = getCached(cacheKey);
    if (cached !== null) return cached;
  }

  if (!signal && !bypassCache && inFlightRequests.has(cacheKey)) {
    return inFlightRequests.get(cacheKey);
  }

  const run = (async () => {
    const init = {
      method,
      mode: "cors",
      credentials: "omit",
      signal,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    };

    const res = await fetch(url, init);
    const text = await res.text();

    if (/Blocked\?|loko\.devh\.in\/docs#access/i.test(text)) {
      throw new LokoApiError("Loko API access restricted for this client", {
        status: res.status,
        blocked: true,
      });
    }

    if (!res.ok) {
      throw new LokoApiError(`Loko API returned HTTP ${res.status}`, {
        status: res.status,
      });
    }

    let parsed;
    try {
      parsed = JSON.parse(text);
    } catch {
      throw new LokoApiError("Loko API did not return valid JSON", {
        status: res.status,
      });
    }

    if (ttlMs > 0) {
      setCached(cacheKey, parsed, ttlMs);
    }
    return parsed;
  })();

  if (!signal) {
    inFlightRequests.set(cacheKey, run);
  }
  try {
    return await run;
  } finally {
    inFlightRequests.delete(cacheKey);
  }
}

export function searchLokoTrains(query, { signal } = {}) {
  const q = String(query || "").trim();
  if (!q) return Promise.resolve({ data: [] });
  return lokoRequest(`/search/train?q=${encodeURIComponent(q)}`, {
    method: "GET",
    ttlMs: SEARCH_TTL_MS,
    signal,
  });
}

export function searchLokoRoute({ from, to, date } = {}, { signal } = {}) {
  return lokoRequest("/search/route", {
    method: "POST",
    body: {
      from: String(from || "").trim().toUpperCase(),
      to: String(to || "").trim().toUpperCase(),
      ...(date ? { date: String(date).trim() } : {}),
    },
    ttlMs: SEARCH_TTL_MS,
    signal,
  });
}

export function getLokoTrainSchedule(trainNumber, { signal } = {}) {
  const tn = String(trainNumber || "").trim();
  return lokoRequest("/train/schedule", {
    method: "POST",
    body: { train: tn },
    ttlMs: SCHEDULE_TTL_MS,
    signal,
  });
}

export function getLokoTrainLiveStatus(trainNumber, date, { signal, bypassCache = false } = {}) {
  const tn = String(trainNumber || "").trim();
  return lokoRequest("/train/live/status", {
    method: "POST",
    body: {
      train_number: tn,
      ...(date ? { date: String(date).trim() } : {}),
    },
    ttlMs: DEFAULT_TTL_MS,
    bypassCache,
    signal,
  });
}

export function getLokoLiveTrain(trainNumber, { signal } = {}) {
  const tn = String(trainNumber || "").trim();
  return lokoRequest(`/live/train/${encodeURIComponent(tn)}`, {
    method: "GET",
    ttlMs: DEFAULT_TTL_MS,
    signal,
  });
}

export function getLokoTrainRouteGeo(trainNumber, { signal } = {}) {
  const tn = String(trainNumber || "").trim();
  return lokoRequest(`/train/${encodeURIComponent(tn)}/route`, {
    method: "GET",
    ttlMs: SCHEDULE_TTL_MS,
    signal,
  });
}

export function getLokoTrainNoStop({ train, stopFrom, stopTo } = {}, { signal } = {}) {
  return lokoRequest("/train/live/nostop", {
    method: "POST",
    body: {
      train: String(train || "").trim(),
      stop_from: String(stopFrom || "").trim().toUpperCase(),
      stop_to: String(stopTo || "").trim().toUpperCase(),
    },
    ttlMs: DEFAULT_TTL_MS,
    signal,
  });
}

export function getLokoTrainFacts(trainNumber, { signal } = {}) {
  const tn = String(trainNumber || "").trim();
  return lokoRequest(`/train/${encodeURIComponent(tn)}/facts`, {
    method: "GET",
    ttlMs: SCHEDULE_TTL_MS,
    signal,
  });
}

export function getLokoTrainDelays(trainNumber, { signal } = {}) {
  const tn = String(trainNumber || "").trim();
  return lokoRequest(`/train/${encodeURIComponent(tn)}/delays`, {
    method: "GET",
    ttlMs: SCHEDULE_TTL_MS,
    signal,
  });
}

export function getLokoTrainPunctuality(trainNumber, { signal } = {}) {
  const tn = String(trainNumber || "").trim();
  return lokoRequest(`/train/${encodeURIComponent(tn)}/punctuality`, {
    method: "GET",
    ttlMs: SCHEDULE_TTL_MS,
    signal,
  });
}

export function getLokoStationBoard(code, { show = "all", limit = 25, signal } = {}) {
  const stn = String(code || "").trim().toUpperCase();
  return lokoRequest(
    `/station/${encodeURIComponent(stn)}/board?show=${encodeURIComponent(show)}&limit=${limit}`,
    {
      method: "GET",
      ttlMs: DEFAULT_TTL_MS,
      signal,
    }
  );
}

export function getLokoStationSchedule(code, { signal } = {}) {
  const stn = String(code || "").trim().toUpperCase();
  return lokoRequest(`/station/schedule?code=${encodeURIComponent(stn)}`, {
    method: "GET",
    ttlMs: SCHEDULE_TTL_MS,
    signal,
  });
}

export function getLokoStationFacts(code, { signal } = {}) {
  const stn = String(code || "").trim().toUpperCase();
  return lokoRequest(`/station/${encodeURIComponent(stn)}/facts`, {
    method: "GET",
    ttlMs: SCHEDULE_TTL_MS,
    signal,
  });
}

export function getLokoStationCoords(code, { signal } = {}) {
  const stn = String(code || "").trim().toUpperCase();
  return lokoRequest(`/station/coords/${encodeURIComponent(stn)}`, {
    method: "GET",
    ttlMs: SCHEDULE_TTL_MS,
    signal,
  });
}

export function getLokoPnrDetails(pnr, { signal } = {}) {
  const cleaned = String(pnr || "").replace(/\D+/g, "");
  if (!/^\d{10}$/.test(cleaned)) {
    return Promise.reject(new LokoApiError("Enter a valid 10-digit PNR number."));
  }
  // Never cache or log PNR numbers.
  return lokoRequest("/pnr-details", {
    method: "POST",
    body: { pnr: cleaned },
    ttlMs: 0,
    signal,
  });
}

export function getLokoLiveExceptions({ signal } = {}) {
  return lokoRequest("/live/exceptions", {
    method: "GET",
    ttlMs: 60 * 1000,
    signal,
  });
}

export function getLokoLiveExceptionsSummary({ signal } = {}) {
  return lokoRequest("/live/exceptions/summary", {
    method: "GET",
    ttlMs: 60 * 1000,
    signal,
  });
}

export function getLokoTrainCoaches(trainNumber, { date, station, signal } = {}) {
  const tn = String(trainNumber || "").trim();
  const params = new URLSearchParams();
  if (date) params.set("date", String(date).trim());
  if (station) params.set("station", String(station).trim().toUpperCase());
  const qs = params.toString();
  return lokoRequest(`/train/${encodeURIComponent(tn)}/coaches${qs ? `?${qs}` : ""}`, {
    method: "GET",
    ttlMs: SCHEDULE_TTL_MS,
    signal,
  });
}
