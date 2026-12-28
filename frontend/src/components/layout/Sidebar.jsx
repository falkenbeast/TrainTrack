import {
  ChevronLeft,
  ChevronRight,
  Compass,
  Info,
  Map,
  MapPin,
  RefreshCw,
  Search,
  TrainFront,
} from "lucide-react";

import { FEATURE_FLAGS } from "../../config/featureFlags";
import { formatTimestampIST } from "../../utils/trainUtils";

const NAV_ITEMS = [
  ...(FEATURE_FLAGS.LIVE_MAP_ENABLED
    ? [{ id: "Live Map", label: "Live Map", icon: Map }]
    : []),
  { id: "Train Search", label: "Train Search", icon: Search },
  { id: "Station Explorer", label: "Station Explorer", icon: MapPin },
  { id: "Travel Tools", label: "Travel Tools", icon: Compass },
  { id: "About", label: "About", icon: Info },
];

export default function Sidebar({
  activePage,
  onSelectPage,
  collapsed,
  onToggleCollapse,
  mobileOpen,
  onCloseMobile,
  lastRefreshAt,
  onRefreshSystem,
}) {
  const syncLabel = lastRefreshAt
    ? formatTimestampIST(lastRefreshAt)
    : "Not synced";

  return (
    <aside
      className={`tt-sidebar ${collapsed ? "collapsed" : ""} ${
        mobileOpen ? "mobile-open" : ""
      }`}
    >
      <div className="tt-sidebar-header">
        <div className="tt-brand">
          <div className="tt-brand-icon" title="TrainTrack">
            <TrainFront size={19} />
          </div>
          {!collapsed && (
            <div className="tt-brand-text">
              <div className="tt-brand-title">TrainTrack</div>
              <div className="tt-brand-sub">FALKENBEAST LABS</div>
            </div>
          )}
        </div>

        <button
          type="button"
          className="tt-icon-btn tt-collapse-btn"
          onClick={onToggleCollapse}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        >
          {collapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}
        </button>
      </div>

      <nav className="tt-sidebar-nav" aria-label="Primary navigation">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activePage === item.id;
          return (
            <button
              key={item.id}
              type="button"
              className={`tt-sidebar-item ${isActive ? "active" : ""}`}
              onClick={() => {
                onSelectPage(item.id);
                if (onCloseMobile) onCloseMobile();
              }}
              title={collapsed ? item.label : undefined}
              aria-label={item.label}
            >
              <Icon size={18} />
              {!collapsed && <span>{item.label}</span>}
            </button>
          );
        })}
      </nav>

      <div className="tt-sidebar-footer">
        {collapsed ? (
          <button
            type="button"
            className="tt-icon-btn tt-sidebar-sync-btn"
            onClick={onRefreshSystem}
            title={`Refresh system status (${syncLabel})`}
            aria-label="Refresh system status"
          >
            <RefreshCw size={14} />
          </button>
        ) : (
          <>
            <div className="tt-sidebar-sync-row">
              <span className="tt-sidebar-sync-time" title="Last synchronization">
                Sync: {syncLabel}
              </span>
              <button
                type="button"
                className="tt-icon-btn tt-sidebar-sync-btn"
                onClick={onRefreshSystem}
                title="Refresh system status (read-only)"
                aria-label="Refresh system status"
              >
                <RefreshCw size={13} />
              </button>
            </div>
            <div className="tt-sidebar-note">
              Operational estimates via NTES &amp; PostGIS. Not GPS telemetry.
            </div>
          </>
        )}
      </div>
    </aside>
  );
}
