# sqiao-visits — visitor counter Worker

Cloudflare Worker + D1 behind the "Visitors by city" block at the bottom of the
homepage. The site itself stays static on GitHub Pages; this Worker is the only
piece with a backend.

- Worker URL: `https://stats.sqiao.fyi` (custom domain; `https://sqiao-visits.sqiao.workers.dev` still works but is DNS-blocked in mainland China)
- D1 database: `sqiao-visits` (`f0471b67-05a6-4735-a36a-d8f1e10bd718`)

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/hit` | Record one visit. Called by `layouts/_partials/extend_footer.html` via `navigator.sendBeacon`. Returns 204. |
| `GET` | `/stats` | Totals + per-city aggregates for the map. `Cache-Control: public, max-age=300`. |

`/stats` response:

```json
{
  "total": 123,
  "year": 2026,
  "yearTotal": 45,
  "cities": [{"city": "Hong Kong", "country": "HK", "lat": 22.32, "lon": 114.17, "count": 88}],
  "updated": "2026-12-09T14:00:00.000Z"
}
```

## What is stored

One row per (day, city, country) in `visits`, with an aggregate `count`.
**No IP addresses, no cookies.** City / lat / lon come from Cloudflare's
`request.cf`, so they are free of any client-side geolocation.

Bot user-agents, `prefetch`/`prerender` requests, and requests from
data-center / hosting ASNs are dropped; the client honours DNT/GPC and counts
at most once per browser-tab session (`sessionStorage`, one beacon per session,
on every page), and skips `navigator.webdriver` (headless browsers).

The hosting blocklist is `DC_ASN` + `DC_ORG` in `src/index.js`: the big clouds
(AWS, GCP, Azure, DigitalOcean, OVH, Hetzner, Linode, Vultr, Alibaba, Tencent,
Huawei, Oracle…), common hosts (ColoCrossing, M247, Datacamp, Zenlayer, G-Core,
…) and a generic organization-name fallback. CDNs (Cloudflare, Akamai, Fastly)
are deliberately NOT blocked — iCloud Private Relay and WARP exit there, and
those are real readers. Trade-off: readers on a VPN/proxy whose exit is a
hosting ASN are not counted either.

On top of that, `CITY_BLOCK` in `src/index.js` drops specific `city|country`
pairs before they reach the counter, for geos that are hosting/VPN exits only
and for the owner's own network:

- `Floris|US` — AWS us-east-1 (Ashburn) hosting enclave
- `Kwai Chung|HK` — the owner's own network

Matched on city **and** country, so a same-named city elsewhere (San José, Costa
Rica, for one) is unaffected. Trade-off: a real reader who geolocates to one of
those cities is not counted, and the block applies to future hits only — rows
already in `visits` have to be deleted separately.

To see what the Worker thinks of your own connection without writing a row:

```bash
curl -s -X POST "https://stats.sqiao.fyi/hit?debug=1" \
  -H "User-Agent: Mozilla/5.0" -H "content-type: text/plain" -d '{"p":"/"}'
# {"asn":9269,"org":"Hong Kong Broadband Network Ltd","ua_bot":false,...,"city_blocked":false,"would_count":true}
```

Unit tests: `cd worker && npm test` (Node 20+, no dependencies).

## Deploying

```bash
cd worker
npx wrangler login          # OAuth in the browser; the token lasts ~1 hour
npx wrangler deploy
```

First-time setup only (already done once):

```bash
npx wrangler d1 create sqiao-visits          # copy database_id into wrangler.toml
npx wrangler d1 execute sqiao-visits --remote --file schema.sql
```

Registering the `workers.dev` subdomain (`sqiao`) is also a one-off —
`PUT /accounts/<id>/workers/subdomain`.

## Inspecting the data

```bash
npx wrangler d1 execute sqiao-visits --remote \
  --command "SELECT day, city, country, count FROM visits ORDER BY day DESC LIMIT 20"

npx wrangler d1 execute sqiao-visits --remote \
  --command "SELECT SUM(count) AS total FROM visits"
```

To wipe the counters and start from zero:
`--command "DELETE FROM visits;"`

## Turning the widget off

Remove `visitsAPI` from the site's `config.yml`. The Worker can stay deployed;
the free tier covers this traffic many times over.

## Known limitation

`*.workers.dev` is DNS-polluted in mainland China, so mainland visitors neither
see the widget nor get counted — the block hides itself when the fetch fails.
Serving it on a custom subdomain of `sqiao.fyi` would require moving the domain's
nameservers to Cloudflare.
