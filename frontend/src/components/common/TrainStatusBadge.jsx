export default function TrainStatusBadge({ status }) {
  const normalized = String(status || "")
    .trim()
    .toUpperCase()
    .replace(/_/g, " ");

  let label = "YET TO START";
  let badgeClass = "tt-badge tt-badge-warning";
  let styleOverride = undefined;

  if (normalized === "RUNNING" || normalized === "LIVE" || normalized === "IN TRANSIT") {
    label = "RUNNING";
    badgeClass = "tt-badge tt-badge-success";
  } else if (normalized === "DELAYED") {
    label = "DELAYED";
    badgeClass = "tt-badge tt-badge-warning";
  } else if (normalized === "CANCELLED") {
    label = "CANCELLED";
    badgeClass = "tt-badge tt-badge-danger";
    styleOverride = {
      color: "#FCA5A5",
      borderColor: "rgba(248, 113, 113, 0.45)",
      background: "rgba(239, 68, 68, 0.14)",
    };
  } else if (normalized === "NOT OPERATED") {
    label = "NOT OPERATED";
    badgeClass = "tt-badge tt-badge-outline";
  } else if (normalized === "SCHEDULED") {
    label = "SCHEDULED";
    badgeClass = "tt-badge tt-badge-outline";
  } else if (normalized === "STATUS UNAVAILABLE") {
    label = "STATUS UNAVAILABLE";
    badgeClass = "tt-badge tt-badge-outline";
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

  return (
    <span className={badgeClass} style={styleOverride}>
      {label}
    </span>
  );
}
