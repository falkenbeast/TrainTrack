import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { fileURLToPath } from "node:url";

import worker from "../worker.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DIST_DIR = path.resolve(__dirname, "..", "dist");

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".xml": "application/xml; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon",
  ".png": "image/png",
  ".webmanifest": "application/manifest+json; charset=utf-8",
};

function createDistAssetsEnv() {
  return {
    ASSETS: {
      async fetch(req) {
        const u = new URL(req.url);
        const rel = decodeURIComponent(u.pathname).replace(/^\/+/, "");
        const full = path.join(DIST_DIR, rel);
        // Prevent escape outside dist
        if (!full.startsWith(DIST_DIR) || !fs.existsSync(full) || !fs.statSync(full).isFile()) {
          return new Response("Not Found", { status: 404 });
        }
        const ext = path.extname(full).toLowerCase();
        const body = req.method === "HEAD" ? null : fs.readFileSync(full);
        return new Response(body, {
          status: 200,
          headers: { "Content-Type": MIME_TYPES[ext] || "application/octet-stream" },
        });
      },
    },
  };
}

const env = createDistAssetsEnv();

function req(urlPath, method = "GET") {
  return new Request(`https://falkenbeast.in${urlPath}`, { method });
}

describe("traintrack-frontend Cloudflare Worker", () => {
  test("never handles requests outside /traintrack", async () => {
    for (const bad of ["/", "/about", "/projects", "/traintrack-other", "/traintrack-other/about"]) {
      const res = await worker.fetch(req(bad), env);
      assert.equal(res.status, 404, `Expected 404 for ${bad}`);
    }
  });

  test("redirects bare /traintrack to /traintrack/ preserving query string", async () => {
    const res = await worker.fetch(req("/traintrack?page=live-map"), env);
    assert.equal(res.status, 301);
    assert.equal(res.headers.get("location"), "https://falkenbeast.in/traintrack/?page=live-map");
  });

  test("rejects non-GET/HEAD methods with 405", async () => {
    const res = await worker.fetch(req("/traintrack/", "POST"), env);
    assert.equal(res.status, 405);
  });

  test("serves /traintrack/ root HTML with Live Map assets prefixed", async () => {
    const res = await worker.fetch(req("/traintrack/"), env);
    assert.equal(res.status, 200);
    const html = await res.text();
    assert.match(html, /\/traintrack\/assets\/index-[A-Za-z0-9_-]+\.js/);
    assert.match(html, /<link rel="canonical" href="https:\/\/falkenbeast\.in\/traintrack\/"/);
    assert.equal(res.headers.get("x-content-type-options"), "nosniff");
    assert.equal(res.headers.get("cache-control"), "public, max-age=0, must-revalidate");
  });

  test("serves prerendered HTML for /about, /station-explorer, /travel-tools, and nested tool", async () => {
    const cases = [
      ["/traintrack/about", "About TrainTrack"],
      ["/traintrack/about/", "About TrainTrack"],
      ["/traintrack/station-explorer", "Station Explorer"],
      ["/traintrack/travel-tools", "Travel Tools"],
      ["/traintrack/travel-tools/journey-planner", "Journey Planner"],
      ["/traintrack/travel-tools/pnr-status?pnr=123", "PNR Status"],
    ];
    for (const [route, expectedHeading] of cases) {
      const res = await worker.fetch(req(route), env);
      assert.equal(res.status, 200, `Expected 200 for ${route}`);
      const html = await res.text();
      assert.ok(html.includes(expectedHeading), `Missing heading '${expectedHeading}' in ${route}`);
    }
  });

  test("falls back to SPA index.html for alias and dynamic routes", async () => {
    for (const alias of ["/traintrack/stations", "/traintrack/live-map", "/traintrack/travel-tools/connecting-trains"]) {
      const res = await worker.fetch(req(alias), env);
      assert.equal(res.status, 200, `Expected 200 SPA fallback for ${alias}`);
      const html = await res.text();
      assert.ok(html.includes('<div id="root">'));
    }
  });

  test("resolves hashed static JS/CSS assets with immutable caching", async () => {
    const jsFile = fs.readdirSync(path.join(DIST_DIR, "assets")).find((f) => f.startsWith("index-") && f.endsWith(".js"));
    assert.ok(jsFile, "Expected compiled index-*.js in dist/assets");

    const res = await worker.fetch(req(`/traintrack/assets/${jsFile}`), env);
    assert.equal(res.status, 200);
    assert.match(res.headers.get("cache-control") || "", /immutable/);
    const body = await res.text();
    assert.ok(body.length > 10000);
  });

  test("returns 404 (not index.html) for missing static assets", async () => {
    const res = await worker.fetch(req("/traintrack/assets/does-not-exist-123.js"), env);
    assert.equal(res.status, 404);
  });

  test("serves sitemap.xml and robots.txt under /traintrack/", async () => {
    const sm = await worker.fetch(req("/traintrack/sitemap.xml"), env);
    assert.equal(sm.status, 200);
    assert.ok((await sm.text()).includes("https://falkenbeast.in/traintrack/about"));

    const rb = await worker.fetch(req("/traintrack/robots.txt"), env);
    assert.equal(rb.status, 200);
    assert.ok((await rb.text()).includes("Sitemap: https://falkenbeast.in/traintrack/sitemap.xml"));
  });

  test("blocks path traversal attempts", async () => {
    const res = await worker.fetch(req("/traintrack/../etc/passwd"), env);
    assert.ok(res.status === 400 || res.status === 404);
  });

  test("serves branding icons and webmanifest with correct MIME types and non-immutable cache", async () => {
    const cases = [
      ["/traintrack/assets/favicon.svg", "image/svg+xml"],
      ["/traintrack/assets/favicon.ico", "image/x-icon"],
      ["/traintrack/assets/apple-touch-icon.png", "image/png"],
      ["/traintrack/assets/icon-192.png", "image/png"],
      ["/traintrack/assets/icon-512.png", "image/png"],
      ["/traintrack/assets/site.webmanifest", "application/manifest+json; charset=utf-8"],
    ];

    for (const [assetUrl, expectedMime] of cases) {
      const res = await worker.fetch(req(assetUrl), env);
      assert.equal(res.status, 200, `Expected 200 for ${assetUrl}`);
      assert.equal(res.headers.get("content-type"), expectedMime, `Wrong MIME for ${assetUrl}`);
      assert.equal(res.headers.get("x-content-type-options"), "nosniff");
      const cc = res.headers.get("cache-control") || "";
      assert.ok(!cc.includes("immutable"), `Branding asset ${assetUrl} must not be immutable`);
      assert.match(cc, /must-revalidate/);
      const buf = Buffer.from(await res.arrayBuffer());
      assert.ok(buf.length > 0, `Empty response for ${assetUrl}`);
    }

    const missingIcon = await worker.fetch(req("/traintrack/assets/missing-favicon.png"), env);
    assert.equal(missingIcon.status, 404);
  });

  test("validates built site.webmanifest, favicon dimensions, and SVG integrity", async () => {
    const manifestRes = await worker.fetch(req("/traintrack/assets/site.webmanifest"), env);
    const manifest = await manifestRes.json();
    assert.equal(manifest.name, "TrainTrack");
    assert.equal(manifest.short_name, "TrainTrack");
    assert.equal(manifest.start_url, "/traintrack/");
    assert.equal(manifest.scope, "/traintrack/");
    assert.equal(manifest.display, "standalone");
    assert.ok(Array.isArray(manifest.icons) && manifest.icons.length >= 2);
    for (const icon of manifest.icons) {
      assert.ok(icon.src.startsWith("/traintrack/assets/"), `Icon src must be under /traintrack/assets/: ${icon.src}`);
      assert.ok(icon.purpose !== "any maskable", "Split any and maskable purposes");
    }

    const svgText = await (await worker.fetch(req("/traintrack/assets/favicon.svg"), env)).text();
    assert.match(svgText, /<svg[^>]+viewBox="0 0 256 256"/);
    assert.match(svgText, /<\/svg>\s*$/);

    const icoBuf = Buffer.from(await (await worker.fetch(req("/traintrack/assets/favicon.ico"), env)).arrayBuffer());
    assert.equal(icoBuf.readUInt16LE(0), 0);
    assert.equal(icoBuf.readUInt16LE(2), 1);
    const icoCount = icoBuf.readUInt16LE(4);
    const icoSizes = [];
    for (let i = 0; i < icoCount; i++) {
      const o = 6 + i * 16;
      icoSizes.push(`${icoBuf[o] || 256}x${icoBuf[o + 1] || 256}`);
    }
    assert.ok(icoSizes.includes("16x16"), "favicon.ico must include 16x16");
    assert.ok(icoSizes.includes("32x32"), "favicon.ico must include 32x32");

    const pngChecks = [
      ["/traintrack/assets/apple-touch-icon.png", 180, 180],
      ["/traintrack/assets/icon-192.png", 192, 192],
      ["/traintrack/assets/icon-512.png", 512, 512],
    ];
    for (const [assetUrl, expW, expH] of pngChecks) {
      const buf = Buffer.from(await (await worker.fetch(req(assetUrl), env)).arrayBuffer());
      assert.equal(buf.readUInt32BE(0), 0x89504e47, `${assetUrl} must be a valid PNG`);
      assert.equal(buf.readUInt32BE(16), expW, `${assetUrl} width mismatch`);
      assert.equal(buf.readUInt32BE(20), expH, `${assetUrl} height mismatch`);
    }
  });

  test("all prerendered HTML files declare /traintrack/assets/ favicons and manifest with no root-relative refs", async () => {
    const htmlFiles = [];
    function walk(dir) {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(full);
        else if (entry.name.endsWith(".html")) htmlFiles.push(full);
      }
    }
    walk(DIST_DIR);
    assert.ok(htmlFiles.length >= 13, `Expected >=13 HTML files, got ${htmlFiles.length}`);

    for (const file of htmlFiles) {
      const html = fs.readFileSync(file, "utf-8");
      assert.ok(html.includes('href="/traintrack/assets/favicon.svg"'), `Missing favicon.svg in ${file}`);
      assert.ok(html.includes('href="/traintrack/assets/favicon.ico"'), `Missing favicon.ico in ${file}`);
      assert.ok(html.includes('href="/traintrack/assets/apple-touch-icon.png"'), `Missing apple-touch-icon in ${file}`);
      assert.ok(html.includes('href="/traintrack/assets/site.webmanifest"'), `Missing manifest in ${file}`);
      assert.ok(html.includes('<meta name="theme-color" content="#030818"'), `Missing theme-color in ${file}`);
      assert.ok(!/href="\/(assets\/|favicon|apple-touch-icon|icon-|site\.webmanifest)/.test(html), `Root-relative icon ref in ${file}`);
    }
  });
});
