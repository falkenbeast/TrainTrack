/**
 * Indian Railways Zone Overview metadata derived strictly from verified
 * zone-tagged stations in backend/data/datameet_stations.geojson (4,352 stations
 * across 17 zones).
 *
 * NOTE: Official Indian Railways zone boundary polygons are NOT present in the
 * repository. Boundaries are intentionally left empty rather than inventing
 * or approximating official polygons. Drop an official GeoJSON FeatureCollection
 * into EMPTY_ZONE_BOUNDARIES_GEOJSON to render true zone boundaries.
 */

export const ZONE_OVERVIEW_ENTER_KM = 285;
export const ZONE_OVERVIEW_EXIT_KM = 235;

export const EMPTY_ZONE_BOUNDARIES_GEOJSON = {
  type: "FeatureCollection",
  features: [],
};

const RAILWAY_ZONE_ENTRIES = [
  { code: "NR", name: "Northern Railway", count: 587, coords: [76.6527, 29.852], color: "#66BFFF" },
  { code: "WR", name: "Western Railway", count: 446, coords: [72.3681, 22.3831], color: "#F5B94C" },
  { code: "NWR", name: "North Western Railway", count: 417, coords: [74.3533, 27.1248], color: "#E8A87C" },
  { code: "SR", name: "Southern Railway", count: 315, coords: [78.2205, 10.9147], color: "#55DFA5" },
  { code: "SCR", name: "South Central Railway", count: 292, coords: [78.2305, 17.7229], color: "#68C7A5" },
  { code: "SWR", name: "South Western Railway", count: 289, coords: [76.1255, 14.0733], color: "#7DD3FC" },
  { code: "NER", name: "North Eastern Railway", count: 259, coords: [81.7762, 27.4496], color: "#B58CFF" },
  { code: "NFR", name: "Northeast Frontier Railway", count: 256, coords: [92.5758, 26.226], color: "#A78BFA" },
  { code: "ER", name: "Eastern Railway", count: 247, coords: [88.2829, 23.3047], color: "#EA617B" },
  { code: "ECR", name: "East Central Railway", count: 190, coords: [85.4049, 25.4874], color: "#F472B6" },
  { code: "WCR", name: "West Central Railway", count: 171, coords: [77.9268, 24.1366], color: "#36D6FF" },
  { code: "CR", name: "Central Railway", count: 159, coords: [74.8693, 18.4465], color: "#D65370" },
  { code: "NCR", name: "North Central Railway", count: 156, coords: [78.6621, 26.2745], color: "#93C5FD" },
  { code: "SECR", name: "South East Central Railway", count: 144, coords: [80.0344, 21.9283], color: "#34D399" },
  { code: "SER", name: "South Eastern Railway", count: 106, coords: [86.4437, 22.7937], color: "#FBBF24" },
  { code: "ECoR", name: "East Coast Railway", count: 74, coords: [83.0715, 18.94], color: "#38BDF8" },
  { code: "KR", name: "Konkan Railway", count: 63, coords: [73.8165, 15.7079], color: "#C084FC" },
];

export const RAILWAY_ZONE_CENTROIDS_GEOJSON = {
  type: "FeatureCollection",
  features: RAILWAY_ZONE_ENTRIES.map((z) => ({
    type: "Feature",
    properties: {
      code: z.code,
      name: z.name,
      label: `${z.code}\n${z.name}`,
      station_count: z.count,
      color: z.color,
    },
    geometry: {
      type: "Point",
      coordinates: z.coords,
    },
  })),
};

export const SUPPORTED_RAILWAY_ZONES = RAILWAY_ZONE_ENTRIES.map((z) => ({
  code: z.code,
  name: z.name,
  stationCount: z.count,
}));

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
 * Apply hysteresis around the ~300 km threshold so small zoom nudges never
 * cause rapid flickering between national zone overview and detailed mode.
 */
export function resolveZoneOverviewMode(scaleKm, currentlyInOverview) {
  if (!Number.isFinite(scaleKm)) return Boolean(currentlyInOverview);
  if (currentlyInOverview) {
    return scaleKm > ZONE_OVERVIEW_EXIT_KM;
  }
  return scaleKm >= ZONE_OVERVIEW_ENTER_KM;
}
