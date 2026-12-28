import {
  buildJsonLd,
  findSeoRoute,
  getConfiguredSiteUrl,
  SITE_NAME,
} from "./seoConfig";

function upsertMeta(attr, key, content) {
  if (typeof document === "undefined") return;
  let el = document.head.querySelector(`meta[${attr}="${key}"]`);
  if (!el) {
    el = document.createElement("meta");
    el.setAttribute(attr, key);
    document.head.appendChild(el);
  }
  el.setAttribute("content", content);
}

function upsertCanonical(href) {
  if (typeof document === "undefined") return;
  let link = document.head.querySelector('link[rel="canonical"]');
  if (!href) {
    if (link) link.remove();
    return;
  }
  if (!link) {
    link = document.createElement("link");
    link.setAttribute("rel", "canonical");
    document.head.appendChild(link);
  }
  link.setAttribute("href", href);
}

function upsertJsonLd(payload) {
  if (typeof document === "undefined") return;
  const id = "tt-seo-jsonld";
  let script = document.getElementById(id);
  if (!script) {
    script = document.createElement("script");
    script.id = id;
    script.type = "application/ld+json";
    document.head.appendChild(script);
  }
  script.textContent = JSON.stringify(payload);
}

export function applyRouteSeo(pathname) {
  if (typeof document === "undefined") return;
  const routeMeta = findSeoRoute(pathname);
  const siteUrl = getConfiguredSiteUrl();
  const canonicalUrl = siteUrl
    ? `${siteUrl}${routeMeta.path === "/" ? "" : routeMeta.path}`
    : "";

  document.title = routeMeta.title;
  upsertMeta("name", "description", routeMeta.description);
  upsertMeta("name", "robots", routeMeta.indexable ? "index, follow" : "noindex, nofollow");

  upsertMeta("property", "og:type", "website");
  upsertMeta("property", "og:locale", "en_IN");
  upsertMeta("property", "og:site_name", SITE_NAME);
  upsertMeta("property", "og:title", routeMeta.title);
  upsertMeta("property", "og:description", routeMeta.description);
  if (canonicalUrl) upsertMeta("property", "og:url", canonicalUrl);

  upsertMeta("name", "twitter:card", "summary");
  upsertMeta("name", "twitter:title", routeMeta.title);
  upsertMeta("name", "twitter:description", routeMeta.description);

  upsertCanonical(canonicalUrl);
  upsertJsonLd(buildJsonLd(routeMeta, siteUrl));
}
