import api from "./api";
import { getLokoStationBoard } from "./lokoApiService";
import { normalizeLokoStationBoard } from "../utils/lokoNormalizer";

export const getStationsNearby = async ({
  lat,
  lon,
  radiusKm = 25,
  limit = 50,
  signal,
}) => {
  const response = await api.get("/stations/nearby", {
    params: { lat, lon, radius_km: radiusKm, limit },
    timeout: 10000,
    signal,
  });
  return response.data;
};

export const getStationsInBounds = async ({
  minLon,
  minLat,
  maxLon,
  maxLat,
  limit = 200,
  signal,
}) => {
  const response = await api.get("/stations/bounds", {
    params: {
      min_lon: minLon,
      min_lat: minLat,
      max_lon: maxLon,
      max_lat: maxLat,
      limit,
    },
    timeout: 10000,
    signal,
  });
  return response.data;
};

export const getRoutesInBounds = async ({
  minLon,
  minLat,
  maxLon,
  maxLat,
  limit = 100,
  signal,
}) => {
  const response = await api.get("/routes/bounds", {
    params: {
      min_lon: minLon,
      min_lat: minLat,
      max_lon: maxLon,
      max_lat: maxLat,
      limit,
    },
    timeout: 10000,
    signal,
  });
  return response.data;
};

export const getRouteGeometry = async (routeId, signal) => {
  const response = await api.get(`/routes/${routeId}/geometry`, {
    timeout: 10000,
    signal,
  });
  return response.data;
};

export const getInfrastructureTracksInBounds = async ({
  minLon,
  minLat,
  maxLon,
  maxLat,
  zoom,
  limit = 1500,
  compact = true,
  signal,
}) => {
  const response = await api.get("/infrastructure/railway-tracks/bounds", {
    params: {
      min_lon: minLon,
      min_lat: minLat,
      max_lon: maxLon,
      max_lat: maxLat,
      zoom,
      limit,
      ...(compact ? { compact: true } : {}),
    },
    timeout: 25000,
    signal,
  });
  return response.data;
};

export const getInfrastructureJunctionsInBounds = async ({
  minLon,
  minLat,
  maxLon,
  maxLat,
  limit = 500,
  compact = true,
  signal,
}) => {
  const response = await api.get("/infrastructure/junctions/bounds", {
    params: {
      min_lon: minLon,
      min_lat: minLat,
      max_lon: maxLon,
      max_lat: maxLat,
      limit,
      ...(compact ? { compact: true } : {}),
    },
    timeout: 10000,
    signal,
  });
  return response.data;
};

export const getInfrastructureYardsInBounds = async ({
  minLon,
  minLat,
  maxLon,
  maxLat,
  limit = 1000,
  compact = true,
  signal,
}) => {
  const response = await api.get("/infrastructure/yards/bounds", {
    params: {
      min_lon: minLon,
      min_lat: minLat,
      max_lon: maxLon,
      max_lat: maxLat,
      limit,
      ...(compact ? { compact: true } : {}),
    },
    timeout: 10000,
    signal,
  });
  return response.data;
};

export const getInfrastructureCoverage = async (signal) => {
  const response = await api.get("/infrastructure/coverage", {
    timeout: 10000,
    signal,
  });
  return response.data;
};

export const searchStations = async (query, limit = 15, signal) => {
  const response = await api.get("/stations/search", {
    params: {
      q: query,
      limit,
    },
    timeout: 10000,
    signal,
  });
  return response.data;
};

export const getLokoStationLiveBoard = async (stationCode, signal) => {
  const code = String(stationCode || "").trim().toUpperCase();
  if (!code) return null;
  try {
    const payload = await getLokoStationBoard(code, {
      show: "all",
      limit: 20,
      signal,
    });
    return normalizeLokoStationBoard(payload, code);
  } catch (err) {
    if (err?.name === "AbortError" || err?.code === "ERR_CANCELED") {
      throw err;
    }
    return null;
  }
};

export const getStationIntelligence = async (stationCode, signal) => {
  const code = String(stationCode || "").trim().toUpperCase();
  const response = await api.get(`/stations/${encodeURIComponent(code)}/intelligence`, {
    timeout: 12000,
    signal,
  });
  return response.data;
};

export const getStationCatalogueTrains = async (
  stationCode,
  { q = "", page = 1, limit = 10, sortBy = "train_number", signal } = {}
) => {
  const code = String(stationCode || "").trim().toUpperCase();
  const params = {
    page,
    limit,
    sort_by: sortBy,
  };
  if (q && q.trim()) {
    params.q = q.trim();
  }
  const response = await api.get(`/stations/${encodeURIComponent(code)}/trains`, {
    params,
    timeout: 12000,
    signal,
  });
  return response.data;
};

export const getStationTimetableBoard = async (
  stationCode,
  {
    boardType = "departures",
    boardDate = "",
    q = "",
    category = "",
    sortBy = "time",
    page = 1,
    limit = 10,
    signal,
  } = {}
) => {
  const code = String(stationCode || "").trim().toUpperCase();
  const params = {
    board_type: boardType,
    sort_by: sortBy,
    page,
    limit,
  };
  if (boardDate) params.board_date = boardDate;
  if (q && q.trim()) params.q = q.trim();
  if (category && category.trim()) params.category = category.trim();

  const response = await api.get(`/stations/${encodeURIComponent(code)}/board`, {
    params,
    timeout: 12000,
    signal,
  });
  return response.data;
};

export const getStationNearbyConnectivity = async (
  stationCode,
  { radiusKm = 50, limit = 20, signal } = {}
) => {
  const code = String(stationCode || "").trim().toUpperCase();
  const response = await api.get(
    `/stations/${encodeURIComponent(code)}/nearby-connectivity`,
    {
      params: { radius_km: radiusKm, limit },
      timeout: 12000,
      signal,
    }
  );
  return response.data;
};

export const getStationPairConnections = async (
  stationCode,
  targetCode,
  { limit = 12, signal } = {}
) => {
  const c1 = String(stationCode || "").trim().toUpperCase();
  const c2 = String(targetCode || "").trim().toUpperCase();
  const response = await api.get(
    `/stations/${encodeURIComponent(c1)}/connections/${encodeURIComponent(c2)}`,
    {
      params: { limit },
      timeout: 12000,
      signal,
    }
  );
  return response.data;
};
