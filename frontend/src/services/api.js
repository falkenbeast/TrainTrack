import axios from "axios";

const DEFAULT_API_BASE_URL = import.meta.env.PROD
  ? "https://api.falkenbeast.in/api/v1"
  : "http://127.0.0.1:8000/api/v1";

const rawApiBase = String(import.meta.env.VITE_API_BASE_URL || "").trim();
const API_BASE_URL = (rawApiBase || DEFAULT_API_BASE_URL).replace(/\/+$/, "");

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 45000,
  headers: {
    "Content-Type": "application/json",
  },
});

export default api;
