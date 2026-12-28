export function getLocalDate() {
  const date = new Date();
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function formatDate(value) {
  if (!value) return "Unavailable";
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

export function formatTimestampIST(value) {
  if (!value) return "Unavailable";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }) + " IST";
}

export function formatStatus(status) {
  if (!status) return "Unavailable";
  return status
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function isValidCoordinatePair(lat, lon) {
  return (
    typeof lat === "number" &&
    typeof lon === "number" &&
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    lat >= -90 &&
    lat <= 90 &&
    lon >= -180 &&
    lon <= 180
  );
}

export function classifyTrainCategory() {
  return "Others";
}

export function getPositionStatusMeta(status) {
  switch (status) {
    case "CONFIRMED_AT_STATION":
      return {
        label: "Confirmed at Station",
        color: "#22c55e",
        tone: "success",
      };
    case "ESTIMATED_IN_TRANSIT":
      return {
        label: "Estimated in Transit",
        color: "#66BFFF",
        tone: "accent",
      };
    case "POSITION_STALE":
      return {
        label: "Position Stale",
        color: "#eab308",
        tone: "warning",
      };
    default:
      return {
        label: "Position Unavailable",
        color: "#64748b",
        tone: "muted",
      };
  }
}
