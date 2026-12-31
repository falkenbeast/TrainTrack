import assert from "node:assert/strict";
import { describe, test } from "node:test";

import worker, { DEFAULT_UPSTREAM_ORIGIN } from "../worker.js";

const ENV = {
  UPSTREAM_ORIGIN: "https://traintrack-backend-dxnphnp5gq-el.a.run.app",
};

function createMockFetch(handler) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url: String(url), init });
    return handler(String(url), init);
  };
  return { fetchImpl, calls };
}

describe("traintrack-api-proxy Cloudflare Worker", () => {
  test("1. forwards GET requests preserving full path", async () => {
    const { fetchImpl, calls } = createMockFetch(
      () =>
        new Response(JSON.stringify({ success: true, status: "operational" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
    );

    const req = new Request("https://api.falkenbeast.in/api/v1/system/health");
    const res = await worker.fetch(req, ENV, {}, fetchImpl);

    assert.equal(res.status, 200);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, `${DEFAULT_UPSTREAM_ORIGIN}/api/v1/system/health`);
    assert.equal(calls[0].init.method, "GET");
    assert.equal(calls[0].init.body, undefined);
    assert.deepEqual(await res.json(), { success: true, status: "operational" });
  });

  test("2. forwards POST requests with JSON body unchanged", async () => {
    const payload = { train_number: "12301", journey_date: "2026-12-29" };
    let receivedBody = "";
    const { fetchImpl, calls } = createMockFetch(async (_url, init) => {
      receivedBody = await new Response(init.body).text();
      return new Response(JSON.stringify({ success: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const req = new Request("https://api.falkenbeast.in/api/v1/trains/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const res = await worker.fetch(req, ENV, {}, fetchImpl);

    assert.equal(res.status, 200);
    assert.equal(calls[0].init.method, "POST");
    assert.deepEqual(JSON.parse(receivedBody), payload);
    assert.equal(calls[0].init.headers.get("content-type"), "application/json");
  });

  test("3. preserves query parameters verbatim", async () => {
    const { fetchImpl, calls } = createMockFetch(
      () => new Response("{}", { status: 200 })
    );

    const req = new Request(
      "https://api.falkenbeast.in/api/v1/travel-tools/trains-between-stations?from=LKO&to=NDLS&date=2026-12-29&only_running=true"
    );
    await worker.fetch(req, ENV, {}, fetchImpl);

    assert.equal(
      calls[0].url,
      `${DEFAULT_UPSTREAM_ORIGIN}/api/v1/travel-tools/trains-between-stations?from=LKO&to=NDLS&date=2026-12-29&only_running=true`
    );
  });

  test("4. forwards Authorization and X-Admin-Key headers without leaking in logs", async () => {
    const logs = [];
    const origLog = console.log;
    console.log = (msg) => logs.push(String(msg));
    try {
      const { fetchImpl, calls } = createMockFetch(
        () => new Response("{}", { status: 200 })
      );

      const req = new Request("https://api.falkenbeast.in/api/v1/monitoring/overview", {
        headers: {
          Authorization: "Bearer super-secret-token",
          "X-Admin-Key": "super-secret-admin-key",
          Cookie: "session=secret-cookie",
        },
      });
      await worker.fetch(req, ENV, {}, fetchImpl);

      assert.equal(calls[0].init.headers.get("authorization"), "Bearer super-secret-token");
      assert.equal(calls[0].init.headers.get("x-admin-key"), "super-secret-admin-key");
      assert.equal(calls[0].init.headers.get("x-forwarded-host"), "api.falkenbeast.in");
      assert.equal(calls[0].init.headers.get("x-forwarded-proto"), "https");

      const combinedLogs = logs.join("\n");
      assert.ok(!combinedLogs.includes("super-secret-token"));
      assert.ok(!combinedLogs.includes("super-secret-admin-key"));
      assert.ok(!combinedLogs.includes("secret-cookie"));
    } finally {
      console.log = origLog;
    }
  });

  test("5. forwards OPTIONS CORS preflight requests and preserves CORS response headers", async () => {
    const { fetchImpl, calls } = createMockFetch(
      () =>
        new Response(null, {
          status: 200,
          headers: {
            "Access-Control-Allow-Origin": "https://falkenbeast.in",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, Authorization, X-Admin-Key",
          },
        })
    );

    const req = new Request("https://api.falkenbeast.in/api/v1/trains/search", {
      method: "OPTIONS",
      headers: {
        Origin: "https://falkenbeast.in",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
      },
    });
    const res = await worker.fetch(req, ENV, {}, fetchImpl);

    assert.equal(res.status, 200);
    assert.equal(calls[0].init.method, "OPTIONS");
    assert.equal(calls[0].init.headers.get("origin"), "https://falkenbeast.in");
    assert.equal(calls[0].init.headers.get("access-control-request-method"), "POST");
    assert.equal(res.headers.get("access-control-allow-origin"), "https://falkenbeast.in");
    assert.equal(res.headers.get("access-control-allow-methods"), "GET, POST, OPTIONS");
  });

  test("6 & 7. preserves response status codes, custom headers, and response body", async () => {
    const body = JSON.stringify({ success: true, count: 2, items: ["a", "b"] });
    const { fetchImpl } = createMockFetch(
      () =>
        new Response(body, {
          status: 201,
          headers: {
            "Content-Type": "application/json",
            "X-Backend-Trace": "trace-42",
          },
        })
    );

    const req = new Request("https://api.falkenbeast.in/api/v1/test");
    const res = await worker.fetch(req, ENV, {}, fetchImpl);

    assert.equal(res.status, 201);
    assert.equal(res.headers.get("x-backend-trace"), "trace-42");
    assert.equal(await res.text(), body);
  });

  test("8. passes upstream 4xx and 5xx responses through intact", async () => {
    for (const code of [401, 404, 422, 429, 500, 503]) {
      const { fetchImpl } = createMockFetch(
        () =>
          new Response(JSON.stringify({ success: false, code }), {
            status: code,
            headers: { "Content-Type": "application/json" },
          })
      );
      const req = new Request("https://api.falkenbeast.in/api/v1/resource");
      const res = await worker.fetch(req, ENV, {}, fetchImpl);
      assert.equal(res.status, code);
      assert.deepEqual(await res.json(), { success: false, code });
    }
  });

  test("9. returns safe 502 JSON without leaking upstream details on network failure", async () => {
    const { fetchImpl } = createMockFetch(() => {
      throw new TypeError("fetch failed: https://traintrack-backend-dxnphnp5gq-el.a.run.app ECONNRESET");
    });

    const req = new Request("https://api.falkenbeast.in/api/v1/system/health");
    const res = await worker.fetch(req, ENV, {}, fetchImpl);

    assert.equal(res.status, 502);
    assert.equal(res.headers.get("cache-control"), "no-store");
    const text = await res.text();
    assert.ok(!text.includes("a.run.app"));
    assert.ok(!text.includes("ECONNRESET"));
    assert.deepEqual(JSON.parse(text), {
      success: false,
      detail: "Upstream service is temporarily unavailable.",
    });
  });

  test("10. disables edge and browser caching on dynamic/live/auth responses", async () => {
    const dynamicPaths = [
      "/api/v1/system/health",
      "/api/v1/network/live-trains",
      "/api/v1/trains/12301/position",
      "/api/v1/trains/12301/lifecycle",
      "/api/v1/travel-tools/trains/12301/running-status",
    ];
    for (const p of dynamicPaths) {
      const { fetchImpl, calls } = createMockFetch(
        () =>
          new Response("{}", {
            status: 200,
            headers: { "Cache-Control": "public, max-age=3600" },
          })
      );
      const req = new Request(`https://api.falkenbeast.in${p}`);
      const res = await worker.fetch(req, ENV, {}, fetchImpl);
      assert.equal(calls[0].init.cf.cacheTtl, 0, `Expected cacheTtl=0 for ${p}`);
      assert.equal(calls[0].init.cf.cacheEverything, false);
      assert.equal(res.headers.get("cache-control"), "no-store");
      assert.equal(res.headers.get("pragma"), "no-cache");
    }

    // Authenticated request to an otherwise static path must never be cached.
    const { fetchImpl, calls } = createMockFetch(
      () => new Response("{}", { status: 200 })
    );
    const authReq = new Request("https://api.falkenbeast.in/api/v1/trains/categories/map", {
      headers: { Authorization: "Bearer tok" },
    });
    const authRes = await worker.fetch(authReq, ENV, {}, fetchImpl);
    assert.equal(calls[0].init.cf.cacheTtl, 0);
    assert.equal(authRes.headers.get("cache-control"), "no-store");
  });

  test("10b. caches public static GET via Cache API, returns 304 on ETag match, and bypasses cache on auth/cookies", async () => {
    const store = new Map();
    const mockCache = {
      async match(keyReq) {
        const hit = store.get(keyReq.url);
        return hit ? hit.clone() : undefined;
      },
      async put(keyReq, res) {
        store.set(keyReq.url, res.clone());
      },
    };

    const staticCases = [
      ["/api/v1/infrastructure/railway-tracks/bounds?zoom=4.05&compact=true", 86400],
      ["/api/v1/trains/categories/map?compact=true", 86400],
      ["/api/v1/stations/bounds?limit=9000", 86400],
      ["/api/v1/trains/12301/route-geometry", 86400],
      ["/api/v1/network/coverage/summary", 3600],
      ["/api/v1/stations/NDLS/intelligence", 3600],
    ];
    for (const [p, expectedTtl] of staticCases) {
      const { fetchImpl, calls } = createMockFetch(
        () =>
          new Response(JSON.stringify({ ok: true }), {
            status: 200,
            headers: {
              "Content-Type": "application/json",
              "Cache-Control": `public, max-age=3600, s-maxage=${expectedTtl}`,
              ETag: 'W/"abc123"',
            },
          })
      );
      // Hit 1: MISS -> fetches upstream (with implicit fetch cache disabled) and stores in Cache API
      const res1 = await worker.fetch(
        new Request(`https://api.falkenbeast.in${p}`),
        ENV,
        {},
        fetchImpl,
        mockCache
      );
      assert.equal(calls.length, 1, `Expected origin call on MISS for ${p}`);
      assert.equal(calls[0].init.cf.cacheTtl, 0);
      assert.equal(calls[0].init.cf.cacheEverything, false);
      assert.equal(calls[0].init.cf.cacheTtlByStatus["100-599"], -1);
      assert.equal(res1.headers.get("cf-cache-status"), "MISS");
      assert.match(res1.headers.get("cache-control") || "", /public/);
      assert.equal(res1.headers.get("etag"), 'W/"abc123"');
      await res1.text();

      // Hit 2: HIT -> served directly from Cache API without calling upstream
      const res2 = await worker.fetch(
        new Request(`https://api.falkenbeast.in${p}`),
        ENV,
        {},
        fetchImpl,
        mockCache
      );
      assert.equal(calls.length, 1, `Expected Cache API HIT without origin call for ${p}`);
      assert.equal(res2.headers.get("cf-cache-status"), "HIT");
      assert.equal(res2.headers.get("etag"), 'W/"abc123"');

      // Hit 3: Matching If-None-Match -> 304 Not Modified without calling upstream
      const res304 = await worker.fetch(
        new Request(`https://api.falkenbeast.in${p}`, {
          headers: { "If-None-Match": 'W/"abc123"' },
        }),
        ENV,
        {},
        fetchImpl,
        mockCache
      );
      assert.equal(calls.length, 1);
      assert.equal(res304.status, 304);
      assert.equal(res304.headers.get("cf-cache-status"), "HIT");
    }

    // Authenticated requests (Authorization, X-Admin-Key, Cookie) MUST bypass the
    // already-populated public cache entry and hit upstream every single time.
    for (const [headerName, headerValue] of [
      ["Authorization", "Bearer secret-check"],
      ["X-Admin-Key", "admin-check"],
      ["Cookie", "session=abc"],
    ]) {
      const { fetchImpl, calls } = createMockFetch(
        () =>
          new Response(JSON.stringify({ ok: true, auth: true }), {
            status: 200,
            headers: {
              "Content-Type": "application/json",
              "Cache-Control": "public, max-age=3600, s-maxage=86400",
              ETag: 'W/"abc123"',
            },
          })
      );
      const authRes = await worker.fetch(
        new Request("https://api.falkenbeast.in/api/v1/trains/categories/map?compact=true", {
          headers: { [headerName]: headerValue },
        }),
        ENV,
        {},
        fetchImpl,
        mockCache
      );
      assert.equal(calls.length, 1, `${headerName} must bypass Cache API and hit upstream`);
      assert.equal(authRes.headers.get("cf-cache-status"), "BYPASS");
      assert.equal(authRes.headers.get("cache-control"), "no-store");
      assert.equal(authRes.headers.get("pragma"), "no-cache");
      assert.equal(authRes.headers.get("etag"), null);
    }

    // Upstream errors on uncached static paths must never be stored in Cache API.
    const errPath = "/api/v1/stations/TEST/intelligence";
    const { fetchImpl: errFetch, calls: errCalls } = createMockFetch(
      () => new Response("{}", { status: 500 })
    );
    const errRes = await worker.fetch(
      new Request(`https://api.falkenbeast.in${errPath}`),
      ENV,
      {},
      errFetch,
      mockCache
    );
    assert.equal(errRes.status, 500);
    assert.equal(errRes.headers.get("cache-control"), "no-store");
    assert.equal(store.has(`https://api-cache.traintrack.local/v2${errPath}`), false);
    assert.equal(errCalls.length, 1);
  });

  test("10c. prevents CORS cache poisoning across Origin-less, trusted, and untrusted requests", async () => {
    const store = new Map();
    const mockCache = {
      async match(keyReq) {
        const hit = store.get(keyReq.url);
        return hit ? hit.clone() : undefined;
      },
      async put(keyReq, res) {
        store.set(keyReq.url, res.clone());
      },
    };

    const categoriesPath = "/api/v1/trains/categories/map?compact=true";
    // Case 1: Origin-less MISS populates shared /v2/ cache entry (without ACAO).
    const { fetchImpl: f1, calls: c1 } = createMockFetch(
      () =>
        new Response('{"ok":true}', {
          status: 200,
          headers: {
            "Content-Type": "application/json",
            "Cache-Control": "public, max-age=3600, s-maxage=86400",
            ETag: 'W/"cat-v2"',
          },
        })
    );
    const missNoOrigin = await worker.fetch(
      new Request(`https://api.falkenbeast.in${categoriesPath}`),
      ENV,
      {},
      f1,
      mockCache
    );
    assert.equal(c1.length, 1);
    assert.equal(missNoOrigin.headers.get("cf-cache-status"), "MISS");
    assert.equal(missNoOrigin.headers.get("access-control-allow-origin"), null);
    assert.equal(missNoOrigin.headers.get("vary"), "Origin, Accept-Encoding");
    await missNoOrigin.text();

    // Shared cache entry must NEVER store Access-Control-Allow-Origin.
    assert.equal(store.has(`https://api-cache.traintrack.local/v2${categoriesPath}`), true);
    assert.equal(
      store.get(`https://api-cache.traintrack.local/v2${categoriesPath}`).headers.get("access-control-allow-origin"),
      null
    );

    // Case 2: Trusted-Origin HIT after Origin-less MISS -> HIT + exact ACAO + Vary.
    const hitTrusted = await worker.fetch(
      new Request(`https://api.falkenbeast.in${categoriesPath}`, {
        headers: { Origin: "https://falkenbeast.in" },
      }),
      ENV,
      {},
      f1,
      mockCache
    );
    assert.equal(c1.length, 1);
    assert.equal(hitTrusted.headers.get("cf-cache-status"), "HIT");
    assert.equal(hitTrusted.headers.get("access-control-allow-origin"), "https://falkenbeast.in");
    assert.equal(hitTrusted.headers.get("vary"), "Origin, Accept-Encoding");

    // Case 3: Untrusted-Origin HIT after Origin-less MISS -> HIT + NO ACAO.
    const hitEvil = await worker.fetch(
      new Request(`https://api.falkenbeast.in${categoriesPath}`, {
        headers: { Origin: "https://evil.example.com" },
      }),
      ENV,
      {},
      f1,
      mockCache
    );
    assert.equal(c1.length, 1);
    assert.equal(hitEvil.headers.get("cf-cache-status"), "HIT");
    assert.equal(hitEvil.headers.get("access-control-allow-origin"), null);
    assert.equal(hitEvil.headers.get("vary"), "Origin, Accept-Encoding");

    // Case 4: Trusted-Origin MISS -> MISS + ACAO, followed by Trusted-Origin HIT + ACAO,
    // and Untrusted-Origin HIT -> NO ACAO leaked!
    const tracksPath = "/api/v1/infrastructure/railway-tracks/bounds?zoom=4.05&compact=true";
    const { fetchImpl: f2, calls: c2 } = createMockFetch(
      () =>
        new Response('{"ok":true}', {
          status: 200,
          headers: {
            "Content-Type": "application/json",
            "Cache-Control": "public, max-age=3600, s-maxage=86400",
            "Access-Control-Allow-Origin": "https://falkenbeast.in",
            ETag: 'W/"trk-v2"',
          },
        })
    );
    const tMiss = await worker.fetch(
      new Request(`https://api.falkenbeast.in${tracksPath}`, {
        headers: { Origin: "https://falkenbeast.in" },
      }),
      ENV,
      {},
      f2,
      mockCache
    );
    assert.equal(c2.length, 1);
    assert.equal(tMiss.headers.get("cf-cache-status"), "MISS");
    assert.equal(tMiss.headers.get("access-control-allow-origin"), "https://falkenbeast.in");
    assert.equal(tMiss.headers.get("vary"), "Origin, Accept-Encoding");
    await tMiss.text();

    // Confirm cached entry stripped ACAO even when origin returned it on MISS.
    assert.equal(
      store.get(`https://api-cache.traintrack.local/v2${tracksPath}`).headers.get("access-control-allow-origin"),
      null
    );

    const tHitTrusted = await worker.fetch(
      new Request(`https://api.falkenbeast.in${tracksPath}`, {
        headers: { Origin: "https://falkenbeast.in" },
      }),
      ENV,
      {},
      f2,
      mockCache
    );
    assert.equal(c2.length, 1);
    assert.equal(tHitTrusted.headers.get("cf-cache-status"), "HIT");
    assert.equal(tHitTrusted.headers.get("access-control-allow-origin"), "https://falkenbeast.in");

    const tHitEvil = await worker.fetch(
      new Request(`https://api.falkenbeast.in${tracksPath}`, {
        headers: { Origin: "https://evil.example.com" },
      }),
      ENV,
      {},
      f2,
      mockCache
    );
    assert.equal(c2.length, 1);
    assert.equal(tHitEvil.headers.get("cf-cache-status"), "HIT");
    assert.equal(tHitEvil.headers.get("access-control-allow-origin"), null);

    // Case 5: Authenticated request on cached /v2/ entry still bypasses cache completely.
    const authRes = await worker.fetch(
      new Request(`https://api.falkenbeast.in${tracksPath}`, {
        headers: {
          Origin: "https://falkenbeast.in",
          Authorization: "Bearer check-v2",
        },
      }),
      ENV,
      {},
      f2,
      mockCache
    );
    assert.equal(c2.length, 2);
    assert.equal(authRes.headers.get("cf-cache-status"), "BYPASS");
    assert.equal(authRes.headers.get("cache-control"), "no-store");
    assert.equal(authRes.headers.get("etag"), null);
  });

  test("11. enforces fixed upstream origin and prevents open-proxy tricks", async () => {
    const { fetchImpl, calls } = createMockFetch(
      () => new Response("ok", { status: 200 })
    );

    // Attempt protocol-relative path + spoofed Host/X-Forwarded-Host + URL query host
    const req = new Request(
      "https://api.falkenbeast.in//evil.example.com/steal?url=https://evil.example.com",
      {
        headers: {
          "X-Forwarded-Host": "evil.example.com",
        },
      }
    );
    await worker.fetch(req, ENV, {}, fetchImpl);

    const target = new URL(calls[0].url);
    assert.equal(target.origin, DEFAULT_UPSTREAM_ORIGIN);
    assert.equal(calls[0].init.headers.get("host"), new URL(DEFAULT_UPSTREAM_ORIGIN).host);
    assert.equal(calls[0].init.headers.get("x-forwarded-host"), "api.falkenbeast.in");
  });

  test("12. forwards HEAD requests with empty response body", async () => {
    const { fetchImpl, calls } = createMockFetch(
      () =>
        new Response(null, {
          status: 200,
          headers: { "Content-Type": "application/json", "X-Check": "ok" },
        })
    );

    const req = new Request("https://api.falkenbeast.in/api/v1/system/health", {
      method: "HEAD",
    });
    const res = await worker.fetch(req, ENV, {}, fetchImpl);

    assert.equal(res.status, 200);
    assert.equal(calls[0].init.method, "HEAD");
    assert.equal(res.headers.get("x-check"), "ok");
    assert.equal(await res.text(), "");
  });

  test("supports PUT, PATCH, DELETE and rejects unsupported methods with 405", async () => {
    for (const method of ["PUT", "PATCH", "DELETE"]) {
      const { fetchImpl, calls } = createMockFetch(
        () => new Response("{}", { status: 200 })
      );
      const req = new Request("https://api.falkenbeast.in/api/v1/item", { method });
      const res = await worker.fetch(req, ENV, {}, fetchImpl);
      assert.equal(res.status, 200);
      assert.equal(calls[0].init.method, method);
    }

    const { fetchImpl, calls } = createMockFetch(() => new Response("nope", { status: 200 }));
    // Use a request-like object for TRACE since Node's Fetch Request constructor forbids TRACE.
    const traceReq = {
      url: "https://api.falkenbeast.in/api/v1/item",
      method: "TRACE",
      headers: new Headers(),
      body: null,
    };
    const traceRes = await worker.fetch(traceReq, ENV, {}, fetchImpl);
    assert.equal(traceRes.status, 405);
    assert.equal(calls.length, 0);
    assert.ok(traceRes.headers.get("allow")?.includes("GET"));

    const propfindRes = await worker.fetch(
      new Request("https://api.falkenbeast.in/api/v1/item", { method: "PROPFIND" }),
      ENV,
      {},
      fetchImpl
    );
    assert.equal(propfindRes.status, 405);
    assert.equal(calls.length, 0);
  });
});
