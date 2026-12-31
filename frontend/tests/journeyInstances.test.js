import test from "node:test";
import assert from "node:assert/strict";

import {
  addCalendarDays,
  classifyJourneyDateRelation,
  computeJourneyInstanceKey,
  getTodayISTDate,
  resolveJourneyDate,
} from "../src/utils/journeyDateResolver.js";
import {
  buildUnifiedTrainIntelligence,
  normalizeLokoLiveMapResponse,
} from "../src/utils/lokoNormalizer.js";
import { TRAIN_CATEGORY_COLORS } from "../src/utils/trainColors.js";

const SAMPLE_SCHEDULE = {
  train_number: "12301",
  train_name: "Howrah Rajdhani Express",
  runs_on_days: "Mon,Wed,Fri",
  total_distance_km: 1451,
  stops: [
    { sequence: 1, station_code: "HWH", station_name: "Howrah Jn", is_origin: true, is_stopping: true, journey_day: 1, scheduled_departure: "16:50", distance_km: 0 },
    { sequence: 2, station_code: "DDU", station_name: "Pt DD Upadhyaya Jn", is_stopping: true, journey_day: 2, scheduled_arrival: "00:55", scheduled_departure: "01:05", distance_km: 660 },
    { sequence: 3, station_code: "NDLS", station_name: "New Delhi", is_destination: true, is_stopping: true, journey_day: 2, scheduled_arrival: "10:05", distance_km: 1451 },
  ],
};

test("preserves concurrent multi-day instances of the same train number without collisions", () => {
  // Dec 31 2026 20:00 UTC => Jan 1 2027 01:30 IST
  const feedMs = Date.parse("2026-12-31T20:00:00Z");
  const payload = {
    meta: { dataId: feedMs, timestamp: new Date(feedMs).toISOString() },
    trains: [
      // Run started Dec 31 (dayOffset = 1)
      ["12301", 1, 1, 25.28, 83.12, 290, 12, 1, 1, "DDU", 660, "NDLS", 1451, 118],
      // Run started Jan 1 (dayOffset = 0)
      ["12301", 1, 0, 22.58, 88.34, 0, 0, 0, 1, "HWH", 0, "DDU", 660, 0],
    ],
  };

  const res = normalizeLokoLiveMapResponse(payload);
  assert.equal(res.totalReturned, 2);
  assert.equal(res.validCount, 2);
  assert.equal(res.duplicateCount, 0);

  const dates = res.trains.map((t) => t.journeyDate).sort();
  assert.deepEqual(dates, ["2026-12-31", "2027-01-01"]);

  const keys = res.trains.map((t) =>
    computeJourneyInstanceKey(t.trainNumber, t.journeyDate, t.dayOffset)
  );
  assert.notEqual(keys[0], keys[1]);
});

test("same train number with same dayOffset still deduplicates preferring live record", () => {
  const feedMs = Date.parse("2026-12-31T20:00:00Z");
  const payload = {
    meta: { dataId: feedMs, timestamp: new Date(feedMs).toISOString() },
    trains: [
      ["12301", 1, 1, 25.2, 83.1, 0, 0, 0, 0, "DDU", 660, "NDLS", 1451, 0],
      ["12301", 1, 1, 25.4, 82.9, 285, 10, 1, 1, "DDU", 660, "NDLS", 1451, 112],
    ],
  };

  const res = normalizeLokoLiveMapResponse(payload);
  assert.equal(res.validCount, 1);
  assert.equal(res.duplicateCount, 1);
  assert.equal(res.trains[0].isLive, true);
  assert.equal(res.trains[0].latitude, 25.4);
  assert.equal(res.trains[0].journeyDate, "2026-12-31");
});

test("overnight live record resolves to previous originating IST service date", () => {
  // 2027-01-01 01:30 IST
  const now = new Date("2026-12-31T20:00:00Z");
  const res = resolveJourneyDate(
    {
      train_number: "12301",
      day_offset: 1,
      observation_timestamp: now.toISOString(),
    },
    { now }
  );
  assert.equal(res.resolvedJourneyDate, "2026-12-31");
  assert.equal(res.resolutionSource, "PROVIDER_DAY_OFFSET");
});

test("classifyJourneyDateRelation accurately separates past, today, and future in IST", () => {
  const now = new Date("2026-12-31T20:00:00Z"); // 2027-01-01 01:30 IST
  const today = getTodayISTDate(now);
  assert.equal(today, "2027-01-01");
  assert.equal(classifyJourneyDateRelation(addCalendarDays(today, -1), now), "PAST");
  assert.equal(classifyJourneyDateRelation(today, now), "TODAY");
  assert.equal(classifyJourneyDateRelation(addCalendarDays(today, 1), now), "FUTURE");
});

test("historical journey never displays live marker or mismatched live status", () => {
  const result = buildUnifiedTrainIntelligence({
    trainNumber: "12301",
    journeyDate: "2026-12-28", // Monday (scheduled)
    dataMode: "HISTORICAL",
    schedule: SAMPLE_SCHEDULE,
    liveRecord: {
      train_number: "12301",
      journey_date: "2027-01-01",
      latitude: 25.28,
      longitude: 83.12,
      speed: 118,
      delay_minutes: 15,
      is_live: true,
    },
    liveStatus: {
      journey_date: "2027-01-01",
      journey_status: "RUNNING",
      latitude: 25.28,
      longitude: 83.12,
      speed: 118,
    },
    fallbackRouteData: {
      basic: {
        train_name: "Howrah Rajdhani Express",
        service_type: "Rajdhani",
        display_category: "Rajdhani",
        running_days: "Mon,Wed,Fri",
      },
    },
  });

  assert.equal(result.train.data_mode, "HISTORICAL");
  assert.equal(result.train.journey_date, "2026-12-28");
  assert.equal(result.train.category, "Rajdhani");
  assert.equal(result.train.service_type, "Rajdhani");
  assert.equal(result.train.display_category, "Rajdhani");
  assert.equal(result.train.speed_kmph, null);
  assert.equal(result.train.delay_minutes, null);
  assert.equal(result.train.historical_status, "UNAVAILABLE");
  assert.equal(result.position.latitude, null);
  assert.equal(result.position.longitude, null);
  assert.equal(result.position.position_status, "POSITION_UNAVAILABLE");
  assert.equal(result.position.source, "HISTORICAL");
});

test("historical journey respects non-operating weekday schedule", () => {
  const result = buildUnifiedTrainIntelligence({
    trainNumber: "12301",
    journeyDate: "2026-12-29", // Tuesday (not in Mon,Wed,Fri)
    dataMode: "HISTORICAL",
    schedule: SAMPLE_SCHEDULE,
  });

  assert.equal(result.train.scheduled_on_date, false);
  assert.equal(result.train.historical_status, "NOT_SCHEDULED");
  assert.equal(result.train.journey_status, "NOT_SCHEDULED");
  assert.equal(result.position.latitude, null);
});

test("future journey shows Yet to start without live marker or cancellation assumption", () => {
  const scheduled = buildUnifiedTrainIntelligence({
    trainNumber: "12301",
    journeyDate: "2027-01-04", // Monday (scheduled)
    dataMode: "FUTURE",
    schedule: SAMPLE_SCHEDULE,
    liveRecord: {
      train_number: "12301",
      journey_date: "2027-01-01",
      latitude: 25.28,
      longitude: 83.12,
      speed: 118,
      is_live: true,
    },
    liveStatus: {
      journey_date: "2027-01-01",
      journey_status: "RUNNING",
      latitude: 25.28,
      longitude: 83.12,
      speed: 118,
    },
  });

  assert.equal(scheduled.train.data_mode, "FUTURE");
  assert.equal(scheduled.train.journey_date, "2027-01-04");
  assert.equal(scheduled.train.journey_status, "YET_TO_START");
  assert.equal(scheduled.train.scheduled_on_date, true);
  assert.equal(scheduled.train.progress_percentage, 0);
  assert.equal(scheduled.train.current_distance_km, null);
  assert.equal(scheduled.train.speed_kmph, null);
  assert.equal(scheduled.train.delay_minutes, null);
  assert.equal(scheduled.train.current_position, null);
  assert.equal(scheduled.train.category, "Rajdhani");
  assert.equal(TRAIN_CATEGORY_COLORS[scheduled.train.category].color, "#F5222D");
  assert.equal(scheduled.position.latitude, null);
  assert.equal(scheduled.position.longitude, null);
  assert.equal(scheduled.position.source, "FUTURE");
  assert.equal(scheduled.position.position_status, "POSITION_UNAVAILABLE");

  // Non-operating future date marks NOT_SCHEDULED (still not CANCELLED)
  const nonOperating = buildUnifiedTrainIntelligence({
    trainNumber: "12301",
    journeyDate: "2027-01-05", // Tuesday
    dataMode: "FUTURE",
    schedule: SAMPLE_SCHEDULE,
  });
  assert.equal(nonOperating.train.scheduled_on_date, false);
  assert.equal(nonOperating.train.journey_status, "NOT_SCHEDULED");
  assert.equal(nonOperating.position.latitude, null);
});

test("live mode rejects mismatched originating-date liveRecord and liveStatus", () => {
  const result = buildUnifiedTrainIntelligence({
    trainNumber: "12301",
    journeyDate: "2027-01-01",
    dataMode: "LIVE",
    schedule: SAMPLE_SCHEDULE,
    liveRecord: {
      train_number: "12301",
      journey_date: "2026-12-31", // yesterday's overnight run!
      latitude: 25.28,
      longitude: 83.12,
      speed: 120,
      delay_minutes: 25,
      is_live: true,
    },
    liveStatus: {
      journey_date: "2026-12-31",
      journey_status: "RUNNING",
      latitude: 25.28,
      longitude: 83.12,
      speed: 120,
      delay_minutes: 25,
    },
  });

  // Must NOT contaminate 2027-01-01 instance with 2026-12-31 live position!
  assert.equal(result.train.journey_date, "2027-01-01");
  assert.equal(result.train.instance_key, "12301:2027-01-01");
  assert.equal(result.position.latitude, null);
  assert.equal(result.position.longitude, null);
  assert.equal(result.train.delay_minutes, null);
  assert.equal(result.train.speed_kmph, null);
  assert.equal(result.train.journey_status, "YET_TO_START");
});
