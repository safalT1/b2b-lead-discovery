/** Shared formatting, DOM, and safety helpers. */

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

export const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[c]));

export const safeUrl = (u) => {
  try {
    const x = new URL(u);
    return ["http:", "https:", "mailto:", "tel:"].includes(x.protocol) ? x.href : "#";
  } catch {
    return "#";
  }
};

export function fmtDate(d) {
  if (!d) return "—";
  try {
    return new Date(d).toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return String(d);
  }
}

export function fmtRelative(d) {
  if (!d) return "—";
  try {
    const diff = Math.floor((Date.now() - new Date(d).getTime()) / 1000);
    if (diff < 60) return "just now";
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    return `${Math.floor(diff / 86400)}d ago`;
  } catch {
    return fmtDate(d);
  }
}

const STATUS_LABELS = {
  new: "New",
  contacted: "Contacted",
  replied: "Replied",
  meeting: "Meeting",
  won: "Won",
  lost: "Lost",
  do_not_contact: "Do Not Contact",
  queued: "Queued",
  discovering: "Discovering",
  processing: "Crawling",
  completed: "Completed",
  failed: "Failed",
  live: "Live",
  redirect: "Redirect",
  parked: "Parked",
  down: "Offline",
  error: "Error",
  blocked: "Blocked",
  unknown: "Unchecked",
  created: "Lead Added",
  status_changed: "Stage Updated",
  assigned: "Owner Assigned",
  note_updated: "Note Updated",
  edited: "Details Edited",
  verified_email: "Verified Email",
  email_unverified: "Email Found",
  phone: "Phone",
  decision_makers: "Team Contacts",
  industry_match: "Industry Match",
  opportunities: "Opportunities",
  contact_form: "Contact Form",
  social: "Social Profile",
  address: "Address",
  name: "Company Name",
  site_live: "Live Site",
  site_unreachable: "Unreachable Site",
};

export function friendlyStatus(s) {
  return STATUS_LABELS[s] || esc(String(s ?? "").replace(/_/g, " "));
}

export const scoreCls = (s) => (s >= 60 ? "hi" : s >= 35 ? "mid" : "lo");
export const scoreLabel = (s) => (s >= 60 ? "High Quality" : s >= 35 ? "Good" : "Basic");
export const siteCls = (s) =>
  ({ live: "ok", redirect: "warn", parked: "bad", down: "bad", error: "bad", blocked: "warn" }[s] || "");

export function friendlyError(err) {
  const raw = String(err?.message || err || "");
  const low = raw.toLowerCase();
  if (low.includes("connecterror") || low.includes("nodename nor servname") || low.includes("network error")) {
    return "Network/DNS connection failed from the backend server. Ensure the server has internet access (run ./run-local.sh outside any offline sandbox).";
  }
  if (low.includes("overpass") || low.includes("servers busy")) {
    return "OpenStreetMap Overpass servers are temporarily busy. Try again or add Wikidata / Geoapify.";
  }
  if (low.includes("already running")) {
    return "This extraction is already running. Wait for it to finish or click Reset.";
  }
  if (low.includes("session expired") || raw.includes("401")) {
    return "Your session expired. Please sign in again.";
  }
  return raw.length > 200 ? raw.slice(0, 200) + "..." : raw;
}

export async function copyText(text, toastFn) {
  try {
    await navigator.clipboard.writeText(text);
    toastFn?.("Copied to clipboard", "ok");
  } catch {
    toastFn?.("Copy failed", "error");
  }
}

export const COUNTRIES = [
  ["NP", "Nepal (NP)"],
  ["US", "United States (US)"],
  ["GB", "United Kingdom (GB)"],
  ["CA", "Canada (CA)"],
  ["AU", "Australia (AU)"],
  ["IN", "India (IN)"],
  ["DE", "Germany (DE)"],
  ["FR", "France (FR)"],
  ["SG", "Singapore (SG)"],
  ["AE", "United Arab Emirates (AE)"],
  ["NL", "Netherlands (NL)"],
  ["IE", "Ireland (IE)"],
  ["NZ", "New Zealand (NZ)"],
  ["JP", "Japan (JP)"],
  ["ES", "Spain (ES)"],
  ["IT", "Italy (IT)"],
  ["BR", "Brazil (BR)"],
  ["MX", "Mexico (MX)"],
  ["ZA", "South Africa (ZA)"],
  ["SE", "Sweden (SE)"],
  ["NO", "Norway (NO)"],
  ["DK", "Denmark (DK)"],
  ["CH", "Switzerland (CH)"],
  ["PH", "Philippines (PH)"],
  ["MY", "Malaysia (MY)"],
  ["TH", "Thailand (TH)"],
  ["BD", "Bangladesh (BD)"],
  ["PK", "Pakistan (PK)"],
];
