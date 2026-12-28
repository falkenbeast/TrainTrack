import { Radio } from "lucide-react";
import { formatTimestampIST } from "../../utils/trainUtils";

export default function DataStatusIndicator({
  backendStatus,
  schedulerStatus,
  lastRefreshAt,
}) {
  const isOnline = backendStatus === "Connected";
  const schedulerRunning = Boolean(schedulerStatus?.running);
  const intervalMins = schedulerStatus?.interval_seconds
    ? Math.round(schedulerStatus.interval_seconds / 60)
    : 8;

  return (
    <div className="tt-data-status">
      <div className="tt-status-pill">
        <span className={`tt-dot ${isOnline ? "online" : "offline"}`} />
        <span>{backendStatus}</span>
      </div>

      <div
        className="tt-status-pill tt-hide-sm"
        title={`Backend NTES scheduler refreshes every ${intervalMins} min`}
      >
        <Radio
          size={13}
          className={schedulerRunning ? "tt-accent-text" : "tt-muted-text"}
        />
        <span>
          Scheduler: {schedulerRunning ? `Active (${intervalMins}m)` : "Idle"}
        </span>
      </div>

      {lastRefreshAt && (
        <span className="tt-refresh-time tt-hide-md">
          Sync {formatTimestampIST(lastRefreshAt)}
        </span>
      )}
    </div>
  );
}
