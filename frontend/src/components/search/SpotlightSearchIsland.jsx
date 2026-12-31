import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  RefreshCw,
  Route as RouteIcon,
  Search,
  TrainFront,
} from "lucide-react";

import AtlasLayerPanel from "../map/AtlasLayerPanel";
import StationAutocompleteInput from "./StationAutocompleteInput";
import TrainAutocompleteInput from "./TrainAutocompleteInput";
import { formatDate } from "../../utils/trainUtils";

export default function SpotlightSearchIsland({
  mode = "train",
  onSearch,
  searchLoading,
  searchError,
  selectedTrain,
  loadingTarget = null,
  onClearTracking,
  onSelectStation,
  routeLoading = false,
  activeRouteBasic = null,
  onClearRoute,
  prefillTrainNumber = "",
  atlasPanelProps = null,
  liveTrains = [],
  lokoMeta = null,
}) {
  const [trainInput, setTrainInput] = useState("");

  useEffect(() => {
    if (prefillTrainNumber) {
      setTrainInput(String(prefillTrainNumber));
    }
  }, [prefillTrainNumber]);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!trainInput.trim() || searchLoading) return;
    onSearch(trainInput, { selectionSource: "MANUAL_SEARCH" });
  };

  const compactTrainNumber =
    selectedTrain?.train_number || loadingTarget?.trainNumber || "";
  const compactTrainName = selectedTrain?.train_name || "";
  const compactJourneyDate =
    selectedTrain?.journey_date || loadingTarget?.journeyDate || "";
  const compactLoading = Boolean(searchLoading || loadingTarget?.loading);

  return (
    <div className="tt-spotlight-wrap">
      {selectedTrain || compactTrainNumber ? (
        <div
          className="tt-spotlight-island tt-spotlight-selected"
          role="region"
          aria-label="Selected train"
        >
          <button
            type="button"
            className="tt-spotlight-back-btn"
            onClick={onClearTracking}
            title="Clear selected train and return to search"
            aria-label="Back to search"
          >
            <ArrowLeft size={16} />
          </button>

          <div className="tt-spotlight-selected-info">
            <TrainFront size={20} className="tt-train-identity-icon" aria-hidden="true" />
            <span className="tt-spotlight-train-title">
              <strong>{compactTrainNumber}</strong>
              {compactTrainName ? ` · ${compactTrainName}` : ""}
            </span>
            {compactLoading ? (
              <RefreshCw
                size={13}
                className="spin tt-accent-text"
                aria-label="Loading train details"
              />
            ) : null}
          </div>
          {compactJourneyDate ? (
            <span
              className="tt-spotlight-date-pill"
              data-testid="spotlight-origin-date"
              title="Selected originating service date"
            >
              {formatDate(compactJourneyDate)}
            </span>
          ) : null}
        </div>
      ) : activeRouteBasic ? (
        <div
          className="tt-spotlight-island tt-spotlight-selected"
          role="region"
          aria-label="Selected route"
        >
          <button
            type="button"
            className="tt-spotlight-back-btn"
            onClick={onClearRoute}
            title="Clear route intelligence and return to search"
            aria-label="Back to search"
          >
            <ArrowLeft size={16} />
          </button>

          <div className="tt-spotlight-selected-info">
            <RouteIcon size={15} className="tt-accent-text" />
            <span className="tt-spotlight-train-title">
              <strong>{activeRouteBasic.train_number}</strong>
              {activeRouteBasic.train_name ? ` · ${activeRouteBasic.train_name}` : ""}
            </span>
          </div>

          <div className="tt-spotlight-date-pill">
            <span>Route</span>
          </div>
        </div>
      ) : (
        <div className="tt-spotlight-row">
          {atlasPanelProps ? <AtlasLayerPanel {...atlasPanelProps} /> : null}
          {mode === "station" ? (
            <div
              className="tt-spotlight-island tt-spotlight-station-bar"
              role="search"
              aria-label="Station search"
            >
              <StationAutocompleteInput
                onSelectStation={(st, opts) => onSelectStation?.(st, opts)}
              />
            </div>
          ) : (
            <form
              className="tt-spotlight-island"
              onSubmit={handleSubmit}
              role="search"
              aria-label="Train search"
            >
              <TrainAutocompleteInput
                value={trainInput}
                onChange={setTrainInput}
                onSelectTrain={(tn) => {
                  setTrainInput(tn);
                  if (!searchLoading) {
                    onSearch(tn, { selectionSource: "MANUAL_SEARCH" });
                  }
                }}
                placeholder="Search train no. or name (e.g. 13009, Rajdhani)"
                ariaLabel="Search train number or name"
                disabled={searchLoading}
                className="tt-spotlight-ac"
                liveTrains={liveTrains}
                lokoMeta={lokoMeta}
              />

              <button
                type="submit"
                className="tt-spotlight-track-btn"
                aria-label={searchLoading ? "Tracking train" : "Track train"}
                disabled={searchLoading || !trainInput.trim()}
              >
                {searchLoading ? (
                  <>
                    <RefreshCw size={14} className="spin" />
                    <span>Tracking</span>
                  </>
                ) : (
                  <>
                    <Search size={14} />
                    <span>Track</span>
                  </>
                )}
              </button>
            </form>
          )}
        </div>
      )}

      {searchError && (
        <div className="tt-spotlight-error" role="alert">
          <AlertCircle size={14} />
          <span>{searchError}</span>
        </div>
      )}
    </div>
  );
}
