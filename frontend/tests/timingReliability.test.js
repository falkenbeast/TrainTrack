import test from "node:test";
import assert from "node:assert/strict";

import {
  buildUnifiedTrainIntelligence,
  computeTrainTimingsFingerprint,
  finalizeUnresolvedStations,
  mergeLiveStatusActuals,
  mergeNtesActualTimes,
  normalizeLokoLiveStatus,
} from "../src/utils/lokoNormalizer.js";

test("12533-style payload preserves actuals for passed stations even when departed flag is omitted", () => {
  const payload = {
    data: {
      train_number: "12533",
      train_name: "Pushpak Express",
      start_date: "31-12-2026",
      running_status: "running",
      current_station: "VGLJ",
      departedCurStn: false,
      days_schedule: [
        {
          sno: 1,
          station_code: "LJN",
          station_name: "Lucknow Jn",
          sch_departure_date: "2026-12-31",
          sch_departure_time: "21:25",
          actual_departure_date: "2026-12-31",
          actual_departure_time: "21:30",
          distance_km: 0,
        },
        {
          sno: 2,
          station_code: "CNB",
          station_name: "Kanpur Central",
          sch_arrival_date: "2026-12-31",
          sch_arrival_time: "22:55",
          actual_arrival_date: "2026-12-31",
          actual_arrival_time: "23:05",
          sch_departure_date: "2026-12-31",
          sch_departure_time: "23:00",
          actual_departure_date: "2026-12-31",
          actual_departure_time: "23:12",
          distance_km: 74,
        },
        {
          sno: 3,
          station_code: "ORAI",
          station_name: "Orai",
          sch_arrival_date: "2027-01-01",
          sch_arrival_time: "00:35",
          actual_arrival_date: "2027-01-01",
          actual_arrival_time: "00:50",
          sch_departure_date: "2027-01-01",
          sch_departure_time: "00:37",
          actual_departure_date: "2027-01-01",
          actual_departure_time: "00:52",
          distance_km: 180,
        },
        {
          sno: 4,
          station_code: "VGLJ",
          station_name: "Virangana Lakshmibai Jhansi",
          curStn: true,
          departed: false,
          sch_arrival_date: "2027-01-01",
          sch_arrival_time: "02:35",
          actual_arrival_date: "2027-01-01",
          actual_arrival_time: "02:55",
          sch_departure_date: "2027-01-01",
          sch_departure_time: "02:45",
          actual_departure_date: "2027-01-01",
          actual_departure_time: "03:05",
          distance_km: 294,
        },
        {
          sno: 5,
          station_code: "BPL",
          station_name: "Bhopal Jn",
          source: "eta",
          departed: false,
          sch_arrival_date: "2027-01-01",
          sch_arrival_time: "07:05",
          actual_arrival_date: "2027-01-01",
          actual_arrival_time: "07:25",
          distance_km: 586,
        },
      ],
    },
  };

  const liveStatus = normalizeLokoLiveStatus(payload, "12533", "2026-12-31");
  const { train } = buildUnifiedTrainIntelligence({
    trainNumber: "12533",
    journeyDate: "2026-12-31",
    dataMode: "LIVE",
    liveStatus,
  });

  // LJN origin departure recorded as actual
  assert.equal(train.stations[0].departure.actual?.time, "21:30");
  // CNB & ORAI (passed, departed omitted) MUST be actuals, NOT expected
  assert.equal(train.stations[1].arrival.actual?.time, "23:05");
  assert.equal(train.stations[1].departure.actual?.time, "23:12");
  assert.equal(train.stations[2].arrival.actual?.time, "00:50");
  assert.equal(train.stations[2].departure.actual?.time, "00:52");
  assert.equal(train.stations[2].journey_day, 2);
  // Delay across midnight rollover computed accurately (00:35 -> 00:50 = 15m)
  assert.equal(train.stations[2].arrival.delay_minutes, 15);
  // VGLJ current station arrived (departed: false) -> arrival actual, departure NOT actual
  assert.equal(train.stations[3].arrival.actual?.time, "02:55");
  assert.equal(train.stations[3].departure.actual, null);
  // BPL upcoming ETA -> NEVER actual, strictly expected
  assert.equal(train.stations[4].arrival.actual, null);
  assert.equal(train.stations[4].arrival.expected?.time, "07:25");
});

test("mergeLiveStatusActuals never overwrites valid actuals with incomplete refresh", () => {
  const initial = {
    train_number: "12533",
    journey_date: "2026-12-31",
    journey_status: "RUNNING",
    total_distance_km: 586,
    current_distance_km: 180,
    delay_minutes: 15,
    current_position: { station_code: "ORAI", station_name: "Orai" },
    upcoming_station: { station_code: "VGLJ", station_name: "VGLJ" },
    stations: [
      {
        station_code: "LJN",
        station_name: "Lucknow Jn",
        is_origin: true,
        is_destination: false,
        is_stopping: true,
        arrival: { scheduled: null, actual: null, expected: null, delay_minutes: null, delay: null },
        departure: {
          scheduled: { time: "21:25", date: "2026-12-31" },
          actual: { time: "21:30", date: "2026-12-31", is_dynamic: false, source: "LOKO" },
          expected: null,
          delay_minutes: 5,
          delay: "5 min delay",
        },
      },
      {
        station_code: "CNB",
        station_name: "Kanpur Central",
        is_origin: false,
        is_destination: false,
        is_stopping: true,
        arrival: {
          scheduled: { time: "22:55", date: "2026-12-31" },
          actual: { time: "23:05", date: "2026-12-31", is_dynamic: false, source: "LOKO" },
          expected: null,
          delay_minutes: 10,
          delay: "10 min delay",
        },
        departure: {
          scheduled: { time: "23:00", date: "2026-12-31" },
          actual: { time: "23:12", date: "2026-12-31", is_dynamic: false, source: "LOKO" },
          expected: null,
          delay_minutes: 12,
          delay: "12 min delay",
        },
      },
      {
        station_code: "VGLJ",
        station_name: "Virangana Lakshmibai Jhansi",
        is_origin: false,
        is_destination: true,
        is_stopping: true,
        arrival: {
          scheduled: { time: "02:35", date: "2027-01-01" },
          actual: null,
          expected: null,
          delay_minutes: null,
          delay: null,
        },
        departure: { scheduled: null, actual: null, expected: null, delay_minutes: null, delay: null },
      },
    ],
  };

  // Fresh refresh omits CNB actuals (upstream incomplete snapshot)
  const incompleteStatus = {
    journey_status: "RUNNING",
    current_station_code: "ORAI",
    next_station_code: "VGLJ",
    delay_minutes: 15,
    current_distance_km: 180,
    station_events: [
      {
        station_code: "LJN",
        station_name: "Lucknow Jn",
        actual_departure: { time: "21:30", date: "2026-12-31", is_dynamic: false, source: "LOKO" },
      },
      {
        station_code: "CNB",
        station_name: "Kanpur Central",
        actual_arrival: null,
        actual_departure: null,
        expected_arrival: { time: "23:08", date: "2026-12-31", is_dynamic: true, source: "LOKO" },
      },
    ],
  };

  const merged = mergeLiveStatusActuals(initial, incompleteStatus);
  assert.equal(merged.stations[1].arrival.actual?.time, "23:05");
  assert.equal(merged.stations[1].arrival.actual?.retained_unconfirmed, true);
  assert.equal(merged.stations[1].departure.actual?.time, "23:12");
  assert.equal(merged.stations[1].departure.actual?.retained_unconfirmed, true);
  assert.equal(merged.stations[1].arrival.expected, null);
  assert.equal(
    computeTrainTimingsFingerprint(initial),
    computeTrainTimingsFingerprint(merged),
    "Fingerprint should stay unchanged when no newer timings arrived"
  );
});

test("mergeNtesActualTimes matches repeated station codes sequentially and ignores dynamic estimates", () => {
  const baseTrain = {
    train_number: "99901",
    journey_date: "2026-12-31",
    data_mode: "LIVE",
    stations: [
      {
        station_code: "JHS",
        station_name: "Jhansi",
        is_origin: true,
        is_destination: false,
        is_stopping: true,
        actual_timing_status: "PENDING",
        arrival: { scheduled: null, actual: null, expected: null },
        departure: { scheduled: { time: "10:00", date: "2026-12-31" }, actual: null, expected: null },
      },
      {
        station_code: "JHS",
        station_name: "Jhansi Return",
        is_origin: false,
        is_destination: true,
        is_stopping: true,
        actual_timing_status: "PENDING",
        arrival: { scheduled: { time: "22:00", date: "2026-12-31" }, actual: null, expected: null },
        departure: { scheduled: null, actual: null, expected: null },
      },
    ],
  };

  const ntesData = {
    stations: [
      {
        station_code: "VGLJ", // renamed alias for JHS
        station_name: "Virangana Lakshmibai Jhansi",
        departure: {
          actual: { time: "10:05", date: "31-Dec", is_dynamic: false },
          delay_minutes: 5,
        },
      },
      {
        station_code: "VGLJ",
        station_name: "Virangana Lakshmibai Jhansi",
        arrival: {
          actual: { time: "22:20", date: "31-Dec", is_dynamic: true }, // dynamic estimate
          delay_minutes: 20,
        },
      },
    ],
  };

  const merged = mergeNtesActualTimes(baseTrain, ntesData);
  assert.equal(merged.stations[0].departure.actual?.time, "10:05");
  assert.equal(merged.stations[1].arrival.actual, null);
  assert.equal(merged.stations[1].arrival.expected?.time, "22:20");
});

test("finalizeUnresolvedStations clears stuck PENDING statuses", () => {
  const train = {
    stations: [
      { station_code: "A", actual_timing_status: "COMPLETE" },
      { station_code: "B", actual_timing_status: "PENDING" },
    ],
  };
  const out = finalizeUnresolvedStations(train);
  assert.equal(out.stations[0].actual_timing_status, "COMPLETE");
  assert.equal(out.stations[1].actual_timing_status, "UNRESOLVED");
  assert.equal(finalizeUnresolvedStations(out), out);
});
