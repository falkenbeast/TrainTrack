import { ArrowLeft, Map, Wrench } from "lucide-react";

export default function LiveMapUnavailablePage({ onReturnToTrainSearch }) {
  return (
    <div className="tt-page-surface">
      <div className="tt-status-fallback-card" role="region" aria-label="Live Map Temporarily Unavailable">
        <div className="tt-status-fallback-icon">
          <Map size={24} />
        </div>
        <div className="tt-eyebrow">FALKENBEAST LABS · FEATURE NOTICE</div>
        <h1 className="tt-status-fallback-title">Live Map Temporarily Unavailable</h1>
        <p className="tt-status-fallback-desc">
          The nationwide Live Map view is temporarily disabled while we improve
          fleet coverage and passenger tracking reliability. Single-train tracking,
          Station Explorer, and Route Explorer remain fully operational.
        </p>
        <div className="tt-status-fallback-meta">
          <Wrench size={14} />
          <span>Backend tracking services and map infrastructure remain intact.</span>
        </div>
        <button
          type="button"
          className="tt-primary-action-btn"
          onClick={onReturnToTrainSearch}
        >
          <ArrowLeft size={15} />
          <span>Return to Train Search</span>
        </button>
      </div>
    </div>
  );
}
