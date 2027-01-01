import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  CHANGE_EVENT_TYPES,
  classifyAndValidateLiveSnapshot,
  createUnresolvedQueueState,
  evaluateLiveTrackingEligibility,
  formatResilientStatusLabel,
  GATE_STATES,
  getDueRecheckTrainNumbers,
  isNonStandardShuttleRecord,
  markRecheckAttempted,
  mergeCategoryMaps,
  mergeVerifiedUpdatesSafely,
  normalizeTrainNumberKey,
  PROVISIONAL_OTHERS_COLOR,
  RECORD_STATUSES,
  TRACKING_ELIGIBILITY,
  updateUnresolvedQueue,
} from "../src/utils/classificationGate.js";
import { normalizeLokoRecord } from "../src/utils/lokoNormalizer.js";
import {
  APPROVED_TRAIN_CATEGORIES,
  isTrainVisibleForCategories,
  TRAIN_CATEGORY_COLORS,
  UNRESOLVED_TRAIN_COLOR,
} from "../src/utils/trainColors.js";

const baseDir = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const overlayJson = JSON.parse(
  fs.readFileSync(path.resolve(baseDir, "../src/data/verifiedRegistryOverlay.json"), "utf-8")
);
const overlayData = overlayJson.data;

test("GATE_STATES defines the complete 8-state classification-first lifecycle", () => {
  for (const key of [
    "INITIALIZING",
    "FETCHING_LIVE_FEED",
    "LOADING_CLASSIFICATION_REGISTRY",
    "CLASSIFYING_TRAINS",
    "VALIDATING_CLASSIFICATIONS",
    "READY",
    "CLASSIFICATION_INCOMPLETE",
    "ERROR",
  ]) {
    assert.equal(GATE_STATES[key], key);
  }
});

test("verifiedRegistryOverlay carries full metadata parity across all 16051 records", () => {
  assert.equal(overlayJson.version, "2027.01.6");
  assert.equal(Object.keys(overlayData).length, 16051);
  assert.equal(overlayData["68768"].category, "Others");
  assert.equal(overlayData["68768"].service_type, "MEMU");
  assert.equal(overlayData["68768"].category_color, "#FF7043");
  const supplied40 = [
    "00454","08245","09707","13265","14502","14656","14812","15317","15318","15677",
    "16237","16238","16243","16244","16249","16250","16275","16276","16379","17081",
    "17689","18062","26407","26655","26656","26659","26903","33864","33868","34559",
    "35026","56215","61629","63278","64635","64636","64637","65140","66074","77653",
  ];
  for (const tn of supplied40) {
    assert.ok(overlayData[tn], `Missing supplied train ${tn}`);
    assert.equal(overlayData[tn].category_color, TRAIN_CATEGORY_COLORS[overlayData[tn].category].color);
  }
  for (const [tn, rec] of Object.entries(overlayData)) {
    assert.match(tn, /^\d{4,6}$/);
    assert.ok(APPROVED_TRAIN_CATEGORIES.includes(rec.category), `${tn} invalid category`);
    assert.equal(rec.category_color, TRAIN_CATEGORY_COLORS[rec.category].color, `${tn} color mismatch`);
    assert.ok(rec.display_category, `${tn} missing display_category`);
    assert.ok(rec.service_type, `${tn} missing service_type`);
    assert.ok(rec.classification_source, `${tn} missing classification_source`);
    assert.ok(rec.verification_status, `${tn} missing verification_status`);
    assert.ok(rec.confidence, `${tn} missing confidence`);
  }
});

test("normalizeTrainNumberKey strictly preserves leading zeros", () => {
  assert.equal(normalizeTrainNumberKey("00132"), "00132");
  assert.equal(normalizeTrainNumberKey("02423"), "02423");
  assert.equal(normalizeTrainNumberKey(" 12301 "), "12301");
  assert.equal(normalizeTrainNumberKey(""), "");
  assert.equal(normalizeTrainNumberKey("ABC"), "");
});

test("mergeCategoryMaps prefers newer verified version and detects backend/overlay mismatches", () => {
  const backendPartial = {
    "12122": {
      category: "Express", // stale wrong backend value (older version)
      registry_version: "2027.01.1",
      train_name: "MP Sampark Kranti",
      verification_status: "VERIFIED",
      confidence: "MEDIUM",
    },
    "00132": {
      category: "Others",
      registry_version: "2027.01.2",
      verification_status: "VERIFIED",
      confidence: "HIGH",
    },
    "12301": {
      category: "Rajdhani",
      registry_version: "2027.01.2",
      verification_status: "VERIFIED",
      confidence: "HIGH",
    },
  };
  const { map, sourceByTrain, consistencyMismatches, registryVersion } = mergeCategoryMaps(
    backendPartial,
    overlayData,
    { backendVersion: "2027.01.1", overlayVersion: "2027.01.6", backendOk: true, returnMeta: true }
  );
  assert.equal(registryVersion, "2027.01.6");
  assert.equal(map["12122"].category, "Sampark Kranti");
  assert.equal(map["12122"].category_color, TRAIN_CATEGORY_COLORS["Sampark Kranti"].color);
  assert.equal(sourceByTrain["12122"], "LOCAL_PREFERRED");
  assert.equal(sourceByTrain["12301"], "BACKEND_AND_LOCAL");
  assert.equal(consistencyMismatches.length, 1);
  assert.equal(consistencyMismatches[0].train_number, "12122");
  assert.equal(Object.keys(map).length, 16051);

  // Newer backend CONFLICT_RESOLVED entry MUST beat older overlay entry
  const newerBackend = {
    "22330": {
      category: "Superfast Express",
      registry_version: "2027.02.0",
      verification_status: "CONFLICT_RESOLVED",
      confidence: "HIGH",
    },
  };
  const upgraded = mergeCategoryMaps(newerBackend, overlayData, {
    backendVersion: "2027.02.0",
    overlayVersion: "2027.01.2",
    backendOk: true,
    returnMeta: true,
  });
  assert.equal(upgraded.map["22330"].category, "Superfast Express");
  assert.equal(upgraded.sourceByTrain["22330"], "BACKEND_PREFERRED");
});

test("classifyAndValidateLiveSnapshot approves complete verified batch including concurrent multi-day instances", () => {
  const trains = [
    { trainNumber: "12301", dayOffset: 0, latitude: 22.58, longitude: 88.34, journeyDate: "2027-01-01" },
    { trainNumber: "12301", dayOffset: 1, latitude: 25.28, longitude: 83.12, journeyDate: "2026-12-31" },
    { trainNumber: "02423", dayOffset: 0, latitude: 27.47, longitude: 94.91, journeyDate: "2027-01-01" },
    { trainNumber: "22330", dayOffset: 0, latitude: 23.0, longitude: 87.3, journeyDate: "2027-01-01" },
    { trainNumber: "12122", dayOffset: 0, latitude: 25.4, longitude: 78.5, journeyDate: "2027-01-01" },
    { trainNumber: "27421", dayOffset: 0, latitude: 22.6, longitude: 88.3, journeyDate: "2027-01-01" },
  ];

  const res = classifyAndValidateLiveSnapshot(trains, overlayData);
  assert.equal(res.allValid, true);
  assert.equal(res.summary.totalInstances, 6);
  assert.equal(res.summary.classifiedCount, 6);
  assert.equal(res.summary.unresolvedCount, 0);
  assert.equal(res.summary.duplicateCount, 0);
  assert.equal(res.summary.colorMismatchCount, 0);

  for (const ft of res.classifiedTrains) {
    assert.ok(APPROVED_TRAIN_CATEGORIES.includes(ft.train_category));
    assert.equal(ft.display_category, ft.train_category);
    assert.ok(ft.service_type);
    assert.ok(ft.classification_source);
    assert.equal(ft.enrichment_status, "RESOLVED");
    assert.equal(ft.train_color, TRAIN_CATEGORY_COLORS[ft.train_category].color);
  }
  const rajIds = res.classifiedTrains.filter((f) => f.train_number === "12301").map((f) => f.instance_id).sort();
  assert.deepEqual(rajIds, ["12301:2026-12-31", "12301:2027-01-01"]);
});

test("classifyAndValidateLiveSnapshot enforces session immutability across live refreshes", () => {
  const initial = classifyAndValidateLiveSnapshot(
    [{ trainNumber: "22330", dayOffset: 0, latitude: 23.0, longitude: 87.3, journeyDate: "2027-01-01" }],
    overlayData
  );
  assert.equal(initial.allValid, true);
  const prevByInstanceId = new Map(initial.classifiedTrains.map((t) => [t.instance_id, t]));

  // Simulate refresh where train 22330 moves and registry temporarily omits/mutates it
  const mutatedMap = { ...overlayData, "22330": { ...overlayData["22330"], category: "Others", category_color: "#FF7043" } };
  const refresh = classifyAndValidateLiveSnapshot(
    [{ trainNumber: "22330", dayOffset: 0, latitude: 23.15, longitude: 87.45, journeyDate: "2027-01-01", speed: 92 }],
    mutatedMap,
    { prevByInstanceId, allowReclassify: false }
  );
  assert.equal(refresh.allValid, true);
  assert.equal(refresh.summary.sessionPreservedCount, 1);
  assert.equal(refresh.classifiedTrains[0].train_category, "Express");
  assert.equal(refresh.classifiedTrains[0].train_color, "#FF5EC4");
  assert.equal(refresh.classifiedTrains[0].latitude, 23.15);
  assert.equal(refresh.classifiedTrains[0].speed, 92);

  // Explicit controlled registry refresh DOES allow reclassification
  const controlled = classifyAndValidateLiveSnapshot(
    [{ trainNumber: "22330", dayOffset: 0, latitude: 23.2, longitude: 87.5, journeyDate: "2027-01-01" }],
    mutatedMap,
    { prevByInstanceId, allowReclassify: true }
  );
  assert.equal(controlled.classifiedTrains[0].train_category, "Others");
  assert.equal(controlled.classifiedTrains[0].train_color, "#FF7043");
});

test("classifyAndValidateLiveSnapshot blocks READY on unknown trains without guessing Express or Others", () => {
  const trains = [
    { trainNumber: "12301", dayOffset: 0, latitude: 22.58, longitude: 88.34, journeyDate: "2027-01-01" },
    { trainNumber: "99991", dayOffset: 0, latitude: 19.07, longitude: 72.87, journeyDate: "2027-01-01" },
  ];
  const res = classifyAndValidateLiveSnapshot(trains, overlayData);
  assert.equal(res.allValid, false);
  assert.equal(res.summary.classifiedCount, 1);
  assert.equal(res.summary.unresolvedCount, 1);
  assert.equal(res.unresolvedTrains[0].train_number, "99991");
  assert.equal(res.unresolvedTrains[0].train_category, null);
  assert.equal(res.unresolvedTrains[0].train_color, UNRESOLVED_TRAIN_COLOR);
  assert.equal(res.unresolvedTrains[0].enrichment_status, "UNKNOWN");
});

test("classifyAndValidateLiveSnapshot flags duplicate journey instances and color mismatches", () => {
  const dup = classifyAndValidateLiveSnapshot(
    [
      { trainNumber: "12301", dayOffset: 0, latitude: 22.58, longitude: 88.34, journeyDate: "2027-01-01" },
      { trainNumber: "12301", dayOffset: 0, latitude: 22.6, longitude: 88.3, journeyDate: "2027-01-01" },
    ],
    overlayData
  );
  assert.equal(dup.allValid, false);
  assert.deepEqual(dup.duplicateIds, ["12301:2027-01-01"]);

  const badColorMap = {
    ...overlayData,
    "12301": { ...overlayData["12301"], category_color: "#64748B" },
  };
  const mm = classifyAndValidateLiveSnapshot(
    [{ trainNumber: "12301", dayOffset: 0, latitude: 22.58, longitude: 88.34, journeyDate: "2027-01-01" }],
    badColorMap
  );
  assert.equal(mm.allValid, false);
  assert.equal(mm.summary.colorMismatchCount, 1);
});

test("invalid train numbers retain complete untruncated diagnostic metadata without weakening validation", () => {
  const rawRow = ["SAMPLE-X", 3, 0, 19.07, 72.87, 90, 5, 1, 1, "CSMT", 0, "PUNE", 192, 60];
  const res = classifyAndValidateLiveSnapshot(
    [
      {
        trainNumber: "SAMPLE-X",
        typeId: 3,
        dayOffset: 0,
        journeyDate: "2027-01-01",
        latitude: 19.07,
        longitude: 72.87,
        bearing: 90,
        delayMinutes: 5,
        departed: true,
        isLive: true,
        currentStation: "CSMT",
        nextStation: "PUNE",
        speed: 60,
        rawRecord: rawRow,
      },
    ],
    overlayData
  );
  assert.equal(res.allValid, false);
  assert.equal(res.summary.invalidNumberCount, 1);
  assert.equal(res.invalidNumbers.length, 1);
  const diag = res.invalidNumbers[0];
  assert.equal(diag.raw_train_number, "SAMPLE-X");
  assert.equal(diag.normalized_train_number, "");
  assert.equal(diag.instance_id, "SAMPLE-X:2027-01-01");
  assert.equal(diag.type_id, 3);
  assert.equal(diag.current_station, "CSMT");
  assert.equal(diag.next_station, "PUNE");
  assert.equal(diag.failing_field, "train_number");
  assert.deepEqual(diag.raw_loko_record, rawRow);
  assert.ok(diag.validation_error.includes("SAMPLE-X"));
});

test("exact 7-SPL 3 Matheran shuttle record is explicitly excluded without blocking passenger trains or guessing category", () => {
  const rawShuttle = ["7-SPL 3", 9, 0, 18.99418, 73.2735, 261.9, 0, 1, 0, "ANLG", 0, "MAE", 2, 0];
  const rawRegular = ["12301", 1, 0, 22.58, 88.34, 300, 0, 1, 1, "HWH", 0, "DHN", 259, 105];
  const rawNotLivePassenger = ["11063", 3, 0, 11.65, 78.15, 0, 0, 1, 0, "PDI", 0, "JBC", 10, 0];
  const freshIso = new Date().toISOString();
  const ctx = { feedTimestamp: freshIso, observationTimestamp: freshIso };

  const normShuttle = normalizeLokoRecord(rawShuttle, ctx);
  const normRegular = normalizeLokoRecord(rawRegular, ctx);
  const normNotLive = normalizeLokoRecord(rawNotLivePassenger, ctx);

  assert.equal(isNonStandardShuttleRecord(normShuttle.trainNumber, normShuttle), true);
  assert.equal(isNonStandardShuttleRecord("7-SPL 3", { typeId: 3, currentStation: "HWH", nextStation: "DLI" }), false);
  assert.equal(isNonStandardShuttleRecord("11039-Slip", { typeId: 9, currentStation: "ANLG", nextStation: "MAE" }), false);
  assert.equal(isNonStandardShuttleRecord("12345A", { typeId: 9 }), false);

  const res = classifyAndValidateLiveSnapshot([normRegular, normNotLive, normShuttle], overlayData);
  assert.equal(res.allValid, true);
  assert.equal(res.summary.totalInstances, 3);
  assert.equal(res.summary.eligibleInstances, 2);
  assert.equal(res.summary.excludedNonStandardCount, 1);
  assert.equal(res.summary.classifiedCount, 2);
  assert.equal(res.summary.invalidNumberCount, 0);
  assert.equal(res.summary.unresolvedCount, 0);
  assert.equal(res.classifiedTrains.length, 2);
  // 11063 (isLive: false) MUST remain classified and NOT silently dropped
  assert.ok(res.classifiedTrains.some((t) => t.train_number === "11063"));
  // 7-SPL 3 MUST NOT enter classifiedTrains or receive a fabricated category
  assert.ok(!res.classifiedTrains.some((t) => t.train_number === "7-SPL 3"));
  assert.equal(res.excludedNonStandardRecords[0].raw_train_number, "7-SPL 3");
  assert.equal(res.excludedNonStandardRecords[0].exclusion_reason, "NON_STANDARD_HERITAGE_SHUTTLE_IDENTIFIER");
  assert.deepEqual(res.excludedNonStandardRecords[0].raw_loko_record, rawShuttle);

  // Unknown genuine passenger train MUST still block READY
  const normUnknown = normalizeLokoRecord(["99991", 3, 0, 19.07, 72.87, 90, 0, 1, 1, "CSMT", 0, "PUNE", 192, 60], ctx);
  const blockedUnknown = classifyAndValidateLiveSnapshot([normRegular, normShuttle, normUnknown], overlayData);
  assert.equal(blockedUnknown.allValid, false);
  assert.equal(blockedUnknown.summary.unresolvedCount, 1);
  assert.equal(blockedUnknown.unresolvedTrains[0].train_number, "99991");

  // Malformed identifier MUST still fail /^\d{4,6}$/
  const normMalformed = normalizeLokoRecord(["11039-Slip", 3, 0, 19.07, 72.87, 90, 0, 1, 1, "CSMT", 0, "PUNE", 192, 60], ctx);
  const blockedMalformed = classifyAndValidateLiveSnapshot([normRegular, normShuttle, normMalformed], overlayData);
  assert.equal(blockedMalformed.allValid, false);
  assert.equal(blockedMalformed.summary.invalidNumberCount, 1);
  assert.equal(blockedMalformed.invalidNumbers[0].raw_train_number, "11039-Slip");
  // Resilient verified-publication model: valid trains STILL publish without blocking!
  assert.equal(blockedMalformed.canPublishVerified, true);
  assert.equal(blockedMalformed.verifiedTrains.length, 1);
  assert.equal(blockedMalformed.verifiedTrains[0].train_number, "12301");
});

test("resilient verified-publication isolates unknown/invalid/ambiguous/pending trains while publishing 2000+ verified trains with zero grey markers", () => {
  const verifiedKeys = Object.keys(overlayData).slice(0, 2000);
  const trains = verifiedKeys.map((tn, idx) => ({
    trainNumber: tn,
    dayOffset: 0,
    journeyDate: "2027-01-01",
    latitude: 18 + (idx % 10) * 0.5,
    longitude: 73 + (idx % 15) * 0.5,
    typeId: 2,
    isLive: idx % 5 !== 0, // includes stationary isLive: false trains
  }));
  // Inject 1 unknown, 2 more unknowns, 1 malformed, 1 ambiguous, 1 pending, and 7-SPL 3
  trains.push(
    { trainNumber: "99991", dayOffset: 0, journeyDate: "2027-01-01", latitude: 20.1, longitude: 75.2, typeId: 3 },
    { trainNumber: "99992", dayOffset: 0, journeyDate: "2027-01-01", latitude: 21.1, longitude: 76.2, typeId: 4 },
    { trainNumber: "99993", dayOffset: 0, journeyDate: "2027-01-01", latitude: 22.1, longitude: 77.2, typeId: 1 },
    { trainNumber: "BAD-ID", dayOffset: 0, journeyDate: "2027-01-01", latitude: 22.5, longitude: 78.1, typeId: 3 },
    { trainNumber: "88881", dayOffset: 0, journeyDate: "2027-01-01", latitude: 23.0, longitude: 79.0, typeId: 2 },
    { trainNumber: "88882", dayOffset: 0, journeyDate: "2027-01-01", latitude: 23.4, longitude: 79.4, typeId: 2 },
    { trainNumber: "7-SPL 3", dayOffset: 0, journeyDate: "2027-01-01", latitude: 18.99418, longitude: 73.2735, typeId: 9, currentStation: "ANLG", nextStation: "MAE", isLive: false }
  );

  const mapWithEdgeCases = {
    ...overlayData,
    "88881": {
      category: "Express",
      category_color: "#FF5EC4",
      is_ambiguous: true,
      ambiguity_reason: "OVERLAPPING_SERVICES_FOR_TRAIN_NUMBER_ON_DATE",
      service_identity: "SVC_AMBIG",
    },
    "88882": {
      category: "Superfast Express",
      category_color: "#00C2A8",
      verification_status: RECORD_STATUSES.PENDING_VERIFICATION,
    },
  };

  const res = classifyAndValidateLiveSnapshot(trains, mapWithEdgeCases);
  assert.equal(res.allValid, false);
  assert.equal(res.canPublishVerified, true);
  assert.equal(res.verifiedTrains.length, 2000);
  assert.equal(res.summary.unresolvedCount, 3);
  assert.equal(res.summary.invalidNumberCount, 1);
  assert.equal(res.summary.ambiguousCount, 1);
  assert.equal(res.summary.pendingVerificationCount, 1);
  assert.equal(res.summary.excludedNonStandardCount, 1);
  assert.equal(res.statusLabel, "Live Map Ready | 2,000 verified trains | 6 pending verification");

  // Strictly zero grey markers or non-verified trains inside verifiedTrains
  for (const t of res.verifiedTrains) {
    assert.ok(APPROVED_TRAIN_CATEGORIES.includes(t.train_category));
    assert.equal(t.train_color, TRAIN_CATEGORY_COLORS[t.train_category].color);
    assert.notEqual(t.train_color, UNRESOLVED_TRAIN_COLOR);
    assert.equal(t.enrichment_status, "RESOLVED");
  }
  assert.equal(res.verifiedTrains.some((t) => ["99991", "99992", "99993", "BAD-ID", "88881", "88882", "7-SPL 3"].includes(t.train_number)), false);

  // All-resolved status label format check
  assert.equal(
    formatResilientStatusLabel({ verifiedCount: 2097, unresolvedCount: 0, ambiguousCount: 0, pendingVerificationCount: 0, invalidNumberCount: 0 }),
    "Live Map Ready | 2,097 verified trains"
  );
});

test("category changes (Express->SF, Duronto->Express, Passenger->MEMU) update only on verified refresh and never from feed typeId alone", () => {
  const baseTrains = [
    { trainNumber: "12301", dayOffset: 0, journeyDate: "2027-01-01", latitude: 22.58, longitude: 88.34, typeId: 1 },
    { trainNumber: "22330", dayOffset: 0, journeyDate: "2027-01-01", latitude: 23.0, longitude: 87.3, typeId: 3 },
    { trainNumber: "68768", dayOffset: 0, journeyDate: "2027-01-01", latitude: 21.25, longitude: 81.63, typeId: 6 },
  ];
  const initial = classifyAndValidateLiveSnapshot(baseTrains, overlayData);
  const prevMap = new Map(initial.verifiedTrains.map((t) => [t.instance_id, t]));

  // Feed changes typeId ONLY (unverified change) -> must keep verified category & flag VERIFIED_WITH_UPDATED_METADATA
  const feedTypeChanged = classifyAndValidateLiveSnapshot(
    [
      { ...baseTrains[0], typeId: 8 },
      baseTrains[1],
      baseTrains[2],
    ],
    overlayData,
    { prevByInstanceId: prevMap, allowReclassify: false }
  );
  const raj = feedTypeChanged.verifiedTrains.find((t) => t.train_number === "12301");
  assert.equal(raj.train_category, "Rajdhani");
  assert.equal(raj.train_color, "#F5222D");
  assert.equal(raj.record_status, RECORD_STATUSES.VERIFIED_WITH_UPDATED_METADATA);
  assert.equal(feedTypeChanged.summary.updatedMetadataCount, 1);
  assert.equal(feedTypeChanged.detectedChanges[0].event_type, CHANGE_EVENT_TYPES.CATEGORY_CHANGE);
  assert.equal(feedTypeChanged.detectedChanges[0].auto_reclassified, false);

  // Controlled verified registry refresh updates category & color cleanly
  const upgradedMap = {
    ...overlayData,
    "22330": { ...overlayData["22330"], category: "Superfast Express", category_color: "#00C2A8", service_type: "Superfast Express" },
    "12259": { ...overlayData["12259"], category: "Express", category_color: "#FF5EC4", service_type: "Express" },
    "68768": { ...overlayData["68768"], category: "Others", category_color: "#FF7043", service_type: "MEMU" },
  };
  const durontoInit = classifyAndValidateLiveSnapshot(
    [{ trainNumber: "12259", dayOffset: 0, journeyDate: "2027-01-01", latitude: 22.6, longitude: 88.3, typeId: 4 }],
    overlayData
  );
  prevMap.set(durontoInit.verifiedTrains[0].instance_id, durontoInit.verifiedTrains[0]);

  const controlled = classifyAndValidateLiveSnapshot(
    [
      baseTrains[1],
      { trainNumber: "12259", dayOffset: 0, journeyDate: "2027-01-01", latitude: 22.6, longitude: 88.3, typeId: 3 },
      baseTrains[2],
    ],
    upgradedMap,
    { prevByInstanceId: prevMap, allowReclassify: true }
  );
  assert.equal(controlled.verifiedTrains.find((t) => t.train_number === "22330").train_category, "Superfast Express");
  assert.equal(controlled.verifiedTrains.find((t) => t.train_number === "22330").train_color, "#00C2A8");
  assert.equal(controlled.verifiedTrains.find((t) => t.train_number === "12259").train_category, "Express");
  assert.equal(controlled.verifiedTrains.find((t) => t.train_number === "12259").train_color, "#FF5EC4");
  assert.equal(controlled.verifiedTrains.find((t) => t.train_number === "68768").service_type, "MEMU");
  assert.equal(controlled.summary.detectedCategoryChangeCount, 2);
});

test("unresolved queue deduplicates observations, enforces backoff, and clears on resolution", () => {
  const q = createUnresolvedQueueState();
  const t0 = 1_700_000_000_000;
  updateUnresolvedQueue(
    q,
    [
      { train_number: "99991", instance_id: "99991:2027-01-01", record_status: RECORD_STATUSES.UNRESOLVED, type_id: 3, current_station: "HWH" },
      { train_number: "BAD", instance_id: "BAD:2027-01-01", record_status: RECORD_STATUSES.INVALID_IDENTIFIER },
    ],
    new Set(["12301"]),
    t0
  );
  assert.equal(q.size, 2);
  assert.deepEqual(getDueRecheckTrainNumbers(q, t0), ["99991"]);

  // Advance backoff -> must NOT re-fire immediately
  markRecheckAttempted(q, ["99991"], t0);
  assert.deepEqual(getDueRecheckTrainNumbers(q, t0 + 5_000), []);
  // After 30s backoff expires -> due again
  assert.deepEqual(getDueRecheckTrainNumbers(q, t0 + 31_000), ["99991"]);

  // Duplicate observation increments observation_count without duplicating queue entry
  updateUnresolvedQueue(
    q,
    [{ train_number: "99991", instance_id: "99991:2027-01-01", record_status: RECORD_STATUSES.UNRESOLVED }],
    new Set(),
    t0 + 10_000
  );
  assert.equal(q.size, 2);
  assert.equal(q.get("99991:2027-01-01").observation_count, 2);

  // Once resolved, automatically cleared from queue
  updateUnresolvedQueue(q, [], new Set(["99991"]), t0 + 35_000);
  assert.equal(q.has("99991:2027-01-01"), false);
  assert.equal(q.size, 1);
});

test("Live Map eligibility prioritizes active/stationary-active trains and excludes inactive/stale/historical unknown records", () => {
  const nowMs = Date.parse("2027-01-01T08:20:00Z");
  const freshTs = "2027-01-01T08:15:00Z";
  const staleTs = "2027-01-01T05:00:00Z"; // > 2 hours old

  // Direct eligibility checks
  assert.equal(
    evaluateLiveTrackingEligibility({ isLive: true, departed: true, speed: 95, observationTimestamp: freshTs }, { nowMs, todayIst: "2027-01-01" }).state,
    TRACKING_ELIGIBILITY.ACTIVE_LIVE
  );
  // Stationary active (speed=0, isLive=true)
  assert.equal(
    evaluateLiveTrackingEligibility({ isLive: true, departed: true, speed: 0, observationTimestamp: freshTs }, { nowMs, todayIst: "2027-01-01" }).isEligibleForLiveMap,
    true
  );
  // En-route awaiting GPS (isLive=false, departed=true, fresh) — MUST stay eligible!
  const awaitingGps = evaluateLiveTrackingEligibility(
    { isLive: false, departed: true, speed: 0, observationTimestamp: freshTs },
    { nowMs, todayIst: "2027-01-01" }
  );
  assert.equal(awaitingGps.isEligibleForLiveMap, true);
  assert.equal(awaitingGps.state, TRACKING_ELIGIBILITY.STATIONARY_ACTIVE);
  assert.equal(awaitingGps.reason, "DEPARTED_AWAITING_GPS_UPDATE");

  // Inactive unknown (isLive=false, departed=false, no active status) — excluded from active queue
  const inactive = evaluateLiveTrackingEligibility(
    { isLive: false, departed: false, speed: 0, observationTimestamp: freshTs },
    { nowMs, todayIst: "2027-01-01" }
  );
  assert.equal(inactive.isEligibleForLiveMap, false);
  assert.equal(inactive.state, TRACKING_ELIGIBILITY.INACTIVE_NON_LIVE);

  // Stale feed observation (> 2h old) — excluded from active queue
  const stale = evaluateLiveTrackingEligibility(
    { isLive: true, departed: true, speed: 60, observationTimestamp: staleTs },
    { nowMs, todayIst: "2027-01-01" }
  );
  assert.equal(stale.isEligibleForLiveMap, false);
  assert.equal(stale.reason, "STALE_FEED_OBSERVATION");

  // Historical / completed journey — excluded from active queue
  const hist = evaluateLiveTrackingEligibility(
    { isLive: false, departed: true, journeyDate: "2026-12-20", observationTimestamp: freshTs },
    { nowMs, todayIst: "2027-01-01" }
  );
  assert.equal(hist.isEligibleForLiveMap, false);
  assert.equal(hist.state, TRACKING_ELIGIBILITY.HISTORICAL_OR_COMPLETED);

  // Mixed snapshot check: active verified + stationary verified + isLive:false departed verified
  // + active unknown (e.g. 16124 departing 13:30 IST) + inactive unknowns + stale unknown + historical unknown
  const res = classifyAndValidateLiveSnapshot(
    [
      { trainNumber: "12301", dayOffset: 0, journeyDate: "2027-01-01", latitude: 22.58, longitude: 88.34, isLive: true, departed: true, speed: 105, observationTimestamp: freshTs },
      { trainNumber: "68768", dayOffset: 0, journeyDate: "2027-01-01", latitude: 21.25, longitude: 81.63, isLive: true, departed: true, speed: 0, observationTimestamp: freshTs },
      { trainNumber: "11063", dayOffset: 0, journeyDate: "2027-01-01", latitude: 18.86, longitude: 73.32, isLive: false, departed: true, speed: 0, observationTimestamp: freshTs },
      { trainNumber: "16237", dayOffset: 0, journeyDate: "2027-01-01", latitude: 10.52, longitude: 76.21, isLive: true, departed: true, speed: 68, observationTimestamp: freshTs },
      // Active unknown (MUST enter unresolved queue, NEVER published grey)
      { trainNumber: "16124", dayOffset: 0, journeyDate: "2027-01-01", latitude: 12.97, longitude: 77.57, isLive: false, departed: true, speed: 0, observationTimestamp: freshTs },
      // Inactive / stale / historical unknowns (MUST NOT block readiness or pollute unresolved queue!)
      { trainNumber: "69149", dayOffset: 0, journeyDate: "2027-01-01", latitude: 21.70, longitude: 72.99, isLive: false, departed: false, speed: 0, observationTimestamp: freshTs },
      { trainNumber: "99988", dayOffset: 0, journeyDate: "2027-01-01", latitude: 22.1, longitude: 75.1, isLive: true, departed: true, speed: 40, observationTimestamp: staleTs },
      { trainNumber: "99989", dayOffset: 0, journeyDate: "2026-12-20", latitude: 23.1, longitude: 76.1, isLive: false, departed: true, speed: 0, observationTimestamp: freshTs },
      { trainNumber: "99990", dayOffset: 0, journeyDate: "2027-01-01", latitude: 24.1, longitude: 77.1, data_mode: "HISTORICAL", observationTimestamp: freshTs },
    ],
    overlayData,
    { nowMs, todayIst: "2027-01-01" }
  );

  assert.equal(res.canPublishVerified, true);
  assert.equal(res.verifiedTrains.length, 4);
  assert.equal(res.summary.stationaryActiveCount, 3); // 68768, 11063, 16124
  assert.equal(res.summary.unresolvedCount, 1);
  assert.equal(res.unresolvedTrains[0].train_number, "16124");
  assert.equal(res.summary.inactiveExcludedCount, 4); // 69149, 99988, 99989, 99990
  assert.equal(res.statusLabel, "Live Map Ready | 4 verified trains | 1 pending verification");
  assert.ok(res.verifiedTrains.some((t) => t.train_number === "11063"));
  assert.ok(res.verifiedTrains.some((t) => t.train_number === "68768" && t.service_type === "MEMU"));
  assert.ok(res.verifiedTrains.some((t) => t.train_number === "16237"));
  assert.ok(!res.verifiedTrains.some((t) => ["16124", "69149", "99988", "99989", "99990"].includes(t.train_number)));

  // Active unresolved queue receives ONLY 16124 — NOT the 4 inactive/stale/historical unknowns!
  const q = createUnresolvedQueueState();
  updateUnresolvedQueue(q, res.diagnosticQueue, new Set(res.verifiedTrains.map((t) => t.train_number)), nowMs);
  assert.deepEqual(Array.from(q.values()).map((r) => r.train_number), ["16124"]);
});

test("provisional Others rendering, category filtering, automatic upgrade, and stale-response rejection", () => {
  const nowMs = Date.parse("2027-01-01T08:40:00Z");
  const freshTs = "2027-01-01T08:35:00Z";
  const snapshot = [
    { trainNumber: "12301", dayOffset: 0, journeyDate: "2027-01-01", latitude: 22.58, longitude: 88.34, isLive: true, departed: true, speed: 105, observationTimestamp: freshTs },
    // Unknown active train -> MUST appear immediately as provisional Others (#FF7043)
    { trainNumber: "99991", dayOffset: 0, journeyDate: "2027-01-01", latitude: 19.07, longitude: 72.87, isLive: false, departed: true, speed: 0, observationTimestamp: freshTs },
    // Unknown inactive train -> MUST NOT appear even provisionally
    { trainNumber: "69149", dayOffset: 0, journeyDate: "2027-01-01", latitude: 21.70, longitude: 72.99, isLive: false, departed: false, speed: 0, observationTimestamp: freshTs },
  ];

  const initial = classifyAndValidateLiveSnapshot(snapshot, overlayData, { nowMs, todayIst: "2027-01-01" });
  assert.equal(initial.verifiedTrains.length, 1);
  assert.equal(initial.provisionalTrains.length, 1);
  assert.equal(initial.publishableTrains.length, 2);
  assert.equal(initial.inactiveExcludedRecords.length, 1);

  const prov = initial.provisionalTrains[0];
  assert.equal(prov.train_number, "99991");
  assert.equal(prov.train_category, "Others");
  assert.equal(prov.train_color, PROVISIONAL_OTHERS_COLOR);
  assert.equal(prov.train_color, "#FF7043");
  assert.equal(prov.is_provisional, true);
  assert.equal(prov.enrichment_status, RECORD_STATUSES.PROVISIONAL_UNVERIFIED);
  assert.equal(prov.record_status, RECORD_STATUSES.PROVISIONAL_UNVERIFIED);
  assert.notEqual(prov.train_color, UNRESOLVED_TRAIN_COLOR);

  // Category filter: provisional Others shows under Others, hidden under Rajdhani-only
  const provCls = { category: prov.train_category, isResolved: true };
  assert.equal(isTrainVisibleForCategories(provCls, new Set(["Others"])), true);
  assert.equal(isTrainVisibleForCategories(provCls, new Set(["Rajdhani"])), false);
  assert.equal(isTrainVisibleForCategories(provCls, new Set([])), false);

  // Stale-response guard: seq=5 accepted; stale seq=3 MUST be rejected; provisional updates MUST be rejected
  const seqMap = new Map();
  const up1 = mergeVerifiedUpdatesSafely(
    overlayData,
    {
      "99991": {
        category: "Superfast Express",
        service_type: "Superfast Express",
        verification_status: "VERIFIED",
        verification_seq: 5,
      },
      "99992": {
        category: "Others",
        verification_status: "PROVISIONAL_UNVERIFIED",
        is_provisional: true,
        verification_seq: 6,
      },
    },
    seqMap
  );
  assert.deepEqual(up1.appliedTrainNumbers, ["99991"]);
  assert.equal(up1.map["99992"], undefined);

  const staleAttempt = mergeVerifiedUpdatesSafely(
    up1.map,
    {
      "99991": {
        category: "Express",
        verification_status: "VERIFIED",
        verification_seq: 3,
      },
    },
    seqMap
  );
  assert.deepEqual(staleAttempt.appliedTrainNumbers, []);
  assert.deepEqual(staleAttempt.rejectedStaleTrainNumbers, ["99991"]);
  assert.equal(staleAttempt.map["99991"].category, "Superfast Express");

  // Re-run classification after verified update -> provisional 99991 upgrades automatically!
  const upgraded = classifyAndValidateLiveSnapshot(snapshot, up1.map, {
    nowMs,
    todayIst: "2027-01-01",
    allowReclassify: true,
  });
  assert.equal(upgraded.verifiedTrains.length, 2);
  assert.equal(upgraded.provisionalTrains.length, 0);
  const resolved99991 = upgraded.verifiedTrains.find((t) => t.train_number === "99991");
  assert.equal(resolved99991.train_category, "Superfast Express");
  assert.equal(resolved99991.train_color, "#00C2A8");
  assert.equal(resolved99991.is_provisional, undefined);

  // Newer verified category downgrade (Superfast Express -> Express, seq=8) updates marker color cleanly
  const downgrade = mergeVerifiedUpdatesSafely(
    up1.map,
    { "99991": { category: "Express", service_type: "Express", verification_status: "CONFLICT_RESOLVED", verification_seq: 8 } },
    seqMap
  );
  const downgradedSnap = classifyAndValidateLiveSnapshot(snapshot, downgrade.map, {
    nowMs,
    todayIst: "2027-01-01",
    prevByInstanceId: new Map(upgraded.verifiedTrains.map((t) => [t.instance_id, t])),
    allowReclassify: true,
  });
  const d99991 = downgradedSnap.verifiedTrains.find((t) => t.train_number === "99991");
  assert.equal(d99991.train_category, "Express");
  assert.equal(d99991.train_color, "#FF5EC4");
});
