import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  BarChart3,
  CalendarClock,
  ChevronRight,
  Clock,
  GitCompareArrows,
  Map as MapIcon,
  Moon,
  Navigation,
  Search,
  Sun,
  Ticket,
  TrainFront,
} from "lucide-react";
import CoachPositionSection from "../components/travel-tools/CoachPositionSection";
import {
  DelayHistoryTool,
  PunctualityStatsTool,
  TrainComparisonTool,
} from "../components/travel-tools/ExploreAnalyseTools";
import {
  TrainsBetweenStationsTool,
  TrainScheduleTool,
} from "../components/travel-tools/FindTrainsTools";
import { JourneyPlannerTool } from "../components/travel-tools/JourneyPlanningTools";
import {
  PnrStatusTool,
  StationBoardTool,
} from "../components/travel-tools/PassengerTools";
import { RouteExplorerTool } from "../components/travel-tools/RouteExplorerTool";
import {
  buildPageUrl,
  parseLocation,
  pushAppUrl,
} from "../utils/appRouter";
import { applyRouteSeo } from "../utils/seoManager";
import "../components/travel-tools/travelTools.css";

const CONTEXT_STORAGE_KEY = "tt_travel_tools_ctx_v2";

const TOOL_GROUPS = [
  {
    id: "find-trains",
    title: "Find Trains",
    tools: [
      {
        id: "trains-between-stations",
        title: "Trains Between Stations",
        description: "Find direct trains between any two stations on your travel date.",
        icon: TrainFront,
        badge: "Timetable",
        variant: "t3-variant-a",
      },
      {
        id: "train-schedule",
        title: "Train Schedule",
        description: "View your train's complete route, station stops and scheduled timings.",
        icon: CalendarClock,
        badge: "Full Route",
        variant: "t3-variant-b",
      },
    ],
  },
  {
    id: "plan-journey",
    title: "Plan a Journey",
    tools: [
      {
        id: "journey-planner",
        title: "Journey Planner",
        description: "Find direct trains and journeys with one or more changes in one unified view.",
        icon: Navigation,
        badge: "Direct & Connecting",
        variant: "t3-variant-c",
      },
    ],
  },
  {
    id: "passenger-services",
    title: "Passenger Services",
    tools: [
      {
        id: "pnr-status",
        title: "PNR Status",
        description: "Check your booking status, coach and berth using your 10-digit PNR.",
        icon: Ticket,
        badge: "Booking",
        variant: "t3-variant-e",
      },
      {
        id: "station-board",
        title: "Arrivals and Departures",
        description: "Browse all scheduled arrivals and departures at any station.",
        icon: Clock,
        badge: "Station Board",
        variant: "t3-variant-f",
      },
    ],
  },
  {
    id: "explore-train",
    title: "Explore Your Train",
    tools: [
      {
        id: "train-comparison",
        title: "Train Comparison",
        description: "Compare two trains side by side on travel time, distance and stops.",
        icon: GitCompareArrows,
        badge: "Compare",
        variant: "t3-variant-a",
      },
      {
        id: "delay-history",
        title: "Delay History",
        description: "Review recorded past delays for a train whenever history is available.",
        icon: BarChart3,
        badge: "Recorded Trips",
        variant: "t3-variant-b",
      },
      {
        id: "punctuality-stats",
        title: "Punctuality Statistics",
        description: "See on-time rates and delay patterns based on recorded journeys.",
        icon: BarChart3,
        badge: "Summary",
        variant: "t3-variant-c",
      },
      {
        id: "route-explorer",
        title: "Route Explorer",
        description: "Follow your train's path and explore its scheduled stopping stations on a map.",
        icon: MapIcon,
        badge: "Route Map",
        variant: "t3-variant-d",
      },
    ],
  },
];

const ALL_TOOLS = TOOL_GROUPS.flatMap((g) =>
  g.tools.map((t) => ({ ...t, groupId: g.id, groupTitle: g.title }))
);

function loadSavedContext() {
  try {
    const raw = sessionStorage.getItem(CONTEXT_STORAGE_KEY);
    if (!raw) return {};
    return JSON.parse(raw) || {};
  } catch {
    return {};
  }
}

function saveContext(ctx) {
  try {
    sessionStorage.setItem(CONTEXT_STORAGE_KEY, JSON.stringify(ctx));
  } catch {
    // Ignore storage issues
  }
}

export default function TravelToolsPage() {
  const initialSaved = useMemo(() => loadSavedContext(), []);
  const initialRoute = useMemo(() => parseLocation(window.location), []);

  const [theme, setTheme] = useState(initialSaved.theme === "light" ? "light" : "dark");
  const [activeToolId, setActiveToolId] = useState(initialRoute.toolId);
  const [toolParams, setToolParams] = useState(() => ({
    train: initialRoute.params.get("train") || "",
    station: initialRoute.params.get("station") || "",
  }));
  const [searchQuery, setSearchQuery] = useState(initialSaved.searchQuery || "");
  const [groupFilter, setGroupFilter] = useState(initialSaved.groupFilter || "all");
  const shellRef = useRef(null);
  const pendingScrollRef = useRef(null);

  // Persist landing context (theme, category filter, search query)
  useEffect(() => {
    saveContext({
      theme,
      searchQuery,
      groupFilter,
      scrollTop: shellRef.current?.scrollTop || 0,
    });
  }, [theme, searchQuery, groupFilter]);

  useEffect(() => {
    applyRouteSeo(window.location.pathname);
  }, [activeToolId]);
  useEffect(() => {
    if (!activeToolId && pendingScrollRef.current != null && shellRef.current) {
      shellRef.current.scrollTop = pendingScrollRef.current;
      pendingScrollRef.current = null;
    }
  }, [activeToolId]);

  // Sync component state with browser Back / Forward (popstate)
  useEffect(() => {
    const onPopState = () => {
      const parsed = parseLocation(window.location);
      if (parsed.page === "Travel Tools") {
        setActiveToolId(parsed.toolId);
        setToolParams({
          train: parsed.params.get("train") || "",
          station: parsed.params.get("station") || "",
        });
        if (!parsed.toolId) {
          const saved = loadSavedContext();
          pendingScrollRef.current = Number(saved.scrollTop || 0);
        }
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const activeTool = useMemo(
    () => ALL_TOOLS.find((t) => t.id === activeToolId) || null,
    [activeToolId]
  );

  const openTool = useCallback(
    (id, params = {}) => {
      if (!activeToolId && shellRef.current) {
        saveContext({
          theme,
          searchQuery,
          groupFilter,
          scrollTop: shellRef.current.scrollTop || 0,
        });
      }
      const nextUrl = buildPageUrl("Travel Tools", { toolId: id, params });
      pushAppUrl(nextUrl, { page: "Travel Tools", toolId: id, params });
      setToolParams({
        train: params.train || "",
        station: params.station || "",
      });
      setActiveToolId(id);
      if (shellRef.current) shellRef.current.scrollTop = 0;
    },
    [activeToolId, theme, searchQuery, groupFilter]
  );

  const goToLanding = useCallback(() => {
    const saved = loadSavedContext();
    pendingScrollRef.current = Number(saved.scrollTop || 0);
    pushAppUrl(buildPageUrl("Travel Tools"), { page: "Travel Tools", toolId: null });
    setActiveToolId(null);
    setToolParams({ train: "", station: "" });
  }, []);

  const handleHistoryBack = useCallback(() => {
    if (window.history.length > 1) {
      window.history.back();
    } else {
      goToLanding();
    }
  }, [goToLanding]);

  const filteredGroups = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return TOOL_GROUPS.filter((g) => groupFilter === "all" || g.id === groupFilter)
      .map((g) => ({
        ...g,
        tools: g.tools.filter(
          (t) =>
            !q ||
            t.title.toLowerCase().includes(q) ||
            t.description.toLowerCase().includes(q) ||
            t.badge.toLowerCase().includes(q)
        ),
      }))
      .filter((g) => g.tools.length > 0);
  }, [searchQuery, groupFilter]);

  const renderAttribution = () => {
    const usesLoko = activeToolId === "pnr-status" || activeToolId === "train-schedule";
    const usesTransitRadar = activeToolId === "punctuality-stats";
    const showBothOnLanding = !activeToolId;
    return (
      <footer className="t3-credits-foot" aria-label="Attribution">
        <span>
          <strong>TrainTrack</strong> · Built by Falkenbeast Labs
          {(showBothOnLanding || usesLoko) && (
            <>
              {" · "}
              <a
                href="https://loko.devh.in"
                target="_blank"
                rel="noopener noreferrer"
                style={{ color: "var(--t3-accent)", textDecoration: "none" }}
              >
                Train data: Loko
              </a>
            </>
          )}
          {(showBothOnLanding || usesTransitRadar) && (
            <>
              {" · "}
              <a
                href="https://transit.bengawalk.com"
                target="_blank"
                rel="noopener noreferrer"
                style={{ color: "var(--t3-accent)", textDecoration: "none" }}
              >
                Source: Transit Radar, Bengawalk
              </a>
            </>
          )}
        </span>
      </footer>
    );
  };

  const renderActiveTool = () => {
    switch (activeToolId) {
      case "trains-between-stations":
        return <TrainsBetweenStationsTool onOpenTool={openTool} />;
      case "train-schedule":
        return (
          <TrainScheduleTool
            initialTrainNumber={toolParams.train}
            onOpenTool={openTool}
            CoachPositionSlot={CoachPositionSection}
          />
        );
      case "journey-planner":
      case "connecting-trains":
        return <JourneyPlannerTool onOpenTool={openTool} />;
      case "pnr-status":
        return <PnrStatusTool />;
      case "station-board":
        return (
          <StationBoardTool
            initialStationCode={toolParams.station}
            onOpenTool={openTool}
          />
        );
      case "train-comparison":
        return <TrainComparisonTool />;
      case "delay-history":
        return <DelayHistoryTool initialTrainNumber={toolParams.train} />;
      case "punctuality-stats":
        return <PunctualityStatsTool />;
      case "route-explorer":
        return <RouteExplorerTool initialTrainNumber={toolParams.train} />;
      default:
        return null;
    }
  };

  return (
    <div
      ref={shellRef}
      className="tt-tools-shell"
      data-theme={theme}
      data-testid="travel-tools-shell"
    >
      <div className="t3-container">
        <header className="t3-topbar">
          <div>
            <nav className="t3-breadcrumb" aria-label="Breadcrumb">
              {activeTool ? (
                <>
                  <button
                    type="button"
                    className="t3-breadcrumb-link"
                    onClick={goToLanding}
                  >
                    Travel Tools
                  </button>
                  <span>/</span>
                  <span>{activeTool.groupTitle}</span>
                  <span>/</span>
                  <span style={{ color: "var(--t3-text)" }}>{activeTool.title}</span>
                </>
              ) : (
                <span style={{ color: "var(--t3-accent)" }}>Travel Tools</span>
              )}
            </nav>
            <h1 className="t3-title">
              {activeTool ? activeTool.title : "Travel Tools"}
            </h1>
            <p className="t3-subtitle">
              {activeTool
                ? activeTool.description
                : "Everything you need to find trains, check schedules, plan your journey and explore routes across Indian Railways."}
            </p>
          </div>

          <div className="t3-topbar-actions">
            {activeTool && (
              <button
                type="button"
                className="t3-btn"
                data-testid="travel-tools-back-btn"
                onClick={handleHistoryBack}
              >
                <ArrowLeft size={14} />
                Back
              </button>
            )}
            <button
              type="button"
              className="t3-btn"
              data-testid="travel-tools-theme-toggle"
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
            >
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
              {theme === "dark" ? "Light" : "Dark"}
            </button>
          </div>
        </header>

        {!activeTool ? (
          <>
            <div className="t3-filter-bar">
              <div className="t3-search-input-wrap">
                <Search size={14} className="t3-search-icon" />
                <input
                  type="text"
                  className="t3-input t3-input-with-icon"
                  placeholder="Search travel tools..."
                  aria-label="Search travel tools"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
              </div>

              <div className="t3-cat-tabs" role="tablist" aria-label="Tool categories">
                <button
                  type="button"
                  role="tab"
                  aria-selected={groupFilter === "all"}
                  className={`t3-btn t3-btn-sm ${groupFilter === "all" ? "t3-btn-active" : ""}`}
                  onClick={() => setGroupFilter("all")}
                >
                  All ({ALL_TOOLS.length})
                </button>
                {TOOL_GROUPS.map((g) => (
                  <button
                    key={g.id}
                    type="button"
                    role="tab"
                    aria-selected={groupFilter === g.id}
                    className={`t3-btn t3-btn-sm ${groupFilter === g.id ? "t3-btn-active" : ""}`}
                    onClick={() => setGroupFilter(g.id)}
                  >
                    {g.title}
                  </button>
                ))}
              </div>
            </div>

            {filteredGroups.map((group) => (
              <section key={group.id} className="t3-group">
                <div className="t3-group-header">
                  <h2 className="t3-group-title">{group.title}</h2>
                  <span className="t3-group-count">
                    {group.tools.length} tool{group.tools.length === 1 ? "" : "s"}
                  </span>
                </div>
                <div className="t3-grid">
                  {group.tools.map((tool) => {
                    const Icon = tool.icon;
                    return (
                      <button
                        key={tool.id}
                        type="button"
                        className={`t3-card t3-card-clickable t3-border-glow ${tool.variant}`}
                        data-testid={`tool-card-${tool.id}`}
                        onClick={() => openTool(tool.id)}
                      >
                        <div className="t3-card-top">
                          <div className="t3-card-icon">
                            <Icon size={17} />
                          </div>
                          <span className="t3-badge t3-badge-neutral">{tool.badge}</span>
                        </div>
                        <h3 className="t3-card-title">{tool.title}</h3>
                        <p className="t3-card-desc">{tool.description}</p>
                        <div className="t3-card-foot">
                          <span>Open</span>
                          <ChevronRight size={14} />
                        </div>
                      </button>
                    );
                  })}
                </div>
              </section>
            ))}

            {filteredGroups.length === 0 && (
              <div className="t3-panel t3-border-glow t3-variant-c">
                <p className="t3-disclaimer" style={{ textAlign: "center" }}>
                  No tools matched &ldquo;{searchQuery}&rdquo;.
                </p>
              </div>
            )}
          </>
        ) : (
          renderActiveTool()
        )}

        {renderAttribution()}
      </div>
    </div>
  );
}
