import test from "node:test";
import assert from "node:assert/strict";

import { deriveJourneyStartDate } from "../src/utils/journeyDateResolver.js";

function route({ originDeparture = "23:45", activeDay = 1 } = {}) {
  return {
    stops: [
      { sequence: 1, is_origin: true, station_code: "DNR", station_name: "Danapur", scheduled_departure: originDeparture, journey_day: 1 },
      { sequence: 2, station_code: "BXR", station_name: "Buxar", scheduled_arrival: "01:00", scheduled_departure: "01:05", journey_day: activeDay },
      { sequence: 3, station_code: "ARA", station_name: "Ara", scheduled_arrival: "02:00", scheduled_departure: "02:05", journey_day: activeDay },
    ],
  };
}

const overnightFeed = { is_live: true, departed: true, current_station: "BXR", next_station: "ARA" };

test("derives the previous date for a running overnight train before origin time", () => {
  const now = new Date("2026-12-24T19:50:00Z"); // 01:20 in India on Dec 25
  assert.equal(deriveJourneyStartDate(overnightFeed, route(), now), "2026-12-24");
});

test("keeps a same-day running journey on today when origin time has passed", () => {
  const now = new Date("2026-12-25T04:30:00Z"); // 10:00 in India
  const sameDayRoute = {
    stops: [
      { sequence: 1, is_origin: true, station_code: "DNR", station_name: "Danapur", scheduled_departure: "08:00", journey_day: 1 },
      { sequence: 2, station_code: "BXR", station_name: "Buxar", scheduled_arrival: "09:15", scheduled_departure: "09:20", journey_day: 1 },
      { sequence: 3, station_code: "ARA", station_name: "Ara", scheduled_arrival: "10:15", scheduled_departure: "10:20", journey_day: 1 },
    ],
  };
  assert.equal(deriveJourneyStartDate(overnightFeed, sameDayRoute, now), "2026-12-25");
});

test("uses the current timetable stop day to resolve multi-day runs", () => {
  const now = new Date("2026-12-24T19:50:00Z");
  assert.equal(deriveJourneyStartDate(overnightFeed, route({ activeDay: 2 }), now), "2026-12-24");
});

test("does not infer yesterday for a train still at origin without running evidence", () => {
  const notRunning = { is_live: false, departed: false, speed: 0, current_station: "DNR", next_station: "BXR" };
  const now = new Date("2026-12-24T19:50:00Z");
  assert.equal(deriveJourneyStartDate(notRunning, route(), now), null);
});

test("returns no date when origin departure time is unavailable", () => {
  const noTimetable = route({ originDeparture: null });
  assert.equal(deriveJourneyStartDate(overnightFeed, noTimetable, new Date("2026-12-24T19:50:00Z")), null);
});
