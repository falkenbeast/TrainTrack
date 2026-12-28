import api from "./api";

export const getSystemHealth = async (signal) => {
  const response = await api.get("/system/health", { timeout: 10000, signal });
  return response.data;
};

export const getSystemInfo = async (signal) => {
  const response = await api.get("/system/info", { timeout: 10000, signal });
  return response.data;
};

export const getSchedulerStatus = async (signal) => {
  const response = await api.get("/system/scheduler", { timeout: 10000, signal });
  return response.data;
};

export const getNetworkCoverageSummary = async (signal) => {
  const response = await api.get("/network/coverage/summary", {
    timeout: 15000,
    signal,
  });
  return response.data;
};
