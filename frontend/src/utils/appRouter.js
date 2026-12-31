/**
 * Lightweight history-aware SPA router helper for TrainTrack.
 * Uses native History API (pushState / popstate) so Back, Forward,
 * direct URL loading, refresh, and native trackpad swipe gestures work
 * cleanly across Chrome, Edge, and Firefox without extra dependencies.
 *
 * Automatically supports subpath production builds (e.g. /traintrack/)
 * via Vite's `import.meta.env.BASE_URL`, while keeping `/` in local dev.
 */

export const PAGE_PATHS = {
  "Live Map": "/",
  "Station Explorer": "/station-explorer",
  "Travel Tools": "/travel-tools",
  About: "/about",
};

const VALID_TRAVEL_TOOL_IDS = new Set([
  "trains-between-stations",
  "train-schedule",
  "journey-planner",
  "connecting-trains",
  "pnr-status",
  "station-board",
  "train-comparison",
  "delay-history",
  "punctuality-stats",
  "route-explorer",
]);

export function normalizeAppBase(rawBase) {
  const value = String(rawBase || "/").trim();
  if (!value || value === "/") return "/";
  return `/${value.replace(/^\/+|\/+$/g, "")}/`;
}

export function getAppBase() {
  if (typeof import.meta !== "undefined" && import.meta.env?.BASE_URL) {
    return normalizeAppBase(import.meta.env.BASE_URL);
  }
  return "/";
}

/**
 * Strip the active app base prefix (e.g. `/traintrack/`) from a pathname,
 * returning a normalized app-relative route path starting with `/`.
 */
export function stripAppBase(pathname, base = getAppBase()) {
  const normBase = normalizeAppBase(base);
  const raw = String(pathname || "/").trim() || "/";
  const withLeading = raw.startsWith("/") ? raw : `/${raw}`;
  const cleaned = withLeading.replace(/\/+$/, "") || "/";

  if (normBase === "/") {
    return cleaned;
  }

  const baseNoTrailing = normBase.slice(0, -1); // e.g. "/traintrack"
  const lowerCleaned = cleaned.toLowerCase();
  const lowerBase = baseNoTrailing.toLowerCase();

  if (lowerCleaned === lowerBase) {
    return "/";
  }
  if (lowerCleaned.startsWith(`${lowerBase}/`)) {
    return cleaned.slice(baseNoTrailing.length) || "/";
  }
  return cleaned;
}

/**
 * Prefix an app-relative path (e.g. `/about`, `/`, `/travel-tools/pnr-status`)
 * with the active app base so internal URLs never escape to the domain root.
 */
export function withAppBase(appPath, base = getAppBase()) {
  const normBase = normalizeAppBase(base);
  const raw = String(appPath || "/").trim() || "/";
  const rel = raw.startsWith("/") ? raw : `/${raw}`;

  if (normBase === "/") {
    return rel === "/" ? "/" : rel.replace(/\/+$/, "") || "/";
  }

  const stripped = stripAppBase(rel, normBase);
  const baseNoTrailing = normBase.slice(0, -1); // e.g. "/traintrack"
  if (stripped === "/") {
    return normBase; // "/traintrack/"
  }
  return `${baseNoTrailing}${stripped}`;
}

export function parseLocation(loc = window.location, { base = getAppBase() } = {}) {
  const pathname = stripAppBase(loc?.pathname || "/", base);
  const lower = pathname.toLowerCase();
  const params = new URLSearchParams(loc?.search || "");

  if (lower === "/about") {
    return { page: "About", toolId: null, params };
  }
  if (lower === "/station-explorer" || lower === "/stations") {
    return { page: "Station Explorer", toolId: null, params };
  }
  if (lower === "/travel-tools") {
    return { page: "Travel Tools", toolId: null, params };
  }
  if (lower.startsWith("/travel-tools/")) {
    const slug = lower.slice("/travel-tools/".length).split("/")[0];
    if (VALID_TRAVEL_TOOL_IDS.has(slug)) {
      return { page: "Travel Tools", toolId: slug, params };
    }
    return { page: "Travel Tools", toolId: null, params };
  }
  if (
    lower === "/live-map" ||
    (loc?.hash || "").toLowerCase().includes("live-map") ||
    (params.get("page") || "").toLowerCase() === "live-map"
  ) {
    return { page: "Live Map", toolId: null, params };
  }
  return { page: "Live Map", toolId: null, params };
}

export function buildPageUrl(
  page,
  { toolId = null, params = {}, base = getAppBase() } = {}
) {
  let path = PAGE_PATHS[page] || "/";
  if (page === "Travel Tools" && toolId && VALID_TRAVEL_TOOL_IDS.has(toolId)) {
    path = `/travel-tools/${toolId}`;
  }
  const fullPath = withAppBase(path, base);
  const search = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== undefined && v !== null && String(v).trim() !== "") {
      search.set(k, String(v).trim());
    }
  }
  const qs = search.toString();
  return `${fullPath}${qs ? `?${qs}` : ""}`;
}

export function pushAppUrl(url, state = null, { base = getAppBase() } = {}) {
  if (typeof window === "undefined") return;
  const raw = String(url || "/");
  const qIdx = raw.indexOf("?");
  const rawPath = qIdx === -1 ? raw : raw.slice(0, qIdx);
  const rawSearch = qIdx === -1 ? "" : raw.slice(qIdx);
  const target = `${withAppBase(rawPath, base)}${rawSearch}`;
  const current = `${window.location.pathname}${window.location.search}`;
  if (current === target) return;
  window.history.pushState(state, "", target);
}
