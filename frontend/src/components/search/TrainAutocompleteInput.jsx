import { useEffect, useMemo, useRef, useState } from "react";
import { Search, TrainFront, X } from "lucide-react";

import { autocompleteTrains } from "../../services/trainApi";
import { getTrainCategoryColor, resolveTrainCategory } from "../../utils/trainColors";
import {
  normalizeTrainKey,
  rankTrainSuggestions,
  resolveAutocompleteLiveStatus,
} from "../../utils/trainSearchRanking";

const FEED_STALE_MS = 5 * 60 * 1000;

function HighlightMatch({ text, query }) {
  if (!text) return null;
  const q = (query || "").trim();
  if (!q) return <>{text}</>;
  const idx = text.toLowerCase().indexOf(q.toLowerCase());
  if (idx === -1) return <>{text}</>;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="tt-ac-mark">{text.slice(idx, idx + q.length)}</mark>
      {text.slice(idx + q.length)}
    </>
  );
}

export default function TrainAutocompleteInput({
  value,
  onChange,
  onSelectTrain,
  placeholder = "Train no. or name (e.g. 13009, Rajdhani)",
  ariaLabel = "Train number or name",
  disabled = false,
  className = "",
  showIcon = true,
  liveTrains = [],
  lokoMeta = null,
}) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [suggestions, setSuggestions] = useState([]);
  const [activeIndex, setActiveIndex] = useState(-1);

  const { liveTrainMap, isFeedValid } = useMemo(() => {
    const map = new Map();
    const list = Array.isArray(liveTrains) ? liveTrains : [];
    for (const row of list) {
      const key = normalizeTrainKey(row?.train_number);
      if (!key) continue;
      const existing = map.get(key);
      if (!existing || (existing.is_stale && !row.is_stale)) {
        map.set(key, row);
      }
    }

    const status = lokoMeta?.status || "";
    const lastFetchMs = lokoMeta?.lastFetchAt
      ? Date.parse(lokoMeta.lastFetchAt)
      : NaN;
    const isFreshByTime =
      !Number.isFinite(lastFetchMs) || Date.now() - lastFetchMs <= FEED_STALE_MS;
    const hasNonStaleRow = list.some((row) => !row?.is_stale);
    const valid =
      status === "LIVE" &&
      list.length > 0 &&
      isFreshByTime &&
      hasNonStaleRow;

    return { liveTrainMap: map, isFeedValid: valid };
  }, [liveTrains, lokoMeta?.status, lokoMeta?.lastFetchAt]);

  const wrapRef = useRef(null);
  const debounceRef = useRef(null);
  const abortRef = useRef(null);
  const requestSeqRef = useRef(0);
  const itemRefs = useRef([]);

  useEffect(() => {
    const handleOutside = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  useEffect(() => {
    const trimmed = (value || "").trim();
    if (debounceRef.current) clearTimeout(debounceRef.current);
    if (abortRef.current) abortRef.current.abort();

    if (!trimmed) {
      setSuggestions([]);
      setLoading(false);
      setActiveIndex(-1);
      return undefined;
    }

    setLoading(true);
    const reqId = ++requestSeqRef.current;
    debounceRef.current = setTimeout(async () => {
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        const applyItems = (items) => {
          const seen = new Set();
          const deduped = [];
          for (const item of items || []) {
            const key = normalizeTrainKey(item?.train_number);
            if (key && !seen.has(key)) {
              seen.add(key);
              deduped.push(item);
              if (deduped.length >= 200) break;
            }
          }
          setSuggestions(deduped);
          setActiveIndex(deduped.length > 0 ? 0 : -1);
        };

        const res = await autocompleteTrains(trimmed, 200, controller.signal, {
          onRemoteResults: (mergedItems) => {
            if (controller.signal.aborted || reqId !== requestSeqRef.current) return;
            applyItems(mergedItems);
          },
        });
        if (controller.signal.aborted || reqId !== requestSeqRef.current) return;
        applyItems(res?.data || []);
      } catch (err) {
        if (
          reqId === requestSeqRef.current &&
          err.name !== "CanceledError" &&
          err.name !== "AbortError"
        ) {
          setSuggestions([]);
          setActiveIndex(-1);
        }
      } finally {
        if (reqId === requestSeqRef.current) {
          setLoading(false);
        }
      }
    }, 280);

    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [value]);

  const trimmed = (value || "").trim();
  const showDropdown = open && trimmed.length > 0;

  const rankedSuggestions = useMemo(
    () =>
      rankTrainSuggestions(suggestions, {
        query: trimmed,
        liveTrainMap,
        isFeedValid,
        limit: 200,
      }),
    [suggestions, trimmed, liveTrainMap, isFeedValid]
  );

  useEffect(() => {
    if (!open || activeIndex < 0) return;
    const el = itemRefs.current[activeIndex];
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ block: "nearest" });
    }
  }, [activeIndex, open]);

  const handleSelect = (item) => {
    setOpen(false);
    setActiveIndex(-1);
    onChange(item.train_number);
    if (onSelectTrain) {
      onSelectTrain(item.train_number);
    }
  };

  const handleKeyDown = (e) => {
    if (!open) {
      if (e.key === "ArrowDown" && rankedSuggestions.length > 0) {
        setOpen(true);
        setActiveIndex(0);
        e.preventDefault();
      }
      return;
    }

    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (rankedSuggestions.length > 0) {
        setActiveIndex((prev) => (prev + 1) % rankedSuggestions.length);
      }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (rankedSuggestions.length > 0) {
        setActiveIndex((prev) =>
          prev <= 0 ? rankedSuggestions.length - 1 : prev - 1
        );
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
    } else if (
      e.key === "Enter" &&
      activeIndex >= 0 &&
      rankedSuggestions[activeIndex]
    ) {
      e.preventDefault();
      handleSelect(rankedSuggestions[activeIndex]);
    }
  };

  return (
    <div ref={wrapRef} className={`tt-ac-wrap ${className}`}>
      <div className="tt-search-field tt-ac-field">
        {showIcon && <Search size={15} className="tt-muted-text" />}
        <input
          type="text"
          placeholder={placeholder}
          value={value}
          onChange={(e) => {
            onChange(e.target.value);
            setOpen(true);
          }}
          onFocus={() => {
            if (trimmed) setOpen(true);
          }}
          onKeyDown={handleKeyDown}
          aria-label={ariaLabel}
          aria-expanded={showDropdown}
          aria-autocomplete="list"
          autoComplete="off"
          disabled={disabled}
        />
        {trimmed.length > 0 && !disabled && (
          <button
            type="button"
            className="tt-ac-clear-btn"
            onClick={() => {
              onChange("");
              setSuggestions([]);
              setOpen(false);
            }}
            aria-label="Clear search input"
            title="Clear"
          >
            <X size={13} />
          </button>
        )}
      </div>

      {showDropdown && (
        <div className="tt-ac-dropdown" role="listbox">
          {loading && rankedSuggestions.length === 0 ? (
            <div className="tt-ac-empty">Searching train catalog...</div>
          ) : rankedSuggestions.length === 0 ? (
            <div className="tt-ac-empty">
              No matching trains found. Press Track with a 4–6 digit train number to search.
            </div>
          ) : (
            rankedSuggestions.map((item, idx) => {
              const { matchedLive, statusBadge } = resolveAutocompleteLiveStatus(
                item.train_number,
                liveTrainMap,
                isFeedValid
              );

              const origin = item.source_station_name || item.origin;
              const dest = item.destination_station_name || item.destination;
              const routeText =
                origin && dest
                  ? `${origin} → ${dest}`
                  : item.route_name
                  ? item.route_name.replace(" - ", " → ")
                  : null;

              const catLabel = resolveTrainCategory({
                verifiedEntry: matchedLive
                  ? { category: matchedLive.train_category }
                  : null,
                trainName: item.train_name,
                explicitCategory: item.category || item.train_type,
              });
              const catMeta = getTrainCategoryColor(catLabel);

              return (
                <button
                  key={item.train_number}
                  ref={(el) => {
                    itemRefs.current[idx] = el;
                  }}
                  type="button"
                  role="option"
                  aria-selected={idx === activeIndex}
                  className={`tt-ac-item ${
                    idx === activeIndex ? "active" : ""
                  }`}
                  onMouseEnter={() => setActiveIndex(idx)}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    handleSelect(item);
                  }}
                >
                  <div className="tt-ac-item-top">
                    <span className="tt-ac-num">
                      <TrainFront size={13} />
                      <span>
                        <HighlightMatch text={item.train_number} query={trimmed} />
                      </span>
                    </span>
                    <span className="tt-ac-name">
                      <HighlightMatch
                        text={item.train_name || "Unavailable"}
                        query={trimmed}
                      />
                    </span>
                    <span
                      className="tt-ac-cat"
                      style={{
                        backgroundColor: catMeta.tint,
                        borderColor: catMeta.borderTint,
                        color: catMeta.color,
                      }}
                    >
                      {catLabel}
                    </span>
                    <span className={`tt-ac-status ${statusBadge.cls}`}>
                      {statusBadge.label}
                    </span>
                  </div>
                  {routeText && (
                    <div className="tt-ac-route">{routeText}</div>
                  )}
                </button>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
