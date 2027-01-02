/**
 * Centralized SEO route metadata for all active public TrainTrack routes.
 * Production URL MUST be configured via VITE_SITE_URL before launch —
 * never hardcode localhost or invent an unconfirmed domain.
 */

export const SITE_NAME = "TrainTrack";
export const SITE_TAGLINE = "Your Interface to Indian Railways.";
export const SITE_ORG = "Falkenbeast Labs";
export const SITE_DEVELOPER = "FalkenBeast (Ayush)";

export function getConfiguredSiteUrl() {
  const raw =
    (typeof import.meta !== "undefined" && import.meta.env?.VITE_SITE_URL) ||
    (typeof process !== "undefined" && process.env?.VITE_SITE_URL) ||
    "";
  const cleaned = String(raw).trim().replace(/\/+$/, "");
  if (!cleaned) return "";
  if (/localhost|127\.0\.0\.1/i.test(cleaned)) return "";
  return cleaned;
}

function normalizeSeoBase(rawBase) {
  const value = String(rawBase || "/").trim();
  if (!value || value === "/") return "/";
  return `/${value.replace(/^\/+|\/+$/g, "")}/`;
}

export function getCanonicalSiteRoot(siteUrl = "", basePath = "/") {
  const base = String(siteUrl || "").trim().replace(/\/+$/, "");
  if (!base) return "";
  const normBase = normalizeSeoBase(basePath);
  if (normBase === "/") return base;
  const baseNoTrailing = normBase.slice(0, -1); // e.g. "/traintrack"
  if (base.toLowerCase().endsWith(baseNoTrailing.toLowerCase())) {
    return base;
  }
  return `${base}${baseNoTrailing}`;
}

export function buildCanonicalUrl(routePath, siteUrl = "", basePath = "/") {
  const root = getCanonicalSiteRoot(siteUrl, basePath);
  if (!root) return "";
  const normBase = normalizeSeoBase(basePath);
  const cleanRoute = String(routePath || "/").replace(/\/+$/, "") || "/";
  if (cleanRoute === "/") {
    return normBase === "/" ? root : `${root}/`;
  }
  return `${root}${cleanRoute.startsWith("/") ? cleanRoute : `/${cleanRoute}`}`;
}

export const SEO_ROUTES = [
  {
    path: "/",
    title: "TrainTrack — Indian Railways Train Information & Routes | Falkenbeast Labs",
    description:
      "TrainTrack — Your Interface to Indian Railways. Explore Indian train schedules, train routes in India, station connectivity, and journey planning tools by Falkenbeast Labs.",
    heading: "TrainTrack — Your Interface to Indian Railways.",
    breadcrumb: [{ name: "Home", path: "/" }],
    indexable: true,
    changefreq: "weekly",
    priority: "1.0",
  },
  {
    path: "/station-explorer",
    title: "Indian Railways Station Explorer — Stations & Connectivity | TrainTrack",
    description:
      "Explore Indian railway stations by code or name with the TrainTrack station explorer. View states, zones, scheduled boards, and regional connectivity.",
    heading: "Station Explorer",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Station Explorer", path: "/station-explorer" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.9",
  },
  {
    path: "/travel-tools",
    title: "Travel Tools — Indian Railways Schedules, Routes & Planner | TrainTrack",
    description:
      "Practical Indian Railways train information tools: find trains between stations, view Indian train schedules, plan journeys, check PNR status, and explore routes.",
    heading: "Travel Tools",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.9",
  },
  {
    path: "/travel-tools/trains-between-stations",
    title: "Trains Between Stations — Direct Train Search | TrainTrack",
    description:
      "Find direct Indian Railways trains between any two stations with scheduled timings, stops, operating days, and overnight journey handling.",
    heading: "Trains Between Stations",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
      { name: "Trains Between Stations", path: "/travel-tools/trains-between-stations" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.85",
  },
  {
    path: "/travel-tools/train-schedule",
    title: "Train Schedule & Route Timings | TrainTrack",
    description:
      "Check complete Indian train schedules with ordered stopping stations, arrival and departure times, halts, operating days, and route distances.",
    heading: "Train Schedule",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
      { name: "Train Schedule", path: "/travel-tools/train-schedule" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.85",
  },
  {
    path: "/travel-tools/journey-planner",
    title: "Indian Railway Journey Planner — Direct & Multi-Train Routes | TrainTrack",
    description:
      "Plan Indian Railways journeys with direct trains and multi-train connecting options sorted by fewer changes, travel time, and waiting periods.",
    heading: "Journey Planner",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
      { name: "Journey Planner", path: "/travel-tools/journey-planner" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.85",
  },
  {
    path: "/travel-tools/pnr-status",
    title: "PNR Status Check | TrainTrack",
    description:
      "Check Indian Railways 10-digit PNR booking status, coach, and berth details privately without storing or logging full PNR numbers.",
    heading: "PNR Status",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
      { name: "PNR Status", path: "/travel-tools/pnr-status" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.8",
  },
  {
    path: "/travel-tools/station-board",
    title: "Station Arrivals and Departures Board | TrainTrack",
    description:
      "Browse scheduled arrivals and departures at Indian Railways stations with chronological timings, halts, and full paginated timetable listings.",
    heading: "Arrivals and Departures",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
      { name: "Arrivals and Departures", path: "/travel-tools/station-board" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.8",
  },
  {
    path: "/travel-tools/train-comparison",
    title: "Train Comparison — Compare Schedules & Stops | TrainTrack",
    description:
      "Compare two Indian Railways trains side by side on travel time, distance, average scheduled speed, stopping stations, and recorded punctuality.",
    heading: "Train Comparison",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
      { name: "Train Comparison", path: "/travel-tools/train-comparison" },
    ],
    indexable: true,
    changefreq: "monthly",
    priority: "0.75",
  },
  {
    path: "/travel-tools/delay-history",
    title: "Train Delay History — Recorded Observations | TrainTrack",
    description:
      "Inspect genuinely recorded past delay observations for Indian trains with transparent sample sizes and observation dates.",
    heading: "Delay History",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
      { name: "Delay History", path: "/travel-tools/delay-history" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.75",
  },
  {
    path: "/travel-tools/punctuality-stats",
    title: "Train Punctuality Statistics & Coverage | TrainTrack",
    description:
      "Explore recorded on-time rates, average and median delays, delay distributions, and network observation coverage across Indian Railways.",
    heading: "Punctuality Statistics",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
      { name: "Punctuality Statistics", path: "/travel-tools/punctuality-stats" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.75",
  },
  {
    path: "/travel-tools/route-explorer",
    title: "Railway Route Explorer — Stops & Alignments | TrainTrack",
    description:
      "Follow Indian Railways train routes on an interactive map and inspect scheduled stopping stations, timings, halts, and distances.",
    heading: "Route Explorer",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "Travel Tools", path: "/travel-tools" },
      { name: "Route Explorer", path: "/travel-tools/route-explorer" },
    ],
    indexable: true,
    changefreq: "weekly",
    priority: "0.8",
  },
  {
    path: "/about",
    title: "About TrainTrack — Indian Railways Platform by Falkenbeast Labs",
    description:
      "Learn about TrainTrack by Falkenbeast Labs (developer: FalkenBeast (Ayush)): features for travellers and railway enthusiasts, data credits, and our approach to railway information.",
    heading: "About TrainTrack",
    breadcrumb: [
      { name: "Home", path: "/" },
      { name: "About", path: "/about" },
    ],
    indexable: true,
    changefreq: "monthly",
    priority: "0.7",
  },
];

export function findSeoRoute(pathname, basePath = "/") {
  const normBase = normalizeSeoBase(basePath);
  let raw = String(pathname || "/").replace(/\/+$/, "") || "/";
  if (normBase !== "/") {
    const baseNoTrailing = normBase.slice(0, -1).toLowerCase();
    if (raw.toLowerCase() === baseNoTrailing) {
      raw = "/";
    } else if (raw.toLowerCase().startsWith(`${baseNoTrailing}/`)) {
      raw = raw.slice(baseNoTrailing.length) || "/";
    }
  }
  const norm = raw.toLowerCase();
  return SEO_ROUTES.find((r) => r.path === norm) || SEO_ROUTES[0];
}

export function buildOgImageUrl(siteUrl = "", basePath = "/") {
  const root = getCanonicalSiteRoot(siteUrl, basePath);
  if (!root) return "";
  return `${root}/assets/og-image.png`;
}

export function buildLogoUrl(siteUrl = "", basePath = "/") {
  const root = getCanonicalSiteRoot(siteUrl, basePath);
  if (!root) return "";
  return `${root}/assets/traintrack-logo.png`;
}

export function buildJsonLd(routeMeta, siteUrl = "", basePath = "/") {
  const base = getCanonicalSiteRoot(siteUrl, basePath);
  const baseUrl = base ? `${base}/` : undefined;
  const fullUrl = buildCanonicalUrl(routeMeta.path, siteUrl, basePath) || undefined;
  const imageUrl = buildOgImageUrl(siteUrl, basePath) || undefined;
  const logoUrl = buildLogoUrl(siteUrl, basePath) || undefined;

  const org = {
    "@type": "Organization",
    name: SITE_ORG,
    ...(baseUrl ? { url: baseUrl } : {}),
    ...(logoUrl ? { logo: { "@type": "ImageObject", url: logoUrl } } : {}),
  };

  const developer = {
    "@type": "Person",
    name: SITE_DEVELOPER,
  };

  const website = {
    "@type": "WebSite",
    name: SITE_NAME,
    alternateName: `${SITE_NAME} — ${SITE_TAGLINE}`,
    ...(baseUrl ? { url: baseUrl } : {}),
    publisher: { "@type": "Organization", name: SITE_ORG },
  };

  const isAbout = routeMeta.path === "/about";
  const webPage = {
    "@type": isAbout ? "AboutPage" : "WebPage",
    name: routeMeta.title,
    description: routeMeta.description,
    ...(fullUrl ? { url: fullUrl } : {}),
    ...(imageUrl ? { primaryImageOfPage: imageUrl } : {}),
    ...(isAbout
      ? {
          about: { "@type": "Organization", name: SITE_ORG },
          author: developer,
        }
      : {}),
  };

  const breadcrumb = {
    "@type": "BreadcrumbList",
    itemListElement: (routeMeta.breadcrumb || []).map((b, idx) => ({
      "@type": "ListItem",
      position: idx + 1,
      name: b.name,
      ...(base ? { item: buildCanonicalUrl(b.path, siteUrl, basePath) } : {}),
    })),
  };

  const graph = [org, website, webPage, breadcrumb];
  if (routeMeta.path === "/") {
    graph.push({
      "@type": "SoftwareApplication",
      name: SITE_NAME,
      applicationCategory: "TravelApplication",
      operatingSystem: "Web",
      ...(baseUrl ? { url: baseUrl } : {}),
      ...(imageUrl ? { image: imageUrl } : {}),
      description: routeMeta.description,
      creator: { "@type": "Organization", name: SITE_ORG },
      author: developer,
    });
  }

  return {
    "@context": "https://schema.org",
    "@graph": graph,
  };
}
