import test from "node:test";
import assert from "node:assert/strict";

import {
  computeSearchMatchTier,
  rankTrainSuggestions,
  resolveAutocompleteLiveStatus,
} from "../src/utils/trainSearchRanking.js";
import { resolveTrainCategory } from "../src/utils/trainColors.js";

function makeLiveMap(entries) {
  return new Map(entries.map((row) => [String(row.train_number).trim(), row]));
}

test("live trains always rank above non-live trains regardless of category", () => {
  const liveMap = makeLiveMap([
    { train_number: "18529", train_category: "Express", is_stale: false },
    { train_number: "55101", train_category: "Others", is_stale: false },
  ]);
  const suggestions = [
    { train_number: "22436", train_name: "Vande Bharat Express", train_type: "Vande Bharat" },
    { train_number: "12301", train_name: "Howrah Rajdhani Express", train_type: "Rajdhani" },
    { train_number: "18529", train_name: "Durg - Visakhapatnam Express", train_type: "Express" },
    { train_number: "55101", train_name: "Ballia Passenger", train_type: "Others" },
  ];

  const ranked = rankTrainSuggestions(suggestions, {
    query: "express",
    liveTrainMap: liveMap,
    isFeedValid: true,
  });

  assert.deepEqual(
    ranked.map((t) => t.train_number),
    ["18529", "55101", "22436", "12301"]
  );
  // Existing category labels remain intact
  assert.equal(resolveTrainCategory({ trainName: ranked[0].train_name }), "Express");
  assert.equal(resolveTrainCategory({ trainName: ranked[2].train_name }), "Vande Bharat");
});

test("live Express train outranks non-live Vande Bharat even on exact non-live name match", () => {
  const liveMap = makeLiveMap([
    { train_number: "18529", train_category: "Express", is_stale: false },
  ]);
  const suggestions = [
    { train_number: "22436", train_name: "Vande Bharat", train_type: "Vande Bharat" },
    { train_number: "18529", train_name: "Durg - Vande Bharat Link Express", train_type: "Express" },
  ];

  const ranked = rankTrainSuggestions(suggestions, {
    query: "vande bharat",
    liveTrainMap: liveMap,
    isFeedValid: true,
  });
  assert.equal(ranked[0].train_number, "18529");
  assert.equal(ranked[1].train_number, "22436");
});

test("exact number, exact name, prefix, word-start, and partial matches rank accurately within each group", () => {
  const liveMap = makeLiveMap([
    { train_number: "12533", is_stale: false },
    { train_number: "125331", is_stale: false },
    { train_number: "912533", is_stale: false },
    { train_number: "55001", is_stale: false },
  ]);
  const suggestions = [
    { train_number: "55001", train_name: "Other Live Match" },     // live, other (tier 5)
    { train_number: "912533", train_name: "Special Link" },        // live, substring (tier 4)
    { train_number: "125331", train_name: "Pushpak Clone" },       // live, prefix (tier 2)
    { train_number: "12533", train_name: "Pushpak Express" },      // live, exact (tier 0)
    { train_number: "55002", train_name: "Other Offline Match" },  // not live, other (tier 5)
    { train_number: "812533", train_name: "Night Mail" },          // not live, substring (tier 4)
    { train_number: "125330", train_name: "Extra Special" },       // not live, prefix (tier 2)
  ];

  const ranked = rankTrainSuggestions(suggestions, {
    query: "12533",
    liveTrainMap: liveMap,
    isFeedValid: true,
  });
  assert.deepEqual(
    ranked.map((t) => t.train_number),
    ["12533", "125331", "912533", "55001", "125330", "812533", "55002"]
  );

  // Verify exact name vs word-start vs partial substring tiers
  assert.equal(computeSearchMatchTier({ train_number: "1", train_name: "Rajdhani" }, "rajdhani"), 1);
  assert.equal(computeSearchMatchTier({ train_number: "1", train_name: "Rajdhani Express" }, "rajdhani"), 2);
  assert.equal(computeSearchMatchTier({ train_number: "1", train_name: "Mumbai Rajdhani" }, "rajdhani"), 3);
  assert.equal(computeSearchMatchTier({ train_number: "1", train_name: "NewRajdhaniSpl" }, "rajdhani"), 4);
});

test("non-live results retain relevance ordering when no trains are live", () => {
  const suggestions = [
    { train_number: "12302", train_name: "New Delhi Howrah Rajdhani Express" },
    { train_number: "12309", train_name: "Rajdhani Express" },
    { train_number: "12301", train_name: "Rajdhani" },
    { train_number: "19999", train_name: "Other Train" },
  ];

  const ranked = rankTrainSuggestions(suggestions, {
    query: "rajdhani",
    liveTrainMap: new Map(),
    isFeedValid: true,
  });
  assert.deepEqual(
    ranked.map((t) => t.train_number),
    ["12301", "12309", "12302", "19999"]
  );
});

test("missing or stale live status never becomes LIVE", () => {
  const staleMap = makeLiveMap([
    { train_number: "12533", is_stale: true },
  ]);
  const staleStatus = resolveAutocompleteLiveStatus("12533", staleMap, true);
  assert.equal(staleStatus.isLive, false);
  assert.equal(staleStatus.statusBadge.label, "STATUS UNKNOWN");

  const validMap = makeLiveMap([
    { train_number: "12533", is_stale: false },
  ]);
  const invalidFeedStatus = resolveAutocompleteLiveStatus("12533", validMap, false);
  assert.equal(invalidFeedStatus.isLive, false);
  assert.equal(invalidFeedStatus.statusBadge.label, "STATUS UNKNOWN");

  const missingStatus = resolveAutocompleteLiveStatus("22436", validMap, true);
  assert.equal(missingStatus.isLive, false);
  assert.equal(missingStatus.statusBadge.label, "NOT LIVE");

  const liveStatus = resolveAutocompleteLiveStatus("12533", validMap, true);
  assert.equal(liveStatus.isLive, true);
  assert.equal(liveStatus.statusBadge.label, "LIVE NOW");
});

test("duplicates are collapsed cleanly without dropping valid train names", () => {
  const liveMap = makeLiveMap([
    { train_number: "18529", is_stale: false },
  ]);
  const suggestions = [
    { train_number: "18529", train_name: "" },
    { train_number: "18529", train_name: "Durg - Visakhapatnam Express" },
    { train_number: "22436", train_name: "Vande Bharat Express" },
    { train_number: "22436", train_name: "Vande Bharat Express" },
  ];

  const ranked = rankTrainSuggestions(suggestions, {
    query: "express",
    liveTrainMap: liveMap,
    isFeedValid: true,
  });
  assert.equal(ranked.length, 2);
  assert.equal(ranked[0].train_number, "18529");
  assert.equal(ranked[0].train_name, "Durg - Visakhapatnam Express");
  assert.equal(ranked[1].train_number, "22436");
});
