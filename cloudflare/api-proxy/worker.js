/**
 * Cloudflare Worker API Proxy for TrainTrack (`traintrack-api-proxy`).
 *
 * Transparently proxies https://api.falkenbeast.in -> fixed Google Cloud Run origin.
 * - Fixed upstream origin only (cannot be used as an open proxy).
 * - Preserves path, query string, HTTP method, streaming request/response bodies,
 *   relevant headers (including Authorization, X-Admin-Key, Origin, CORS preflight headers),
 *   and upstream status codes without transformation.
 * - Never caches dynamic, live, POST, health, or authenticated API responses.
 * - Selectively allows Cloudflare edge caching ONLY for allowlisted public
 *   static reference GET/HEAD endpoints (200/304 responses without auth/cookies)
 *   to dramatically reduce Google Cloud Run origin egress.
 * - Never logs secrets, Authorization headers, cookies, query values, or request bodies.
 */

export const DEFAULT_UPSTREAM_ORIGIN =
  "https://traintrack-backend-dxnphnp5gq-el.a.run.app";

export const ALLOWED_CORS_ORIGIN = "https://falkenbeast.in";

const CACHE_KEY_PREFIX = "https://api-cache.traintrack.local/v2";

const ALLOWED_METHODS = new Set([
  "GET",
  "POST",
  "PUT",
  "PATCH",
  "DELETE",
  "HEAD",
  "OPTIONS",
]);

// RFC 9110 hop-by-hop headers that must not be forwarded blindly across proxies.
const HOP_BY_HOP_HEADERS = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "trailers",
  "transfer-encoding",
  "upgrade",
]);

const REQUEST_HEADERS_TO_STRIP = new Set([
  ...HOP_BY_HOP_HEADERS,
  "host",
  "x-forwarded-host",
]);

const RESPONSE_HEADERS_TO_STRIP = new Set([...HOP_BY_HOP_HEADERS]);

// Strict allowlist of public, read-only, non-personalized reference endpoints
// safe for Cloudflare edge caching. Never add live, position, lifecycle,
// running-status, health, scheduler, monitoring, or admin paths here.
const STATIC_CACHE_RULES = [
  {
    pattern: /^\/api\/v1\/infrastructure\/(?:railway-tracks|stations|junctions|yards)\/bounds$/,
    edgeTtl: 86400,
    cacheControl: "public, max-age=3600, s-maxage=86400, stale-while-revalidate=86400",
  },
  {
    pattern: /^\/api\/v1\/stations\/bounds$/,
    edgeTtl: 86400,
    cacheControl: "public, max-age=3600, s-maxage=86400, stale-while-revalidate=86400",
  },
  {
    pattern: /^\/api\/v1\/routes\/bounds$/,
    edgeTtl: 86400,
    cacheControl: "public, max-age=3600, s-maxage=86400, stale-while-revalidate=86400",
  },
  {
    pattern: /^\/api\/v1\/trains\/categories\/map$/,
    edgeTtl: 86400,
    cacheControl: "public, max-age=3600, s-maxage=86400, stale-while-revalidate=86400",
  },
  {
    pattern: /^\/api\/v1\/trains\/\d{4,6}\/route-geometry$/,
    edgeTtl: 86400,
    cacheControl: "public, max-age=1800, s-maxage=86400, stale-while-revalidate=86400",
  },
  {
    pattern: /^\/api\/v1\/trains\/catalogue\/\d{4,6}\/route$/,
    edgeTtl: 86400,
    cacheControl: "public, max-age=1800, s-maxage=86400, stale-while-revalidate=86400",
  },
  {
    pattern: /^\/api\/v1\/routes\/train\/\d{4,6}\/intelligence$/,
    edgeTtl: 86400,
    cacheControl: "public, max-age=1800, s-maxage=86400, stale-while-revalidate=86400",
  },
  {
    pattern: /^\/api\/v1\/routes\/\d+\/geometry$/,
    edgeTtl: 86400,
    cacheControl: "public, max-age=1800, s-maxage=86400, stale-while-revalidate=86400",
  },
  {
    pattern: /^\/api\/v1\/(?:infrastructure\/coverage|network\/coverage\/summary|network\/topology\/summary)$/,
    edgeTtl: 3600,
    cacheControl: "public, max-age=300, s-maxage=3600, stale-while-revalidate=3600",
  },
  {
    pattern: /^\/api\/v1\/stations\/[A-Za-z0-9_-]{1,12}\/(?:intelligence|nearby-connectivity)$/,
    edgeTtl: 3600,
    cacheControl: "public, max-age=600, s-maxage=3600, stale-while-revalidate=3600",
  },
];

function hasSensitiveRequestHeaders(headers) {
  return (
    headers.has("authorization") ||
    headers.has("x-admin-key") ||
    headers.has("cookie")
  );
}

function getStaticCachePolicy(method, pathname, headers) {
  if (method !== "GET" && method !== "HEAD") return null;
  if (hasSensitiveRequestHeaders(headers)) {
    return null;
  }
  return STATIC_CACHE_RULES.find((rule) => rule.pattern.test(pathname)) || null;
}

function applyCorsAndVaryForStatic(headers, incomingOrigin) {
  // Never retain or leak a stale/mismatched Access-Control-Allow-Origin from cache or origin.
  headers.delete("access-control-allow-origin");
  if (incomingOrigin === ALLOWED_CORS_ORIGIN) {
    headers.set("Access-Control-Allow-Origin", ALLOWED_CORS_ORIGIN);
  }
  headers.set("Vary", "Origin, Accept-Encoding");
}

function etagMatches(ifNoneMatch, etag) {
  if (!ifNoneMatch || !etag) return false;
  const target = etag.replace(/^W\//i, "").trim();
  for (const part of ifNoneMatch.split(",")) {
    const raw = part.trim();
    if (raw === "*") return true;
    if (raw.replace(/^W\//i, "").trim() === target) return true;
  }
  return false;
}

function resolveUpstreamOrigin(env) {
  const raw = String(env?.UPSTREAM_ORIGIN || DEFAULT_UPSTREAM_ORIGIN).trim();
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    return new URL(DEFAULT_UPSTREAM_ORIGIN);
  }
  // Enforce HTTPS and reject embedded credentials or arbitrary paths.
  if (parsed.protocol !== "https:" || parsed.username || parsed.password) {
    return new URL(DEFAULT_UPSTREAM_ORIGIN);
  }
  return new URL(parsed.origin);
}

function buildSafeUpstreamUrl(incomingUrl, upstreamOrigin) {
  // Collapse leading repeated slashes so paths like "//evil.com/x" can never
  // alter the upstream URL authority.
  const safePath = incomingUrl.pathname.startsWith("/")
    ? incomingUrl.pathname.replace(/^\/+/, "/")
    : `/${incomingUrl.pathname}`;
  const target = new URL(safePath, upstreamOrigin);
  target.search = incomingUrl.search;

  // Hard open-proxy invariant: resolved origin must match the fixed upstream origin.
  if (target.origin !== upstreamOrigin.origin) {
    throw new Error("Upstream origin invariant violated");
  }
  return target;
}

function buildForwardRequestHeaders(incomingHeaders, incomingUrl, upstreamOrigin) {
  const headers = new Headers();
  for (const [name, value] of incomingHeaders.entries()) {
    const lower = name.toLowerCase();
    if (REQUEST_HEADERS_TO_STRIP.has(lower)) continue;
    headers.append(name, value);
  }

  // Forward the original hostname and protocol without exposing credentials.
  headers.set("Host", upstreamOrigin.host);
  headers.set("X-Forwarded-Host", incomingUrl.host);
  headers.set("X-Forwarded-Proto", "https");
  return headers;
}

function buildForwardResponseHeaders(upstreamHeaders, status, cachePolicy) {
  const headers = new Headers();
  for (const [name, value] of upstreamHeaders.entries()) {
    const lower = name.toLowerCase();
    if (RESPONSE_HEADERS_TO_STRIP.has(lower)) continue;
    headers.append(name, value);
  }

  headers.set("X-Content-Type-Options", "nosniff");

  // Only allow caching for allowlisted public static GET responses returning 200/304.
  const canCache = cachePolicy && (status === 200 || status === 304);
  if (canCache) {
    if (!headers.has("cache-control")) {
      headers.set("Cache-Control", cachePolicy.cacheControl);
    }
    headers.delete("pragma");
    return headers;
  }

  // Explicitly prevent caching of dynamic, live, private, or error API responses.
  headers.set("Cache-Control", "no-store");
  headers.set("Pragma", "no-cache");
  return headers;
}

function logRequest(fields) {
  // Emit structured metadata only — never headers, auth, cookies, query strings, or bodies.
  console.log(JSON.stringify({ event: "api_proxy", ...fields }));
}

export default {
  async fetch(
    request,
    env,
    ctx,
    fetchImpl = globalThis.fetch,
    cacheImpl = typeof caches !== "undefined" ? caches.default : null
  ) {
    const startedAt = Date.now();
    const requestId =
      request.headers.get("cf-ray") ||
      (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : "unknown");

    let incomingUrl;
    try {
      incomingUrl = new URL(request.url);
    } catch {
      return new Response(
        JSON.stringify({ success: false, detail: "Invalid request URL." }),
        {
          status: 400,
          headers: {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
          },
        }
      );
    }

    const method = request.method.toUpperCase();
    if (!ALLOWED_METHODS.has(method)) {
      logRequest({
        request_id: requestId,
        method,
        path: incomingUrl.pathname,
        status: 405,
        duration_ms: Date.now() - startedAt,
      });
      return new Response(
        JSON.stringify({ success: false, detail: "Method not allowed." }),
        {
          status: 405,
          headers: {
            "Content-Type": "application/json; charset=utf-8",
            Allow: Array.from(ALLOWED_METHODS).join(", "),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
          },
        }
      );
    }

    const upstreamOrigin = resolveUpstreamOrigin(env);
    let upstreamUrl;
    try {
      upstreamUrl = buildSafeUpstreamUrl(incomingUrl, upstreamOrigin);
    } catch {
      return new Response(
        JSON.stringify({ success: false, detail: "Invalid request path." }),
        {
          status: 400,
          headers: {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
          },
        }
      );
    }

    const forwardHeaders = buildForwardRequestHeaders(
      request.headers,
      incomingUrl,
      upstreamOrigin
    );
    const hasBody = method !== "GET" && method !== "HEAD" && method !== "OPTIONS";
    const isAuthenticated = hasSensitiveRequestHeaders(request.headers);
    const cachePolicy = getStaticCachePolicy(
      method,
      incomingUrl.pathname,
      request.headers
    );

    // Use explicit Cache API ONLY for unauthenticated allowlisted public static GET/HEAD.
    // Namespace `/v2/` invalidates previously poisoned Origin-less cache entries.
    // Authenticated requests (Authorization, X-Admin-Key, Cookie) completely bypass the
    // Cache API and disable fetch() edge caching so they can never receive cached responses.
    const incomingOrigin = request.headers.get("origin");
    const cacheKey =
      cachePolicy && cacheImpl
        ? new Request(
            `${CACHE_KEY_PREFIX}${incomingUrl.pathname}${incomingUrl.search}`,
            { method: "GET" }
          )
        : null;

    if (cacheKey) {
      try {
        const cachedResp = await cacheImpl.match(cacheKey);
        if (cachedResp) {
          const cachedEtag = cachedResp.headers.get("etag");
          const outHeaders = buildForwardResponseHeaders(
            cachedResp.headers,
            cachedResp.status,
            cachePolicy
          );
          applyCorsAndVaryForStatic(outHeaders, incomingOrigin);
          outHeaders.set("CF-Cache-Status", "HIT");

          if (etagMatches(request.headers.get("if-none-match"), cachedEtag)) {
            logRequest({
              request_id: requestId,
              method,
              path: incomingUrl.pathname,
              status: 304,
              cache_policy: "STATIC_HIT",
              duration_ms: Date.now() - startedAt,
            });
            return new Response(null, {
              status: 304,
              headers: outHeaders,
            });
          }

          logRequest({
            request_id: requestId,
            method,
            path: incomingUrl.pathname,
            status: cachedResp.status,
            cache_policy: "STATIC_HIT",
            duration_ms: Date.now() - startedAt,
          });
          return new Response(method === "HEAD" ? null : cachedResp.body, {
            status: cachedResp.status,
            statusText: cachedResp.statusText,
            headers: outHeaders,
          });
        }
      } catch {
        // Fall through to origin on Cache API read error
      }
    }

    // Bypass Cloudflare's implicit fetch() edge cache on all subrequests so public entries
    // can never collide with authenticated requests. Explicit Cache API above owns caching.
    if (isAuthenticated || !cachePolicy) {
      forwardHeaders.set("Cache-Control", "no-cache, no-store");
    }

    const upstreamRequestInit = {
      method,
      headers: forwardHeaders,
      body: hasBody ? request.body : undefined,
      redirect: "manual",
      cf: {
        cacheTtl: 0,
        cacheTtlByStatus: { "100-599": -1 },
        cacheEverything: false,
      },
    };

    try {
      const upstreamResponse = await fetchImpl(
        upstreamUrl.toString(),
        upstreamRequestInit
      );
      const responseHeaders = buildForwardResponseHeaders(
        upstreamResponse.headers,
        upstreamResponse.status,
        cachePolicy
      );

      // Strip ETag on authenticated bypass responses to prevent conditional-cache reuse.
      if (isAuthenticated) {
        responseHeaders.delete("etag");
        responseHeaders.set("CF-Cache-Status", "BYPASS");
      } else if (cachePolicy && (upstreamResponse.status === 200 || upstreamResponse.status === 304)) {
        applyCorsAndVaryForStatic(responseHeaders, incomingOrigin);
        responseHeaders.set("CF-Cache-Status", "MISS");
      } else {
        responseHeaders.set("CF-Cache-Status", "DYNAMIC");
      }

      const canStoreInCache =
        cacheKey &&
        method === "GET" &&
        upstreamResponse.status === 200 &&
        !upstreamResponse.headers.has("set-cookie");

      let clientBody = method === "HEAD" ? null : upstreamResponse.body;
      if (canStoreInCache && upstreamResponse.body && typeof upstreamResponse.body.tee === "function") {
        const [toClient, toCache] = upstreamResponse.body.tee();
        clientBody = toClient;
        const cacheHeaders = new Headers(responseHeaders);
        cacheHeaders.delete("cf-cache-status");
        // Never store Access-Control-Allow-Origin inside the shared cache entry;
        // apply it dynamically per request based on exact incoming Origin match.
        cacheHeaders.delete("access-control-allow-origin");
        cacheHeaders.set("Vary", "Origin, Accept-Encoding");
        cacheHeaders.set(
          "Cache-Control",
          `public, max-age=${cachePolicy.edgeTtl}, s-maxage=${cachePolicy.edgeTtl}`
        );
        const putPromise = cacheImpl
          .put(
            cacheKey,
            new Response(toCache, {
              status: 200,
              headers: cacheHeaders,
            })
          )
          .catch(() => {});
        if (ctx && typeof ctx.waitUntil === "function") {
          ctx.waitUntil(putPromise);
        } else {
          await putPromise;
        }
      }

      logRequest({
        request_id: requestId,
        method,
        path: incomingUrl.pathname,
        status: upstreamResponse.status,
        cache_policy: isAuthenticated
          ? "BYPASS_AUTH"
          : cachePolicy
          ? "STATIC_MISS"
          : "NO_STORE",
        duration_ms: Date.now() - startedAt,
      });

      return new Response(clientBody, {
        status: upstreamResponse.status,
        statusText: upstreamResponse.statusText,
        headers: responseHeaders,
      });
    } catch (err) {
      logRequest({
        request_id: requestId,
        method,
        path: incomingUrl.pathname,
        status: 502,
        error_type: err?.name || "UpstreamFetchError",
        duration_ms: Date.now() - startedAt,
      });

      // Return safe generic 502 without leaking internal Cloud Run hostnames or details.
      return new Response(
        JSON.stringify({
          success: false,
          detail: "Upstream service is temporarily unavailable.",
        }),
        {
          status: 502,
          headers: {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
          },
        }
      );
    }
  },
};
