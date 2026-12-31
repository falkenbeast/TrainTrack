import {
  Compass,
  Database,
  ExternalLink,
  Info,
  ShieldCheck,
  Sparkles,
  User,
  Users,
  Mail,
  Eye,
} from "lucide-react";
import { buildPageUrl } from "../utils/appRouter";
import "./aboutPage.css";

const DATA_SOURCES = [
  {
    name: "Loko",
    usage: "Train schedules, running information, PNR lookups, and coach details where available.",
    license: "Public attribution required",
    url: "https://loko.devh.in",
    accent: "ice",
  },
  {
    name: "Transit Radar, Bengawalk",
    usage: "Operational railway position feeds used for coverage and analytics.",
    license: "ODbL-1.0",
    url: "https://transit.bengawalk.com",
    accent: "cyan",
  },
  {
    name: "OpenStreetMap",
    usage: "Railway network alignments, boundaries, and geographic context.",
    license: "ODbL 1.0",
    url: "https://www.openstreetmap.org/copyright",
    accent: "emerald",
  },
  {
    name: "OpenFreeMap",
    usage: "Vector basemap tiles powering interactive railway maps.",
    license: "OpenFreeMap / OpenStreetMap data",
    url: "https://openfreemap.org/",
    accent: "violet",
  },
  {
    name: "MapLibre GL JS",
    usage: "Open-source interactive map rendering engine.",
    license: "BSD-3-Clause",
    url: "https://maplibre.org/",
    accent: "indigo",
  },
  {
    name: "DataMeet",
    usage: "Open Indian Railways station coordinate dataset.",
    license: "CC-BY-4.0",
    url: "https://github.com/datameet/railways",
    accent: "amber",
  },
  {
    name: "Indian Railways / CRIS / NTES",
    usage: "Public enquiry reference for supplemental arrival and departure records where available.",
    license: "No official affiliation",
    url: "https://enquiry.indianrail.gov.in/",
    accent: "slate",
  },
];

export default function AboutPage({ onSelectPage }) {
  const handleInternalNav = (event, pageName) => {
    if (
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      event.button !== 0
    ) {
      return;
    }
    if (typeof onSelectPage === "function") {
      event.preventDefault();
      onSelectPage(pageName);
    }
  };

  return (
    <div
      className="tt-page-surface tt-about-page tt-about-scroll-root"
      data-testid="about-page"
    >
      <div className="tt-about-container">
        {/* 1. ABOUT TRAINTRACK — Ice Blue */}
        <section className="tt-about-card tt-about-accent-ice tt-about-card-intro">
          <div className="tt-eyebrow">FALKENBEAST LABS • ABOUT TRAINTRACK</div>
          <h1 className="tt-about-headline">About TrainTrack</h1>
          <div className="tt-about-prose">
            <p>
              TrainTrack is an independent Indian Railways exploration and
              travel-information platform designed to make railway information
              easier to discover, understand, and use. Whether you want to look
              up Indian train schedules, inspect complete train routes and
              stopping stations, explore railway stations and regional
              connectivity, or review available train-running information,
              TrainTrack brings practical railway utilities together in one
              calm, focused interface.
            </p>
            <p>
              Travellers can search trains between stations, compare services
              side by side, check PNR status where supported, explore scheduled
              station arrivals and departures, and plan direct or multi-train
              journeys with clear timings and route distances. Built for both
              everyday passengers and railway enthusiasts, TrainTrack presents
              scheduled timetables, provider-reported operational updates, and
              recorded observations honestly—so you always know what each piece
              of information represents.
            </p>
            <p className="tt-about-signoff">
              <strong>TrainTrack — Your Interface to Indian Railways.</strong>
              <span>Built by Falkenbeast Labs.</span>
            </p>
          </div>
        </section>

        {/* 2. WHAT TRAINTRACK OFFERS — Cyan */}
        <section className="tt-about-card tt-about-accent-cyan">
          <div className="tt-about-card-header">
            <Compass size={17} className="tt-about-icon" />
            <h2>What TrainTrack Offers</h2>
          </div>
          <ul className="tt-about-offer-list">
            <li>Find trains using train numbers, names, or station pairs</li>
            <li>Explore complete train routes and verified scheduled stopping stations</li>
            <li>Review scheduled arrivals, departures, halts, and route distances</li>
            <li>Discover railway stations, zones, states, and nearby connectivity</li>
            <li>Plan direct journeys and alternative multi-train itineraries</li>
            <li>Check PNR status where supported by external providers</li>
            <li>Compare two trains side by side on timings, stops, and distance</li>
            <li>Review recorded delay history and punctuality summaries where observations exist</li>
          </ul>
          <p className="tt-about-inline-nav">
            Explore directly:{" "}
            <a
              href={buildPageUrl("Station Explorer")}
              className="tt-about-link"
              onClick={(e) => handleInternalNav(e, "Station Explorer")}
            >
              Station Explorer
            </a>{" "}
            <span aria-hidden="true">·</span>{" "}
            <a
              href={buildPageUrl("Travel Tools")}
              className="tt-about-link"
              onClick={(e) => handleInternalNav(e, "Travel Tools")}
            >
              Travel Tools
            </a>
          </p>
        </section>

        {/* 3. WHY TRAINTRACK — Purple */}
        <section className="tt-about-card tt-about-accent-purple">
          <div className="tt-about-card-header">
            <Sparkles size={17} className="tt-about-icon" />
            <h2>Why TrainTrack</h2>
          </div>
          <ul className="tt-about-offer-list">
            <li>One unified place for train, station, route, and journey information</li>
            <li>Designed to serve both everyday travellers and railway enthusiasts</li>
            <li>Clear separation between scheduled timings and reported operational updates</li>
            <li>Honest handling of missing, partial, or unrecorded railway information</li>
            <li>Clean, distraction-free reading experience across desktop and mobile</li>
          </ul>
        </section>

        {/* 4. BUILT FOR TRAVELLERS & ENTHUSIASTS — Emerald */}
        <section className="tt-about-card tt-about-accent-emerald">
          <div className="tt-about-card-header">
            <Users size={17} className="tt-about-icon" />
            <h2>Built for Travellers and Railway Enthusiasts</h2>
          </div>
          <div className="tt-about-audience-grid">
            <div className="tt-about-audience-card">
              <h3>Railway Enthusiasts</h3>
              <ul>
                <li>Explore stations across the Indian railway network</li>
                <li>Inspect stopping patterns, alignments, and route distances</li>
                <li>Understand station hierarchy and regional connectivity</li>
                <li>View available track and corridor context on maps</li>
              </ul>
            </div>
            <div className="tt-about-audience-card">
              <h3>Passengers and Travellers</h3>
              <ul>
                <li>Find direct and multi-train options between stations</li>
                <li>Check scheduled station arrivals, departures, and halts</li>
                <li>Compare travel times and stop counts across trains</li>
                <li>Review recorded punctuality information where available</li>
              </ul>
            </div>
          </div>
        </section>

        {/* 5. OUR APPROACH — Warm Amber */}
        <section className="tt-about-card tt-about-accent-amber">
          <div className="tt-about-card-header">
            <Eye size={17} className="tt-about-icon" />
            <h2>Our Approach to Information</h2>
          </div>
          <div className="tt-about-prose">
            <p>
              Railway data comes from multiple independent sources, and each
              type of information means something different:
            </p>
            <ul className="tt-about-offer-list">
              <li>
                <strong>Scheduled timetable information</strong> reflects planned
                stopping stations, timings, and operating days — not live delays.
              </li>
              <li>
                <strong>Provider-reported operational information</strong> depends
                on external availability and freshness, and may be delayed or
                incomplete for some services.
              </li>
              <li>
                <strong>Recorded historical observations</strong> represent only
                genuinely captured trips and are not presented as nationwide
                averages across every Indian train.
              </li>
              <li>
                <strong>Estimated or approximate values</strong> (such as route
                distances scaled along ordered stops) are clearly labelled and
                never mixed silently with verified figures.
              </li>
            </ul>
            <p>
              Displayed train positions, when shown, are indicative rather than
              exact GPS locations. Always confirm urgent travel details with
              official station announcements and Indian Railways portals.
            </p>
          </div>
        </section>

        {/* 6. DATA SOURCES AND CREDITS — Blue-Indigo */}
        <section className="tt-about-card tt-about-accent-indigo">
          <div className="tt-about-card-header">
            <Database size={17} className="tt-about-icon" />
            <h2>Data Sources and Credits</h2>
          </div>

          <div className="tt-sources-grid" data-testid="about-sources-grid">
            {DATA_SOURCES.map((src) => (
              <article
                key={src.name}
                className={`tt-source-item tt-source-accent-${src.accent}`}
                data-testid="about-source-card"
              >
                <div className="tt-source-top">
                  <strong className="tt-source-name">{src.name}</strong>
                  <a
                    href={src.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="tt-about-link tt-source-visit"
                    aria-label={`Visit ${src.name} (opens in a new tab)`}
                    data-testid="about-source-visit-link"
                  >
                    <span>Visit</span>
                    <ExternalLink size={12} aria-hidden="true" />
                  </a>
                </div>
                <p className="tt-source-desc">{src.usage}</p>
                <small className="tt-source-license">{src.license}</small>
              </article>
            ))}
          </div>

          <div className="tt-about-disclaimer">
            <ShieldCheck size={15} className="tt-about-icon" />
            <span>
              TrainTrack is an independent project by Falkenbeast Labs and is
              not officially affiliated with or endorsed by Indian Railways or
              CRIS.
            </span>
          </div>
        </section>

        {/* 7. DEVELOPER / FALKENBEAST LABS — Violet */}
        <section
          className="tt-about-card tt-about-accent-violet"
          data-testid="about-developer-section"
        >
          <div className="tt-about-card-header">
            <User size={17} className="tt-about-icon" />
            <h2>Developer &amp; Organisation</h2>
          </div>
          <div className="tt-kv-grid">
            <div className="tt-kv">
              <span>Product</span>
              <strong>TrainTrack</strong>
            </div>
            <div className="tt-kv">
              <span>Tagline</span>
              <strong>Your Interface to Indian Railways.</strong>
            </div>
            <div className="tt-kv">
              <span>Organisation</span>
              <strong>Falkenbeast Labs</strong>
            </div>
            <div className="tt-kv">
              <span>Developer</span>
              <strong>FalkenBeast (Ayush)</strong>
            </div>
            <div className="tt-kv tt-kv-full">
              <span>Contact</span>
              <strong>
                <a
                  href="mailto:arshayush21@gmail.com"
                  className="tt-about-link"
                >
                  <Mail size={13} aria-hidden="true" />
                  <span>arshayush21@gmail.com</span>
                </a>
              </strong>
            </div>
          </div>
          <p className="tt-about-subnote">
            <Info size={13} className="tt-about-icon" aria-hidden="true" />
            <span>
              Built independently to make Indian railway information clearer,
              calmer, and easier to explore.
            </span>
          </p>
        </section>
      </div>
    </div>
  );
}
