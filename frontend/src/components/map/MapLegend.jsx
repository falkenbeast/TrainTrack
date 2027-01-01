import { useEffect, useState } from "react";
import { ChevronDown, ListFilter } from "lucide-react";

import {
  COMPLETED_ROUTE_COLOR,
  SELECTED_ROUTE_COLOR,
  TRAIN_CATEGORY_COLORS,
} from "../../utils/trainColors";

const CATEGORY_SWATCHES = Object.values(TRAIN_CATEGORY_COLORS).map((item) => ({
  key: item.key,
  label: item.label,
}));

const ALL_CATEGORY_KEYS = CATEGORY_SWATCHES.map((item) => item.key);

const STATION_HIERARCHY_ITEMS = [
  { key: "capital_hub", label: "Capital Hubs", color: "#B58CFF" },
  { key: "tier_1_hub", label: "Tier 1 Hubs", color: "#36D6FF" },
  { key: "tier_2_hub", label: "Tier 2 Hubs", color: "#36D69A" },
  { key: "regional_station", label: "Regional Stations", color: "#F5B94C" },
];

const ALL_STATION_KEYS = STATION_HIERARCHY_ITEMS.map((item) => item.key);

export default function MapLegend({
  mode = "live",
  stationCategoryCounts = {
    capital_hub: 0,
    tier_1_hub: 0,
    tier_2_hub: 0,
    regional_station: 0,
  },
  selectedStationCategories = ALL_STATION_KEYS,
  onToggleStationCategory = null,
  onResetStationCategories = null,
  onHideAllStationCategories = null,
  selectedCategories = ALL_CATEGORY_KEYS,
  onToggleCategory = null,
  onResetCategories = null,
  onHideAllCategories = null,
  selectedTrain = null,
}) {
  const [isCollapsed, setIsCollapsed] = useState(() => {
    if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
      return (
        window.matchMedia("(max-height: 520px)").matches ||
        window.matchMedia("(max-width: 640px)").matches
      );
    }
    return false;
  });

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return undefined;
    }
    const mqH = window.matchMedia("(max-height: 520px)");
    const mqW = window.matchMedia("(max-width: 640px)");
    const onChange = () => {
      if (mqH.matches || mqW.matches) {
        setIsCollapsed(true);
      }
    };
    mqH.addEventListener?.("change", onChange);
    mqW.addEventListener?.("change", onChange);
    return () => {
      mqH.removeEventListener?.("change", onChange);
      mqW.removeEventListener?.("change", onChange);
    };
  }, []);
  const isStationMode = mode === "station";
  const activeSet = new Set(
    Array.isArray(selectedCategories) ? selectedCategories : ALL_CATEGORY_KEYS
  );
  const isFiltered = activeSet.size < CATEGORY_SWATCHES.length;

  const activeStationSet = new Set(
    Array.isArray(selectedStationCategories)
      ? selectedStationCategories
      : ALL_STATION_KEYS
  );
  const isStationFiltered = activeStationSet.size < STATION_HIERARCHY_ITEMS.length;

  return (
    <div
      className="tt-map-legend-wrap"
      aria-label={
        isStationMode
          ? "Station explorer map legend"
          : "Map and train category legend"
      }
    >
      <div
        className={`tt-map-legend-card ${isCollapsed ? "is-collapsed" : ""}`}
      >
        {isStationMode ? (
          <>
            <div className="tt-legend-header-row">
              {isCollapsed && (
                <button
                  type="button"
                  className="tt-legend-mobile-icon-btn"
                  onClick={() => setIsCollapsed(false)}
                  aria-expanded="false"
                  aria-label="Expand Station Hierarchy panel"
                  title="Station Hierarchy · Loaded totals"
                  data-testid="station-legend-collapsed-icon-btn"
                >
                  <ListFilter size={17} aria-hidden="true" />
                  {isStationFiltered && (
                    <span className="tt-legend-active-dot" aria-hidden="true" />
                  )}
                </button>
              )}
              <div className="tt-legend-header-text">
                <div className="tt-legend-section-title">Station Hierarchy</div>
                <div className="tt-legend-subtitle">
                  Loaded totals · zoom reveals tiers
                </div>
              </div>
              <div className="tt-legend-header-actions">
                {!isCollapsed &&
                  (isStationFiltered ? (
                    onResetStationCategories && (
                      <button
                        type="button"
                        className="tt-legend-reset-btn"
                        onClick={onResetStationCategories}
                        aria-label="Show all station categories"
                      >
                        Show All
                      </button>
                    )
                  ) : (
                    onHideAllStationCategories && (
                      <button
                        type="button"
                        className="tt-legend-reset-btn"
                        onClick={onHideAllStationCategories}
                        aria-label="Hide all station categories"
                      >
                        Hide All
                      </button>
                    )
                  ))}
                <button
                  type="button"
                  className="tt-legend-collapse-btn"
                  onClick={(e) => {
                    e.stopPropagation();
                    setIsCollapsed((prev) => !prev);
                  }}
                  aria-label={
                    isCollapsed
                      ? "Expand Station Hierarchy panel"
                      : "Collapse Station Hierarchy panel"
                  }
                  aria-expanded={!isCollapsed}
                  title={isCollapsed ? "Expand" : "Minimize"}
                >
                  <ChevronDown
                    size={14}
                    className="tt-legend-chevron"
                    aria-hidden="true"
                  />
                </button>
              </div>
            </div>
            <div
              className={`tt-legend-collapse-body ${
                isCollapsed ? "is-collapsed" : "is-expanded"
              }`}
              aria-hidden={isCollapsed}
            >
              <div className="tt-legend-collapse-inner">
                <div className="tt-legend-vlist">
                  {STATION_HIERARCHY_ITEMS.map((item) => {
                    const checked = activeStationSet.has(item.key);
                    const count = stationCategoryCounts?.[item.key] ?? 0;
                    return (
                      <button
                        key={item.key}
                        type="button"
                        role="checkbox"
                        aria-checked={checked}
                        tabIndex={isCollapsed ? -1 : 0}
                        data-station-category={item.key}
                        className={`tt-legend-cat-btn ${
                          checked ? "is-active" : "is-inactive"
                        }`}
                        style={
                          checked
                            ? {
                                borderColor: `${item.color}55`,
                                backgroundColor: `${item.color}14`,
                              }
                            : undefined
                        }
                        onClick={() => onToggleStationCategory?.(item.key)}
                      >
                        <span
                          className="tt-legend-cat-dot"
                          style={{
                            backgroundColor: item.color,
                            boxShadow: checked ? `0 0 8px ${item.color}88` : "none",
                          }}
                        />
                        <span className="tt-legend-cat-label">{item.label}</span>
                        <span
                          style={{
                            marginLeft: "auto",
                            fontSize: 10.5,
                            color: checked ? "#CBD5E1" : "#64748B",
                            fontVariantNumeric: "tabular-nums",
                          }}
                        >
                          {count}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </>
        ) : (
          <>
            <div className="tt-legend-header-row">
              {isCollapsed && (
                <button
                  type="button"
                  className="tt-legend-mobile-icon-btn"
                  onClick={() => setIsCollapsed(false)}
                  aria-expanded="false"
                  aria-label="Expand train categories"
                  title="Train Categories"
                  data-testid="legend-collapsed-icon-btn"
                >
                  <ListFilter size={17} aria-hidden="true" />
                  {isFiltered && <span className="tt-legend-active-dot" aria-hidden="true" />}
                </button>
              )}
              <div className="tt-legend-section-title">Train Categories</div>
              <div className="tt-legend-header-actions">
                {!isCollapsed &&
                  (isFiltered ? (
                    onResetCategories && (
                      <button
                        type="button"
                        className="tt-legend-reset-btn"
                        onClick={onResetCategories}
                        aria-label="Show all train categories"
                      >
                        Show All
                      </button>
                    )
                  ) : (
                    onHideAllCategories && (
                      <button
                        type="button"
                        className="tt-legend-reset-btn"
                        onClick={onHideAllCategories}
                        aria-label="Hide all train categories"
                      >
                        Hide All
                      </button>
                    )
                  ))}
                <button
                  type="button"
                  className="tt-legend-collapse-btn"
                  onClick={() => setIsCollapsed((prev) => !prev)}
                  aria-expanded={!isCollapsed}
                  aria-label={
                    isCollapsed
                      ? "Expand train categories"
                      : "Collapse train categories"
                  }
                  title={isCollapsed ? "Expand categories" : "Collapse categories"}
                >
                  <ChevronDown size={14} className="tt-legend-chevron" aria-hidden="true" />
                </button>
              </div>
            </div>
            <div
              className={`tt-legend-collapse-body ${
                isCollapsed ? "is-collapsed" : "is-expanded"
              }`}
              aria-hidden={isCollapsed}
            >
              <div className="tt-legend-collapse-inner">
                <div
                  className="tt-legend-vlist"
                  role="group"
                  aria-label="Filter train categories"
                >
                  {CATEGORY_SWATCHES.map((item) => {
                    const c = TRAIN_CATEGORY_COLORS[item.key];
                    const isActive = activeSet.has(item.key);
                    return (
                      <button
                        key={item.key}
                        type="button"
                        data-category={item.key}
                        aria-pressed={isActive}
                        tabIndex={isCollapsed ? -1 : 0}
                        className={`tt-legend-item tt-legend-cat-btn ${
                          isActive ? "is-active" : "is-inactive"
                        }`}
                        style={{
                          backgroundColor: isActive ? c.tint : "transparent",
                          borderColor: isActive
                            ? c.borderTint
                            : "rgba(148, 163, 184, 0.14)",
                        }}
                        onClick={() => onToggleCategory?.(item.key)}
                        title={isActive ? `Hide ${c.label}` : `Show ${c.label}`}
                      >
                        <span
                          className="tt-legend-dot"
                          style={{
                            background: c.color,
                            boxShadow: isActive ? `0 0 6px ${c.glow}` : "none",
                          }}
                        />
                        <span>{c.label}</span>
                      </button>
                    );
                  })}
                </div>

                <div className="tt-legend-divider" />

                <div className="tt-legend-vlist">
                  <div className="tt-legend-item">
                    <span className="tt-legend-line tt-legend-bg-rail" />
                    <span>Rail Network</span>
                  </div>
                  <div className="tt-legend-item">
                    <span className="tt-legend-dot tt-legend-station-ring" />
                    <span>Stations</span>
                  </div>
                  {selectedTrain && (
                    <>
                      <div className="tt-legend-item">
                        <span
                          className="tt-legend-line"
                          style={{
                            background: COMPLETED_ROUTE_COLOR,
                            boxShadow: "0 0 6px rgba(85, 223, 165, 0.55)",
                          }}
                        />
                        <span>Completed Route</span>
                      </div>
                      <div className="tt-legend-item">
                        <span
                          className="tt-legend-line"
                          style={{
                            background: SELECTED_ROUTE_COLOR,
                            boxShadow: "0 0 6px rgba(245, 247, 255, 0.55)",
                          }}
                        />
                        <span>Remaining Route</span>
                      </div>
                    </>
                  )}
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
