/**
 * Deterministic client-side ranking for train search autocomplete.
 *
 * Uses existing authoritative live-status data only (never infers liveness
 * from category, schedule, or train name; never treats stale/unavailable
 * status as LIVE).
 */

export function normalizeTrainKey(value) {
  return String(value ?? "").trim();
}

function normalizeSearchText(value) {
  return String(value ?? "")
    .normalize("NFKC")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Resolve authoritative badge metadata for a single suggestion entry.
 */
export function resolveAutocompleteLiveStatus(trainNumber, liveTrainMap, isFeedValid) {
  const tnKey = normalizeTrainKey(trainNumber);
  const matchedLive = tnKey && liveTrainMap ? liveTrainMap.get(tnKey) || null : null;

  if (!isFeedValid || (matchedLive && matchedLive.is_stale)) {
    return {
      isLive: false,
      matchedLive,
      statusBadge: { label: "STATUS UNKNOWN", cls: "is-unknown" },
    };
  }
  if (matchedLive) {
    return {
      isLive: true,
      matchedLive,
      statusBadge: { label: "LIVE NOW", cls: "is-live" },
    };
  }
  return {
    isLive: false,
    matchedLive: null,
    statusBadge: { label: "NOT LIVE", cls: "is-not-live" },
  };
}

/**
 * Relevance tier within a live/non-live group (lower number = stronger match):
 * 0: Exact train number match
 * 1: Exact train name match
 * 2: Strongest prefix match (train number prefix or full train name prefix)
 * 3: Word-start match inside train name
 * 4: Partial substring match (train name or train number)
 * 5: Other relevant matches (stable fallback)
 */
export function computeSearchMatchTier(item, query) {
  const q = normalizeSearchText(query);
  if (!q) return 5;

  const num = normalizeSearchText(item?.train_number);
  const name = normalizeSearchText(item?.train_name);

  if (num && num === q) return 0;
  if (name && name === q) return 1;
  if ((num && num.startsWith(q)) || (name && name.startsWith(q))) return 2;

  if (name) {
    const words = name.split(/[\s\-–—_/.,()]+/).filter(Boolean);
    if (words.some((w) => w.startsWith(q))) return 3;
    if (name.includes(q)) return 4;
  }
  if (num && num.includes(q)) return 4;

  return 5;
}

/**
 * Deduplicate and rank autocomplete suggestions with authoritative LIVE trains
 * strictly above non-live trains, preserving category-agnostic ordering and
 * stable relevance tie-breaking within each group.
 */
export function rankTrainSuggestions(
  items = [],
  { query = "", liveTrainMap = new Map(), isFeedValid = false, limit = 200 } = {}
) {
  const seen = new Map();
  const deduped = [];

  for (let i = 0; i < (items || []).length; i += 1) {
    const item = items[i];
    const key = normalizeTrainKey(item?.train_number);
    if (!key) continue;

    if (seen.has(key)) {
      // Keep the richer duplicate entry in place without introducing duplicates
      const existingIdx = seen.get(key);
      const existing = deduped[existingIdx].item;
      if (!existing?.train_name && item?.train_name) {
        deduped[existingIdx].item = item;
      }
      continue;
    }

    const liveInfo = resolveAutocompleteLiveStatus(key, liveTrainMap, isFeedValid);
    seen.set(key, deduped.length);
    deduped.push({
      item,
      originalIndex: i,
      isLive: liveInfo.isLive,
      matchTier: computeSearchMatchTier(item, query),
    });
  }

  deduped.sort((a, b) => {
    // 1. LIVE NOW strictly above all non-live entries (regardless of category)
    if (a.isLive !== b.isLive) {
      return a.isLive ? -1 : 1;
    }
    // 2. Match relevance within each group
    if (a.matchTier !== b.matchTier) {
      return a.matchTier - b.matchTier;
    }
    // 3. Deterministic stability
    return a.originalIndex - b.originalIndex;
  });

  const safeLimit = Math.max(1, Number(limit) || 200);
  return deduped.slice(0, safeLimit).map((entry) => entry.item);
}
