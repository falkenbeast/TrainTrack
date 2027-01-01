import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  computeScaleKmPer100Px,
  EMPTY_ZONE_BOUNDARIES_GEOJSON,
  FALLBACK_ZONE_CENTROIDS_GEOJSON,
  RAILWAY_ZONE_CENTROIDS_GEOJSON,
  RAILWAY_ZONE_COVERAGE_SUMMARY,
  RAILWAY_ZONE_HQ_GEOJSON,
  RAILWAY_ZONE_METADATA_BY_CODE,
  resolveZoneBoundaryVisibility,
  resolveZoneOverviewMode,
  SUPPORTED_RAILWAY_ZONES,
  validateAndNormalizeZoneBoundaries,
  VERIFIED_ZONE_BOUNDARIES_GEOJSON,
  ZONE_OVERVIEW_ENTER_KM,
  ZONE_OVERVIEW_EXIT_KM,
  ZONE_VISIBILITY_EXIT_KM,
  ZONE_VISIBILITY_THRESHOLD_KM,
} from "../src/utils/railwayZones.js";

test("railway zone metadata covers 17 verified zones without fabricated polygons", () => {
  assert.equal(SUPPORTED_RAILWAY_ZONES.length, 17);
  assert.equal(RAILWAY_ZONE_CENTROIDS_GEOJSON.features.length, 17);
  assert.equal(FALLBACK_ZONE_CENTROIDS_GEOJSON.features.length, 17);
  assert.equal(EMPTY_ZONE_BOUNDARIES_GEOJSON.features.length, 0);
  assert.equal(VERIFIED_ZONE_BOUNDARIES_GEOJSON.features.length, 0);
  assert.equal(RAILWAY_ZONE_COVERAGE_SUMMARY.totalZones, 17);
  assert.equal(RAILWAY_ZONE_COVERAGE_SUMMARY.verifiedPolygonCount, 0);
  assert.equal(RAILWAY_ZONE_COVERAGE_SUMMARY.fallbackCount, 17);

  const codes = new Set();
  for (const ft of FALLBACK_ZONE_CENTROIDS_GEOJSON.features) {
    const { code, name, station_count, color, headquarters, verification_status, geometry_mode } =
      ft.properties;
    assert.ok(code && !codes.has(code), `Duplicate or missing code: ${code}`);
    codes.add(code);
    assert.ok(name && name.length > 3);
    assert.ok(station_count > 0);
    assert.ok(headquarters && headquarters.length > 2);
    assert.equal(verification_status, "FALLBACK_NO_POLYGON");
    assert.equal(geometry_mode, "FALLBACK_POINT");
    assert.match(color, /^#[0-9A-Fa-f]{6}$/);
    const [lon, lat] = ft.geometry.coordinates;
    assert.ok(lon >= 67 && lon <= 98 && lat >= 6 && lat <= 37.5, `Out of India bounds: ${code}`);
    assert.ok(RAILWAY_ZONE_METADATA_BY_CODE[code]);
  }
});

test("headquarters GeoJSON includes only verified local station coordinates (KR omitted)", () => {
  const hqCodes = new Set(RAILWAY_ZONE_HQ_GEOJSON.features.map((f) => f.properties.code));
  assert.equal(RAILWAY_ZONE_HQ_GEOJSON.features.length, 16);
  assert.equal(hqCodes.has("KR"), false);
  assert.equal(RAILWAY_ZONE_METADATA_BY_CODE.KR.hqCoords, null);
  for (const ft of RAILWAY_ZONE_HQ_GEOJSON.features) {
    const [lon, lat] = ft.geometry.coordinates;
    assert.ok(lon >= 67 && lon <= 98 && lat >= 6 && lat <= 37.5);
    assert.equal(ft.properties.source, "datameet_stations.geojson");
  }
});

test("300 km boundary visibility rule: hidden at 301 km, visible at 300 km and 299 km", () => {
  assert.equal(ZONE_VISIBILITY_THRESHOLD_KM, 300);
  assert.ok(ZONE_VISIBILITY_EXIT_KM > ZONE_VISIBILITY_THRESHOLD_KM);

  // Strict threshold checks from both hidden and visible states
  assert.equal(resolveZoneBoundaryVisibility(301, false), false);
  assert.equal(resolveZoneBoundaryVisibility(301, true), false);
  assert.equal(resolveZoneBoundaryVisibility(300, false), true);
  assert.equal(resolveZoneBoundaryVisibility(300, true), true);
  assert.equal(resolveZoneBoundaryVisibility(299, false), true);
  assert.equal(resolveZoneBoundaryVisibility(299, true), true);

  // Tiny dead-band prevents jitter flickering right above 300 km
  assert.equal(resolveZoneBoundaryVisibility(300.2, true), true);
  assert.equal(resolveZoneBoundaryVisibility(300.2, false), false);

  // Repeated zoom crossing produces deterministic transitions
  let vis = false;
  for (const [km, expected] of [
    [450, false],
    [301, false],
    [300, true],
    [299, true],
    [300.2, true],
    [301, false],
    [300.2, false],
    [299, true],
    [305, false],
  ]) {
    vis = resolveZoneBoundaryVisibility(km, vis);
    assert.equal(vis, expected, `Unexpected visibility at ${km} km`);
  }
});

test("validateAndNormalizeZoneBoundaries accepts only verified, valid India polygons", () => {
  const sampleValid = {
    type: "Feature",
    properties: {
      code: "NR",
      name: "Northern Railway",
      source: "Official Test Source",
      verification_status: "VERIFIED",
    },
    geometry: {
      type: "Polygon",
      coordinates: [[[76, 28], [78, 28], [78, 30], [76, 30], [76, 28]]],
    },
  };
  const unverified = {
    ...sampleValid,
    properties: { ...sampleValid.properties, code: "WR", verification_status: "APPROXIMATE" },
  };
  const unclosedRing = {
    ...sampleValid,
    properties: { ...sampleValid.properties, code: "SR" },
    geometry: { type: "Polygon", coordinates: [[[78, 10], [80, 10], [80, 12], [78, 12]]] },
  };
  const outOfBounds = {
    ...sampleValid,
    properties: { ...sampleValid.properties, code: "ER" },
    geometry: { type: "Polygon", coordinates: [[[10, 10], [12, 10], [12, 12], [10, 12], [10, 10]]] },
  };
  const duplicate = { ...sampleValid };

  const res = validateAndNormalizeZoneBoundaries({
    type: "FeatureCollection",
    features: [sampleValid, unverified, unclosedRing, outOfBounds, duplicate],
  });
  assert.deepEqual(res.acceptedCodes, ["NR"]);
  assert.equal(res.rejected.length, 4);
  assert.equal(res.featureCollection.features[0].properties.color, "#66BFFF");
  assert.equal(res.featureCollection.features[0].properties.geometry_mode, "POLYGON");
});

test("legacy resolveZoneOverviewMode hysteresis remains intact", () => {
  assert.ok(ZONE_OVERVIEW_ENTER_KM > ZONE_OVERVIEW_EXIT_KM);
  assert.equal(resolveZoneOverviewMode(280, false), false);
  assert.equal(resolveZoneOverviewMode(285, false), true);
  assert.equal(resolveZoneOverviewMode(260, true), true);
  assert.equal(resolveZoneOverviewMode(235, true), false);
});

test("computeScaleKmPer100Px calculates continuous geographic distance", () => {
  const mockMap = (lat, zoom) => ({
    getCenter: () => ({ lat, lng: 82.2 }),
    getZoom: () => zoom,
  });
  const kmOverview = computeScaleKmPer100Px(mockMap(21.8, 4.05));
  const kmDetailed = computeScaleKmPer100Px(mockMap(21.8, 7.0));
  assert.ok(kmOverview > 301, `Expected > 301 km at z4.05, got ${kmOverview}`);
  assert.ok(kmDetailed < 299, `Expected < 299 km at z7.0, got ${kmDetailed}`);
  assert.ok(kmOverview > kmDetailed);
});

test("atlasStyle does not include misleading railway-zone fallback dots, labels, or sources", () => {
  const stylePath = path.resolve(
    path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")),
    "../src/utils/atlasStyle.js"
  );
  const src = fs.readFileSync(stylePath, "utf-8");
  assert.equal(src.includes("railway-zone-centroids"), false);
  assert.equal(src.includes("railway-zone-labels"), false);
  assert.equal(src.includes("railway-zone-boundaries"), false);
  assert.equal(src.includes("railway-zone-hq"), false);
});
