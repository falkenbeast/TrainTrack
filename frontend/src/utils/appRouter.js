/**
 * Lightweight history-aware SPA router helper for TrainTrack.
 * Uses native History API (pushState / popstate) so Back, Forward,
 * direct URL loading, refresh, and native trackpad swipe gestures work
 * cleanly across Chrome, Edge, and Firefox without extra dependencies.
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

export function parseLocation(loc = window.location) {
  const pathname = (loc?.pathname || "/").replace(/\/+$/, "") || "/";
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

export function buildPageUrl(page, { toolId = null, params = {} } = {}) {
  let path = PAGE_PATHS[page] || "/";
  if (page === "Travel Tools" && toolId && VALID_TRAVEL_TOOL_IDS.has(toolId)) {
    path = `/travel-tools/${toolId}`;
  }
  const search = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== undefined && v !== null && String(v).trim() !== "") {
      search.set(k, String(v).trim());
    }
  }
  const qs = search.toString();
  return `${path}${qs ? `?${qs}` : ""}`;
}

export function pushAppUrl(url, state = null) {
  if (typeof window === "undefined") return;
  const current = `${window.location.pathname}${window.location.search}`;
  if (current === url) return;
  window.history.pushState(state, "", url);
}
