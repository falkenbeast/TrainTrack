import test from "node:test";
import assert from "node:assert/strict";

import {
  buildUnifiedTrainIntelligence,
  normalizeLokoLiveStatus,
} from "../src/utils/lokoNormalizer.js";

test("18233 pre-departure parked coordinates do not force RUNNING or 'Departed from Indore Jn'", () => {
  const payload = {
    data: {
      train_number: "18233",
      train_name: "Narmada Express",
      start_date: "01-01-2027",
      current_station: "INDB",
      current_station_name: "Indore Jn",
      next_station: "DWX",
      next_station_name: "Dewas",
      lat: 22.7177,
      lng: 75.8673,
      departedCurStn: false,
      days_schedule: [
        {
          sno: 1,
          station_code: "INDB",
          station_name: "Indore Jn",
          sch_departure_date: "2027-01-01",
          sch_departure_time: "23:55", // guaranteed future relative to current clock
          distance_km: 0,
        },
        {
          sno: 2,
          station_code: "DWX",
          station_name: "Dewas",
          sch_arrival_date: "2027-01-02",
          sch_arrival_time: "00:40",
          distance_km: 39,
        },
      ],
    },
  };

  // Without explicit running_status, bare coords MUST NOT infer RUNNING
  const liveStatus = normalizeLokoLiveStatus(payload, "18233", "2027-01-01");
  assert.notEqual(liveStatus.journey_status, "RUNNING");

  const { train, position } = buildUnifiedTrainIntelligence({
    trainNumber: "18233",
    journeyDate: "2027-01-01",
    dataMode: "LIVE",
    liveStatus: { ...liveStatus, journey_status: "RUNNING" }, // even if provider falsely sends RUNNING pre-departure
    liveRecord: { train_number: "18233", journey_date: "2027-01-01", latitude: 22.7177, longitude: 75.8673 },
  });

  assert.equal(train.journey_status, "YET_TO_START");
  assert.equal(train.current_position, null);
  assert.equal(train.upcoming_station, null);
  assert.equal(position.position_status, "POSITION_UNAVAILABLE");
  assert.equal(position.latitude, null);
  assert.equal(position.longitude, null);
});

test("18233 with explicit CANCELLED or NOT_OPERATED suppresses active position", () => {
  const baseLive = {
    train_number: "18233",
    journey_date: "2027-01-01",
    current_station_code: "INDB",
    next_station_code: "DWX",
    station_events: [
      {
        station_code: "INDB",
        station_name: "Indore Jn",
        scheduled_departure: { time: "16:10", date: "2027-01-01" },
      },
      {
        station_code: "DWX",
        station_name: "Dewas",
        scheduled_arrival: { time: "16:50", date: "2027-01-01" },
      },
    ],
  };

  for (const status of ["CANCELLED", "NOT_OPERATED"]) {
    const { train, position } = buildUnifiedTrainIntelligence({
      trainNumber: "18233",
      journeyDate: "2027-01-01",
      dataMode: "LIVE",
      liveStatus: { ...baseLive, journey_status: status },
    });
    assert.equal(train.journey_status, status);
    assert.equal(train.current_position, null);
    assert.equal(position.position_status, "POSITION_UNAVAILABLE");
  }
});

test("18233 with verified early actual departure resolves to RUNNING", () => {
  const { train } = buildUnifiedTrainIntelligence({
    trainNumber: "18233",
    journeyDate: "2027-01-01",
    dataMode: "LIVE",
    liveStatus: {
      train_number: "18233",
      journey_date: "2027-01-01",
      journey_status: "RUNNING",
      current_station_code: "INDB",
      next_station_code: "DWX",
      station_events: [
        {
          station_code: "INDB",
          station_name: "Indore Jn",
          scheduled_departure: { time: "23:55", date: "2027-01-01" },
          actual_departure: { time: "23:50", date: "2027-01-01", is_dynamic: false, source: "LOKO" },
        },
        {
          station_code: "DWX",
          station_name: "Dewas",
          scheduled_arrival: { time: "00:40", date: "2027-01-02" },
        },
      ],
    },
  });
  assert.equal(train.journey_status, "RUNNING");
  assert.equal(train.stations[0].departure.actual?.time, "23:50");
});
