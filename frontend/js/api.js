/** Fetch wrapper with JWT authentication and clean error handling. */
import { state } from "./state.js";

export async function api(path, opts = {}) {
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
    res = await fetch(path, fetchOpts);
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

  if (res.status === 204) return null;
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res;
}
