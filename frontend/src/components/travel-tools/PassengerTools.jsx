import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { getLokoPnrDetails } from "../../services/lokoApiService";
import { getStationTimetableBoard } from "../../services/stationApi";
import {
  EmptyState,
  ErrorBanner,
  InfoBanner,
  LoadingBlock,
  ProviderAttribution,
  StationPicker,
} from "./TravelToolsShared";

function maskPnr(pnr) {
  const digits = String(pnr || "").replace(/\D+/g, "");
  if (digits.length !== 10) return "••••••••••";
  return `${digits.slice(0, 3)}••••${digits.slice(7)}`;
}

function formatClock(val) {
  if (!val) return "—";
  const m = String(val).match(/^(\d{1,2}):(\d{2})/);
  return m ? `${m[1].padStart(2, "0")}:${m[2]}` : String(val);
}

export function PnrStatusTool() {
  const [pnrInput, setPnrInput] = useState("");
  const [maskedLabel, setMaskedLabel] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);

  const handleLookup = async (e) => {
    e.preventDefault();
    const digits = pnrInput.replace(/\D+/g, "");
    if (!/^\d{10}$/.test(digits)) {
      setError("Enter a valid 10-digit Indian Railways PNR number.");
      return;
    }
    setLoading(true);
    setError(null);
    setResult(null);
    setMaskedLabel(maskPnr(digits));
    try {
      const payload = await getLokoPnrDetails(digits);
      setResult(payload?.data || payload);
      setPnrInput("");
    } catch (err) {
      setError(
        err?.blocked
          ? "PNR status lookup is temporarily unavailable for this browser."
          : err?.message || "Unable to retrieve PNR status right now."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="t3-panel t3-border-glow t3-variant-e">
      <InfoBanner message="Your full PNR number is never saved or logged." />

      <form onSubmit={handleLookup} className="t3-form-grid">
        <div className="t3-field">
          <label className="t3-label" htmlFor="pnr-input">
            10-Digit PNR Number
          </label>
          <input
            id="pnr-input"
            className="t3-input"
            type="text"
            inputMode="numeric"
            maxLength={10}
            autoComplete="off"
            placeholder="Enter 10-digit PNR"
            value={pnrInput}
            onChange={(e) => setPnrInput(e.target.value.replace(/\D+/g, "").slice(0, 10))}
          />
        </div>
        <button type="submit" className="t3-btn t3-btn-primary" disabled={loading}>
          <Search size={14} />
          Check Status
        </button>
      </form>

      {error && <ErrorBanner message={error} />}
      {loading && <LoadingBlock label="Checking your PNR status..." />}

      {!loading && result && (
        <div className="t3-result-card">
          <div className="t3-result-head">
            <span className="t3-result-title">PNR {maskedLabel}</span>
            <span className="t3-badge">
              {result.chartStatus || result.chart_status || (result.chartPrepared ? "Chart Prepared" : "Status Updated")}
            </span>
          </div>
          <div className="t3-meta-row">
            {(result.trainNumber || result.train_no || result.trainNo) && (
              <span>
                <strong>Train:</strong> {result.trainNumber || result.train_no || result.trainNo}{" "}
                {result.trainName || result.train_name || ""}
              </span>
            )}
            {(result.from || result.boardingPoint || result.source) && (
              <span>
                <strong>Route:</strong> {result.from || result.boardingPoint || result.source} →{" "}
                {result.to || result.reservationUpto || result.destination || "—"}
              </span>
            )}
            {(result.doj || result.dateOfJourney || result.journey_date) && (
              <span>
                <strong>Date:</strong> {result.doj || result.dateOfJourney || result.journey_date}
              </span>
            )}
          </div>
          {Array.isArray(result.passengers || result.passengerList) && (
            <div className="t3-table-wrap">
              <table className="t3-table">
                <thead>
                  <tr>
                    <th>Passenger</th>
                    <th>Booking</th>
                    <th>Current</th>
                    <th>Coach / Berth</th>
                  </tr>
                </thead>
                <tbody>
                  {(result.passengers || result.passengerList).map((p, i) => (
                    <tr key={i}>
                      <td>#{i + 1}</td>
                      <td>{p.bookingStatus || p.booking_status || "—"}</td>
                      <td>{p.currentStatus || p.current_status || "—"}</td>
                      <td>
                        {[p.coach || p.coachPosition, p.berth || p.berthNo]
                          .filter(Boolean)
                          .join(" / ") || "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div style={{ marginTop: 4 }}>
            <ProviderAttribution label="Train data by Loko" url="https://loko.devh.in" />
          </div>
        </div>
      )}
    </div>
  );
}

const BOARD_PAGE_SIZE = 25;

export function StationBoardTool({ initialStationCode = "", onOpenTool }) {
  const [stationCode, setStationCode] = useState(initialStationCode || "NDLS");
  const [boardType, setBoardType] = useState("departures");
  const [boardDate, setBoardDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [board, setBoard] = useState(null);

  const loadBoard = async (code = stationCode, type = boardType, targetPage = 1, dateVal = boardDate) => {
    const cleaned = String(code || "").trim().toUpperCase().split(/\s+/)[0];
    if (!cleaned) {
      setError("Enter a valid station code.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await getStationTimetableBoard(cleaned, {
        boardType: type,
        boardDate: dateVal || undefined,
        page: targetPage,
        limit: BOARD_PAGE_SIZE,
      });
      setBoard(res?.data || res);
      setPage(targetPage);
    } catch (err) {
      setError(err?.response?.data?.detail || "Unable to load station schedule board.");
      setBoard(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (initialStationCode) {
      setStationCode(initialStationCode);
      loadBoard(initialStationCode, boardType, 1, boardDate);
    }
  }, [initialStationCode]);

  const rows = board?.items || board?.trains || [];
  const totalItems = Number(board?.total_items ?? rows.length);
  const totalPages = Number(board?.total_pages ?? 1);
  const hasAnyPlatform = rows.some((tr) => Boolean(tr.platform_number));
  const rangeStart = totalItems === 0 ? 0 : (page - 1) * BOARD_PAGE_SIZE + 1;
  const rangeEnd = Math.min(totalItems, page * BOARD_PAGE_SIZE);

  return (
    <div className="t3-panel t3-border-glow t3-variant-f">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          loadBoard(stationCode, boardType, 1, boardDate);
        }}
        className="t3-form-grid"
      >
        <StationPicker
          id="sb-station"
          label="Station Code or Name"
          value={stationCode}
          onChange={(c) => setStationCode(c)}
        />
        <div className="t3-field">
          <label className="t3-label" htmlFor="sb-type">
            Show
          </label>
          <select
            id="sb-type"
            className="t3-select"
            value={boardType}
            onChange={(e) => {
              const nextType = e.target.value;
              setBoardType(nextType);
              loadBoard(stationCode, nextType, 1, boardDate);
            }}
          >
            <option value="departures">All Scheduled Departures</option>
            <option value="arrivals">All Scheduled Arrivals</option>
          </select>
        </div>
        <div className="t3-field">
          <label className="t3-label" htmlFor="sb-date">
            Date
          </label>
          <input
            id="sb-date"
            type="date"
            className="t3-input"
            value={boardDate}
            onChange={(e) => setBoardDate(e.target.value)}
          />
        </div>
        <button type="submit" className="t3-btn t3-btn-primary">
          <Search size={14} />
          Load Board
        </button>
      </form>

      {error && <ErrorBanner message={error} />}
      {loading && <LoadingBlock label="Loading complete scheduled board..." />}

      {!loading && board && (
        <>
          <div className="t3-result-head">
            <span className="t3-result-title">
              {board.station_code} · {board.station_name} — Scheduled{" "}
              {boardType === "arrivals" ? "Arrivals" : "Departures"}
            </span>
            <span className="t3-badge t3-badge-neutral">
              Scheduled timings · {totalItems} total train{totalItems === 1 ? "" : "s"}
            </span>
          </div>

          {rows.length === 0 ? (
            <EmptyState title="No scheduled trains found for this station and date" />
          ) : (
            <>
              <div className="t3-table-wrap">
                <table className="t3-table">
                  <thead>
                    <tr>
                      <th>Train</th>
                      <th>Route</th>
                      <th>Scheduled Arr</th>
                      <th>Scheduled Dep</th>
                      <th>Halt</th>
                      {hasAnyPlatform && <th>Platform</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((tr) => (
                      <tr key={`${tr.train_number}-${tr.sequence || ""}`}>
                        <td>
                          <button
                            type="button"
                            className="t3-btn t3-btn-sm"
                            onClick={() => onOpenTool("train-schedule", { train: tr.train_number })}
                          >
                            {tr.train_number}
                          </button>{" "}
                          {tr.train_name}
                        </td>
                        <td>
                          {tr.origin_station_code || tr.origin_code || "—"} →{" "}
                          {tr.destination_station_code || tr.destination_code || "—"}
                        </td>
                        <td>{formatClock(tr.scheduled_arrival)}</td>
                        <td>{formatClock(tr.scheduled_departure)}</td>
                        <td>{tr.halt_minutes != null ? `${tr.halt_minutes}m` : "—"}</td>
                        {hasAnyPlatform && <td>{tr.platform_number || "—"}</td>}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="t3-pagination">
                <span>
                  Showing {rangeStart}–{rangeEnd} of {totalItems} scheduled{" "}
                  {boardType === "arrivals" ? "arrivals" : "departures"}
                </span>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <button
                    type="button"
                    className="t3-btn t3-btn-sm"
                    disabled={page <= 1}
                    onClick={() => loadBoard(stationCode, boardType, page - 1, boardDate)}
                  >
                    <ChevronLeft size={14} /> Prev
                  </button>
                  <span>
                    Page {page} of {totalPages}
                  </span>
                  <button
                    type="button"
                    className="t3-btn t3-btn-sm"
                    disabled={page >= totalPages}
                    onClick={() => loadBoard(stationCode, boardType, page + 1, boardDate)}
                  >
                    Next <ChevronRight size={14} />
                  </button>
                </div>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
