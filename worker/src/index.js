// Visitor counter for sqiao.fyi — Cloudflare Worker + D1.
// POST /hit    : record one visit (city-level geo from request.cf)
// GET  /stats  : aggregate totals + per-city counts for the map
// No cookies, no IP storage: only (day, city, country, lat, lon, count) aggregates.

const ALLOW = new Set(["https://sqiao.fyi", "https://www.sqiao.fyi"]);
const LOCAL = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/;

const BOT = /bot|crawl|spider|slurp|bingpreview|facebookexternalhit|embedly|pinterest|w3c_validator|whatsapp|telegrambot|semrush|ahrefs|yandex|baiduspider|petalbot|python-requests|aiohttp|curl\/|wget|headless|phantom|puppeteer|playwright|monitoring|uptime/i;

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

async function hit(request, env, h) {
  const ua = request.headers.get("User-Agent") || "";
  const purpose = (request.headers.get("Sec-Purpose") || request.headers.get("Purpose") || "");
  if (BOT.test(ua) || /prefetch|prerender/i.test(purpose)) {
    return new Response(null, { status: 204, headers: h });
  }

  const cf = request.cf || {};
  const city = cf.city || "";
  const country = cf.country || "";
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
    if (url.pathname === "/hit" && request.method === "POST") return hit(request, env, h);
    if (url.pathname === "/stats") return stats(env, h);
    if (url.pathname === "/") return json({ ok: true, endpoints: ["POST /hit", "GET /stats"] }, h);
    return new Response("not found", { status: 404, headers: h });
  },
};
