import { AlertTriangle, Radio, RefreshCw } from "lucide-react";

import { formatTimestampIST } from "../../utils/trainUtils";

const STATUS_META = {
  CONNECTING: { label: "CONNECTING", dotClass: "is-connecting" },
  LIVE: { label: "LIVE", dotClass: "is-live" },
  UPDATING: { label: "UPDATING", dotClass: "is-updating" },
  CONNECTION_ERROR: { label: "CONNECTION ERROR", dotClass: "is-error" },
  DATA_UNAVAILABLE: { label: "DATA UNAVAILABLE", dotClass: "is-unavailable" },
};

export default function LiveMapStatusPill({
  status = "CONNECTING",
  totalReturned = 0,
  validCount = 0,
  lastFetchAt = null,
  errorMessage = null,
}) {
  const meta = STATUS_META[status] || STATUS_META.CONNECTING;
  const timeStr = lastFetchAt ? formatTimestampIST(lastFetchAt) : "Not yet synced";

  return (
    <div
      className={`tt-loko-status-pill ${meta.dotClass}`}
      role="status"
      aria-live="polite"
      title="Browser-originated Loko Live Map feed (provider-reported positions, not GPS-confirmed)"
    >
      <div className="tt-loko-status-top">
        <span className={`tt-loko-dot ${meta.dotClass}`} aria-hidden="true" />
        <span className="tt-loko-status-badge">{meta.label}</span>
        {status === "UPDATING" || status === "CONNECTING" ? (
          <RefreshCw size={12} className="tt-spin tt-accent-text" />
        ) : status === "CONNECTION_ERROR" ? (
          <AlertTriangle size={12} className="tt-warn-text" />
        ) : (
          <Radio size={12} className="tt-accent-text" />
        )}
      </div>

      <div className="tt-loko-status-meta">
        <span>
          {validCount} mapped{totalReturned ? ` / ${totalReturned} records` : ""}
        </span>
        <span>·</span>
        <span>Sync: {timeStr}</span>
      </div>

      <div className="tt-loko-status-sub">
        {errorMessage
          ? `${errorMessage} (showing last received positions)`
          : "Loko browser feed · Provider-reported (not GPS-confirmed)"}
      </div>
    </div>
  );
}
