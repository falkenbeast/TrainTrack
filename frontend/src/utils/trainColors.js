export const SELECTED_ROUTE_COLOR = "#F5F7FF";
export const COMPLETED_ROUTE_COLOR = "#55DFA5";
export const CURRENT_POSITION_COLOR = "#D18ACB";

export const APPROVED_TRAIN_CATEGORIES = [
  "Vande Bharat",
  "Rajdhani",
  "Shatabdi",
  "Duronto",
  "Jan Shatabdi",
  "Sampark Kranti",
  "Superfast Express",
  "Express",
  "Others",
];

export const TRAIN_CATEGORY_COLORS = {
  "Vande Bharat": { key: "Vande Bharat", label: "Vande Bharat", color: "#32B8F0", glow: "rgba(50, 184, 240, 0.24)", tint: "rgba(50, 184, 240, 0.08)", borderTint: "rgba(50, 184, 240, 0.24)" },
  Rajdhani: { key: "Rajdhani", label: "Rajdhani", color: "#F5222D", glow: "rgba(245, 34, 45, 0.24)", tint: "rgba(245, 34, 45, 0.08)", borderTint: "rgba(245, 34, 45, 0.24)" },
  Shatabdi: { key: "Shatabdi", label: "Shatabdi", color: "#F2C14E", glow: "rgba(242, 193, 78, 0.24)", tint: "rgba(242, 193, 78, 0.08)", borderTint: "rgba(242, 193, 78, 0.24)" },
  Duronto: { key: "Duronto", label: "Duronto", color: "#A78BFA", glow: "rgba(167, 139, 250, 0.24)", tint: "rgba(167, 139, 250, 0.08)", borderTint: "rgba(167, 139, 250, 0.24)" },
  "Jan Shatabdi": { key: "Jan Shatabdi", label: "Jan Shatabdi", color: "#55CFA3", glow: "rgba(85, 207, 163, 0.24)", tint: "rgba(85, 207, 163, 0.08)", borderTint: "rgba(85, 207, 163, 0.24)" },
  "Sampark Kranti": { key: "Sampark Kranti", label: "Sampark Kranti", color: "#E6FF00", glow: "rgba(230, 255, 0, 0.24)", tint: "rgba(230, 255, 0, 0.08)", borderTint: "rgba(230, 255, 0, 0.24)" },
  "Superfast Express": { key: "Superfast Express", label: "Superfast Express", color: "#00C2A8", glow: "rgba(0, 194, 168, 0.24)", tint: "rgba(0, 194, 168, 0.08)", borderTint: "rgba(0, 194, 168, 0.24)" },
  Express: { key: "Express", label: "Express", color: "#FF5EC4", glow: "rgba(255, 94, 196, 0.24)", tint: "rgba(255, 94, 196, 0.08)", borderTint: "rgba(255, 94, 196, 0.24)" },
  Others: { key: "Others", label: "Others", color: "#FF7043", glow: "rgba(255, 112, 67, 0.24)", tint: "rgba(255, 112, 67, 0.08)", borderTint: "rgba(255, 112, 67, 0.24)" },
};

const _NAME_MATCH_CACHE = new Map();

const ORDERED_NAME_PATTERNS = [
  ["Vande Bharat", /\bvande\s+bharat\b/],
  ["Rajdhani", /\brajdhani\b/],
  ["Jan Shatabdi", /\bjan\s*shatabdi\b/],
  ["Shatabdi", /\bshatabdi\b/],
  ["Duronto", /\bduronto\b/],
  ["Sampark Kranti", /\b(?:sampark\s+kranti|s\.?\s*kranti)\b/],
  ["Superfast Express", /(?<!\bnon\s)\b(?:super\s*fast|sf\s*(?:express|exp)|sf|s\s+f\s+(?:express|exp|mail|special|spl|intercity))\b/],
  ["Express", /\b(?:express|exp)\b/],
];

export function classifyTrainNameFallback(trainName) {
  const raw = String(trainName || "").trim();
  if (!raw) return "Others";
  if (_NAME_MATCH_CACHE.has(raw)) return _NAME_MATCH_CACHE.get(raw);

  const normalized = raw
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[-–—_/.,()]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();

  let matched = "Others";
  for (const [cat, re] of ORDERED_NAME_PATTERNS) {
    if (re.test(normalized)) {
      matched = cat;
      break;
    }
  }
  if (_NAME_MATCH_CACHE.size > 4000) _NAME_MATCH_CACHE.clear();
  _NAME_MATCH_CACHE.set(raw, matched);
  return matched;
}

/**
 * Single centralized frontend category resolver.
 * Priority: backend hybrid classification entry -> canonical train-name matching -> Others.
 * Never uses Loko typeId or train-number ranges.
 */
export function resolveTrainCategory({
  verifiedEntry = null,
  trainName = null,
  explicitCategory = null,
} = {}) {
  const verifiedCat = verifiedEntry?.category;
  if (verifiedCat && TRAIN_CATEGORY_COLORS[verifiedCat]) {
    return verifiedCat;
  }
  if (trainName) {
    const byName = classifyTrainNameFallback(trainName);
    if (byName !== "Others") return byName;
  }
  if (explicitCategory && TRAIN_CATEGORY_COLORS[explicitCategory]) {
    return explicitCategory;
  }
  return "Others";
}

export const UNRESOLVED_TRAIN_COLOR = "#64748B";

export function getTrainCategoryColor(category) {
  if (!category) return TRAIN_CATEGORY_COLORS.Others;
  return TRAIN_CATEGORY_COLORS[category] || TRAIN_CATEGORY_COLORS.Others;
}

/**
 * Single authoritative classification result consumed identically by
 * live-feed normalization, marker rendering, hover cards, selected-train state,
 * and search autocomplete.
 *
 * Returns { category, color, label, isResolved, source }:
 * - When authoritative metadata exists (verifiedEntry, non-empty trainName, or
 *   valid explicitCategory): resolves to an approved category with its exact
 *   existing palette color and isResolved: true.
 * - When no metadata exists yet (unresolved): returns category: null,
 *   color: UNRESOLVED_TRAIN_COLOR (#64748B), label: "", isResolved: false so
 *   incomplete trains are never mislabelled as "Others" before data arrives.
 */
export function resolveTrainClassification({
  verifiedEntry = null,
  trainName = null,
  explicitCategory = null,
} = {}) {
  const verifiedCat = verifiedEntry?.category;
  if (verifiedCat && TRAIN_CATEGORY_COLORS[verifiedCat]) {
    const meta = TRAIN_CATEGORY_COLORS[verifiedCat];
    return {
      category: verifiedCat,
      color: meta.color,
      label: meta.label,
      isResolved: true,
      source: "VERIFIED",
    };
  }

  const trimmedName = String(trainName || "").trim();
  if (trimmedName) {
    const byName = classifyTrainNameFallback(trimmedName);
    if (byName !== "Others") {
      const meta = TRAIN_CATEGORY_COLORS[byName];
      return {
        category: byName,
        color: meta.color,
        label: meta.label,
        isResolved: true,
        source: "NAME",
      };
    }
  }

  if (explicitCategory && TRAIN_CATEGORY_COLORS[explicitCategory]) {
    const meta = TRAIN_CATEGORY_COLORS[explicitCategory];
    return {
      category: explicitCategory,
      color: meta.color,
      label: meta.label,
      isResolved: true,
      source: "EXPLICIT",
    };
  }

  if (trimmedName) {
    const meta = TRAIN_CATEGORY_COLORS.Others;
    return {
      category: "Others",
      color: meta.color,
      label: meta.label,
      isResolved: true,
      source: "NAME_OTHERS",
    };
  }

  return {
    category: null,
    color: UNRESOLVED_TRAIN_COLOR,
    label: "",
    isResolved: false,
    source: "UNRESOLVED",
  };
}

/**
 * Compute a stable logical identity for a live train marker across refreshes.
 * Keyed primarily by train number + journey date (or day_offset fallback).
 */
export function computeLiveTrainInstanceId(train) {
  const tn = String(train?.train_number ?? train?.trainNumber ?? "").trim();
  const jd = String(train?.journey_date ?? train?.journeyDate ?? "").trim();
  const rawOffset = train?.day_offset ?? train?.dayOffset;
  if (jd) return `${tn}:${jd}`;
  if (rawOffset !== "" && rawOffset !== null && rawOffset !== undefined) {
    return `${tn}:offset_${rawOffset}`;
  }
  return `${tn}:active`;
}

/**
 * Determine whether a live-train marker should be visible under the active
 * category filter:
 * - Hide All (empty set): hide all train markers.
 * - All Categories enabled (unfiltered): keep genuinely unresolved trains
 *   visible with the grey #64748B fallback so classification gaps stay visible.
 * - Specific category or subset selected: hide unresolved trains so they
 *   never bypass active category filters.
 */
export function isTrainVisibleForCategories(cls, activeCategorySet) {
  if (!activeCategorySet || activeCategorySet.size === 0) return false;
  if (!cls || !cls.isResolved) {
    return APPROVED_TRAIN_CATEGORIES.every((cat) => activeCategorySet.has(cat));
  }
  return activeCategorySet.has(cls.category);
}

/**
 * Authoritative metadata merge for a live train record across initial loads,
 * periodic refreshes, backend category-map arrivals, and hover enrichments.
 *
 * Guarantees:
 * - Missing/empty fields never overwrite previously valid metadata.
 * - Newer authoritative verifiedEntry / non-empty trainName can upgrade older
 *   classification deterministically.
 * - "Others" (legitimate orange #FF7043) stays distinct from unresolved
 *   (#64748B, category: null, isResolved: false).
 * - Live status comes strictly from provider data, never inferred from category.
 */
export function mergeLiveTrainMetadata(
  prevItem,
  nextItem,
  { verifiedEntry = null, cachedEntry = null, catStatus = "LOADING" } = {}
) {
  const tn = String(nextItem?.train_number ?? prevItem?.train_number ?? "").trim();
  const clean = (v) => {
    const s = String(v ?? "").trim();
    return s.length > 0 ? s : "";
  };

  const trainName =
    clean(verifiedEntry?.train_name) ||
    clean(cachedEntry?.train_name) ||
    clean(nextItem?.train_name) ||
    clean(prevItem?.train_name);

  const sourceStation =
    clean(verifiedEntry?.source_station_name) ||
    clean(cachedEntry?.source_station_name) ||
    clean(nextItem?.source_station_name) ||
    clean(prevItem?.source_station_name);

  const destStation =
    clean(verifiedEntry?.destination_station_name) ||
    clean(cachedEntry?.destination_station_name) ||
    clean(nextItem?.destination_station_name) ||
    clean(prevItem?.destination_station_name);

  // Explicit category fallback chain: cached authoritative -> incoming -> previous valid
  const fallbackExplicit =
    clean(cachedEntry?.train_category) ||
    clean(nextItem?.train_category) ||
    clean(prevItem?.train_category) ||
    null;

  const cls = resolveTrainClassification({
    verifiedEntry,
    trainName,
    explicitCategory: fallbackExplicit,
  });

  let enrichmentStatus = "PENDING";
  if (cls.isResolved) {
    enrichmentStatus = "RESOLVED";
  } else if (prevItem?.enrichment_status === "UNKNOWN" || catStatus === "READY") {
    enrichmentStatus = "UNKNOWN";
  } else if (catStatus === "ERROR") {
    enrichmentStatus = "FAILED";
  }

  return {
    ...(prevItem || {}),
    ...(nextItem || {}),
    train_number: tn,
    train_name: trainName,
    source_station_name: sourceStation,
    destination_station_name: destStation,
    train_category: cls.isResolved ? cls.category : null,
    display_category: cls.isResolved ? clean(verifiedEntry?.display_category) || cls.category : null,
    service_type: cls.isResolved ? clean(verifiedEntry?.service_type) || cls.category : null,
    classification_source: cls.source,
    train_color: cls.color,
    enrichment_status: enrichmentStatus,
  };
}
