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
  ["Sampark Kranti", /\bsampark\s+kranti\b/],
  ["Superfast Express", /\b(?:super\s*fast|sf|s\s+f\s+(?:express|exp|mail|special|spl|intercity))\b/],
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
