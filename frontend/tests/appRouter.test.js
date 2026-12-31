import assert from "node:assert/strict";
import { describe, test } from "node:test";

import {
  buildPageUrl,
  normalizeAppBase,
  parseLocation,
  pushAppUrl,
  stripAppBase,
  withAppBase,
} from "../src/utils/appRouter.js";
import {
  buildCanonicalUrl,
  buildJsonLd,
  findSeoRoute,
  getCanonicalSiteRoot,
} from "../src/utils/seoConfig.js";

const PROD_BASE = "/traintrack/";
const DEV_BASE = "/";

describe("Subpath base normalization", () => {
  test("normalizes slash variants consistently", () => {
    assert.equal(normalizeAppBase(""), "/");
    assert.equal(normalizeAppBase("/"), "/");
    assert.equal(normalizeAppBase("traintrack"), "/traintrack/");
    assert.equal(normalizeAppBase("/traintrack"), "/traintrack/");
    assert.equal(normalizeAppBase("/traintrack/"), "/traintrack/");
  });

  test("strips prefix safely without matching sibling paths", () => {
    assert.equal(stripAppBase("/traintrack", PROD_BASE), "/");
    assert.equal(stripAppBase("/traintrack/", PROD_BASE), "/");
    assert.equal(stripAppBase("/traintrack/about", PROD_BASE), "/about");
    assert.equal(stripAppBase("/traintrack/about/", PROD_BASE), "/about");
    assert.equal(stripAppBase("/traintrack-other/about", PROD_BASE), "/traintrack-other/about");
    assert.equal(stripAppBase("/about", DEV_BASE), "/about");
  });

  test("prefixes internal routes so they never escape to domain root", () => {
    assert.equal(withAppBase("/", PROD_BASE), "/traintrack/");
    assert.equal(withAppBase("/about", PROD_BASE), "/traintrack/about");
    assert.equal(withAppBase("/station-explorer", PROD_BASE), "/traintrack/station-explorer");
    assert.equal(withAppBase("/traintrack/about", PROD_BASE), "/traintrack/about");
    assert.equal(withAppBase("/", DEV_BASE), "/");
    assert.equal(withAppBase("/about", DEV_BASE), "/about");
  });
});

describe("Route parsing under /traintrack/ production prefix", () => {
  test("root and live-map paths", () => {
    assert.equal(parseLocation({ pathname: "/traintrack/", search: "" }, { base: PROD_BASE }).page, "Live Map");
    assert.equal(parseLocation({ pathname: "/traintrack", search: "" }, { base: PROD_BASE }).page, "Live Map");
    assert.equal(parseLocation({ pathname: "/traintrack/live-map", search: "" }, { base: PROD_BASE }).page, "Live Map");
    assert.equal(parseLocation({ pathname: "/traintrack/", search: "?page=live-map" }, { base: PROD_BASE }).page, "Live Map");
  });

  test("about, station-explorer, and stations alias", () => {
    assert.equal(parseLocation({ pathname: "/traintrack/about", search: "" }, { base: PROD_BASE }).page, "About");
    assert.equal(parseLocation({ pathname: "/traintrack/station-explorer", search: "" }, { base: PROD_BASE }).page, "Station Explorer");
    assert.equal(parseLocation({ pathname: "/traintrack/stations", search: "" }, { base: PROD_BASE }).page, "Station Explorer");
  });

  test("travel tools root, valid toolId, and invalid toolId fallback", () => {
    const rootRes = parseLocation({ pathname: "/traintrack/travel-tools", search: "" }, { base: PROD_BASE });
    assert.equal(rootRes.page, "Travel Tools");
    assert.equal(rootRes.toolId, null);

    const validRes = parseLocation(
      { pathname: "/traintrack/travel-tools/journey-planner", search: "?from=LKO&to=NDLS&date=2026-12-29" },
      { base: PROD_BASE }
    );
    assert.equal(validRes.page, "Travel Tools");
    assert.equal(validRes.toolId, "journey-planner");
    assert.equal(validRes.params.get("from"), "LKO");
    assert.equal(validRes.params.get("to"), "NDLS");
    assert.equal(validRes.params.get("date"), "2026-12-29");

    const invalidRes = parseLocation(
      { pathname: "/traintrack/travel-tools/nonexistent-tool", search: "" },
      { base: PROD_BASE }
    );
    assert.equal(invalidRes.page, "Travel Tools");
    assert.equal(invalidRes.toolId, null);
  });
});

describe("URL building and query parameters", () => {
  test("never emits root domain paths under /traintrack/", () => {
    assert.equal(buildPageUrl("Live Map", { base: PROD_BASE }), "/traintrack/");
    assert.equal(buildPageUrl("About", { base: PROD_BASE }), "/traintrack/about");
    assert.equal(buildPageUrl("Station Explorer", { base: PROD_BASE }), "/traintrack/station-explorer");
    assert.equal(buildPageUrl("Travel Tools", { base: PROD_BASE }), "/traintrack/travel-tools");
    assert.equal(
      buildPageUrl("Travel Tools", {
        toolId: "trains-between-stations",
        params: { from: "LKO", to: "NDLS", empty: "", skip: null },
        base: PROD_BASE,
      }),
      "/traintrack/travel-tools/trains-between-stations?from=LKO&to=NDLS"
    );
  });

  test("preserves local dev URLs under /", () => {
    assert.equal(buildPageUrl("Live Map", { base: DEV_BASE }), "/");
    assert.equal(buildPageUrl("About", { base: DEV_BASE }), "/about");
    assert.equal(
      buildPageUrl("Travel Tools", { toolId: "train-schedule", params: { train: "12301" }, base: DEV_BASE }),
      "/travel-tools/train-schedule?train=12301"
    );
    assert.equal(parseLocation({ pathname: "/about", search: "" }, { base: DEV_BASE }).page, "About");
    assert.equal(
      parseLocation({ pathname: "/travel-tools/pnr-status", search: "" }, { base: DEV_BASE }).toolId,
      "pnr-status"
    );
  });
});

describe("Browser History API navigation (pushState / Back / Forward)", () => {
  test("maintains /traintrack/ prefix across push, dedupe, back, and forward", () => {
    const stack = [{ url: "/traintrack/", state: { page: "Live Map" } }];
    let idx = 0;

    const origWindow = globalThis.window;
    const fakeLocation = () => {
      const u = stack[idx].url;
      const q = u.indexOf("?");
      return {
        pathname: q === -1 ? u : u.slice(0, q),
        search: q === -1 ? "" : u.slice(q),
        hash: "",
      };
    };

    globalThis.window = {
      get location() {
        return fakeLocation();
      },
      history: {
        pushState(state, _title, url) {
          stack.splice(idx + 1);
          stack.push({ url, state });
          idx = stack.length - 1;
        },
        back() {
          if (idx > 0) idx -= 1;
        },
        forward() {
          if (idx < stack.length - 1) idx += 1;
        },
      },
    };

    try {
      pushAppUrl("/traintrack/about", { page: "About" }, { base: PROD_BASE });
      assert.equal(globalThis.window.location.pathname, "/traintrack/about");

      // Duplicate URL push should be ignored
      pushAppUrl("/traintrack/about", { page: "About" }, { base: PROD_BASE });
      assert.equal(stack.length, 2);

      // Bare app-relative path still gets safely prefixed
      pushAppUrl("/travel-tools/route-explorer?train=12301", { page: "Travel Tools" }, { base: PROD_BASE });
      assert.equal(globalThis.window.location.pathname, "/traintrack/travel-tools/route-explorer");
      assert.equal(globalThis.window.location.search, "?train=12301");

      // Back -> About
      globalThis.window.history.back();
      assert.equal(parseLocation(globalThis.window.location, { base: PROD_BASE }).page, "About");

      // Back -> Live Map
      globalThis.window.history.back();
      assert.equal(parseLocation(globalThis.window.location, { base: PROD_BASE }).page, "Live Map");

      // Forward -> About
      globalThis.window.history.forward();
      assert.equal(parseLocation(globalThis.window.location, { base: PROD_BASE }).page, "About");
    } finally {
      globalThis.window = origWindow;
    }
  });
});

describe("SEO canonical & JSON-LD under /traintrack/", () => {
  test("never duplicates /traintrack/traintrack regardless of VITE_SITE_URL format", () => {
    assert.equal(getCanonicalSiteRoot("https://falkenbeast.in", PROD_BASE), "https://falkenbeast.in/traintrack");
    assert.equal(getCanonicalSiteRoot("https://falkenbeast.in/traintrack", PROD_BASE), "https://falkenbeast.in/traintrack");
    assert.equal(getCanonicalSiteRoot("https://falkenbeast.in/traintrack/", PROD_BASE), "https://falkenbeast.in/traintrack");

    assert.equal(buildCanonicalUrl("/", "https://falkenbeast.in", PROD_BASE), "https://falkenbeast.in/traintrack/");
    assert.equal(buildCanonicalUrl("/about", "https://falkenbeast.in/traintrack", PROD_BASE), "https://falkenbeast.in/traintrack/about");
  });

  test("resolves route metadata and JSON-LD URLs under prefix", () => {
    const aboutMeta = findSeoRoute("/traintrack/about", PROD_BASE);
    assert.equal(aboutMeta.path, "/about");
    const ld = buildJsonLd(aboutMeta, "https://falkenbeast.in/traintrack", PROD_BASE);
    const breadcrumb = ld["@graph"].find((n) => n["@type"] === "BreadcrumbList");
    assert.equal(breadcrumb.itemListElement[0].item, "https://falkenbeast.in/traintrack/");
    assert.equal(breadcrumb.itemListElement[1].item, "https://falkenbeast.in/traintrack/about");
  });
});
