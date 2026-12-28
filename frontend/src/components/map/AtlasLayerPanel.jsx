import { useEffect, useRef } from "react";
import { Layers } from "lucide-react";

const LAYER_ITEMS = [
  { key: "stateBoundaries", label: "State Boundaries", available: true },
  { key: "districtBoundaries", label: "District Boundaries", available: true },
  { key: "railwayCorridors", label: "Railway Corridors", available: true },
  { key: "physicalTracks", label: "Physical Railway Tracks", available: true },
  { key: "railwayStations", label: "Railway Stations", available: true },
  { key: "majorJunctions", label: "Major Junctions", available: true },
  { key: "railwayYards", label: "Railway Yards (z11.5+)", available: true },
  { key: "sidingsLoops", label: "Sidings & Loops (z11.5+)", available: true },
  { key: "railwayDepots", label: "Railway Depots (z11.5+)", available: true },
  {
    key: "platformInfrastructure",
    label: "Platform Infrastructure (z13+)",
    available: true,
  },
  { key: "citiesSettlements", label: "Cities & Settlements", available: true },
  { key: "trainMarkers", label: "Train Markers", available: true },
];

export default function AtlasLayerPanel({
  layers,
  onToggleLayer,
  open,
  onToggleOpen,
}) {
  const wrapRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const handlePointerDown = (event) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target)) {
        onToggleOpen();
      }
    };
    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        onToggleOpen();
      }
    };
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, onToggleOpen]);

  return (
    <div className="tt-map-filters-wrap" ref={wrapRef}>
      <button
        type="button"
        className={`tt-map-chip-btn ${open ? "active" : ""}`}
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          onToggleOpen();
        }}
      >
        <Layers size={14} />
        <span>Atlas Layers</span>
      </button>

      {open && (
        <div className="tt-map-filters-popover tt-atlas-panel">
          <div className="tt-filter-header">
            <Layers size={14} />
            <span>Railway GIS Layers</span>
          </div>

          <div className="tt-atlas-layer-list">
            {LAYER_ITEMS.map((item) => (
              <label
                key={item.key}
                className={`tt-checkbox-row ${
                  !item.available ? "tt-layer-unavailable" : ""
                }`}
              >
                <input
                  type="checkbox"
                  checked={item.available ? Boolean(layers[item.key]) : false}
                  disabled={!item.available}
                  onChange={() => onToggleLayer(item.key)}
                />
                <span>{item.label}</span>
                {!item.available && (
                  <small className="tt-unavail-tag">Unavailable</small>
                )}
              </label>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
