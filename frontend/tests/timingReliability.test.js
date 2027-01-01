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
import { buildJourneyProgress } from "../src/utils/journeyProgress.js";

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

test("11706-style payload with departedCurStn=true preserves current-station actuals and never fabricates missing times", () => {
  const payloadWithActuals = {
    data: {
      train_number: "11706",
      train_name: "Rewa - Jabalpur Express",
      start_date: "01-01-2027",
      running_status: "running",
      current_station: "HNM",
      current_station_name: "Hinoutaramban",
      departedCurStn: true,
      days_schedule: [
        {
          sno: 1,
          station_code: "REWA",
          station_name: "Rewa",
          sch_departure_date: "2027-01-01",
          sch_departure_time: "14:00",
          actual_departure_date: "2027-01-01",
          actual_departure_time: "14:04",
          distance_km: 0,
        },
        {
          sno: 2,
          station_code: "TZR",
          station_name: "Turki Road",
          sch_arrival_date: "2027-01-01",
          sch_arrival_time: "14:08",
          sch_departure_date: "2027-01-01",
          sch_departure_time: "14:10",
          // Missing upstream actuals -> MUST stay null (never fabricated from 14:08 / 14:10)
          distance_km: 12,
        },
        {
          sno: 3,
          station_code: "BGHI",
          station_name: "Baghai Road",
          sch_arrival_date: "2027-01-01",
          sch_arrival_time: "14:18",
          sch_departure_date: "2027-01-01",
          sch_departure_time: "14:20",
          actual_arrival_date: "2027-01-01",
          actual_arrival_time: "14:21",
          actual_departure_date: "2027-01-01",
          actual_departure_time: "14:23",
          distance_km: 21,
        },
        {
          sno: 4,
          station_code: "HNM",
          station_name: "Hinoutaramban",
          curStn: true,
          // Per-row `departed` & `updated_at` omitted; top-level `departedCurStn: true` proves departure
          sch_arrival_date: "2027-01-01",
          sch_arrival_time: "14:28",
          sch_departure_date: "2027-01-01",
          sch_departure_time: "14:30",
          actual_arrival_date: "2027-01-01",
          actual_arrival_time: "14:32",
          actual_departure_date: "2027-01-01",
          actual_departure_time: "14:34",
          distance_km: 30,
        },
        {
          sno: 5,
          station_code: "STA",
          station_name: "Satna",
          source: "eta",
          departed: false,
          sch_arrival_date: "2027-01-01",
          sch_arrival_time: "15:00",
          actual_arrival_date: "2027-01-01",
          actual_arrival_time: "15:06",
          distance_km: 49,
        },
      ],
    },
  };

  const liveStatus = normalizeLokoLiveStatus(payloadWithActuals, "11706", "2027-01-01");
  const { train } = buildUnifiedTrainIntelligence({
    trainNumber: "11706",
    journeyDate: "2027-01-01",
    dataMode: "LIVE",
    liveStatus,
  });

  // REWA & BGHI keep genuine actuals
  assert.equal(train.stations[0].departure.actual?.time, "14:04");
  assert.equal(train.stations[2].arrival.actual?.time, "14:21");
  assert.equal(train.stations[2].departure.actual?.time, "14:23");
  // TZR omitted upstream actuals -> MUST stay null (never copy scheduled 14:08/14:10)
  assert.equal(train.stations[1].arrival.actual, null);
  assert.equal(train.stations[1].departure.actual, null);
  // HNM (curStn=true with top-level departedCurStn=true) preserves BOTH genuine actual arrival & departure
  assert.equal(train.stations[3].arrival.actual?.time, "14:32");
  assert.equal(train.stations[3].departure.actual?.time, "14:34");
  // STA upcoming ETA stays strictly in expected, never actual
  assert.equal(train.stations[4].arrival.actual, null);
  assert.equal(train.stations[4].arrival.expected?.time, "15:06");

  // Name-only fallback when station_code is omitted on current row
  const nameOnlyPayload = {
    data: {
      train_number: "11706",
      start_date: "01-01-2027",
      running_status: "running",
      current_station_name: "Hinoutaramban",
      departedCurStn: true,
      days_schedule: [
        { sno: 1, station_name: "Rewa", sch_departure_date: "2027-01-01", sch_departure_time: "14:00", actual_departure_date: "2027-01-01", actual_departure_time: "14:05" },
        { sno: 2, station_name: "Hinoutaramban", sch_arrival_date: "2027-01-01", sch_arrival_time: "14:28", sch_departure_date: "2027-01-01", sch_departure_time: "14:30", actual_arrival_date: "2027-01-01", actual_arrival_time: "14:31", actual_departure_date: "2027-01-01", actual_departure_time: "14:33" },
      ],
    },
  };
  const nameOnlyStatus = normalizeLokoLiveStatus(nameOnlyPayload, "11706", "2027-01-01");
  assert.equal(nameOnlyStatus.station_events[0].actual_departure?.time, "14:05");
  assert.equal(nameOnlyStatus.station_events[1].actual_departure?.time, "14:33");
});

test("52264-style independent Loco/NTES fallback, source attribution, disagreement, and diagnostics", () => {
  const baseTrain = {
    train_number: "52264",
    journey_date: "2027-01-01",
    data_mode: "LIVE",
    stations: [
      {
        station_code: "MLN",
        station_name: "Mailani",
        is_origin: true,
        is_destination: false,
        is_stopping: true,
        arrival: { scheduled: null, actual: null, expected: null },
        departure: {
          scheduled: { time: "10:15", date: "2027-01-01" },
          actual: { time: "10:17", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
          expected: null,
          delay_minutes: 2,
        },
      },
      {
        station_code: "KKRH",
        station_name: "Kakraha Rest House",
        is_origin: false,
        is_destination: false,
        is_stopping: true,
        arrival: {
          scheduled: { time: "13:20", date: "2027-01-01" },
          actual: { time: "13:30", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
          expected: null,
          delay_minutes: 10,
        },
        departure: {
          scheduled: { time: "13:21", date: "2027-01-01" },
          actual: null,
          expected: null,
          delay_minutes: null,
        },
      },
      {
        station_code: "MIW",
        station_name: "Mihin Purwa",
        is_origin: false,
        is_destination: false,
        is_stopping: true,
        arrival: {
          scheduled: { time: "13:33", date: "2027-01-01" },
          actual: null,
          expected: null,
          delay_minutes: null,
        },
        departure: {
          scheduled: { time: "13:34", date: "2027-01-01" },
          actual: { time: "13:45", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
          expected: null,
          delay_minutes: 11,
        },
      },
      {
        station_code: "GGH",
        station_name: "Gaighat Halt",
        is_origin: false,
        is_destination: false,
        is_stopping: true,
        arrival: {
          scheduled: { time: "13:46", date: "2027-01-01" },
          actual: { time: "14:13", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
          expected: null,
          delay_minutes: 27,
        },
        departure: {
          scheduled: { time: "13:47", date: "2027-01-01" },
          actual: { time: "14:13", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
          expected: null,
          delay_minutes: 26,
        },
      },
      {
        station_code: "NNP",
        station_name: "Nanpara Jn",
        is_origin: false,
        is_destination: true,
        is_stopping: true,
        arrival: {
          scheduled: { time: "14:25", date: "2027-01-01" },
          actual: null,
          expected: null,
          delay_minutes: null,
        },
        departure: { scheduled: null, actual: null, expected: null, delay_minutes: null },
      },
    ],
  };

  const ntesData = {
    train_number: "52264",
    journey_date: "2027-01-01",
    stations: [
      {
        station_code: "KKRH",
        station_name: "Kakraha Rest House",
        departure: { actual: { time: "13:32", date: "01-Jan", is_dynamic: false }, delay_minutes: 11 },
      },
      {
        station_code: "MIW",
        station_name: "Mihin Purwa",
        arrival: { actual: { time: "13:43", date: "01-Jan", is_dynamic: false }, delay_minutes: 10 },
      },
      {
        station_code: "GGH",
        station_name: "Gaighat Halt",
        arrival: { actual: { time: "14:18", date: "01-Jan", is_dynamic: false }, delay_minutes: 32 },
        departure: { actual: { time: "14:19", date: "01-Jan", is_dynamic: false }, delay_minutes: 32 },
      },
      {
        station_code: "NNP",
        station_name: "Nanpara Jn",
        arrival: { actual: { time: "14:55", date: "01-Jan", is_dynamic: true }, delay_minutes: 30 },
      },
    ],
  };

  const merged = mergeNtesActualTimes(baseTrain, ntesData);

  // KKRH: Loco arrival preserved, NTES fills missing departure
  assert.equal(merged.stations[1].arrival.actual?.time, "13:30");
  assert.equal(merged.stations[1].arrival_source, "LOKO");
  assert.equal(merged.stations[1].departure.actual?.time, "13:32");
  assert.equal(merged.stations[1].departure_source, "NTES");
  assert.equal(merged.stations[1].departure.delay_minutes, 11);

  // MIW: NTES fills missing arrival, Loco departure preserved
  assert.equal(merged.stations[2].arrival.actual?.time, "13:43");
  assert.equal(merged.stations[2].arrival_source, "NTES");
  assert.equal(merged.stations[2].departure.actual?.time, "13:45");
  assert.equal(merged.stations[2].departure_source, "LOKO");

  // GGH: Disagreement — Loco strictly wins both events
  assert.equal(merged.stations[3].arrival.actual?.time, "14:13");
  assert.equal(merged.stations[3].arrival_source, "LOKO");
  assert.equal(merged.stations[3].departure.actual?.time, "14:13");
  assert.equal(merged.stations[3].departure_source, "LOKO");

  // NNP: Dynamic estimate never promoted to actual
  assert.equal(merged.stations[4].arrival.actual, null);
  assert.equal(merged.stations[4].arrival.expected?.time, "14:55");

  // Structured diagnostics populated
  assert.equal(merged.timing_diagnostics?.ntes_fallback_attempted, true);
  assert.equal(merged.timing_diagnostics?.disagreements.length, 2);
  assert.ok(merged.timing_diagnostics?.ntes_supplied.some((e) => e.station_code === "KKRH" && e.event === "departure"));
  assert.ok(merged.timing_diagnostics?.ntes_supplied.some((e) => e.station_code === "MIW" && e.event === "arrival"));
  assert.ok(merged.timing_diagnostics?.missing_from_loko.some((e) => e.station_code === "KKRH" && e.event === "departure"));
});

test("mergeNtesActualTimes and mergeLiveStatusActuals isolate journey instances and reject stale snapshots", () => {
  const baseTrain = {
    train_number: "52264",
    journey_date: "2027-01-01",
    data_mode: "LIVE",
    current_position: {
      station_code: "GGH",
      station_name: "Gaighat Halt",
      updated_at: "2027-01-01T14:20:00+05:30",
    },
    stations: [
      {
        station_code: "MLN",
        station_name: "Mailani",
        is_origin: true,
        is_destination: false,
        arrival: { scheduled: null, actual: null, expected: null, delay_minutes: null },
        departure: { scheduled: { time: "10:15", date: "2027-01-01" }, actual: null, expected: null, delay_minutes: null },
      },
      {
        station_code: "GGH",
        station_name: "Gaighat Halt",
        is_origin: false,
        is_destination: false,
        arrival: {
          scheduled: { time: "13:46", date: "2027-01-01" },
          actual: { time: "14:13", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
          expected: null,
          delay_minutes: 27,
        },
        departure: {
          scheduled: { time: "13:47", date: "2027-01-01" },
          actual: null,
          expected: null,
          delay_minutes: null,
        },
      },
      {
        station_code: "NNP",
        station_name: "Nanpara Jn",
        is_origin: false,
        is_destination: true,
        arrival: { scheduled: { time: "14:25", date: "2027-01-01" }, actual: null, expected: null, delay_minutes: null },
        departure: { scheduled: null, actual: null, expected: null, delay_minutes: null },
      },
    ],
  };

  // Wrong journey_date in NTES -> ignored completely
  const wrongDateNtes = {
    train_number: "52264",
    journey_date: "2026-12-31",
    stations: [
      {
        station_code: "GGH",
        departure: { actual: { time: "13:55", date: "31-Dec", is_dynamic: false } },
      },
    ],
  };
  assert.equal(mergeNtesActualTimes(baseTrain, wrongDateNtes), baseTrain);

  // Wrong train_number in NTES -> ignored completely
  const wrongTrainNtes = {
    train_number: "52265",
    journey_date: "2027-01-01",
    stations: [
      {
        station_code: "GGH",
        departure: { actual: { time: "13:55", date: "01-Jan", is_dynamic: false } },
      },
    ],
  };
  assert.equal(mergeNtesActualTimes(baseTrain, wrongTrainNtes), baseTrain);

  // Wrong journey_date in liveStatus -> ignored completely
  const wrongDateLive = {
    train_number: "52264",
    journey_date: "2026-12-31",
    source_updated_at: "2027-01-01T14:25:00+05:30",
    station_events: [
      {
        station_code: "GGH",
        actual_arrival: { time: "14:00", date: "2026-12-31", is_dynamic: false, source: "LOKO" },
      },
    ],
  };
  assert.equal(mergeLiveStatusActuals(baseTrain, wrongDateLive), baseTrain);

  // Older observation_timestamp in liveStatus -> stale snapshot rejected
  const staleLive = {
    train_number: "52264",
    journey_date: "2027-01-01",
    source_updated_at: "2027-01-01T14:10:00+05:30",
    station_events: [
      {
        station_code: "GGH",
        actual_arrival: { time: "14:01", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
        actual_departure: { time: "14:02", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
      },
    ],
  };
  assert.equal(mergeLiveStatusActuals(baseTrain, staleLive), baseTrain);

  // Newer snapshot with arrival omitted preserves arrival & accepts new departure
  const newerPartialLive = {
    train_number: "52264",
    journey_date: "2027-01-01",
    source_updated_at: "2027-01-01T14:25:00+05:30",
    station_events: [
      {
        station_code: "GGH",
        actual_arrival: null,
        actual_departure: { time: "14:13", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
      },
    ],
  };
  const updated = mergeLiveStatusActuals(baseTrain, newerPartialLive);
  assert.equal(updated.stations[1].arrival.actual?.time, "14:13");
  assert.equal(updated.stations[1].arrival.actual?.retained_unconfirmed, true);
  assert.equal(updated.stations[1].departure.actual?.time, "14:13");
  assert.equal(updated.stations[1].departure.actual?.retained_unconfirmed, false);
  assert.equal(updated.stations[1].freshness_status, "RETAINED");
});

test("buildJourneyProgress rounds total/covered/remaining distances to 1 decimal place (52264 overlap fix)", () => {
  const progress = buildJourneyProgress({
    train: {
      total_distance_km: 171,
      current_distance_km: 158.2134892,
      stations: [
        { station_code: "MLN", distance_km: 0 },
        { station_code: "NNP", distance_km: 171 },
      ],
    },
    position: {
      distance_covered_km: 158.2134892,
      latitude: 27.95,
      longitude: 81.25,
    },
  });
  assert.equal(progress.totalDistanceKm, 171);
  assert.equal(progress.coveredDistanceKm, 158.2);
  assert.equal(progress.remainingDistanceKm, 12.8);
  assert.equal(progress.progressPercentage, 93);
});
