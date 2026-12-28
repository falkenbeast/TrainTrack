import { getTrainCategoryColor } from "./trainColors";
import { formatTimestampIST } from "./trainUtils";

const CATEGORY_ALIAS_MAP = {
  raj: "Rajdhani",
  rajdhani: "Rajdhani",
  shtb: "Shatabdi",
  jshtb: "Shatabdi",
  shatabdi: "Shatabdi",
  vb: "Vande Bharat",
  "vb sleeper": "Vande Bharat",
  "vande bharat": "Vande Bharat",
  sf: "Superfast",
  skr: "Superfast",
  drnt: "Superfast",
  gr: "Superfast",
  superfast: "Superfast",
  exp: "Express",
  express: "Express",
  mail: "Express",
  pass: "Passenger",
  passenger: "Passenger",
  memu: "Passenger",
  demu: "Passenger",
  freight: "Freight",
};

export function resolveCategoryColor(rawCategory) {
  const key = String(rawCategory || "").trim().toLowerCase();
  const normalized = CATEGORY_ALIAS_MAP[key] || rawCategory || "Unknown";
  return getTrainCategoryColor(normalized);
}

/**
 * Shared DOM element builder/updater for TrainTrack's neon train marker
 * (.tt-train-marker.tt-neon-marker). Reused by both individual Train Search
 * and database-driven Live Map.
 */
export function syncNeonTrainMarkerElement({
  existingEl = null,
  trainNumber,
  trainName = "",
  category = null,
  stateClass = "is-estimated",
  tooltipTitle,
  tooltipStatus,
  extraClass = "",
  variant = "default",
  onClick = null,
}) {
  const catColor = resolveCategoryColor(category);
  const el = existingEl || document.createElement("div");
  const fullClass = [
    "tt-train-marker",
    "tt-neon-marker",
    variant === "train-search" ? "is-train-search" : "",
    stateClass,
    extraClass,
  ]
    .filter(Boolean)
    .join(" ");

  el.className = fullClass;
  el.title = `${trainNumber} ${trainName || ""}`.trim();
  el.setAttribute("role", "button");
  el.setAttribute("tabindex", "0");
  el.setAttribute("aria-label", `${trainNumber} ${trainName || "Train"} — ${tooltipStatus}`);
  el.style.setProperty("--tt-neon-color", catColor.color);
  el.style.setProperty("--tt-neon-glow", catColor.glow);
  if (trainNumber) {
    el.dataset.trainNumber = String(trainNumber);
  }

  if (!existingEl) {
    el.innerHTML = `
      <span class="tt-neon-dot"></span>
      <div class="tt-neon-tooltip" role="tooltip">
        <div class="tt-neon-tooltip-title"></div>
        <div class="tt-neon-tooltip-status"></div>
      </div>
    `;
    if (onClick) {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        onClick();
      });
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          e.stopPropagation();
          onClick();
        }
      });
    }
  }

  const titleEl = el.querySelector(".tt-neon-tooltip-title");
  const statusEl = el.querySelector(".tt-neon-tooltip-status");
  if (titleEl) titleEl.textContent = tooltipTitle;
  if (statusEl) statusEl.textContent = tooltipStatus;

  return el;
}

export function buildLiveTrainTooltipStatus({
  isEstimated,
  freshnessStatus,
  observationTimestamp,
}) {
  const posType = isEstimated ? "Estimated position" : "Confirmed at station";
  const fresh = freshnessStatus || "UNKNOWN";
  const obs = observationTimestamp
    ? formatTimestampIST(observationTimestamp)
    : "Time unavailable";
  return `${posType} · ${fresh} · ${obs}`;
}
