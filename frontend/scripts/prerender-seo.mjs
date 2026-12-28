/**
 * Zero-dependency static SEO post-build script for TrainTrack (Vite SPA).
 *
 * For every active public route in src/utils/seoConfig.js:
 *  - Writes dist/<route>/index.html with unique <title>, <meta>, Open Graph,
 *    Twitter Card, optional canonical (ONLY when VITE_SITE_URL is configured
 *    and NOT localhost), JSON-LD structured data, and semantic <noscript> body.
 *  - Generates dist/sitemap.xml (excluding localhost; placeholder comment if
 *    VITE_SITE_URL is not yet configured).
 *  - Generates dist/robots.txt.
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  buildJsonLd,
  getConfiguredSiteUrl,
  SEO_ROUTES,
  SITE_NAME,
} from "../src/utils/seoConfig.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DIST_DIR = path.resolve(__dirname, "..", "dist");
const BASE_HTML_PATH = path.join(DIST_DIR, "index.html");

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function injectSeo(baseHtml, routeMeta, siteUrl) {
  const canonicalUrl = siteUrl
    ? `${siteUrl}${routeMeta.path === "/" ? "" : routeMeta.path}`
    : "";
  const jsonLd = JSON.stringify(buildJsonLd(routeMeta, siteUrl));

  const tags = [
    `<!-- tt-seo-head-start -->`,
    `<meta name="robots" content="${routeMeta.indexable ? "index, follow" : "noindex, nofollow"}" />`,
    canonicalUrl ? `<link rel="canonical" href="${escapeHtml(canonicalUrl)}" />` : "",
    `<meta property="og:type" content="website" />`,
    `<meta property="og:locale" content="en_IN" />`,
    `<meta property="og:site_name" content="${escapeHtml(SITE_NAME)}" />`,
    `<meta property="og:title" content="${escapeHtml(routeMeta.title)}" />`,
    `<meta property="og:description" content="${escapeHtml(routeMeta.description)}" />`,
    canonicalUrl ? `<meta property="og:url" content="${escapeHtml(canonicalUrl)}" />` : "",
    `<meta name="twitter:card" content="summary" />`,
    `<meta name="twitter:title" content="${escapeHtml(routeMeta.title)}" />`,
    `<meta name="twitter:description" content="${escapeHtml(routeMeta.description)}" />`,
    `<script id="tt-seo-jsonld" type="application/ld+json">${jsonLd}</script>`,
    `<!-- tt-seo-head-end -->`,
  ]
    .filter(Boolean)
    .join("\n    ");

  let html = baseHtml
    .replace(/\s*<!-- tt-seo-head-start -->[\s\S]*?<!-- tt-seo-head-end -->/i, "")
    .replace(/\s*<!-- tt-seo-noscript-start -->[\s\S]*?<!-- tt-seo-noscript-end -->/i, "")
    .replace(/<title>[\s\S]*?<\/title>/i, `<title>${escapeHtml(routeMeta.title)}</title>`)
    .replace(
      /<meta\s+name="description"\s+content="[\s\S]*?"\s*\/?>/i,
      `<meta name="description" content="${escapeHtml(routeMeta.description)}" />`
    )
    .replace("</head>", `    ${tags}\n  </head>`);

  const navLinks = SEO_ROUTES.filter((r) => r.indexable)
    .map((r) => `<li><a href="${escapeHtml(r.path)}">${escapeHtml(r.heading)}</a></li>`)
    .join("");
  const noscriptBlock = `<!-- tt-seo-noscript-start --><noscript><main><h1>${escapeHtml(routeMeta.heading)}</h1><p>${escapeHtml(routeMeta.description)}</p><nav aria-label="TrainTrack pages"><ul>${navLinks}</ul></nav></main></noscript><!-- tt-seo-noscript-end -->`;
  html = html.replace("</body>", `  ${noscriptBlock}\n  </body>`);
  return html;
}

function main() {
  if (!fs.existsSync(BASE_HTML_PATH)) {
    throw new Error("dist/index.html not found. Run vite build first.");
  }
  const baseHtml = fs.readFileSync(BASE_HTML_PATH, "utf-8");
  const siteUrl = getConfiguredSiteUrl();

  for (const route of SEO_ROUTES) {
    const outHtml = injectSeo(baseHtml, route, siteUrl);
    if (route.path === "/") {
      fs.writeFileSync(BASE_HTML_PATH, outHtml, "utf-8");
    } else {
      const targetDir = path.join(DIST_DIR, route.path.replace(/^\/+/, ""));
      fs.mkdirSync(targetDir, { recursive: true });
      fs.writeFileSync(path.join(targetDir, "index.html"), outHtml, "utf-8");
    }
  }

  // Generate sitemap.xml (NEVER emit localhost URLs)
  const sitemapXml = siteUrl
    ? [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        ...SEO_ROUTES.filter((r) => r.indexable).map(
          (r) =>
            `  <url>\n    <loc>${escapeHtml(`${siteUrl}${r.path === "/" ? "" : r.path}`)}</loc>\n    <changefreq>${r.changefreq}</changefreq>\n    <priority>${r.priority}</priority>\n  </url>`
        ),
        "</urlset>",
      ].join("\n")
    : [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<!-- Set VITE_SITE_URL=https://your-production-domain before building to populate canonical sitemap URLs. -->",
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        "</urlset>",
      ].join("\n");

  fs.writeFileSync(path.join(DIST_DIR, "sitemap.xml"), sitemapXml, "utf-8");

  const robotsLines = [
    "User-agent: *",
    "Allow: /",
    "Disallow: /api/",
    ...(siteUrl ? [`Sitemap: ${siteUrl}/sitemap.xml`] : ["# Set VITE_SITE_URL before build to emit Sitemap directive."]),
  ];
  fs.writeFileSync(path.join(DIST_DIR, "robots.txt"), robotsLines.join("\n") + "\n", "utf-8");

  console.log(
    `[prerender-seo] Generated ${SEO_ROUTES.length} static route HTML files, sitemap.xml, and robots.txt (siteUrl=${siteUrl || "UNSET"})`
  );
}

main();
