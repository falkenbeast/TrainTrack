import test from "node:test";
import assert from "node:assert/strict";

import {
  APPROVED_TRAIN_CATEGORIES,
  getTrainCategoryColor,
  resolveTrainCategory,
  resolveTrainClassification,
  TRAIN_CATEGORY_COLORS,
  UNRESOLVED_TRAIN_COLOR,
} from "../src/utils/trainColors.js";
import { buildUnifiedTrainIntelligence } from "../src/utils/lokoNormalizer.js";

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
