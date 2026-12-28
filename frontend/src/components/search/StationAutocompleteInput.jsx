import { useEffect, useId, useRef, useState } from "react";
import { MapPin, RefreshCw, Search, X } from "lucide-react";

import { searchStations } from "../../services/stationApi";

export default function StationAutocompleteInput({
  onSelectStation,
  placeholder = "Search station name or code (e.g. NDLS, Howrah)",
  ariaLabel = "Search station name or code",
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [items, setItems] = useState([]);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [hasSearched, setHasSearched] = useState(false);

  const rootRef = useRef(null);
  const abortRef = useRef(null);
  const skipNextFetchRef = useRef(false);
  const listboxId = useId();

  useEffect(() => {
    if (skipNextFetchRef.current) {
      skipNextFetchRef.current = false;
      return;
    }
    const trimmed = query.trim();
    if (!trimmed) {
      if (abortRef.current) abortRef.current.abort();
      setItems([]);
      setLoading(false);
      setHasSearched(false);
      return;
    }

    const controller = new AbortController();
    abortRef.current = controller;

    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const res = await searchStations(trimmed, 15, controller.signal);
        if (!controller.signal.aborted) {
          setItems(Array.isArray(res?.data) ? res.data : []);
          setActiveIndex(-1);
          setHasSearched(true);
          setOpen(true);
        }
      } catch (err) {
        if (err?.name !== "AbortError" && err?.code !== "ERR_CANCELED") {
          setItems([]);
          setHasSearched(true);
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }, 200);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  useEffect(() => {
    const handleOutside = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  const chooseStation = (station) => {
    if (!station) return;
    skipNextFetchRef.current = true;
    setQuery(`${station.station_code} — ${station.station_name}`);
    setOpen(false);
    setActiveIndex(-1);
    onSelectStation?.(station, { focus: true });
  };

  const handleKeyDown = (e) => {
    if (!open && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      if (items.length > 0) setOpen(true);
      return;
    }
    if (e.key === "Escape") {
      setOpen(false);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((prev) => (prev + 1 < items.length ? prev + 1 : 0));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((prev) => (prev - 1 >= 0 ? prev - 1 : items.length - 1));
    } else if (e.key === "Enter" && open && items.length > 0) {
      e.preventDefault();
      if (activeIndex >= 0 && items[activeIndex]) {
        chooseStation(items[activeIndex]);
      } else {
        const qUpper = query.trim().toUpperCase();
        const exact = items.find(
          (st) => String(st.station_code || "").trim().toUpperCase() === qUpper
        );
        chooseStation(exact || items[0]);
      }
    }
  };

  const trimmed = query.trim();
  const showDropdown = open && trimmed.length > 0;

  return (
    <div ref={rootRef} className="tt-ac-wrap tt-spotlight-ac">
      <div className="tt-search-field tt-ac-field">
        <Search size={15} className="tt-muted-text" />
        <input
          type="text"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            if (!open && e.target.value.trim()) setOpen(true);
          }}
          onFocus={() => {
            if (trimmed && (items.length > 0 || hasSearched)) setOpen(true);
          }}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          aria-label={ariaLabel}
          role="combobox"
          aria-expanded={showDropdown}
          aria-controls={listboxId}
          aria-autocomplete="list"
          autoComplete="off"
        />
        {loading ? <RefreshCw size={14} className="tt-ac-spinner spin" /> : null}
        {query ? (
          <button
            type="button"
            className="tt-ac-clear-btn"
            onClick={() => {
              setQuery("");
              setItems([]);
              setOpen(false);
            }}
            aria-label="Clear station search"
          >
            <X size={13} />
          </button>
        ) : null}
      </div>

      {showDropdown ? (
        <div
          id={listboxId}
          role="listbox"
          className="tt-ac-dropdown tt-station-ac-dropdown"
        >
          {loading && items.length === 0 ? (
            <div className="tt-ac-empty">Searching stations…</div>
          ) : items.length === 0 && hasSearched ? (
            <div className="tt-ac-empty">No matching railway stations found</div>
          ) : (
            items.map((st, idx) => (
              <button
                key={st.station_code}
                type="button"
                role="option"
                aria-selected={idx === activeIndex}
                className={`tt-ac-item ${idx === activeIndex ? "active" : ""}`}
                onMouseEnter={() => setActiveIndex(idx)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  chooseStation(st);
                }}
              >
                <div className="tt-ac-item-top">
                  <span className="tt-ac-num">
                    <MapPin size={12} />
                    <span>{st.station_code}</span>
                  </span>
                  <span className="tt-ac-name">{st.station_name}</span>
                  {st.is_junction ? (
                    <span className="tt-ac-cat">Junction</span>
                  ) : null}
                </div>
                <div className="tt-ac-route">
                  {[st.zone, st.state, st.has_coordinates ? null : "Coordinates unavailable"]
                    .filter(Boolean)
                    .join(" · ") || "Indian Railways"}
                </div>
              </button>
            ))
          )}
        </div>
      ) : null}
    </div>
  );
}
