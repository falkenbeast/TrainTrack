import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

function normalizeBasePath(raw) {
  const value = String(raw || "/").trim();
  if (!value || value === "/") return "/";
  return `/${value.replace(/^\/+|\/+$/g, "")}/`;
}

export default defineConfig(({ command }) => ({
  // Use /traintrack/ for production builds while preserving / for local dev server.
  base:
    command === "build"
      ? normalizeBasePath(process.env.VITE_APP_BASE_PATH || "/traintrack/")
      : "/",

  plugins: [react(), tailwindcss()],

  server: {
    host: "127.0.0.1",
    port: 5173,
  },

  build: {
    chunkSizeWarningLimit: 1100,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("node_modules/maplibre-gl")) {
            return "vendor-maplibre";
          }
          if (
            id.includes("node_modules/recharts") ||
            id.includes("node_modules/d3-") ||
            id.includes("node_modules/victory-vendor")
          ) {
            return "vendor-charts";
          }
          if (
            id.includes("node_modules/react/") ||
            id.includes("node_modules/react-dom/") ||
            id.includes("node_modules/scheduler/")
          ) {
            return "vendor-react";
          }
          if (
            id.includes("node_modules/axios") ||
            id.includes("node_modules/lucide-react")
          ) {
            return "vendor-ui";
          }
          return undefined;
        },
      },
    },
  },
}));
