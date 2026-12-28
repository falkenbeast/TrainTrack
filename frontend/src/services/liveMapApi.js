import api from "./api";

export const getLiveMapTrains = async ({
  minLon,
  minLat,
  maxLon,
  maxLat,
  freshness = "ALL",
  category = "ALL",
  limit = 200,
  offset = 0,
  signal,
} = {}) => {
  const params = { limit, offset };
  if (
    minLon != null &&
    minLat != null &&
    maxLon != null &&
    maxLat != null
  ) {
    params.min_lon = minLon;
    params.min_lat = minLat;
    params.max_lon = maxLon;
    params.max_lat = maxLat;
  }
  if (freshness && freshness !== "ALL") params.freshness = freshness;
  if (category && category !== "ALL") params.category = category;

  const response = await api.get("/network/live-trains", {
    params,
    timeout: 12000,
    signal,
  });
  return response.data;
};

export const getLiveMapSummary = async (signal) => {
  const response = await api.get("/network/live-trains/summary", {
    timeout: 10000,
    signal,
  });
  return response.data;
};
