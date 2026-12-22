/** Fetch wrapper with configurable API base URL, JWT authentication, and clean error handling. */
import { state } from "./state.js";

export function resolveApiUrl(path) {
  if (/^https?:\/\//i.test(path)) return path;
  const base = (window.__LEADBOT_CONFIG__?.API_BASE_URL || "").replace(/\/+$/, "");
  if (!base) return path;
  return path.startsWith("/") ? `${base}${path}` : `${base}/${path}`;
}

/** Short-lived GET cache + in-flight de-duplication.
 *  Stops the dashboard, campaign list and settings pages from asking the API for
 *  the same data several times in a row. Any write clears it. */
const getCache = new Map();
const inFlight = new Map();

export function invalidateApiCache(prefix = "") {
  if (!prefix) {
    getCache.clear();
    return;
  }
  for (const key of [...getCache.keys()]) {
    if (key.includes(prefix)) getCache.delete(key);
  }
}

export async function api(path, opts = {}) {
  const method = (opts.method || "GET").toUpperCase();
  const headers = Object.assign({}, opts.headers || {});
  if (state.token) {
    headers.Authorization = "Bearer " + state.token;
  }
  const fetchOpts = { ...opts, headers };
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    fetchOpts.body = JSON.stringify(opts.json);
    delete fetchOpts.json;
  }

  let res;
  try {
    res = await fetch(resolveApiUrl(path), fetchOpts);
  } catch {
    throw new Error("Unable to connect to the LeadBot API server.");
  }

  if (res.status === 401) {
    state.onLogout?.();
    throw new Error("Session expired — please sign in again.");
  }

  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : (j.detail || []).map((d) => d.msg).join("; ");
    } catch {}
    throw new Error(msg || `Request failed (${res.status})`);
  }

  // Fresh data after any write: drop cached GET responses.
  if (method !== "GET") invalidateApiCache();

  if (res.status === 204) return null;
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res;
}

/** GET with a small TTL cache. Identical concurrent requests share one fetch. */
export async function apiCached(path, ttlMs = 15000) {
  const key = resolveApiUrl(path);
  const now = Date.now();
  const hit = getCache.get(key);
  if (hit && hit.expires > now) return hit.data;
  if (inFlight.has(key)) return inFlight.get(key);

  const request = api(path)
    .then((data) => {
      getCache.set(key, { expires: Date.now() + ttlMs, data });
      return data;
    })
    .finally(() => inFlight.delete(key));

  inFlight.set(key, request);
  return request;
}
