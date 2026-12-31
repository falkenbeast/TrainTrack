import test from "node:test";
import assert from "node:assert/strict";

import {
  computeScaleKmPer100Px,
  EMPTY_ZONE_BOUNDARIES_GEOJSON,
  RAILWAY_ZONE_CENTROIDS_GEOJSON,
  resolveZoneOverviewMode,
  SUPPORTED_RAILWAY_ZONES,
  ZONE_OVERVIEW_ENTER_KM,
  ZONE_OVERVIEW_EXIT_KM,
} from "../src/utils/railwayZones.js";

test("railway zone centroids cover 17 verified zones without fabricated polygons", () => {
  assert.equal(SUPPORTED_RAILWAY_ZONES.length, 17);
  assert.equal(RAILWAY_ZONE_CENTROIDS_GEOJSON.features.length, 17);
  assert.equal(EMPTY_ZONE_BOUNDARIES_GEOJSON.features.length, 0);

  const codes = new Set();
  for (const ft of RAILWAY_ZONE_CENTROIDS_GEOJSON.features) {
    const { code, name, station_count, color } = ft.properties;
    assert.ok(code && !codes.has(code), `Duplicate or missing code: ${code}`);
    codes.add(code);
    assert.ok(name && name.length > 3);
    assert.ok(station_count > 0);
    assert.match(color, /^#[0-9A-Fa-f]{6}$/);
    const [lon, lat] = ft.geometry.coordinates;
    assert.ok(lon >= 67 && lon <= 98 && lat >= 6 && lat <= 37.5, `Out of India bounds: ${code}`);
  }
});

test("300 km hysteresis threshold prevents flickering near boundary", () => {
  assert.ok(ZONE_OVERVIEW_ENTER_KM > ZONE_OVERVIEW_EXIT_KM);
  // Entering from detailed mode
  assert.equal(resolveZoneOverviewMode(280, false), false);
  assert.equal(resolveZoneOverviewMode(285, false), true);
  assert.equal(resolveZoneOverviewMode(400, false), true);
  // Staying in overview mode inside dead-band
  assert.equal(resolveZoneOverviewMode(260, true), true);
  assert.equal(resolveZoneOverviewMode(240, true), true);
  // Exiting to detailed mode below lower bound
  assert.equal(resolveZoneOverviewMode(235, true), false);
  assert.equal(resolveZoneOverviewMode(150, true), false);
  // Staying in detailed mode inside dead-band
  assert.equal(resolveZoneOverviewMode(260, false), false);
});

test("computeScaleKmPer100Px calculates continuous geographic distance", () => {
  const mockMap = (lat, zoom) => ({
    getCenter: () => ({ lat, lng: 82.2 }),
    getZoom: () => zoom,
  });
  const kmOverview = computeScaleKmPer100Px(mockMap(21.8, 4.05));
  const kmDetailed = computeScaleKmPer100Px(mockMap(21.8, 7.0));
  assert.ok(kmOverview > ZONE_OVERVIEW_ENTER_KM, `Expected > ${ZONE_OVERVIEW_ENTER_KM}, got ${kmOverview}`);
  assert.ok(kmDetailed < ZONE_OVERVIEW_EXIT_KM, `Expected < ${ZONE_OVERVIEW_EXIT_KM}, got ${kmDetailed}`);
  assert.ok(kmOverview > kmDetailed);
});
