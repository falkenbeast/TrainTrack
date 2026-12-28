import api from "./api";
import { getLokoTrainSchedule } from "./lokoApiService";
import { normalizeLokoSchedule } from "../utils/lokoNormalizer";

export const getCatalogueRoute = async (trainNumber, signal) => {
  const cleaned = String(trainNumber || "").trim();
  const response = await api.get(
    `/trains/catalogue/${encodeURIComponent(cleaned)}/route`,
    {
      timeout: 20000,
      signal,
    }
  );
  return response.data;
};

export const getRouteIntelligence = async (trainNumber, signal) => {
  const cleaned = String(trainNumber || "").trim();
  try {
    const lokoRes = await getLokoTrainSchedule(cleaned, { signal });
    const normalized = normalizeLokoSchedule(lokoRes, cleaned);
    if (normalized && normalized.stops.length > 0) {
      return {
        success: true,
        source: "LOKO",
        data: {
          basic: {
            train_number: normalized.train_number,
            train_name: normalized.train_name,
            train_category: normalized.train_category,
            total_distance_km: normalized.total_distance_km,
            origin_code: normalized.origin?.station_code || null,
            origin_name: normalized.origin?.station_name || null,
            destination_code: normalized.destination?.station_code || null,
            destination_name: normalized.destination?.station_name || null,
            source: "LOKO",
          },
          stops: normalized.stops,
        },
      };
    }
  } catch (err) {
    if (err?.name === "AbortError" || err?.code === "ERR_CANCELED") {
      throw err;
    }
  }

  return getCatalogueRoute(cleaned, signal);
};
