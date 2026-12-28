import { Filter, Layers } from "lucide-react";

const CATEGORIES = [
  "ALL",
  "Rajdhani",
  "Shatabdi",
  "Vande Bharat",
  "Superfast",
  "Express",
  "Passenger",
];

const STATUSES = ["ALL", "RUNNING", "COMPLETED", "YET_TO_START", "CANCELLED"];
const CONFIDENCES = ["ALL", "HIGH", "MEDIUM", "LOW"];

export default function MapFilters({ filters, onChange, open, onToggle }) {
  return (
    <div className="tt-map-filters-wrap">
      <button
        type="button"
        className={`tt-map-chip-btn ${open ? "active" : ""}`}
        onClick={onToggle}
      >
        <Filter size={14} />
        <span>Filters</span>
      </button>

      {open && (
        <div className="tt-map-filters-popover">
          <div className="tt-filter-header">
            <Layers size={14} />
            <span>Map Layers &amp; Filters</span>
          </div>

          <label className="tt-filter-field">
            <span>Train Category</span>
            <select
              value={filters.category}
              onChange={(e) => onChange({ ...filters, category: e.target.value })}
            >
              {CATEGORIES.map((cat) => (
                <option key={cat} value={cat}>
                  {cat === "ALL" ? "All Categories" : cat}
                </option>
              ))}
            </select>
          </label>

          <label className="tt-filter-field">
            <span>Journey Status</span>
            <select
              value={filters.journeyStatus}
              onChange={(e) =>
                onChange({ ...filters, journeyStatus: e.target.value })
              }
            >
              {STATUSES.map((st) => (
                <option key={st} value={st}>
                  {st === "ALL" ? "All Statuses" : st.replaceAll("_", " ")}
                </option>
              ))}
            </select>
          </label>

          <label className="tt-filter-field">
            <span>Position Confidence</span>
            <select
              value={filters.confidence}
              onChange={(e) => onChange({ ...filters, confidence: e.target.value })}
            >
              {CONFIDENCES.map((c) => (
                <option key={c} value={c}>
                  {c === "ALL" ? "All Levels" : c}
                </option>
              ))}
            </select>
          </label>

          <div className="tt-filter-toggles">
            <label className="tt-checkbox-row">
              <input
                type="checkbox"
                checked={filters.showStations}
                onChange={(e) =>
                  onChange({ ...filters, showStations: e.target.checked })
                }
              />
              <span>Show Stations</span>
            </label>

            <label className="tt-checkbox-row">
              <input
                type="checkbox"
                checked={filters.showRoutes}
                onChange={(e) =>
                  onChange({ ...filters, showRoutes: e.target.checked })
                }
              />
              <span>Show Railway Routes</span>
            </label>
          </div>
        </div>
      )}
    </div>
  );
}
