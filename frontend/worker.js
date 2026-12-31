/**
 * Cloudflare Worker entry for TrainTrack (`traintrack-frontend`).
 *
 * Serves the Vite subpath build stored in `frontend/dist` under `/traintrack/`.
 * - Never handles paths outside `/traintrack` or `/traintrack/*`.
 * - Redirects bare `/traintrack` -> `/traintrack/` (301) preserving query string.
 * - Strips `/traintrack` before querying `env.ASSETS`.
 * - Serves static assets verbatim with appropriate Cache-Control headers.
 * - Serves prerendered `<route>/index.html` when present, otherwise falls back
 *   to `/index.html` for client-side SPA routes (e.g. `/stations`, `/live-map`).
 * - Never returns HTML for a missing file request (e.g. missing `.js`/`.css`).
 */

const PREFIX = "/traintrack";

// Support long standard extensions such as `.webmanifest` (11 chars).
const STATIC_EXT_RE = /\.[a-z0-9]{1,16}$/i;

// Unhashed branding & manifest assets served from /traintrack/assets/ must NOT
// receive immutable 1-year caching and should always carry explicit MIME types.
const BRANDING_ASSETS = {
  "/assets/favicon.svg": {
    contentType: "image/svg+xml",
    cacheControl: "public, max-age=86400, must-revalidate",
  },
  "/assets/favicon.ico": {
    contentType: "image/x-icon",
    cacheControl: "public, max-age=86400, must-revalidate",
  },
  "/assets/apple-touch-icon.png": {
    contentType: "image/png",
    cacheControl: "public, max-age=86400, must-revalidate",
  },
  "/assets/icon-192.png": {
    contentType: "image/png",
    cacheControl: "public, max-age=86400, must-revalidate",
  },
  "/assets/icon-512.png": {
    contentType: "image/png",
    cacheControl: "public, max-age=86400, must-revalidate",
  },
  "/assets/og-image.png": {
    contentType: "image/png",
    cacheControl: "public, max-age=86400, must-revalidate",
  },
  "/assets/traintrack-logo.png": {
    contentType: "image/png",
    cacheControl: "public, max-age=86400, must-revalidate",
  },
  "/assets/site.webmanifest": {
    contentType: "application/manifest+json; charset=utf-8",
    cacheControl: "public, max-age=3600, must-revalidate",
  },
};

const HTML_SECURITY_HEADERS = {
  "Cache-Control": "public, max-age=0, must-revalidate",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "X-Frame-Options": "SAMEORIGIN",
};

function isAllowedPrefix(pathname) {
  return pathname === PREFIX || pathname.startsWith(`${PREFIX}/`);
}

function stripPrefix(pathname) {
  const rest = pathname.slice(PREFIX.length);
  return rest.startsWith("/") ? rest : `/${rest}`;
}

function withHeaders(response, extraHeaders) {
  const headers = new Headers(response.headers);
  for (const [k, v] of Object.entries(extraHeaders)) {
    headers.set(k, v);
  }
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}

async function fetchAsset(env, origin, assetPath, method) {
  const target = new URL(assetPath, origin);
  const req = new Request(target.toString(), { method });
  return env.ASSETS.fetch(req);
}

function hasFileExtension(assetPath) {
  const lastSegment = assetPath.split("/").pop() || "";
  return STATIC_EXT_RE.test(lastSegment);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const { pathname, search } = url;

    // 1. Strict prefix guard: never handle root portfolio or sibling paths.
    if (!isAllowedPrefix(pathname)) {
      return new Response("Not Found", {
        status: 404,
        headers: { "Content-Type": "text/plain; charset=utf-8" },
      });
    }

    // 2. Only serve GET / HEAD requests for static frontend assets & HTML.
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Method Not Allowed", {
        status: 405,
        headers: { Allow: "GET, HEAD" },
      });
    }

    // 3. Canonical trailing slash redirect for bare `/traintrack`.
    if (pathname === PREFIX) {
      return Response.redirect(`${url.origin}${PREFIX}/${search}`, 301);
    }

    // 4. Reject traversal attempts defensively before asset lookup.
    const stripped = stripPrefix(pathname);
    if (stripped.includes("..")) {
      return new Response("Bad Request", { status: 400 });
    }

    // 5. Direct static file request (e.g. /assets/index-*.js, /sitemap.xml, /robots.txt).
    if (hasFileExtension(stripped)) {
      const assetResp = await fetchAsset(env, url.origin, stripped, request.method);
      if (assetResp.status === 404) {
        return new Response("Not Found", {
          status: 404,
          headers: { "Content-Type": "text/plain; charset=utf-8" },
        });
      }
      if (stripped.startsWith("/assets/")) {
        const brandingMeta = BRANDING_ASSETS[stripped];
        if (brandingMeta) {
          return withHeaders(assetResp, {
            "Content-Type": brandingMeta.contentType,
            "Cache-Control": brandingMeta.cacheControl,
            "X-Content-Type-Options": "nosniff",
          });
        }
        return withHeaders(assetResp, {
          "Cache-Control": "public, max-age=31536000, immutable",
          "X-Content-Type-Options": "nosniff",
        });
      }
      if (stripped === "/sitemap.xml" || stripped === "/robots.txt") {
        return withHeaders(assetResp, {
          "Cache-Control": "public, max-age=3600",
          "X-Content-Type-Options": "nosniff",
        });
      }
      return withHeaders(assetResp, { "X-Content-Type-Options": "nosniff" });
    }

    // 6. Root `/traintrack/` -> `/index.html`.
    const cleanRoute = stripped.replace(/\/+$/, "") || "/";
    if (cleanRoute === "/") {
      const rootHtml = await fetchAsset(env, url.origin, "/index.html", request.method);
      return withHeaders(rootHtml, HTML_SECURITY_HEADERS);
    }

    // 7. Try prerendered SEO HTML (`/<route>/index.html`) first.
    const prerenderedResp = await fetchAsset(
      env,
      url.origin,
      `${cleanRoute}/index.html`,
      request.method
    );
    if (prerenderedResp.ok) {
      return withHeaders(prerenderedResp, HTML_SECURITY_HEADERS);
    }

    // 8. SPA fallback for dynamic/alias routes (e.g. /stations, /live-map, unknown tool routes).
    const spaFallback = await fetchAsset(env, url.origin, "/index.html", request.method);
    return withHeaders(spaFallback, HTML_SECURITY_HEADERS);
  },
};
