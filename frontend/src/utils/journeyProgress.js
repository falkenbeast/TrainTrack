/**
 * Shared Journey Progress & Route Geometry Splitting Utilities
 *
 * Single source of truth for:
 * - Normalized journey progress metrics (total, covered, remaining, %)
 * - Current position coordinates & confidence eligibility
 * - Splitting a railway LineString / MultiLineString at the exact projected
 *   point along the track geometry into completed (#39E6A0) and remaining (#66BFFF)
 *   segments with zero gap and zero overlap.
 */

const EARTH_RADIUS_KM = 6371.0088;

function toRad(deg) {
  return (deg * Math.PI) / 180;
}

export function haversineKm(a, b) {
  if (!a || !b) return 0;
  const dLat = toRad(b[1] - a[1]);
  const dLng = toRad(b[0] - a[0]);
  const lat1 = toRad(a[1]);
  const lat2 = toRad(b[1]);
  const sinLat = Math.sin(dLat / 2);
  const sinLng = Math.sin(dLng / 2);
  const h =
    sinLat * sinLat + Math.cos(lat1) * Math.cos(lat2) * sinLng * sinLng;
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.min(1, Math.sqrt(h)));
}

function isValidCoordPair(lat, lng) {
  return (
    typeof lat === "number" &&
    typeof lng === "number" &&
    Number.isFinite(lat) &&
    Number.isFinite(lng) &&
    Math.abs(lat) <= 90 &&
    Math.abs(lng) <= 180 &&
    !(lat === 0 && lng === 0)
  );
}

function dedupeCoords(coords) {
  const out = [];
  for (const pt of coords) {
    if (!Array.isArray(pt) || pt.length < 2) continue;
    const prev = out[out.length - 1];
    if (
      !prev ||
      Math.abs(prev[0] - pt[0]) > 1e-7 ||
      Math.abs(prev[1] - pt[1]) > 1e-7
    ) {
      out.push([pt[0], pt[1]]);
    }
  }
  return out;
}

function toGeoJsonGeometry(parts) {
  const validParts = parts
    .map(dedupeCoords)
    .filter((pts) => pts.length >= 2);
  if (validParts.length === 0) return null;
  if (validParts.length === 1) {
    return { type: "LineString", coordinates: validParts[0] };
  }
  return { type: "MultiLineString", coordinates: validParts };
}

function computePartsLengthKm(parts) {
  let total = 0;
  for (const pts of parts) {
    for (let i = 0; i < pts.length - 1; i++) {
      total += haversineKm(pts[i], pts[i + 1]);
    }
  }
  return total;
}

/**
 * Splits a GeoJSON LineString or MultiLineString at the closest projected point
 * along the railway geometry to (lng, lat).
 */
export function splitRouteGeometryAtPoint(geometry, lng, lat) {
  if (!geometry || !Number.isFinite(lng) || !Number.isFinite(lat)) {
    return null;
  }

  let rawParts = [];
  if (geometry.type === "LineString" && Array.isArray(geometry.coordinates)) {
    rawParts = [geometry.coordinates];
  } else if (
    geometry.type === "MultiLineString" &&
    Array.isArray(geometry.coordinates)
  ) {
    rawParts = geometry.coordinates;
  } else {
    return null;
  }

  const parts = rawParts
    .map(dedupeCoords)
    .filter((pts) => pts.length >= 2);
  if (parts.length === 0) return null;

  const cosLat = Math.max(0.2, Math.cos(toRad(lat)));
  let best = null;

  for (let pIdx = 0; pIdx < parts.length; pIdx++) {
    const pts = parts[pIdx];
    for (let sIdx = 0; sIdx < pts.length - 1; sIdx++) {
      const a = pts[sIdx];
      const b = pts[sIdx + 1];
      const ax = a[0] * cosLat;
      const ay = a[1];
      const bx = b[0] * cosLat;
      const by = b[1];
      const px = lng * cosLat;
      const py = lat;

      const dx = bx - ax;
      const dy = by - ay;
      const lenSq = dx * dx + dy * dy;
      let t = 0;
      if (lenSq > 1e-16) {
        t = ((px - ax) * dx + (py - ay) * dy) / lenSq;
        if (t < 0) t = 0;
        else if (t > 1) t = 1;
      }

      const projX = ax + t * dx;
      const projY = ay + t * dy;
      const distSq = (px - projX) * (px - projX) + (py - projY) * (py - projY);

      if (!best || distSq < best.distSq) {
        best = {
          partIdx: pIdx,
          segIdx: sIdx,
          t,
          projPoint: [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])],
          distSq,
        };
      }
    }
  }

  if (!best) return null;

  const completedParts = [];
  const remainingParts = [];

  for (let pIdx = 0; pIdx < parts.length; pIdx++) {
    const pts = parts[pIdx];
    if (pIdx < best.partIdx) {
      completedParts.push(pts);
    } else if (pIdx > best.partIdx) {
      remainingParts.push(pts);
    } else {
      const head = pts.slice(0, best.segIdx + 1);
      head.push(best.projPoint);
      completedParts.push(head);

      const tail = [best.projPoint, ...pts.slice(best.segIdx + 1)];
      remainingParts.push(tail);
    }
  }

  const completedGeometry = toGeoJsonGeometry(completedParts);
  const remainingGeometry = toGeoJsonGeometry(remainingParts);
  const coveredRouteKm = computePartsLengthKm(completedParts);
  const remainingRouteKm = computePartsLengthKm(remainingParts);
  const routeLengthKm = coveredRouteKm + remainingRouteKm;
  const routeProgressPct =
    routeLengthKm > 0
      ? Math.max(0, Math.min(100, Math.round((coveredRouteKm / routeLengthKm) * 100)))
      : null;

  return {
    completedGeometry,
    remainingGeometry,
    snappedPoint: best.projPoint,
    routeLengthKm,
    coveredRouteKm,
    remainingRouteKm,
    routeProgressPct,
  };
}

/**
 * Resolves the index of the current / last departed station in train.stations.
 */
export function resolveCurrentStationIndex(stations = [], { currentCode, currentName, nextCode, currentDistanceKm } = {}) {
  if (!Array.isArray(stations) || stations.length === 0) return -1;
  const curCodeU = currentCode ? String(currentCode).trim().toUpperCase() : "";
  const curNameU = currentName ? String(currentName).trim().toUpperCase() : "";
  const nextCodeU = nextCode ? String(nextCode).trim().toUpperCase() : "";
  const curKm =
    typeof currentDistanceKm === "number" && Number.isFinite(currentDistanceKm)
      ? currentDistanceKm
      : null;

  const advanceToMostRecentPassed = (baseIdx) => {
    if (baseIdx < 0 || curKm === null) return baseIdx;
    const nextLimitIdx = nextCodeU
      ? stations.findIndex(
          (s, j) =>
            j > baseIdx &&
            String(s?.station_code || "").trim().toUpperCase() === nextCodeU
        )
      : -1;
    const maxIdx = nextLimitIdx > baseIdx ? nextLimitIdx - 1 : stations.length - 1;
    let best = baseIdx;
    const baseKm =
      typeof stations[baseIdx]?.distance_km === "number"
        ? stations[baseIdx].distance_km
        : 0;
    for (let j = baseIdx + 1; j <= maxIdx; j += 1) {
      const d = stations[j]?.distance_km;
      if (typeof d === "number" && d <= curKm && d >= baseKm) {
        best = j;
      }
    }
    return best;
  };

  if (curCodeU || curNameU) {
    const candidates = [];
    for (let i = 0; i < stations.length; i += 1) {
      const sCode = String(stations[i]?.station_code || "").trim().toUpperCase();
      const sName = String(stations[i]?.station_name || "").trim().toUpperCase();
      if ((curCodeU && sCode === curCodeU) || (!curCodeU && curNameU && sName === curNameU) || (curNameU && sName === curNameU)) {
        candidates.push(i);
      }
    }
    if (candidates.length === 1) return advanceToMostRecentPassed(candidates[0]);
    if (candidates.length > 1) {
      let bestIdx = candidates[0];
      let bestScore = Infinity;
      for (const idx of candidates) {
        let score = 0;
        if (nextCodeU) {
          const nextAfter = stations.findIndex(
            (s, j) => j > idx && String(s?.station_code || "").trim().toUpperCase() === nextCodeU
          );
          score += nextAfter > idx ? (nextAfter - idx) * 10 : 10000;
        }
        const stKm = stations[idx]?.distance_km;
        if (curKm !== null && typeof stKm === "number" && (stKm > 0 || idx === 0)) {
          score += Math.abs(stKm - curKm);
        }
        if (score < bestScore) {
          bestScore = score;
          bestIdx = idx;
        }
      }
      return advanceToMostRecentPassed(bestIdx);
    }
  }
  if (nextCodeU) {
    const idx = stations.findIndex(
      (s) => String(s.station_code || "").trim().toUpperCase() === nextCodeU
    );
    if (idx > 0) return idx - 1;
  }
  if (curKm !== null) {
    let bestIdx = -1;
    for (let i = 0; i < stations.length; i++) {
      const d = stations[i]?.distance_km;
      if (typeof d === "number" && d <= curKm) {
        bestIdx = i;
      }
    }
    if (bestIdx >= 0) return bestIdx;
  }
  return -1;
}

/**
 * Builds the single authoritative Journey Progress state shared by:
 * - TrainMap (completed #39E6A0 vs remaining #66BFFF route split)
 * - TrainDetailsPanel (distance, %, and vertical timeline sync)
 */
export function buildJourneyProgress({ train, position, routeGeometry } = {}) {
  const stations = train?.stations || [];
  const lastStation = stations[stations.length - 1];

  const roundOneDecimal = (v) =>
    typeof v === "number" && Number.isFinite(v)
      ? Math.round(v * 10) / 10
      : null;

  const totalDistanceKm = roundOneDecimal(
    typeof train?.total_distance_km === "number"
      ? train.total_distance_km
      : typeof lastStation?.distance_km === "number"
      ? lastStation.distance_km
      : null
  );

  const coveredDistanceKm = roundOneDecimal(
    typeof train?.current_distance_km === "number"
      ? train.current_distance_km
      : typeof position?.distance_covered_km === "number"
      ? position.distance_covered_km
      : null
  );

  const remainingDistanceKm =
    typeof totalDistanceKm === "number" && typeof coveredDistanceKm === "number"
      ? Math.max(0, Math.round((totalDistanceKm - coveredDistanceKm) * 10) / 10)
      : null;

  const progressPercentage =
    typeof train?.progress_percentage === "number"
      ? Math.max(0, Math.min(100, Math.round(train.progress_percentage)))
      : typeof totalDistanceKm === "number" &&
        totalDistanceKm > 0 &&
        typeof coveredDistanceKm === "number"
      ? Math.max(0, Math.min(100, Math.round((coveredDistanceKm / totalDistanceKm) * 100)))
      : null;

  const hasValidCoords = isValidCoordPair(position?.latitude, position?.longitude);
  const currentCoordinates = hasValidCoords
    ? [position.longitude, position.latitude]
    : null;

  const positionStatus = position?.position_status || "POSITION_UNAVAILABLE";
  const positionConfidence = position?.confidence_level || "NONE";

  const hasRenderableGeometry =
    Boolean(routeGeometry?.geometry_available) &&
    (routeGeometry?.geometry?.type === "LineString" ||
      routeGeometry?.geometry?.type === "MultiLineString");

  const isConfidenceSufficient =
    positionStatus !== "POSITION_UNAVAILABLE" &&
    positionConfidence !== "LOW" &&
    positionConfidence !== "NONE";

  const isSplitEligible =
    Boolean(train) &&
    hasValidCoords &&
    hasRenderableGeometry &&
    isConfidenceSufficient;

  let splitResult = null;
  if (isSplitEligible) {
    splitResult = splitRouteGeometryAtPoint(
      routeGeometry.geometry,
      currentCoordinates[0],
      currentCoordinates[1]
    );
  }

  const currentStationIdx = resolveCurrentStationIndex(stations, {
    currentCode:
      position?.last_departed_station?.station_code ||
      train?.current_position?.station_code,
    currentName:
      position?.last_departed_station?.station_name ||
      train?.current_position?.station_name,
    nextCode:
      position?.upcoming_station?.station_code ||
      train?.upcoming_station?.station_code,
    currentDistanceKm: coveredDistanceKm,
  });

  return {
    totalDistanceKm,
    coveredDistanceKm,
    remainingDistanceKm,
    progressPercentage,
    currentCoordinates,
    positionStatus,
    positionConfidence,
    isSplitEligible: Boolean(splitResult),
    completedGeometry: splitResult?.completedGeometry || null,
    remainingGeometry: splitResult?.remainingGeometry || null,
    fullGeometry: !splitResult && hasRenderableGeometry ? routeGeometry.geometry : null,
    snappedCoordinates: splitResult?.snappedPoint || null,
    currentStationIdx,
  };
}
