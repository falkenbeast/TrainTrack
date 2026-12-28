import { TrainFront } from "lucide-react";

/**
 * Shared circular revolving loader with a stationary centered TrainFront icon.
 * Reused across the Train Details initial loading state and the NTES header refresh button.
 */
export default function CircularTrainLoader({
  size = 48,
  iconSize = 20,
  className = "",
  ariaLabel = "Loading",
}) {
  return (
    <span
      className={`tt-circular-train-loader${className ? ` ${className}` : ""}`}
      style={{
        width: `${size}px`,
        height: `${size}px`,
      }}
      role="status"
      aria-label={ariaLabel}
    >
      <span className="tt-circular-train-ring" aria-hidden="true" />
      <TrainFront
        size={iconSize}
        className="tt-circular-train-icon"
        aria-hidden="true"
      />
    </span>
  );
}
