// Visitor counter for sqiao.fyi — Cloudflare Worker + D1.
// POST /hit    : record one visit (city-level geo from request.cf)
// GET  /stats  : aggregate totals + per-city counts for the map
// No cookies, no IP storage: only (day, city, country, lat, lon, count) aggregates.

const ALLOW = new Set(["https://sqiao.fyi", "https://www.sqiao.fyi"]);
const LOCAL = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/;

const BOT = /bot|crawl|spider|slurp|bingpreview|facebookexternalhit|embedly|pinterest|w3c_validator|whatsapp|telegrambot|semrush|ahrefs|yandex|baiduspider|petalbot|python-requests|aiohttp|curl\/|wget|headless|phantom|puppeteer|playwright|monitoring|uptime/i;

// Data-center / hosting networks: scanners, headless crawlers and uptime
// checkers live here; real readers almost never do. Trade-off: a reader on a
// VPN/proxy whose exit node sits in one of these networks is dropped too
// (including the site owner's G-Core proxy hop — remove 199524 if that matters).
const DC_ASN = new Set([
  16509, 14618, 8987,   // Amazon AWS
  15169, 396982,        // Google / Google Cloud
  8075,                 // Microsoft Azure
  14061,                // DigitalOcean
  16276,                // OVH
  24940, 213230,        // Hetzner
  63949,                // Linode / Akamai Connected Cloud
  20473,                // Vultr (The Constant Company)
  51167,                // Contabo
  12876,                // Scaleway
  31898,                // Oracle Cloud
  37963, 45102, 24429,  // Alibaba Cloud
  45090, 132203,        // Tencent Cloud
  55990, 136907,        // Huawei Cloud
  36351,                // IBM Cloud (SoftLayer)
  33070,                // Rackspace
  60781, 28753,         // Leaseweb
  36352,                // ColoCrossing
  25820,                // EGIHosting
  40676,                // Psychz
  8100,                 // QuadraNet
  54290,                // Hostwinds
  47583,                // Hostinger
  22612,                // Namecheap
  26496,                // GoDaddy
  9009,                 // M247
  212238,               // Datacamp
  21859,                // Zenlayer
  199524,               // G-Core Labs
  44477,                // PQ Hosting
  40509,                // Fly.io
  15830,                // Equinix
  8560,                 // IONOS
]);

// Fallback for hosting networks missing from the list above. Deliberately does
// NOT match CDNS (Cloudflare, Akamai, Fastly): iCloud Private Relay and WARP
// exit there, and those are real readers.
const DC_ORG = /(amazon|aws|google (cloud|llc)|microsoft|azure|digital ?ocean|\bovh\b|hetzner|linode|vultr|constant company|contabo|scaleway|oracle|\balibaba\b|aliyun|tencent|huawei cloud|ibm cloud|softlayer|rackspace|leaseweb|colocrossing|egihosting|psychz|quadranet|hostwinds|hostinger|namecheap|godaddy|m247|datacamp|zenlayer|g-core|pq hosting|fly\.io|equinix|\bionos\b|hosting|data ?cent(er|re)|datacenter|colocation|\bvps\b|dedicated server)/i;

// Permanent city-level blocks, matched on "city|country" so a same-named city
// elsewhere is unaffected. Use for geos that are hosting/VPN exits only, and for
// the site owner's own network (own visits stay out of the public count).
//   Floris|US      - AWS us-east-1 (Ashburn) hosting enclave
//   Kwai Chung|HK  - the site owner's own network
const CITY_BLOCK = new Set(["Floris|US", "Kwai Chung|HK"]);

export function isCityBlocked(cf) {
  if (!cf) return false;
  return CITY_BLOCK.has(`${cf.city || ""}|${cf.country || ""}`);
}

export function isDatacenter(cf) {
  if (!cf) return false;
  const asn = Number(cf.asn);
  if (Number.isFinite(asn) && DC_ASN.has(asn)) return true;
  return DC_ORG.test(cf.asOrganization || "");
}

function cors(origin) {
  const ok = ALLOW.has(origin) || LOCAL.test(origin);
  return {
    "Access-Control-Allow-Origin": ok ? origin : "https://sqiao.fyi",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "content-type",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
}

function json(obj, extra = {}, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", ...extra },
  });
}

async function hit(request, env, h, url) {
  const ua = request.headers.get("User-Agent") || "";
  const purpose = (request.headers.get("Sec-Purpose") || request.headers.get("Purpose") || "");
  const cf = request.cf || {};
  const verdict = {
    asn: cf.asn ?? null,
    org: cf.asOrganization ?? null,
    city: cf.city || "",
    country: cf.country || "",
    ua_bot: BOT.test(ua),
    prefetch: /prefetch|prerender/i.test(purpose),
    datacenter: isDatacenter(cf),
    city_blocked: isCityBlocked(cf),
  };

  // POST /hit?debug=1 -> report the verdict and write nothing. Lets you see
  // which ASN a network is on without polluting the public counter.
  if (url && url.searchParams.get("debug") === "1") {
    const would = !verdict.ua_bot && !verdict.prefetch && !verdict.datacenter && !verdict.city_blocked;
    return json({ ...verdict, would_count: would }, h);
  }

  if (verdict.ua_bot || verdict.prefetch || verdict.datacenter || verdict.city_blocked) {
    return new Response(null, { status: 204, headers: h });
  }

  const city = verdict.city;
  const country = verdict.country;
  const lat = cf.latitude ? Number(cf.latitude) : null;
  const lon = cf.longitude ? Number(cf.longitude) : null;
  const day = new Date().toISOString().slice(0, 10);

  // A visit without a resolvable city still counts towards the totals.
  const key = city || "Unknown";

  try {
    await env.DB.prepare(
      `INSERT INTO visits (day, city, country, lat, lon, count)
       VALUES (?, ?, ?, ?, ?, 1)
       ON CONFLICT(day, city, country) DO UPDATE SET
         count = count + 1,
         lat = COALESCE(visits.lat, excluded.lat),
         lon = COALESCE(visits.lon, excluded.lon)`
    ).bind(day, key, country, lat, lon).run();
  } catch (e) {
    return new Response(null, { status: 204, headers: h });
  }
  return new Response(null, { status: 204, headers: h });
}

async function stats(env, h) {
  const year = new Date().getUTCFullYear();
  const [totalRow, yearRow, cities] = await Promise.all([
    env.DB.prepare("SELECT COALESCE(SUM(count), 0) AS n FROM visits").first(),
    env.DB.prepare(
      "SELECT COALESCE(SUM(count), 0) AS n FROM visits WHERE day >= ? AND day <= ?"
    ).bind(`${year}-01-01`, `${year}-12-31`).first(),
    env.DB.prepare(
      `SELECT city, country, AVG(lat) AS lat, AVG(lon) AS lon, SUM(count) AS count
         FROM visits
        WHERE lat IS NOT NULL AND lon IS NOT NULL AND city != ''
        GROUP BY city, country
        ORDER BY count DESC
        LIMIT 400`
    ).all(),
  ]);

  return json(
    {
      total: totalRow ? totalRow.n : 0,
      year,
      yearTotal: yearRow ? yearRow.n : 0,
      cities: cities.results || [],
      updated: new Date().toISOString(),
    },
    { "cache-control": "public, max-age=300", ...h }
  );
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin") || "";
    const h = cors(origin);

    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: h });
    if (url.pathname === "/hit" && request.method === "POST") return hit(request, env, h, url);
    if (url.pathname === "/stats") return stats(env, h);
    if (url.pathname === "/") return json({ ok: true, endpoints: ["POST /hit", "GET /stats"] }, h);
    return new Response("not found", { status: 404, headers: h });
  },
};
