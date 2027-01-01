import test from "node:test";
import assert from "node:assert/strict";

import {
  APPROVED_TRAIN_CATEGORIES,
  computeLiveTrainInstanceId,
  getTrainCategoryColor,
  isTrainVisibleForCategories,
  mergeLiveTrainMetadata,
  resolveTrainCategory,
  resolveTrainClassification,
  TRAIN_CATEGORY_COLORS,
  UNRESOLVED_TRAIN_COLOR,
} from "../src/utils/trainColors.js";
import {
  buildUnifiedTrainIntelligence,
  normalizeLokoLiveMapResponse,
  normalizeLokoRecord,
} from "../src/utils/lokoNormalizer.js";

test("incomplete metadata stays unresolved rather than falsely defaulting to Others", () => {
  const cls = resolveTrainClassification({
    verifiedEntry: null,
    trainName: "",
    explicitCategory: null,
  });
  assert.equal(cls.isResolved, false);
  assert.equal(cls.category, null);
  assert.equal(cls.color, UNRESOLVED_TRAIN_COLOR);
  assert.notEqual(cls.color, TRAIN_CATEGORY_COLORS.Others.color);
});

test("incomplete train upgrades cleanly to authoritative Express classification", () => {
  const before = resolveTrainClassification({ trainName: "", explicitCategory: null });
  assert.equal(before.isResolved, false);

  // Authoritative verified backend entry overrides stale explicit "Others"
  const afterVerified = resolveTrainClassification({
    verifiedEntry: { category: "Express" },
    trainName: "Durg - Visakhapatnam Express",
    explicitCategory: "Others",
  });
  assert.equal(afterVerified.isResolved, true);
  assert.equal(afterVerified.category, "Express");
  assert.equal(afterVerified.color, TRAIN_CATEGORY_COLORS.Express.color);
  assert.equal(afterVerified.source, "VERIFIED");

  // Authoritative train name resolves Express even when catalogue map omits the train
  const afterName = resolveTrainClassification({
    verifiedEntry: null,
    trainName: "Durg - Visakhapatnam Express",
    explicitCategory: null,
  });
  assert.equal(afterName.isResolved, true);
  assert.equal(afterName.category, "Express");
  assert.equal(afterName.color, TRAIN_CATEGORY_COLORS.Express.color);
  assert.equal(afterName.source, "NAME");
});

test("legitimate Others train resolves to Others with orange palette color", () => {
  const fromVerified = resolveTrainClassification({
    verifiedEntry: { category: "Others" },
    trainName: "Raipur - Antagarh DEMU",
  });
  assert.equal(fromVerified.isResolved, true);
  assert.equal(fromVerified.category, "Others");
  assert.equal(fromVerified.color, TRAIN_CATEGORY_COLORS.Others.color);

  const fromName = resolveTrainClassification({
    verifiedEntry: null,
    trainName: "Raipur - Antagarh DEMU",
  });
  assert.equal(fromName.isResolved, true);
  assert.equal(fromName.category, "Others");
  assert.equal(fromName.color, TRAIN_CATEGORY_COLORS.Others.color);
});

test("buildUnifiedTrainIntelligence preserves Express and Superfast Express (no Others downgrade)", () => {
  const expressResult = buildUnifiedTrainIntelligence({
    trainNumber: "18529",
    journeyDate: "2026-12-31",
    schedule: {
      train_number: "18529",
      train_name: "Durg - Visakhapatnam Express",
      stops: [
        { sequence: 1, station_code: "DURG", station_name: "Durg Jn", is_origin: true, is_stopping: true },
        { sequence: 2, station_code: "VSKP", station_name: "Visakhapatnam Jn", is_destination: true, is_stopping: true },
      ],
    },
  });
  assert.equal(expressResult.train.category, "Express");

  const sfResult = buildUnifiedTrainIntelligence({
    trainNumber: "12533",
    journeyDate: "2026-12-31",
    schedule: {
      train_number: "12533",
      train_name: "Pushpak Superfast Express",
      stops: [
        { sequence: 1, station_code: "LJN", station_name: "Lucknow Jn", is_origin: true, is_stopping: true },
        { sequence: 2, station_code: "CSMT", station_name: "Mumbai CSMT", is_destination: true, is_stopping: true },
      ],
    },
  });
  assert.equal(sfResult.train.category, "Superfast Express");
});

test("repeated resolution calls are deterministic and never flip cached classification", () => {
  const input = {
    verifiedEntry: { category: "Express" },
    trainName: "Durg - Visakhapatnam Express",
    explicitCategory: "Express",
  };
  const first = resolveTrainClassification(input);
  for (let i = 0; i < 10; i += 1) {
    const again = resolveTrainClassification(input);
    assert.deepEqual(again, first);
    assert.equal(resolveTrainCategory(input), first.category);
    assert.equal(getTrainCategoryColor(again.category).color, first.color);
  }
});

test("unknown or invalid explicit category values resolve safely without bogus colors", () => {
  const unknownOnly = resolveTrainClassification({
    verifiedEntry: null,
    trainName: "",
    explicitCategory: "NON_EXISTENT_TYPE",
  });
  assert.equal(unknownOnly.isResolved, false);
  assert.equal(unknownOnly.category, null);
  assert.equal(unknownOnly.color, UNRESOLVED_TRAIN_COLOR);

  const unknownWithVerified = resolveTrainClassification({
    verifiedEntry: { category: "UNKNOWN_TYPE" },
    trainName: "Howrah Mail Express",
    explicitCategory: "INVALID",
  });
  assert.equal(unknownWithVerified.isResolved, true);
  assert.equal(unknownWithVerified.category, "Express");
  assert.equal(unknownWithVerified.color, TRAIN_CATEGORY_COLORS.Express.color);
});

test("all 9 approved train categories map to their exact existing colors", () => {
  assert.equal(APPROVED_TRAIN_CATEGORIES.length, 9);
  for (const cat of APPROVED_TRAIN_CATEGORIES) {
    const expectedColor = TRAIN_CATEGORY_COLORS[cat].color;
    const cls = resolveTrainClassification({
      verifiedEntry: { category: cat },
    });
    assert.equal(cls.isResolved, true);
    assert.equal(cls.category, cat);
    assert.equal(cls.color, expectedColor);
    assert.equal(getTrainCategoryColor(cat).color, expectedColor);
  }
});

test("normalizeLokoRecord leaves tuple-array trains unresolved instead of premature Others", () => {
  const row = ["11001", 3, 0, 19.07, 72.87, 90, 5, 1, 1, "CSTM", 0, "DR", 9, 45];
  const rec = normalizeLokoRecord(row);
  assert.ok(rec);
  assert.equal(rec.trainNumber, "11001");
  assert.equal(rec.trainCategory, null);
  assert.equal(rec.enrichmentStatus, "PENDING");
  assert.equal(rec.isLive, true);
});

test("normalizeLokoLiveMapResponse deduplicates duplicate train IDs preferring LIVE", () => {
  const nonLive = ["12533", 2, 0, 26.83, 80.92, 0, 0, 0, 0, "LJN", 0, "CNB", 72, 0];
  const live = ["12533", 2, 0, 26.5, 80.4, 225, 8, 1, 1, "ON", 18, "CNB", 72, 84];
  const res = normalizeLokoLiveMapResponse([nonLive, live]);
  assert.equal(res.duplicateCount, 1);
  assert.equal(res.validCount, 1);
  assert.equal(res.trains[0].isLive, true);
  assert.equal(res.trains[0].latitude, 26.5);
});

test("mergeLiveTrainMetadata never wipes valid category, color, name, or stations on partial refresh", () => {
  const prev = {
    train_number: "12533",
    train_name: "Pushpak Superfast Express",
    source_station_name: "Lucknow Jn",
    destination_station_name: "Mumbai CSMT",
    train_category: "Superfast Express",
    train_color: TRAIN_CATEGORY_COLORS["Superfast Express"].color,
    enrichment_status: "RESOLVED",
    latitude: 26.5,
    longitude: 80.4,
    is_live: true,
    is_stale: false,
  };
  const partialRefresh = {
    train_number: "12533",
    train_name: "",
    source_station_name: "",
    destination_station_name: "",
    train_category: null,
    latitude: 26.2,
    longitude: 80.1,
    is_live: true,
    is_stale: false,
  };
  const merged = mergeLiveTrainMetadata(prev, partialRefresh, {
    verifiedEntry: null,
    cachedEntry: null,
    catStatus: "ERROR",
  });
  assert.equal(merged.train_name, "Pushpak Superfast Express");
  assert.equal(merged.source_station_name, "Lucknow Jn");
  assert.equal(merged.destination_station_name, "Mumbai CSMT");
  assert.equal(merged.train_category, "Superfast Express");
  assert.equal(merged.train_color, TRAIN_CATEGORY_COLORS["Superfast Express"].color);
  assert.equal(merged.enrichment_status, "RESOLVED");
  assert.equal(merged.latitude, 26.2);
  assert.equal(merged.longitude, 80.1);
});

test("mergeLiveTrainMetadata allows newer authoritative verifiedEntry to upgrade classification", () => {
  const prev = {
    train_number: "18529",
    train_name: "",
    train_category: null,
    train_color: UNRESOLVED_TRAIN_COLOR,
    enrichment_status: "UNKNOWN",
    latitude: 21.1,
    longitude: 81.3,
    is_live: true,
  };
  const upgraded = mergeLiveTrainMetadata(prev, prev, {
    verifiedEntry: {
      category: "Express",
      train_name: "Durg - Visakhapatnam Express",
      source_station_name: "Durg Jn",
      destination_station_name: "Visakhapatnam Jn",
    },
    catStatus: "READY",
  });
  assert.equal(upgraded.train_category, "Express");
  assert.equal(upgraded.train_color, TRAIN_CATEGORY_COLORS.Express.color);
  assert.equal(upgraded.enrichment_status, "RESOLVED");
  assert.equal(upgraded.train_name, "Durg - Visakhapatnam Express");
  assert.equal(computeLiveTrainInstanceId(upgraded), computeLiveTrainInstanceId(prev));
});

test("mergeLiveTrainMetadata keeps Others orange distinct from genuinely unresolved slate grey", () => {
  const unresolved = mergeLiveTrainMetadata(
    null,
    { train_number: "99991", train_name: "", train_category: null, is_live: true },
    { verifiedEntry: null, catStatus: "READY" }
  );
  assert.equal(unresolved.train_category, null);
  assert.equal(unresolved.train_color, UNRESOLVED_TRAIN_COLOR);
  assert.equal(unresolved.enrichment_status, "UNKNOWN");

  const genuineOthers = mergeLiveTrainMetadata(
    null,
    { train_number: "78815", train_name: "Raipur - Antagarh DEMU", train_category: null, is_live: true },
    { verifiedEntry: { category: "Others" }, catStatus: "READY" }
  );
  assert.equal(genuineOthers.train_category, "Others");
  assert.equal(genuineOthers.train_color, TRAIN_CATEGORY_COLORS.Others.color);
  assert.equal(genuineOthers.enrichment_status, "RESOLVED");
});

test("isTrainVisibleForCategories shows unresolved only in All Categories and hides them when filtered", () => {
  const allCats = new Set(APPROVED_TRAIN_CATEGORIES);
  const withoutOthers = new Set(
    APPROVED_TRAIN_CATEGORIES.filter((c) => c !== "Others")
  );
  const unresolvedCls = resolveTrainClassification({ trainName: "", explicitCategory: null });
  const othersCls = resolveTrainClassification({ verifiedEntry: { category: "Others" } });
  const shatabdiCls = resolveTrainClassification({ verifiedEntry: { category: "Shatabdi" } });
  const janShatabdiCls = resolveTrainClassification({ verifiedEntry: { category: "Jan Shatabdi" } });

  // All Categories enabled: unresolved stays visible with grey fallback
  assert.equal(isTrainVisibleForCategories(unresolvedCls, allCats), true);
  assert.equal(isTrainVisibleForCategories(othersCls, allCats), true);

  // Hide All: nothing visible
  assert.equal(isTrainVisibleForCategories(unresolvedCls, new Set()), false);
  assert.equal(isTrainVisibleForCategories(othersCls, new Set()), false);

  // Subset filter (Others toggled off): unresolved MUST be hidden
  assert.equal(isTrainVisibleForCategories(unresolvedCls, withoutOthers), false);
  assert.equal(isTrainVisibleForCategories(othersCls, withoutOthers), false);

  // Every individual category tested explicitly (including Shatabdi vs Jan Shatabdi)
  for (const cat of APPROVED_TRAIN_CATEGORIES) {
    const single = new Set([cat]);
    assert.equal(isTrainVisibleForCategories(unresolvedCls, single), false, `${cat}: unresolved must be hidden`);
    const matchCls = resolveTrainClassification({ verifiedEntry: { category: cat } });
    assert.equal(isTrainVisibleForCategories(matchCls, single), true, `${cat}: own category must be visible`);
    assert.equal(matchCls.color, TRAIN_CATEGORY_COLORS[cat].color);
    for (const otherCat of APPROVED_TRAIN_CATEGORIES) {
      if (otherCat === cat) continue;
      const otherCls = resolveTrainClassification({ verifiedEntry: { category: otherCat } });
      assert.equal(isTrainVisibleForCategories(otherCls, single), false, `${cat}: ${otherCat} must be hidden`);
    }
  }
  assert.equal(isTrainVisibleForCategories(shatabdiCls, new Set(["Jan Shatabdi"])), false);
  assert.equal(isTrainVisibleForCategories(janShatabdiCls, new Set(["Shatabdi"])), false);
});

test("mergeLiveTrainMetadata never infers LIVE status from category or name", () => {
  const merged = mergeLiveTrainMetadata(
    null,
    {
      train_number: "22436",
      train_name: "Vande Bharat Express",
      train_category: "Vande Bharat",
      is_live: false,
      is_stale: true,
    },
    { verifiedEntry: { category: "Vande Bharat" }, catStatus: "READY" }
  );
  assert.equal(merged.train_category, "Vande Bharat");
  assert.equal(merged.is_live, false);
  assert.equal(merged.is_stale, true);
});

test("Sampark Kranti official S Kranti abbreviation resolves identically in frontend", () => {
  for (const name of [
    "DELHI H NIZAMUDDIN - JABALPUR S Kranti Exp",
    "JABALPUR - DELHI H NIZAMUDDIN S. Kranti Exp",
    "Madurai - H. Nizamuddin Tamil Nadu S Kranti",
  ]) {
    const cls = resolveTrainClassification({ trainName: name });
    assert.equal(cls.isResolved, true);
    assert.equal(cls.category, "Sampark Kranti");
    assert.equal(cls.color, TRAIN_CATEGORY_COLORS["Sampark Kranti"].color);
  }
});

test("EXP and SF EXP abbreviations match Express (#FF5EC4) and Superfast Express (#00C2A8) with token awareness and priority", () => {
  for (const name of [
    "EXP",
    "EXP.",
    "INTERCITY EXP",
    "PASSENGER EXP",
    "PASSENGER/EXP",
    "MAIL EXP",
    "INTERCITY-EXP",
    "MAIL/EXP",
    "EXPRESS",
  ]) {
    const cls = resolveTrainClassification({ trainName: name });
    assert.equal(cls.isResolved, true, name);
    assert.equal(cls.category, "Express", name);
    assert.equal(cls.color, "#FF5EC4", name);
  }

  for (const name of [
    "SF EXP",
    "SF-EXP",
    "SF/EXP",
    "SF_EXP",
    "SF.EXP",
    "SF-EXP.",
    "S.F.EXP",
    "S.F.-EXP",
    "SFEXP",
    "SFEXPRESS",
    "CHENNAI SF EXP",
    "HOWRAH SF-EXP",
    "MUMBAI SFEXP",
    "DELHI SUPERFAST EXP",
    "DELHI SUPER FAST EXP",
    "DELHI SUPERFAST-EXP",
    "DELHI SUPER-FAST EXP",
    "MUMBAI SUPERFAST EXPRESS",
    "Example S.F. Express",
  ]) {
    const cls = resolveTrainClassification({ trainName: name });
    assert.equal(cls.isResolved, true, name);
    assert.equal(cls.category, "Superfast Express", name);
    assert.equal(cls.color, "#00C2A8", name);
  }

  for (const name of [
    "NON-SF EXP",
    "NON-SUPERFAST EXP",
    "MYSORE - SFG EXP",
    "SFD EXPRESS",
  ]) {
    const cls = resolveTrainClassification({ trainName: name });
    assert.equal(cls.isResolved, true, name);
    assert.equal(cls.category, "Express", name);
    assert.equal(cls.color, "#FF5EC4", name);
  }

  for (const name of [
    "EXPORT SHUTTLE",
    "EXPERIMENT SPECIAL",
    "EXPERT LOCAL",
    "EXPLORER MEMU",
    "COMPLEX PASSENGER",
    "EXPECTED DEMU",
    "INDEX LOCAL",
    "EXP123 SPECIAL",
    "SAFETY SPECIAL",
    "TRANSFER LOCAL",
    "SATISFACTION MEMU",
    "MYSF PASSENGER",
    "SF123 LOCAL",
    "CLASSIFICATION DEMO",
  ]) {
    const cls = resolveTrainClassification({ trainName: name });
    assert.equal(cls.category, "Others", name);
  }

  for (const [name, expected] of [
    ["HOWRAH RAJDHANI EXP", "Rajdhani"],
    ["BHOPAL SHATABDI EXP", "Shatabdi"],
    ["ERNAKULAM JAN SHATABDI EXP", "Jan Shatabdi"],
    ["SEALDAH DURONTO EXP", "Duronto"],
    ["VANDE BHARAT EXP", "Vande Bharat"],
    ["MP SAMPARK KRANTI EXP", "Sampark Kranti"],
    ["CHENNAI SF EXP", "Superfast Express"],
    ["MUMBAI SUPERFAST EXP", "Superfast Express"],
  ]) {
    const cls = resolveTrainClassification({ trainName: name });
    assert.equal(cls.category, expected, name);
  }

  // Verified higher-priority entry must never be overridden by EXP/SF in name
  const verifiedWins = resolveTrainClassification({
    verifiedEntry: { category: "Rajdhani" },
    trainName: "HOWRAH SFEXP",
  });
  assert.equal(verifiedWins.category, "Rajdhani");
  assert.equal(verifiedWins.color, TRAIN_CATEGORY_COLORS.Rajdhani.color);
});

test("directional / multi-day concurrent instances keep distinct stable instance IDs", () => {
  const runDay1 = computeLiveTrainInstanceId({ train_number: "01449", day_offset: 1 });
  const runDay2 = computeLiveTrainInstanceId({ train_number: "01449", day_offset: 2 });
  assert.notEqual(runDay1, runDay2);
  assert.equal(runDay1, "01449:offset_1");
  assert.equal(runDay2, "01449:offset_2");
});

test("frontend verifiedRegistryOverlay.json has full parity with backend registry", async () => {
  const fs = await import("node:fs");
  const path = await import("node:path");
  const baseDir = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
  const overlayPath = path.resolve(baseDir, "../src/data/verifiedRegistryOverlay.json");
  const registryPath = path.resolve(baseDir, "../../backend/data/train_classification_registry.json");
  const payload = JSON.parse(fs.readFileSync(overlayPath, "utf-8"));
  const registry = JSON.parse(fs.readFileSync(registryPath, "utf-8"));
  const regRecords = registry.records;

  assert.ok(payload.version);
  assert.equal(Object.keys(payload.data).length, Object.keys(regRecords).length);
  assert.equal(payload.count, Object.keys(payload.data).length);
  assert.equal(payload.data["12461"]?.category, "Vande Bharat");
  assert.equal(payload.data["12462"]?.category, "Vande Bharat");
  assert.equal(payload.data["12121"]?.category, "Sampark Kranti");
  assert.equal(payload.data["12122"]?.category, "Sampark Kranti");
  assert.equal(payload.data["12277"]?.category, "Shatabdi");
  assert.equal(payload.data["12235"]?.category, "Express");
  assert.equal(payload.data["02423"]?.category, "Rajdhani");
  assert.equal(payload.data["05697"]?.category, "Express");
  assert.equal(payload.data["12275"]?.category, "Express");
  assert.equal(payload.data["22330"]?.category, "Express");
  assert.ok("00132" in payload.data, "Leading-zero train number 00132 must be preserved");
  assert.ok("00150" in payload.data, "Leading-zero train number 00150 must be preserved");

  for (const [tn, regEntry] of Object.entries(regRecords)) {
    const ovEntry = payload.data[tn];
    assert.ok(ovEntry, `Missing train ${tn} in overlay`);
    assert.equal(ovEntry.category, regEntry.display_category, `Category mismatch for ${tn}`);
    assert.equal(ovEntry.service_type, regEntry.service_type || regEntry.display_category, `service_type mismatch for ${tn}`);
    assert.ok(APPROVED_TRAIN_CATEGORIES.includes(ovEntry.category), `${tn}: ${ovEntry.category}`);
  }
});
