import api from "./api";

export const getMonitoringOverview = async (signal) => {
  const response = await api.get("/monitoring/overview", { timeout: 15000, signal });
  return response.data;
};

export const getMonitoringPositions = async (
  { status = "ALL", page = 1, pageSize = 25 } = {},
  signal
) => {
  const response = await api.get("/monitoring/positions", {
    params: { status, page, page_size: pageSize },
    timeout: 15000,
    signal,
  });
  return response.data;
};

export const getMonitoringScraper = async (limit = 20, signal) => {
  const response = await api.get("/monitoring/scraper", {
    params: { limit },
    timeout: 15000,
    signal,
  });
  return response.data;
};

export const getMonitoringScheduler = async (signal) => {
  const response = await api.get("/monitoring/scheduler", { timeout: 15000, signal });
  return response.data;
};

export const getMonitoringStations = async (
  { page = 1, pageSize = 25 } = {},
  signal
) => {
  const response = await api.get("/monitoring/stations", {
    params: { page, page_size: pageSize },
    timeout: 15000,
    signal,
  });
  return response.data;
};

export const getMonitoringJourneys = async (signal) => {
  const response = await api.get("/monitoring/journeys", { timeout: 15000, signal });
  return response.data;
};

export const getMonitoringPositionErrors = async (signal) => {
  const response = await api.get("/monitoring/position-errors", {
    timeout: 15000,
    signal,
  });
  return response.data;
};
