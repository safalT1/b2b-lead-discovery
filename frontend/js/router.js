/** Client-side hash router & navigation state. */
import { state } from "./state.js";
import { $, $$, friendlyError } from "./utils.js";
import { toast } from "./components/toast.js";
import { updateBulkBar } from "./views/leads.js";
import { viewCampaigns } from "./views/campaigns.js";
import { viewDashboard } from "./views/dashboard.js";
import { viewLeads } from "./views/leads.js";
import { viewSettings } from "./views/settings.js";
import { viewSources } from "./views/sources.js";
import { viewSuppression } from "./views/suppression.js";
import { viewUsers } from "./views/users.js";

const ROUTE_META = {
  dashboard: ["Overview", "Real-time extraction metrics & pipeline health"],
  campaigns: ["Extractions", "Discovery campaigns, crawl progress & schedules"],
  leads: ["Leads Directory", "Qualified B2B companies, contacts & exports"],
  settings: ["Data Fields", "Configure extraction, table & export columns"],
  sources: ["Sources", "Free directories, API integrations & capability matrix"],
  suppression: ["Suppression", "Opt-outs & excluded domains"],
  users: ["Team", "Workspace members & permissions"],
};

const VIEWS = {
  dashboard: viewDashboard,
  campaigns: viewCampaigns,
  leads: viewLeads,
  settings: viewSettings,
  sources: viewSources,
  suppression: viewSuppression,
  users: viewUsers,
};

function progress(on) {
  const bar = $("#route-progress");
  if (!bar) return;
  bar.classList.toggle("active", on);
  if (!on) {
    bar.classList.remove("active");
    bar.classList.add("done");
    setTimeout(() => bar.classList.remove("done"), 260);
  }
}

export function route() {
  clearInterval(state.pollTimer);
  const hash = (location.hash || "#/dashboard").replace(/^#\/?/, "");
  const [page] = hash.split("?");
  const viewKey = VIEWS[page] ? page : "dashboard";

  state.activeView = viewKey;
  state.viewToken += 1; // stale async renders check this and bail out
  $$("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === viewKey));

  const [title, sub] = ROUTE_META[viewKey] || ROUTE_META.dashboard;
  const tEl = $("#topbar-title");
  const sEl = $("#topbar-sub");
  if (tEl) tEl.textContent = title;
  if (sEl) sEl.textContent = sub;

  updateBulkBar();

  // Close mobile sidebar after navigation
  $("#sidebar")?.classList.remove("open");
  $("#sidebar-backdrop")?.classList.add("hidden");

  progress(true);
  const token = state.viewToken;
  VIEWS[viewKey]()
    .catch((err) => {
      console.error("View error:", err);
      toast(friendlyError(err), "error");
    })
    .finally(() => {
      if (token === state.viewToken) progress(false);
    });
}
