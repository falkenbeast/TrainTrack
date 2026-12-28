/**
 * Centralized human-readable delay formatter for TrainTrack.
 *
 * Strictly display-only — all stored values and delay calculations remain in minutes.
 * Handles 0, positive delays, negative (early) values, and null/undefined/invalid safely.
 */

function toRoundedMinutes(value) {
  if (value === null || value === undefined || value === "" || typeof value === "boolean") {
    return null;
  }
  const num = Number(value);
  if (!Number.isFinite(num)) return null;
  return Math.round(num);
}

function formatDurationParts(absMinutes) {
  const hours = Math.floor(absMinutes / 60);
  const mins = absMinutes % 60;

  if (hours === 0) {
    return `${mins} min`;
  }
  const hourLabel = hours === 1 ? "1 hour" : `${hours} hours`;
  if (mins === 0) {
    return hourLabel;
  }
  return `${hourLabel} ${mins} min`;
}

/**
 * Format a delay in minutes as a passenger-friendly label:
 * - 0     -> "On time"
 * - 22    -> "22 min delay"
 * - 60    -> "1 hour delay"
 * - 75    -> "1 hour 15 min delay"
 * - 120   -> "2 hours delay"
 * - 244   -> "4 hours 4 min delay"
 * - -8    -> "8 min early"
 * - -60   -> "1 hour early"
 * - -75   -> "1 hour 15 min early"
 *
 * Returns null for missing or invalid values.
 */
export function formatDelayMinutes(value, { onTimeLabel = "On time" } = {}) {
  const mins = toRoundedMinutes(value);
  if (mins === null) return null;
  if (mins === 0) return onTimeLabel;
  if (mins > 0) return `${formatDurationParts(mins)} delay`;
  return `${formatDurationParts(Math.abs(mins))} early`;
}

/**
 * Compact duration variant for tables/KPIs whose column or label already says "Delay"
 * (e.g., Average Delay: "1 hour 24 min", Max: "4 hours 4 min", Early: "8 min early").
 */
export function formatDelayDuration(value, { onTimeLabel = "On time" } = {}) {
  const mins = toRoundedMinutes(value);
  if (mins === null) return null;
  if (mins === 0) return onTimeLabel;
  if (mins > 0) return formatDurationParts(mins);
  return `${formatDurationParts(Math.abs(mins))} early`;
}

/**
 * Compact uppercase delay formatter for estimated arrival/departure delay labels:
 * - 0    -> "On time"
 * - 27   -> "27 MIN"
 * - 45   -> "45 MIN"
 * - 59   -> "59 MIN"
 * - 60   -> "1H 0M"
 * - 61   -> "1H 1M"
 * - 90   -> "1H 30M"
 * - 244  -> "4H 4M"
 * - 327  -> "5H 27M"
 * - -8   -> "8 MIN early"
 * - -60  -> "1H 0M early"
 * - -75  -> "1H 15M early"
 *
 * Returns null for missing or invalid values.
 */
export function formatCompactDelay(value, { onTimeLabel = "On time" } = {}) {
  const mins = toRoundedMinutes(value);
  if (mins === null) return null;
  if (mins === 0) return onTimeLabel;
  const abs = Math.abs(mins);
  const hours = Math.floor(abs / 60);
  const rem = abs % 60;
  const body = hours === 0 ? `${rem} MIN` : `${hours}H ${rem}M`;
  return mins > 0 ? body : `${body} early`;
}

/**
 * Return both display text and semantic tone ("on-time" | "delayed" | "early").
 */
export function getDelayDisplayMeta(value, { onTimeLabel = "On time" } = {}) {
  const mins = toRoundedMinutes(value);
  if (mins === null) return null;
  if (mins === 0) return { text: onTimeLabel, tone: "on-time", minutes: 0 };
  if (mins > 0) {
    return {
      text: `${formatDurationParts(mins)} delay`,
      tone: "delayed",
      minutes: mins,
    };
  }
  return {
    text: `${formatDurationParts(Math.abs(mins))} early`,
    tone: "early",
    minutes: mins,
  };
}
