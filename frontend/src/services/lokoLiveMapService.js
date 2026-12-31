import { normalizeLokoLiveMapResponse } from "../utils/lokoNormalizer";

export const LOKO_LIVE_MAP_URL = "https://lokox.devh.in/api/v1/live/map";
export const LOKO_REFRESH_INTERVAL_MS = 5 * 60 * 1000; // 5 minutes
const DEFAULT_TIMEOUT_MS = 15000;
const DEFAULT_MAX_RETRIES = 2;

const _diag = {
  lastSuccessAt: null,
  lastFailureAt: null,
  lastError: null,
  lastFeatureCount: 0,
  lastRetryCount: 0,
  lastRecoveryOutcome: null,
};

if (typeof window !== "undefined") {
  window.__traintrackLokoDiag = _diag;
}

function parseRetryAfterMs(headerValue) {
  if (!headerValue) return null;
  const secs = Number(headerValue);
  if (Number.isFinite(secs) && secs >= 0) {
    return Math.min(secs * 1000, 30000);
  }
  const dateMs = Date.parse(headerValue);
  if (!Number.isNaN(dateMs)) {
    return Math.min(Math.max(0, dateMs - Date.now()), 30000);
  }
  return null;
}

function isRetryableStatus(status) {
  return status === 429 || (status >= 500 && status <= 599);
}

function sleepWithAbort(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(signal.reason || new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(signal.reason || new DOMException("Aborted", "AbortError"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

/**
 * Fetch live train positions directly from the user's browser via Fetch API
 * with controlled exponential backoff, jitter, Retry-After support, and timeout.
 * Never routes through FastAPI or any backend proxy.
 */
export async function fetchLokoLiveMap({
  signal,
  maxRetries = DEFAULT_MAX_RETRIES,
  timeoutMs = DEFAULT_TIMEOUT_MS,
} = {}) {
  let attempt = 0;

  while (attempt <= maxRetries) {
    const attemptController = new AbortController();
    const timeoutId = setTimeout(() => attemptController.abort(), timeoutMs);
    const onCallerAbort = () => attemptController.abort();
    signal?.addEventListener("abort", onCallerAbort, { once: true });

    try {
      const response = await fetch(LOKO_LIVE_MAP_URL, {
        method: "GET",
        mode: "cors",
        credentials: "omit",
        signal: attemptController.signal,
      });

      if (!response.ok) {
        const err = new Error(`Loko API returned HTTP ${response.status}`);
        err.status = response.status;
        if (isRetryableStatus(response.status) && attempt < maxRetries) {
          const retryAfter = parseRetryAfterMs(response.headers.get("retry-after"));
          const backoff =
            retryAfter ??
            Math.min(1000 * 2 ** attempt + Math.floor(Math.random() * 400), 8000);
          attempt += 1;
          _diag.lastRetryCount = attempt;
          await sleepWithAbort(backoff, signal);
          continue;
        }
        throw err;
      }

      const contentType = response.headers.get("content-type") || "";
      let normalized;
      if (!contentType.includes("application/json")) {
        const text = await response.text();
        try {
          normalized = normalizeLokoLiveMapResponse(JSON.parse(text));
        } catch {
          const parseErr = new Error("Loko API did not return valid JSON");
          parseErr.nonRetryable = true;
          throw parseErr;
        }
      } else {
        const rawData = await response.json();
        normalized = normalizeLokoLiveMapResponse(rawData);
      }

      _diag.lastSuccessAt = new Date().toISOString();
      _diag.lastError = null;
      _diag.lastFeatureCount = Array.isArray(normalized?.trains)
        ? normalized.trains.length
        : 0;
      _diag.lastRetryCount = attempt;
      _diag.lastRecoveryOutcome = attempt > 0 ? "RECOVERED_ON_RETRY" : "OK";
      return normalized;
    } catch (err) {
      if (signal?.aborted) {
        throw err;
      }
      const isTimeoutOrNetwork =
        !err?.nonRetryable &&
        (err?.name === "AbortError" ||
          err?.name === "TypeError" ||
          !err?.status);
      if (isTimeoutOrNetwork && attempt < maxRetries) {
        const backoff = Math.min(
          1000 * 2 ** attempt + Math.floor(Math.random() * 400),
          8000
        );
        attempt += 1;
        _diag.lastRetryCount = attempt;
        await sleepWithAbort(backoff, signal);
        continue;
      }
      _diag.lastFailureAt = new Date().toISOString();
      _diag.lastError = err?.message || "Unknown Loko fetch error";
      _diag.lastRetryCount = attempt;
      _diag.lastRecoveryOutcome = "FAILED";
      throw err;
    } finally {
      clearTimeout(timeoutId);
      signal?.removeEventListener("abort", onCallerAbort);
    }
  }
}
