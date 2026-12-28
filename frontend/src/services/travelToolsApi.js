import api from "./api";

export const getTrainsBetweenStations = async (
  { from, to, date, category, onlyRunning = true, limit = 80 },
  signal
) => {
  const params = { from, to, only_running: onlyRunning, limit };
  if (date) params.date = date;
  if (category && category !== "All") params.category = category;
  const res = await api.get("/travel-tools/trains-between-stations", {
    params,
    timeout: 15000,
    signal,
  });
  return res.data?.data;
};

export const getTravelToolSchedule = async (
  trainNumber,
  { includePassThrough = false } = {},
  signal
) => {
  const tn = String(trainNumber || "").trim();
  const res = await api.get(
    `/travel-tools/trains/${encodeURIComponent(tn)}/schedule`,
    {
      params: { include_pass_through: includePassThrough },
      timeout: 15000,
      signal,
    }
  );
  return res.data?.data;
};

export const getTravelToolRunningStatus = async (trainNumber, date, signal) => {
  const tn = String(trainNumber || "").trim();
  const params = date ? { date } : {};
  const res = await api.get(
    `/travel-tools/trains/${encodeURIComponent(tn)}/running-status`,
    { params, timeout: 18000, signal }
  );
  return res.data?.data;
};

export const getJourneyPlan = async (
  { from, to, date, includeConnecting = true, maxChanges = 4, limit = 30 },
  signal
) => {
  const params = {
    from,
    to,
    include_connecting: includeConnecting,
    max_changes: maxChanges,
    limit,
  };
  if (date) params.date = date;
  const res = await api.get("/travel-tools/journey-planner", {
    params,
    timeout: 25000,
    signal,
  });
  return res.data?.data;
};

export const getConnectingTrains = async (
  { from, to, date, minWaitMinutes = 30, maxWaitMinutes = 720, limit = 20 },
  signal
) => {
  const params = {
    from,
    to,
    min_wait_minutes: minWaitMinutes,
    max_wait_minutes: maxWaitMinutes,
    limit,
  };
  if (date) params.date = date;
  const res = await api.get("/travel-tools/connecting-trains", {
    params,
    timeout: 20000,
    signal,
  });
  return res.data?.data;
};

export const compareTrains = async (trainA, trainB, signal) => {
  const res = await api.get("/travel-tools/compare", {
    params: { train_a: trainA, train_b: trainB },
    timeout: 15000,
    signal,
  });
  return res.data?.data;
};

export const getServiceAlertsStatus = async (signal) => {
  const res = await api.get("/travel-tools/service-alerts", {
    timeout: 10000,
    signal,
  });
  return res.data?.data;
};

export const getGtfsRtStatus = async (refresh = false, signal) => {
  const res = await api.get("/travel-tools/gtfs-rt/status", {
    params: { refresh },
    timeout: 15000,
    signal,
  });
  return res.data?.data;
};

export const getPunctualityOverview = async (signal) => {
  const res = await api.get("/travel-tools/punctuality-overview", {
    timeout: 15000,
    signal,
  });
  return res.data?.data;
};

export const getAnalyticsOverview = async (params = {}, signal) => {
  const res = await api.get("/analytics/overview", {
    params,
    timeout: 12000,
    signal,
  });
  return res.data?.data;
};

export const getAnalyticsDelays = async (params = {}, signal) => {
  const res = await api.get("/analytics/delays", {
    params,
    timeout: 12000,
    signal,
  });
  return res.data?.data;
};

export const getAnalyticsTrains = async (params = {}, signal) => {
  const res = await api.get("/analytics/trains", {
    params,
    timeout: 12000,
    signal,
  });
  return res.data?.data;
};

export const getSingleTrainAnalytics = async (trainNumber, params = {}, signal) => {
  const tn = String(trainNumber || "").trim();
  const res = await api.get(`/analytics/trains/${encodeURIComponent(tn)}`, {
    params,
    timeout: 12000,
    signal,
  });
  return res.data?.data;
};
