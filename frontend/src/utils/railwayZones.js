/**
 * Indian Railways Zone Boundary metadata derived strictly from verified
 * zone-tagged stations in backend/data/datameet_stations.geojson (4,352+ stations
 * across 17 zones) and official Indian Railways administrative records.
 *
 * IMPORTANT — GEOGRAPHICAL ACCURACY:
 * Authoritative digital EPSG:4326 polygon boundaries for Indian Railways zones
 * are NOT published as open machine-readable GeoJSON/Shapefile in the
 * repository, DataMeet, Bharatlas, India Geodata, or OpenStreetMap.
 * We intentionally do NOT fabricate polygons, Voronoi regions, convex hulls,
 * or state-boundary proxies.
 *
 * Verified polygons dropped into VERIFIED_ZONE_BOUNDARIES_SOURCE via
 * validateAndNormalizeZoneBoundaries() will automatically render as thin
 * colored outlines with subtle 4% transparent fills and suppress the fallback
 * centroid dot/label for those zones.
 */

export const ZONE_VISIBILITY_THRESHOLD_KM = 300;
export const ZONE_VISIBILITY_EXIT_KM = 300.5;

// Legacy constants retained for backward compatibility with existing tests/callers.
export const ZONE_OVERVIEW_ENTER_KM = 285;
export const ZONE_OVERVIEW_EXIT_KM = 235;

export const EMPTY_ZONE_BOUNDARIES_GEOJSON = {
  type: "FeatureCollection",
  features: [],
};

const INDIA_BOUNDS = {
  minLon: 65,
  maxLon: 99,
  minLat: 5,
  maxLat: 38,
};

/**
 * Headquarters coordinates are taken strictly from matching station points in
 * backend/data/datameet_stations.geojson. KR (CBD Belapur, Navi Mumbai) is
 * absent from the local dataset, so hqCoords is left null rather than guessed.
 */
const RAILWAY_ZONE_ENTRIES = [
  {
    code: "NR",
    name: "Northern Railway",
    count: 587,
    coords: [76.6527, 29.852],
    color: "#66BFFF",
    headquarters: "New Delhi (Baroda House)",
    hqStationCode: "NDLS",
    hqCoords: [77.220004, 28.642314],
    divisions: ["Delhi", "Ambala", "Firozpur", "Lucknow", "Moradabad"],
  },
  {
    code: "WR",
    name: "Western Railway",
    count: 446,
    coords: [72.3681, 22.3831],
    color: "#F5B94C",
    headquarters: "Mumbai (Churchgate)",
    hqStationCode: "BCT",
    hqCoords: [72.819383, 18.970667],
    divisions: ["Mumbai Central", "Ahmedabad", "Vadodara", "Ratlam", "Rajkot", "Bhavnagar"],
  },
  {
    code: "NWR",
    name: "North Western Railway",
    count: 417,
    coords: [74.3533, 27.1248],
    color: "#E8A87C",
    headquarters: "Jaipur",
    hqStationCode: "JP",
    hqCoords: [75.786923, 26.920203],
    divisions: ["Jaipur", "Ajmer", "Bikaner", "Jodhpur"],
  },
  {
    code: "SR",
    name: "Southern Railway",
    count: 315,
    coords: [78.2205, 10.9147],
    color: "#55DFA5",
    headquarters: "Chennai (Park Town)",
    hqStationCode: "MAS",
    hqCoords: [80.274856, 13.084761],
    divisions: ["Chennai", "Tiruchirappalli", "Madurai", "Palakkad", "Salem", "Thiruvananthapuram"],
  },
  {
    code: "SCR",
    name: "South Central Railway",
    count: 292,
    coords: [78.2305, 17.7229],
    color: "#68C7A5",
    headquarters: "Secunderabad",
    hqStationCode: "SC",
    hqCoords: [78.501481, 17.433147],
    divisions: ["Secunderabad", "Hyderabad", "Vijayawada", "Guntakal", "Guntur", "Nanded"],
  },
  {
    code: "SWR",
    name: "South Western Railway",
    count: 289,
    coords: [76.1255, 14.0733],
    color: "#7DD3FC",
    headquarters: "Hubballi",
    hqStationCode: "UBL",
    hqCoords: [75.148104, 15.350302],
    divisions: ["Hubballi", "Bengaluru", "Mysuru"],
  },
  {
    code: "NER",
    name: "North Eastern Railway",
    count: 259,
    coords: [81.7762, 27.4496],
    color: "#B58CFF",
    headquarters: "Gorakhpur",
    hqStationCode: "GKP",
    hqCoords: [83.381499, 26.759311],
    divisions: ["Izzatnagar", "Lucknow", "Varanasi"],
  },
  {
    code: "NFR",
    name: "Northeast Frontier Railway",
    count: 256,
    coords: [92.5758, 26.226],
    color: "#A78BFA",
    headquarters: "Guwahati (Maligaon)",
    hqStationCode: "KYQ",
    hqCoords: [91.689505, 26.156154],
    divisions: ["Katihar", "Alipurduar", "Rangiya", "Lumding", "Tinsukia"],
  },
  {
    code: "ER",
    name: "Eastern Railway",
    count: 247,
    coords: [88.2829, 23.3047],
    color: "#EA617B",
    headquarters: "Kolkata (Fairlie Place)",
    hqStationCode: "HWH",
    hqCoords: [88.340999, 22.584078],
    divisions: ["Howrah", "Sealdah", "Asansol", "Malda"],
  },
  {
    code: "ECR",
    name: "East Central Railway",
    count: 190,
    coords: [85.4049, 25.4874],
    color: "#F472B6",
    headquarters: "Hajipur",
    hqStationCode: "HJP",
    hqCoords: [85.2155, 25.702909],
    divisions: ["Danapur", "Dhanbad", "Pt. Deen Dayal Upadhyaya", "Sonpur", "Samastipur"],
  },
  {
    code: "WCR",
    name: "West Central Railway",
    count: 171,
    coords: [77.9268, 24.1366],
    color: "#36D6FF",
    headquarters: "Jabalpur",
    hqStationCode: "JBP",
    hqCoords: [79.950919, 23.164636],
    divisions: ["Jabalpur", "Bhopal", "Kota"],
  },
  {
    code: "CR",
    name: "Central Railway",
    count: 159,
    coords: [74.8693, 18.4465],
    color: "#D65370",
    headquarters: "Mumbai (CSMT)",
    hqStationCode: "CSTM",
    hqCoords: [72.836903, 18.944481],
    divisions: ["Mumbai", "Bhusawal", "Pune", "Nagpur", "Solapur"],
  },
  {
    code: "NCR",
    name: "North Central Railway",
    count: 156,
    coords: [78.6621, 26.2745],
    color: "#93C5FD",
    headquarters: "Prayagraj",
    hqStationCode: "ALD",
    hqCoords: [81.828816, 25.446241],
    divisions: ["Prayagraj", "Agra", "Jhansi"],
  },
  {
    code: "SECR",
    name: "South East Central Railway",
    count: 144,
    coords: [80.0344, 21.9283],
    color: "#34D399",
    headquarters: "Bilaspur",
    hqStationCode: "BSP",
    hqCoords: [82.167585, 22.057473],
    divisions: ["Bilaspur", "Raipur", "Nagpur"],
  },
  {
    code: "SER",
    name: "South Eastern Railway",
    count: 106,
    coords: [86.4437, 22.7937],
    color: "#FBBF24",
    headquarters: "Kolkata (Garden Reach)",
    hqStationCode: "SHM",
    hqCoords: [88.315615, 22.555508],
    divisions: ["Kharagpur", "Adra", "Chakradharpur", "Ranchi"],
  },
  {
    code: "ECoR",
    name: "East Coast Railway",
    count: 74,
    coords: [83.0715, 18.94],
    color: "#38BDF8",
    headquarters: "Bhubaneswar",
    hqStationCode: "BBS",
    hqCoords: [85.842595, 20.265388],
    divisions: ["Khurda Road", "Sambalpur", "Waltair"],
  },
  {
    code: "KR",
    name: "Konkan Railway",
    count: 63,
    coords: [73.8165, 15.7079],
    color: "#C084FC",
    headquarters: "Navi Mumbai (CBD Belapur)",
    hqStationCode: null,
    hqCoords: null,
    divisions: [],
  },
];

export const RAILWAY_ZONE_METADATA_BY_CODE = Object.fromEntries(
  RAILWAY_ZONE_ENTRIES.map((z) => [
    z.code,
    {
      code: z.code,
      name: z.name,
      color: z.color,
      stationCount: z.count,
      centroid: z.coords,
      headquarters: z.headquarters,
      hqStationCode: z.hqStationCode,
      hqCoords: z.hqCoords,
      hqCoordSource: z.hqCoords ? "datameet_stations.geojson" : "UNAVAILABLE_IN_LOCAL_DATASET",
      divisions: z.divisions,
      geometryStatus: "UNVERIFIED_MISSING_POLYGON",
      geometrySource: "NONE",
    },
  ])
);

function isValidRing(ring) {
  if (!Array.isArray(ring) || ring.length < 4) return false;
  for (const pt of ring) {
    if (!Array.isArray(pt) || pt.length < 2) return false;
    const [lon, lat] = pt;
    if (
      typeof lon !== "number" ||
      typeof lat !== "number" ||
      !Number.isFinite(lon) ||
      !Number.isFinite(lat) ||
      lon < INDIA_BOUNDS.minLon ||
      lon > INDIA_BOUNDS.maxLon ||
      lat < INDIA_BOUNDS.minLat ||
      lat > INDIA_BOUNDS.maxLat
    ) {
      return false;
    }
  }
  const first = ring[0];
  const last = ring[ring.length - 1];
  return first[0] === last[0] && first[1] === last[1];
}

function isValidZonePolygonGeometry(geometry) {
  if (!geometry || typeof geometry !== "object") return false;
  if (geometry.type === "Polygon") {
    return (
      Array.isArray(geometry.coordinates) &&
      geometry.coordinates.length > 0 &&
      geometry.coordinates.every(isValidRing)
    );
  }
  if (geometry.type === "MultiPolygon") {
    return (
      Array.isArray(geometry.coordinates) &&
      geometry.coordinates.length > 0 &&
      geometry.coordinates.every(
        (poly) => Array.isArray(poly) && poly.length > 0 && poly.every(isValidRing)
      )
    );
  }
  return false;
}

/**
 * Validate and normalize an authoritative railway-zone polygon FeatureCollection.
 * Rejects unverified features, fabricated geometries, invalid rings, and out-of-bounds
 * coordinates so only verified GIS polygons are ever rendered as boundaries.
 */
export function validateAndNormalizeZoneBoundaries(geojson) {
  const inputFeatures = Array.isArray(geojson?.features) ? geojson.features : [];
  const accepted = [];
  const rejected = [];
  const seenCodes = new Set();

  for (const ft of inputFeatures) {
    const props = ft?.properties || {};
    const code = String(props.code || "").trim();
    const name = String(props.name || "").trim();
    const source = String(props.source || "").trim();
    const status = String(props.verification_status || "").trim().toUpperCase();

    if (!code || !name || !source || status !== "VERIFIED") {
      rejected.push({ code: code || null, reason: "MISSING_OR_UNVERIFIED_METADATA" });
      continue;
    }
    if (seenCodes.has(code)) {
      rejected.push({ code, reason: "DUPLICATE_ZONE_CODE" });
      continue;
    }
    if (!isValidZonePolygonGeometry(ft?.geometry)) {
      rejected.push({ code, reason: "INVALID_POLYGON_GEOMETRY" });
      continue;
    }

    const meta = RAILWAY_ZONE_METADATA_BY_CODE[code] || null;
    seenCodes.add(code);
    accepted.push({
      type: "Feature",
      id: code,
      properties: {
        code,
        name: meta?.name || name,
        label: `${code}`,
        color: props.color || meta?.color || "#66BFFF",
        station_count: meta?.stationCount ?? props.station_count ?? 0,
        headquarters: meta?.headquarters ?? props.headquarters ?? null,
        divisions: meta?.divisions ?? (Array.isArray(props.divisions) ? props.divisions : []),
        source,
        verification_status: "VERIFIED",
        geometry_mode: "POLYGON",
      },
      geometry: ft.geometry,
    });
  }

  return {
    featureCollection: {
      type: "FeatureCollection",
      features: accepted,
    },
    acceptedCodes: accepted.map((f) => f.properties.code),
    rejected,
  };
}

// No verified open EPSG:4326 railway-zone polygon dataset is bundled yet.
export const VERIFIED_ZONE_BOUNDARIES_GEOJSON =
  validateAndNormalizeZoneBoundaries(EMPTY_ZONE_BOUNDARIES_GEOJSON).featureCollection;

const VERIFIED_CODE_SET = new Set(
  VERIFIED_ZONE_BOUNDARIES_GEOJSON.features.map((f) => f.properties.code)
);

/**
 * Fallback centroid points strictly for zones lacking a verified polygon boundary.
 * Zones that have a verified polygon are excluded automatically so no duplicates render.
 */
export const FALLBACK_ZONE_CENTROIDS_GEOJSON = {
  type: "FeatureCollection",
  features: RAILWAY_ZONE_ENTRIES.filter((z) => !VERIFIED_CODE_SET.has(z.code)).map((z) => ({
    type: "Feature",
    id: z.code,
    properties: {
      code: z.code,
      name: z.name,
      label: `${z.code}\n${z.name}`,
      station_count: z.count,
      color: z.color,
      headquarters: z.headquarters,
      divisions: z.divisions,
      source: "datameet_stations.geojson (station-derived fallback centroid)",
      verification_status: "FALLBACK_NO_POLYGON",
      geometry_mode: "FALLBACK_POINT",
    },
    geometry: {
      type: "Point",
      coordinates: z.coords,
    },
  })),
};

// Backwards-compatible export alias.
export const RAILWAY_ZONE_CENTROIDS_GEOJSON = FALLBACK_ZONE_CENTROIDS_GEOJSON;

/**
 * Independent optional Headquarters marker GeoJSON using verified station
 * coordinates from backend/data/datameet_stations.geojson.
 */
export const RAILWAY_ZONE_HQ_GEOJSON = {
  type: "FeatureCollection",
  features: RAILWAY_ZONE_ENTRIES.filter((z) => Array.isArray(z.hqCoords)).map((z) => ({
    type: "Feature",
    id: z.code,
    properties: {
      code: z.code,
      name: z.name,
      hq_label: `${z.code} HQ`,
      headquarters: z.headquarters,
      hq_station_code: z.hqStationCode,
      color: z.color,
      source: "datameet_stations.geojson",
    },
    geometry: {
      type: "Point",
      coordinates: z.hqCoords,
    },
  })),
};

export const SUPPORTED_RAILWAY_ZONES = RAILWAY_ZONE_ENTRIES.map((z) => ({
  code: z.code,
  name: z.name,
  stationCount: z.count,
  headquarters: z.headquarters,
  divisions: z.divisions,
  geometryStatus: VERIFIED_CODE_SET.has(z.code)
    ? "VERIFIED_POLYGON"
    : "UNVERIFIED_MISSING_POLYGON",
}));

export const RAILWAY_ZONE_COVERAGE_SUMMARY = {
  totalZones: RAILWAY_ZONE_ENTRIES.length,
  verifiedPolygonCount: VERIFIED_CODE_SET.size,
  fallbackCount: RAILWAY_ZONE_ENTRIES.length - VERIFIED_CODE_SET.size,
  verifiedCodes: Array.from(VERIFIED_CODE_SET),
  fallbackCodes: RAILWAY_ZONE_ENTRIES.filter((z) => !VERIFIED_CODE_SET.has(z.code)).map(
    (z) => z.code
  ),
};

/**
 * Compute continuous geographic kilometres represented by 100 CSS pixels at
 * the current map centre & zoom (matching MapLibre ScaleControl geodesy).
 */
export function computeScaleKmPer100Px(map) {
  if (!map) return Infinity;
  const center = map.getCenter?.();
  const zoom = map.getZoom?.();
  if (!center || !Number.isFinite(center.lat) || !Number.isFinite(zoom)) {
    return Infinity;
  }
  const latRad = (center.lat * Math.PI) / 180;
  const metersPerPx =
    (40075016.686 * Math.cos(latRad)) / (512 * Math.pow(2, zoom));
  return (metersPerPx * 100) / 1000;
}

/**
 * Railway-zone visibility rule around the 300 km threshold:
 * - > 300 km (e.g. 301 km): hidden (false)
 * - <= 300 km (e.g. 300 km, 299 km): visible (true)
 * - Tiny (300, 300.5] dead-band prevents floating-point jitter flickering
 *   when zooming repeatedly across the threshold.
 */
export function resolveZoneBoundaryVisibility(scaleKm, currentlyVisible = false) {
  if (!Number.isFinite(scaleKm)) return false;
  if (scaleKm <= ZONE_VISIBILITY_THRESHOLD_KM) return true;
  if (scaleKm > ZONE_VISIBILITY_EXIT_KM) return false;
  return Boolean(currentlyVisible);
}

/**
 * Legacy overview hysteresis helper preserved for backward compatibility.
 */
export function resolveZoneOverviewMode(scaleKm, currentlyInOverview) {
  if (!Number.isFinite(scaleKm)) return Boolean(currentlyInOverview);
  if (currentlyInOverview) {
    return scaleKm > ZONE_OVERVIEW_EXIT_KM;
  }
  return scaleKm >= ZONE_OVERVIEW_ENTER_KM;
}
