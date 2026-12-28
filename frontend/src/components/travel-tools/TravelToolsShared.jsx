import { useEffect, useRef, useState } from "react";
import { AlertCircle, ExternalLink, Info } from "lucide-react";
import CircularTrainLoader from "../common/CircularTrainLoader";
import { searchStations } from "../../services/stationApi";
import { autocompleteTrains } from "../../services/trainApi";

export function StationPicker({
  id,
  label,
  value,
  onChange,
  placeholder = "Code or name (e.g. NDLS, Lucknow)",
}) {
  const [query, setQuery] = useState(value || "");
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const wrapRef = useRef(null);

  useEffect(() => {
    setQuery(value || "");
  }, [value]);

  useEffect(() => {
    const onDocDown = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", onDocDown);
    return () => document.removeEventListener("pointerdown", onDocDown);
  }, []);

  useEffect(() => {
    const trimmed = query.trim();
    if (!open || trimmed.length < 2) {
      setItems([]);
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      searchStations(trimmed, 10, controller.signal)
        .then((res) => {
          const rows = Array.isArray(res?.data) ? res.data : [];
          setItems(rows);
        })
        .catch(() => {});
    }, 180);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, open]);

  return (
    <div className="t3-field" ref={wrapRef}>
      {label && (
        <label className="t3-label" htmlFor={id}>
          {label}
        </label>
      )}
      <input
        id={id}
        className="t3-input"
        type="text"
        value={query}
        placeholder={placeholder}
        autoComplete="off"
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          const next = e.target.value;
          setQuery(next);
          setOpen(true);
          onChange(next.toUpperCase().trim());
        }}
      />
      {open && items.length > 0 && (
        <ul className="t3-ac-list" role="listbox">
          {items.map((stn) => (
            <li key={stn.station_code}>
              <button
                type="button"
                className="t3-ac-item"
                onClick={() => {
                  const code = String(stn.station_code || "").toUpperCase();
                  setQuery(`${code} — ${stn.station_name}`);
                  onChange(code, stn);
                  setOpen(false);
                }}
              >
                <strong>
                  {stn.station_code} · {stn.station_name}
                </strong>
                <span className="t3-ac-sub">
                  {[stn.state, stn.zone].filter(Boolean).join(" • ") || "Indian Railways"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function TrainPicker({
  id,
  label,
  value,
  onChange,
  placeholder = "Train number or name (e.g. 12301, Rajdhani)",
}) {
  const [query, setQuery] = useState(value || "");
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const wrapRef = useRef(null);

  useEffect(() => {
    setQuery(value || "");
  }, [value]);

  useEffect(() => {
    const onDocDown = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", onDocDown);
    return () => document.removeEventListener("pointerdown", onDocDown);
  }, []);

  useEffect(() => {
    const trimmed = query.trim();
    if (!open || trimmed.length < 2) {
      setItems([]);
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      autocompleteTrains(trimmed, 12, controller.signal)
        .then((res) => {
          const rows = Array.isArray(res?.data) ? res.data : [];
          setItems(rows);
        })
        .catch(() => {});
    }, 180);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, open]);

  return (
    <div className="t3-field" ref={wrapRef}>
      {label && (
        <label className="t3-label" htmlFor={id}>
          {label}
        </label>
      )}
      <input
        id={id}
        className="t3-input"
        type="text"
        value={query}
        placeholder={placeholder}
        autoComplete="off"
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          const next = e.target.value;
          setQuery(next);
          setOpen(true);
          const match = next.match(/\d{4,6}/);
          onChange(match ? match[0] : next.trim());
        }}
      />
      {open && items.length > 0 && (
        <ul className="t3-ac-list" role="listbox">
          {items.map((tr) => (
            <li key={tr.train_number}>
              <button
                type="button"
                className="t3-ac-item"
                onClick={() => {
                  const tn = String(tr.train_number || "").trim();
                  setQuery(`${tn} — ${tr.train_name}`);
                  onChange(tn, tr);
                  setOpen(false);
                }}
              >
                <strong>
                  {tr.train_number} · {tr.train_name}
                </strong>
                <span className="t3-ac-sub">
                  {tr.source_station_code || tr.origin_code || "—"} →{" "}
                  {tr.destination_station_code || tr.destination_code || "—"} ·{" "}
                  {tr.train_type || "Others"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function CategoryPill({ category, color }) {
  return (
    <span
      className="t3-badge"
      style={
        color
          ? {
              borderColor: `${color}66`,
              background: `${color}1A`,
              color,
            }
          : undefined
      }
    >
      <span
        style={{
          width: 7,
          height: 7,
          borderRadius: "50%",
          background: color || "currentColor",
          display: "inline-block",
        }}
      />
      {category || "Others"}
    </span>
  );
}

/** Strict 3-state passenger-facing journey status pill */
export function StatusPill({ status }) {
  const s = String(status || "").toUpperCase();
  const normalized =
    s === "RUNNING"
      ? "RUNNING"
      : s === "COMPLETED"
        ? "COMPLETED"
        : "YET TO START";

  const cls =
    normalized === "RUNNING"
      ? "t3-badge t3-badge-success"
      : normalized === "COMPLETED"
        ? "t3-badge t3-badge-neutral"
        : "t3-badge";

  return <span className={cls}>{normalized}</span>;
}

export function LoadingBlock({ label = "Loading..." }) {
  return (
    <div className="t3-loading" role="status">
      <CircularTrainLoader size={28} />
      <span>{label}</span>
    </div>
  );
}

export function ErrorBanner({ message }) {
  if (!message) return null;
  return (
    <div className="t3-banner t3-banner-error" role="alert">
      <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 1 }} />
      <span>{message}</span>
    </div>
  );
}

export function InfoBanner({ message, warn = false }) {
  if (!message) return null;
  return (
    <div className={`t3-banner ${warn ? "t3-banner-warn" : ""}`}>
      <Info size={16} style={{ flexShrink: 0, marginTop: 1 }} />
      <span>{message}</span>
    </div>
  );
}

export function EmptyState({ title, subtitle }) {
  return (
    <div className="t3-empty">
      <strong style={{ color: "var(--t3-text)" }}>{title}</strong>
      {subtitle && <span>{subtitle}</span>}
    </div>
  );
}

export function ProviderAttribution({ label, url, license }) {
  return (
    <span className="t3-attribution">
      <span>{label}</span>
      {url && (
        <a href={url} target="_blank" rel="noopener noreferrer">
          {url.replace(/^https?:\/\//, "")}
          <ExternalLink
            size={10}
            style={{ marginLeft: 3, verticalAlign: "middle" }}
          />
        </a>
      )}
      {license && <span>({license})</span>}
    </span>
  );
}
