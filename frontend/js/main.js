/** Application Entry Point — Auth, Theme, Live Status, Modals, Router. */
import { api, apiCached, invalidateApiCache, resolveApiUrl } from "./api.js";
import { closeDrawer } from "./components/drawer.js";
import { initExportModal, openExportModal } from "./components/exportModal.js";
import { closeExtractionModal, initExtractionModal, openExtractionModal } from "./components/extractionModal.js";
import { toast } from "./components/toast.js";
import { route } from "./router.js";
import { can, DEFAULT_TABLE_COLS, mapFieldIdToTableCol, state, storeGet, storeSet } from "./state.js";
import { $, $$, friendlyError } from "./utils.js";
import { initBulkActions, loadLeads } from "./views/leads.js";

function applyTheme(theme) {
  state.theme = theme;
  document.documentElement.setAttribute("data-theme", theme);
  storeSet("lb_theme", theme);
  const icon = $("#theme-toggle-icon");
  if (icon) {
    icon.innerHTML =
      theme === "dark"
        ? `<circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>`
        : `<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>`;
  }
}

async function loadFieldSettings() {
  try {
    const res = await apiCached("/api/settings/fields", 60000);
    state.fieldDefs = res.definitions || [];
    state.fieldConfig = {
      collection_fields: res.collection_fields || [],
      display_fields: res.display_fields || [],
      export_fields: res.export_fields || [],
    };
    const saved = storeGet("lb_display_cols");
    if (Array.isArray(saved) && saved.length) {
      state.activeDisplayCols = saved;
    } else if (state.fieldConfig.display_fields.length) {
      state.activeDisplayCols = [
        ...new Set(["score", ...state.fieldConfig.display_fields.map(mapFieldIdToTableCol), "assigned_to"]),
      ];
    } else {
      state.activeDisplayCols = [...DEFAULT_TABLE_COLS];
    }
  } catch {
    state.activeDisplayCols = [...DEFAULT_TABLE_COLS];
  }
}

async function refreshActiveJobsBadge() {
  if (!state.token || document.hidden) return;
  try {
    // One cheap query instead of the full statistics aggregate.
    const live = await apiCached("/api/analytics/live", 10000);
    const active = live.active_runs || 0;
    const pill = $("#topbar-live-pill");
    const navBadge = $("#nav-active-badge");
    if (pill) {
      pill.classList.toggle("hidden", active === 0);
      $("#topbar-live-text").textContent = `${active} Running`;
    }
    if (navBadge) {
      navBadge.classList.toggle("hidden", active === 0);
      navBadge.textContent = String(active);
    }
  } catch {}
}

export function logout() {
  state.token = null;
  state.me = null;
  invalidateApiCache(); // never show one account's cached data to another
  storeSet("lb_token", null);
  clearInterval(state.pollTimer);
  clearInterval(state.liveBadgeTimer);
  $("#app-view")?.classList.add("hidden");
  $("#login-view")?.classList.remove("hidden");
}

async function boot() {
  invalidateApiCache();
  try {
    state.me = await api("/api/auth/me");
    const [meta, users] = await Promise.all([
      apiCached("/api/meta", 300000),
      apiCached("/api/users", 60000),
    ]);
    state.meta = meta;
    state.users = users;
    await loadFieldSettings();
  } catch {
    logout();
    return;
  }

  $("#login-view")?.classList.add("hidden");
  $("#app-view")?.classList.remove("hidden");

  const collapsed = storeGet("lb_sidebar_collapsed", false) === true;
  state.sidebarCollapsed = collapsed;
  $("#app-view")?.classList.toggle("collapsed", collapsed);

  const name = state.me.full_name || state.me.email.split("@")[0];
  $("#me-name").textContent = name;
  $("#me-avatar").textContent = (name[0] || "U").toUpperCase();
  $("#me-role").textContent = state.me.role === "admin" ? "Administrator" : state.me.role === "sales" ? "Sales" : "Viewer";

  $$(".admin-only").forEach((el) => el.classList.toggle("hidden", state.me.role !== "admin"));
  $$(".sales-only").forEach((el) => el.classList.toggle("hidden", !can("sales")));

  refreshActiveJobsBadge();
  clearInterval(state.liveBadgeTimer);
  state.liveBadgeTimer = setInterval(refreshActiveJobsBadge, 20000);

  route();
}

async function handleLogin(e) {
  e.preventDefault();
  const btn = $("#login-submit");
  const errEl = $("#login-error");
  errEl.textContent = "";
  btn.disabled = true;
  try {
    const fd = new FormData(e.target);
    const res = await fetch(resolveApiUrl("/api/auth/token"), { method: "POST", body: new URLSearchParams(fd) });
    if (!res.ok) {
      let msg = "Incorrect email or password";
      try {
        msg = (await res.json()).detail || msg;
      } catch {}
      throw new Error(msg);
    }
    const data = await res.json();
    state.token = data.access_token;
    storeSet("lb_token", state.token);
    await boot();
    toast("Signed in to Gurkha Labs LeadBot", "ok");
  } catch (err) {
    errEl.textContent = friendlyError(err);
  } finally {
    btn.disabled = false;
  }
}

function initShell() {
  state.onLogout = logout;

  const savedTheme = storeGet("lb_theme") || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  applyTheme(savedTheme);
  $("#theme-toggle-btn")?.addEventListener("click", () => {
    applyTheme(state.theme === "dark" ? "light" : "dark");
  });

  $("#login-form")?.addEventListener("submit", handleLogin);
  $("#logout-btn")?.addEventListener("click", logout);

  $("#sidebar-collapse-btn")?.addEventListener("click", () => {
    const next = !$("#app-view").classList.contains("collapsed");
    $("#app-view").classList.toggle("collapsed", next);
    state.sidebarCollapsed = next;
    storeSet("lb_sidebar_collapsed", next);
  });

  const closeSidebar = () => {
    $("#sidebar")?.classList.remove("open");
    $("#sidebar-backdrop")?.classList.add("hidden");
    $("#mobile-menu-btn")?.setAttribute("aria-expanded", "false");
    document.body.classList.remove("no-scroll");
  };

  $("#mobile-menu-btn")?.addEventListener("click", () => {
    const open = !$("#sidebar")?.classList.contains("open");
    $("#sidebar")?.classList.toggle("open", open);
    $("#sidebar-backdrop")?.classList.toggle("hidden", !open);
    $("#mobile-menu-btn")?.setAttribute("aria-expanded", String(open));
    document.body.classList.toggle("no-scroll", open);
  });
  $("#sidebar-backdrop")?.addEventListener("click", closeSidebar);
  $("#sidebar-close-btn")?.addEventListener("click", closeSidebar);

  $("#drawer-close")?.addEventListener("click", closeDrawer);
  $("#drawer-backdrop")?.addEventListener("click", closeDrawer);

  $("#sidebar-new-ext")?.addEventListener("click", () =>
    openExtractionModal(null, () => {
      location.hash = "#/campaigns";
      route();
    })
  );
  $("#topbar-new-ext")?.addEventListener("click", () =>
    openExtractionModal(null, () => {
      location.hash = "#/campaigns";
      route();
    })
  );
  $("#topbar-export-btn")?.addEventListener("click", () => openExportModal());

  initExtractionModal(() => {
    if (state.activeView === "campaigns") route();
    else if (state.activeView === "leads") loadLeads();
    refreshActiveJobsBadge();
  });
  initExportModal();
  initBulkActions();

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeSidebar();
      closeDrawer();
      closeExtractionModal();
      $("#export-modal")?.classList.add("hidden");
      $("#confirm-modal")?.classList.add("hidden");
      $("#add-lead-modal")?.classList.add("hidden");
      $("#runs-modal")?.classList.add("hidden");
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k" && state.token) {
      e.preventDefault();
      if (state.activeView !== "leads") {
        location.hash = "#/leads";
        setTimeout(() => $("#leads-search-input")?.focus(), 120);
      } else {
        $("#leads-search-input")?.focus();
      }
    }
  });

  window.addEventListener("hashchange", route);

  state.token = storeGet("lb_token");
  if (state.token) boot();
  else logout();
}

initShell();
