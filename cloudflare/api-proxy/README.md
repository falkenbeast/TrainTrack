# TrainTrack API Proxy (`traintrack-api-proxy`)

Isolated Cloudflare Worker connecting the custom domain **`https://api.falkenbeast.in`** to the existing Google Cloud Run backend (`https://traintrack-backend-dxnphnp5gq-el.a.run.app`) via **Cloudflare Custom Domains**.

- Does **not** touch `traintrack-frontend`, `portfolio-web`, DNS records for the root domain, Cloud Run, or Neon.
- Cloudflare automatically manages DNS + TLS for `api.falkenbeast.in`.

## Test
```bash
cd cloudflare/api-proxy
node --test tests/worker.test.js
```

## Validate (Dry Run)
```bash
cd cloudflare/api-proxy
npx wrangler deploy --dry-run
```

## Deploy (When Approved)
```bash
cd cloudflare/api-proxy
npx wrangler deploy
```

## Post-Deploy Verification
```bash
curl -fsS https://api.falkenbeast.in/api/v1/system/health
curl -fsS https://api.falkenbeast.in/api/v1/system/health/ready
curl -fsS -o /dev/null -w "%{http_code}\n" https://api.falkenbeast.in/api/v1/trains/categories/map
```
