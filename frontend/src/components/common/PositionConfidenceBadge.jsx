import { getPositionStatusMeta } from "../../utils/trainUtils";

export default function PositionConfidenceBadge({
  positionStatus,
  confidenceLevel,
  confidenceScore,
}) {
  const meta = getPositionStatusMeta(positionStatus);
  const scorePct =
    typeof confidenceScore === "number"
      ? `${Math.round(confidenceScore * 100)}%`
      : null;

  return (
    <div className="tt-pos-badges">
      <span className={`tt-badge tt-badge-${meta.tone}`}>{meta.label}</span>
      {confidenceLevel && confidenceLevel !== "NONE" && (
        <span className="tt-badge tt-badge-outline">
          {confidenceLevel} {scorePct ? `(${scorePct})` : ""}
        </span>
      )}
    </div>
  );
}
