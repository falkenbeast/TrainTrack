export default function TrainStatusBadge({ status }) {
  const normalized = String(status || "")
    .trim()
    .toUpperCase()
    .replace(/_/g, " ");

  let label = "YET TO START";
  let badgeClass = "tt-badge tt-badge-warning";

  if (normalized === "RUNNING" || normalized === "LIVE" || normalized === "IN TRANSIT" || normalized === "DELAYED") {
    label = "RUNNING";
    badgeClass = "tt-badge tt-badge-success";
  } else if (normalized === "COMPLETED" || normalized === "TRIP COMPLETED" || normalized === "RECENTLY COMPLETED") {
    label = "COMPLETED";
    badgeClass = "tt-badge tt-badge-success";
  } else if (normalized === "NOT SCHEDULED") {
    label = "NOT SCHEDULED";
    badgeClass = "tt-badge tt-badge-outline";
  } else if (normalized === "HISTORICAL") {
    label = "HISTORICAL";
    badgeClass = "tt-badge tt-badge-outline";
  }

  return <span className={badgeClass}>{label}</span>;
}
