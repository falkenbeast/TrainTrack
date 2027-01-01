import {
  Compass,
  Info,
  Map,
  MapPin,
} from "lucide-react";

import { FEATURE_FLAGS } from "../../config/featureFlags";

const NAV_ITEMS = [
  ...(FEATURE_FLAGS.LIVE_MAP_ENABLED
    ? [{ id: "Live Map", label: "Live Map", shortLabel: "Live Map", icon: Map }]
    : []),
  { id: "Station Explorer", label: "Station Explorer", shortLabel: "Stations", icon: MapPin },
  { id: "Travel Tools", label: "Travel Tools", shortLabel: "Tools", icon: Compass },
  { id: "About", label: "About", shortLabel: "About", icon: Info },
];

export default function FloatingNavIsland({
  activePage,
  onSelectPage,
}) {
  return (
    <nav
      className="tt-floating-nav"
      aria-label="Primary navigation"
      data-testid="floating-nav-island"
    >
      {NAV_ITEMS.map((item) => {
        const Icon = item.icon;
        const isActive = activePage === item.id;
        return (
          <button
            key={item.id}
            type="button"
            className={`tt-floating-nav-btn ${isActive ? "active" : ""}`}
            onClick={() => onSelectPage(item.id)}
            title={item.label}
            aria-label={item.label}
            aria-current={isActive ? "page" : undefined}
          >
            <Icon size={15} aria-hidden="true" />
            <span className="tt-floating-nav-label tt-nav-label-full">{item.label}</span>
            <span className="tt-floating-nav-label tt-nav-label-short" aria-hidden="true">
              {item.shortLabel}
            </span>
          </button>
        );
      })}
    </nav>
  );
}
