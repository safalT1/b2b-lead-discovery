/** Leads Directory View — filtering, column picker, bulk actions, CSV import, export. */
import { api } from "../api.js";
import { skeletonRows, spinner } from "../components/loading.js";
import { can, DEFAULT_TABLE_COLS, getFieldDef, state, storeGet, storeSet } from "../state.js";
import { $, $$, esc, fmtDate, friendlyError, friendlyStatus, safeUrl, scoreCls, siteCls } from "../utils.js";
import { openLeadDrawer } from "../components/drawer.js";
import { openExportModal } from "../components/exportModal.js";
import { openExtractionModal } from "../components/extractionModal.js";
import { openAddLeadModal, showConfirm } from "../components/modal.js";
import { toast } from "../components/toast.js";

const ALWAYS_COLS = new Set([
  "score", "name", "website", "primary_email", "primary_phone", "city", "country",
  "industry", "description", "address", "primary_person", "primary_role", "linkedin",
  "facebook", "instagram", "contact_form", "site_status", "sales_status", "source",
  "assigned_to", "tech_stack", "opportunities", "created_at", "email_verified",
]);

function leadParams(extra = {}) {
  const p = new URLSearchParams();
  Object.entries({ ...state.leadQuery, ...extra }).forEach(([k, v]) => {
    if (v !== "" && v !== null && v !== undefined) p.set(k, String(v));
  });
  return p;
}

export async function viewLeads() {
  state.lastLoadedLeads = null;
  const q = state.leadQuery;
  const hasActiveFilters = Boolean(q.q || q.country || q.industry || q.site_status || q.sales_status);
  const activeCamp = q.campaign_id ? state.campaigns.find((c) => c.id === +q.campaign_id) : null;

  $("#main").innerHTML = `
    <div class="page-header">
      <div>
        <h1>Leads Directory</h1>
        <p>Search, qualify, assign, and export extracted B2B company records.</p>
      </div>
      <div class="page-actions">
        ${
          can("sales")
            ? `
          <button class="btn" id="leads-add-btn">+ Add Website</button>
          <label class="btn" style="margin:0;cursor:pointer;">
            Import CSV
            <input type="file" id="leads-import-input" accept=".csv" hidden>
          </label>`
            : ""
        }
        <div class="popover-wrap">
          <button class="btn" id="leads-cols-btn" type="button">
            Columns (<span id="visible-col-count">${state.activeDisplayCols.length}</span>) ▾
          </button>
          <div class="popover-menu hidden" id="leads-cols-menu">
            <div class="popover-head">
              <strong>Table Columns</strong>
              <button type="button" class="btn sm ghost" id="leads-cols-reset">Reset</button>
            </div>
            <div id="leads-cols-items"></div>
          </div>
        </div>
        <button class="btn primary" id="leads-export-btn">Export Leads</button>
        <button class="btn filter-toggle" id="leads-filter-toggle" type="button" aria-expanded="false" aria-controls="leads-filter-form">
          Filters
        </button>
      </div>
    </div>

    <div class="filter-pills">
      <button class="pill-tab ${state.activeQuickFilter === "all" ? "active" : ""}" data-qf="all">All Leads</button>
      <button class="pill-tab ${state.activeQuickFilter === "email" ? "active" : ""}" data-qf="email">With Email</button>
      <button class="pill-tab ${state.activeQuickFilter === "phone" ? "active" : ""}" data-qf="phone">With Phone</button>
      <button class="pill-tab ${state.activeQuickFilter === "score60" ? "active" : ""}" data-qf="score60">Score 60+</button>
      <button class="pill-tab ${state.activeQuickFilter === "new" ? "active" : ""}" data-qf="new">Uncontacted</button>
      <button class="pill-tab ${state.activeQuickFilter === "replied" ? "active" : ""}" data-qf="replied">Replied</button>
      ${
        q.campaign_id || q.site_status || q.min_score || q.source
          ? `<button class="btn sm ghost" id="leads-clear-filters" style="margin-left:auto;">
              ${activeCamp ? `Campaign: ${esc(activeCamp.name)} · ` : ""}Clear Filters ✕
             </button>`
          : ""
      }
    </div>

    <form class="card card-tight filter-bar ${window.innerWidth <= 700 && !hasActiveFilters ? "collapsed" : ""}" id="leads-filter-form">
      <label class="field">
        <span class="field-label">Search</span>
        <input name="q" id="leads-search-input" value="${esc(q.q || "")}" placeholder="Name, domain, city, or email...">
      </label>
      <label class="field">
        <span class="field-label">Country</span>
        <input name="country" maxlength="2" value="${esc(q.country || "")}" placeholder="NP, US">
      </label>
      <label class="field">
        <span class="field-label">Industry</span>
        <select name="industry">
          <option value="">All Industries</option>
          ${(state.meta.industries || []).map((i) => `<option value="${esc(i)}" ${q.industry === i ? "selected" : ""}>${esc(i)}</option>`).join("")}
        </select>
      </label>
      <label class="field">
        <span class="field-label">Site Health</span>
        <select name="site_status">
          <option value="">All Sites</option>
          ${(state.meta.site_statuses || []).map((s) => `<option value="${s}" ${q.site_status === s ? "selected" : ""}>${friendlyStatus(s)}</option>`).join("")}
        </select>
      </label>
      <label class="field">
        <span class="field-label">Stage</span>
        <select name="sales_status">
          <option value="">All Stages</option>
          ${(state.meta.sales_statuses || []).map((s) => `<option value="${s}" ${q.sales_status === s ? "selected" : ""}>${friendlyStatus(s)}</option>`).join("")}
        </select>
      </label>
      <label class="field">
        <span class="field-label">Sort</span>
        <select name="sort">
          <option value="score" ${q.sort === "score" ? "selected" : ""}>Highest Score</option>
          <option value="newest" ${q.sort === "newest" ? "selected" : ""}>Newest Added</option>
          <option value="updated" ${q.sort === "updated" ? "selected" : ""}>Recently Updated</option>
          <option value="name" ${q.sort === "name" ? "selected" : ""}>Company Name</option>
        </select>
      </label>
      <label class="field">
        <span class="field-label">Rows</span>
        <select id="leads-page-size" name="page_size">
          ${[25, 50, 100, 200]
            .map((n) => `<option value="${n}" ${(state.leadQuery.page_size || 50) === n ? "selected" : ""}>${n} / page</option>`)
            .join("")}
        </select>
      </label>
      <button class="btn primary filter-submit" type="submit">Apply</button>
    </form>

    <div class="table-card">
      <div class="table-scroll" id="leads-table-wrap">${skeletonRows(10, 6)}</div>
      <div class="pager" id="leads-pager"></div>
    </div>
  `;

  // Show how many rows per page: fewer rows load faster on slow connections.
  $("#leads-page-size")?.addEventListener("change", (e) => {
    state.leadQuery.page_size = +e.target.value;
    state.leadQuery.page = 1;
    loadLeads();
  });

  $("#leads-filter-form").onsubmit = (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    state.leadQuery = { ...state.leadQuery, ...fd, page: 1 };
    loadLeads();
  };

  $("#leads-filter-toggle")?.addEventListener("click", () => {
    const form = $("#leads-filter-form");
    const collapsed = form.classList.toggle("collapsed");
    $("#leads-filter-toggle").setAttribute("aria-expanded", String(!collapsed));
  });

  $("#leads-clear-filters")?.addEventListener("click", () => {
    state.activeQuickFilter = "all";
    state.leadQuery = { page: 1, sort: "score", page_size: 50 };
    viewLeads();
  });

  $$(".pill-tab[data-qf]").forEach((btn) => {
    btn.onclick = () => {
      const qf = btn.dataset.qf;
      state.activeQuickFilter = qf;
      $$(".pill-tab[data-qf]").forEach((b) => b.classList.toggle("active", b === btn));
      delete state.leadQuery.has_email;
      delete state.leadQuery.has_phone;
      delete state.leadQuery.min_score;
      delete state.leadQuery.sales_status;
      if (qf === "email") state.leadQuery.has_email = "true";
      else if (qf === "phone") state.leadQuery.has_phone = "true";
      else if (qf === "score60") state.leadQuery.min_score = 60;
      else if (qf === "new") state.leadQuery.sales_status = "new";
      else if (qf === "replied") state.leadQuery.sales_status = "replied";
      state.leadQuery.page = 1;
      loadLeads();
    };
  });

  // Column visibility menu
  const colBtn = $("#leads-cols-btn");
  const colMenu = $("#leads-cols-menu");
  if (colBtn && colMenu) {
    colBtn.onclick = (e) => {
      e.stopPropagation();
      colMenu.classList.toggle("hidden");
    };
    document.addEventListener("click", (e) => {
      if (!colMenu.contains(e.target) && e.target !== colBtn) colMenu.classList.add("hidden");
    });
    renderColMenu();
  }

  $("#leads-add-btn")?.addEventListener("click", () =>
    openAddLeadModal((lead) => {
      loadLeads();
      if (lead?.id) openLeadDrawer(lead.id, loadLeads);
    })
  );
  $("#leads-export-btn")?.addEventListener("click", () => openExportModal());
  $("#leads-import-input")?.addEventListener("change", handleCsvImport);

  // Sync bulk-assign dropdown options
  const assignSel = $("#bulk-assign-select");
  if (assignSel) {
    assignSel.innerHTML =
      `<option value="">Assign Owner...</option><option value="__unassign__">Unassigned</option>` +
      state.users.map((u) => `<option value="${u.id}">${esc(u.full_name || u.email)}</option>`).join("");
  }

  await loadLeads().catch(() => {});
}

function renderColMenu() {
  const container = $("#leads-cols-items");
  if (!container) return;

  const extra = (state.fieldDefs || [])
    .filter((f) => !DEFAULT_TABLE_COLS.includes(f.id) && ALWAYS_COLS.has(f.id))
    .map((f) => ({ id: f.id, label: f.label, required: Boolean(f.required) }));

  const menuCols = [
    ...DEFAULT_TABLE_COLS.map((id) => ({
      id,
      label: getFieldDef(id).label,
      required: id === "name" || id === "score",
    })),
    ...extra,
  ];

  container.innerHTML = menuCols
    .map((c) => {
      const checked = state.activeDisplayCols.includes(c.id);
      return `
      <label class="popover-item">
        <input type="checkbox" data-col="${esc(c.id)}" ${checked ? "checked" : ""} ${c.required ? "disabled" : ""}>
        <span>${esc(c.label)}</span>
      </label>`;
    })
    .join("");

  container.querySelectorAll("input[type=checkbox]").forEach((cb) => {
    cb.onchange = () => {
      const col = cb.dataset.col;
      let cols = [...state.activeDisplayCols];
      if (cb.checked) {
        if (!cols.includes(col)) cols.push(col);
      } else {
        cols = cols.filter((c) => c !== col);
      }
      if (!cols.includes("name")) cols.unshift("name");
      state.activeDisplayCols = cols;
      storeSet("lb_display_cols", cols);
      if (state.lastLoadedLeads) renderTable(state.lastLoadedLeads);
    };
  });

  $("#leads-cols-reset").onclick = () => {
    state.activeDisplayCols = [...DEFAULT_TABLE_COLS];
    storeSet("lb_display_cols", state.activeDisplayCols);
    renderColMenu();
    if (state.lastLoadedLeads) renderTable(state.lastLoadedLeads);
  };
}

export async function loadLeads({ quiet = false } = {}) {
  const wrap = $("#leads-table-wrap");
  if (!quiet && wrap) {
    // Keep the current table dimmed instead of blanking it during a page change.
    wrap.classList.add("is-loading");
    if (!state.lastLoadedLeads) wrap.innerHTML = skeletonRows(10, 6);
    const pager = $("#leads-pager");
    if (pager && !pager.innerHTML) pager.innerHTML = spinner("Loading leads...");
  }
  try {
    const data = await api("/api/leads?" + leadParams({ page_size: state.leadQuery.page_size || 50 }).toString());
    state.lastLoadedLeads = data;
    renderTable(data);
  } catch (err) {
    if (wrap) {
      wrap.innerHTML = `<div class="empty-state"><div class="empty-icon">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
        </div><h3>Could not load leads</h3><p class="small">${esc(friendlyError(err))}</p>
        <button class="btn primary" id="leads-retry">Try Again</button></div>`;
      $("#leads-retry")?.addEventListener("click", () => loadLeads());
    }
    throw err;
  } finally {
    wrap?.classList.remove("is-loading");
  }
}

function renderCell(lead, col) {
  const userName = (id) => {
    if (!id) return "Unassigned";
    const u = state.users.find((x) => x.id === id);
    return esc(u ? u.full_name || u.email : `User #${id}`);
  };
  switch (col) {
    case "score":
      return `<span class="score-pill ${scoreCls(lead.score)}">${lead.score}</span>`;
    case "name": {
      const letter = (lead.name || lead.domain || "C")[0].toUpperCase();
      return `
        <div class="lead-cell">
          <div class="lead-avatar">${esc(letter)}</div>
          <div style="min-width:0;">
            <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:220px;">${esc(lead.name || lead.domain)}</div>
            <div class="mono xs muted">${esc(lead.domain)}</div>
          </div>
        </div>`;
    }
    case "website":
      return `<a href="${esc(safeUrl(lead.website_url))}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()" class="mono xs">${esc(lead.domain)} ↗</a>`;
    case "primary_email":
      return lead.primary_email
        ? `<div style="display:flex;align-items:center;gap:5px;">
             <a href="mailto:${esc(lead.primary_email)}" onclick="event.stopPropagation()" class="mono small">${esc(lead.primary_email)}</a>
             ${lead.email_verified ? `<span class="badge ok" style="padding:0 5px;font-size:10px;" title="MX Verified">✓</span>` : ""}
           </div>`
        : `<span class="muted">—</span>`;
    case "primary_phone":
      return lead.primary_phone
        ? `<a href="tel:${esc(lead.primary_phone)}" onclick="event.stopPropagation()" class="mono small">${esc(lead.primary_phone)}</a>`
        : `<span class="muted">—</span>`;
    case "city":
      return `<span class="small">${esc([lead.city, lead.country].filter(Boolean).join(", ") || "—")}</span>`;
    case "country":
      return lead.country ? `<span class="badge mono">${esc(lead.country)}</span>` : `<span class="muted">—</span>`;
    case "industry":
      return lead.industry ? `<span class="badge">${esc(lead.industry)}</span>` : `<span class="muted">—</span>`;
    case "site_status":
      return `<span class="badge ${siteCls(lead.site_status)}">${friendlyStatus(lead.site_status)}</span>`;
    case "sales_status":
      return `<span class="badge ${lead.sales_status === "won" ? "ok" : lead.sales_status === "replied" || lead.sales_status === "meeting" ? "accent" : ""}">${friendlyStatus(lead.sales_status)}</span>`;
    case "assigned_to":
      return `<span class="small muted">${userName(lead.assigned_to_id)}</span>`;
    case "source":
      return `<span class="badge mono">${esc(lead.source || "—").toUpperCase()}</span>`;
    case "tech_stack":
      return (lead.tech_stack || []).length
        ? lead.tech_stack.slice(0, 2).map((t) => `<span class="badge" style="margin-right:3px;">${esc(t)}</span>`).join("")
        : `<span class="muted">—</span>`;
    case "opportunities":
      return (lead.opportunities || []).length
        ? `<span class="badge warn">${lead.opportunities.length} signals</span>`
        : `<span class="muted">—</span>`;
    case "created_at":
      return `<span class="xs muted">${fmtDate(lead.created_at)}</span>`;
    default:
      return `<span class="small">${esc(lead[col] || "—")}</span>`;
  }
}

function renderTable(data) {
  const wrap = $("#leads-table-wrap");
  const pager = $("#leads-pager");
  if (!wrap) return;

  const countEl = $("#visible-col-count");
  if (countEl) countEl.textContent = String(state.activeDisplayCols.length);

  if (!data.items || !data.items.length) {
    wrap.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/></svg>
        </div>
        <h3>No leads match your filters</h3>
        <p class="small" style="margin-bottom:14px;">Adjust your filters or launch a new extraction campaign.</p>
        <button class="btn primary" id="empty-new-ext">+ New Extraction</button>
      </div>`;
    $("#empty-new-ext")?.addEventListener("click", () => openExtractionModal(null, () => (location.hash = "#/campaigns")));
    if (pager) pager.innerHTML = "";
    updateBulkBar();
    return;
  }

  const cols = state.activeDisplayCols.filter((c) => ALWAYS_COLS.has(c));
  if (!cols.includes("name")) cols.unshift("name");

  wrap.innerHTML = `
    <table class="stack-on-mobile">
      <thead>
        <tr>
          <th class="col-select" style="width:36px;text-align:center;"><input type="checkbox" id="leads-select-all" aria-label="Select all visible leads"></th>
          ${cols.map((c) => `<th>${esc(getFieldDef(c).label)}</th>`).join("")}
        </tr>
      </thead>
      <tbody>
        ${data.items
          .map((l) => {
            const sel = state.selectedLeadIds.has(l.id);
            return `
            <tr class="clickable ${sel ? "row-selected" : ""}" data-lead-id="${l.id}">
              <td class="col-select" style="text-align:center;" onclick="event.stopPropagation()">
                <input type="checkbox" class="lead-cb" data-id="${l.id}" ${sel ? "checked" : ""} aria-label="Select lead">
              </td>
              ${cols.map((c) => `<td data-label="${esc(getFieldDef(c).label)}" class="col-${esc(c)}">${renderCell(l, c)}</td>`).join("")}
            </tr>`;
          })
          .join("")}
      </tbody>
    </table>`;

  wrap.querySelectorAll(".lead-cb").forEach((cb) => {
    cb.onchange = () => {
      const id = +cb.dataset.id;
      if (cb.checked) state.selectedLeadIds.add(id);
      else state.selectedLeadIds.delete(id);
      cb.closest("tr")?.classList.toggle("row-selected", cb.checked);
      updateBulkBar();
    };
  });

  const selAll = $("#leads-select-all", wrap);
  if (selAll) {
    selAll.checked = data.items.every((l) => state.selectedLeadIds.has(l.id));
    selAll.onchange = () => {
      data.items.forEach((l) => {
        if (selAll.checked) state.selectedLeadIds.add(l.id);
        else state.selectedLeadIds.delete(l.id);
      });
      wrap.querySelectorAll(".lead-cb").forEach((cb) => (cb.checked = selAll.checked));
      wrap.querySelectorAll("tbody tr").forEach((tr) => tr.classList.toggle("row-selected", selAll.checked));
      updateBulkBar();
    };
  }

  wrap.querySelectorAll("tbody tr[data-lead-id]").forEach((tr) => {
    tr.onclick = (e) => {
      if (e.target.closest("a, button, input, select")) return;
      openLeadDrawer(+tr.dataset.leadId, loadLeads);
    };
  });

  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  const start = (data.page - 1) * data.page_size + 1;
  const end = Math.min(data.total, data.page * data.page_size);
  if (pager) {
    pager.innerHTML = `
      <span class="tabular pager-info">Showing <strong>${start}–${end}</strong> of <strong>${data.total.toLocaleString()}</strong> leads</span>
      <div class="pager-controls">
        <button class="btn sm" id="leads-prev" ${data.page <= 1 ? "disabled" : ""}>← Previous</button>
        <span class="badge tabular">Page ${data.page} / ${pages}</span>
        <button class="btn sm" id="leads-next" ${data.page >= pages ? "disabled" : ""}>Next →</button>
      </div>`;
    $("#leads-prev").onclick = () => {
      state.leadQuery.page = data.page - 1;
      loadLeads();
    };
    $("#leads-next").onclick = () => {
      state.leadQuery.page = data.page + 1;
      loadLeads();
    };
  }

  updateBulkBar();
}

async function handleCsvImport(e) {
  const file = e.target.files?.[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  toast("Importing CSV...", "info");
  try {
    const res = await api("/api/leads/import", { method: "POST", body: fd });
    toast(`Imported ${res.created} leads (${res.skipped} skipped)`, "ok");
    loadLeads();
  } catch (err) {
    toast(friendlyError(err), "error");
  } finally {
    e.target.value = "";
  }
}

export function updateBulkBar() {
  const bar = $("#bulk-bar");
  if (!bar) return;
  const n = state.selectedLeadIds.size;
  if (n > 0 && state.activeView === "leads") {
    $("#bulk-count").textContent = String(n);
    bar.classList.remove("hidden");
  } else {
    bar.classList.add("hidden");
  }
}

export function initBulkActions() {
  $("#bulk-status-select")?.addEventListener("change", async (e) => {
    const val = e.target.value;
    if (!val) return;
    const ids = Array.from(state.selectedLeadIds);
    try {
      await api("/api/leads/bulk-action", {
        method: "POST",
        json: { lead_ids: ids, action: "status", sales_status: val },
      });
      toast(`Updated ${ids.length} lead(s) to ${friendlyStatus(val)}`, "ok");
      e.target.value = "";
      loadLeads();
    } catch (err) {
      toast(friendlyError(err), "error");
    }
  });

  $("#bulk-assign-select")?.addEventListener("change", async (e) => {
    const val = e.target.value;
    if (!val) return;
    const ids = Array.from(state.selectedLeadIds);
    const assignedTo = val === "__unassign__" ? null : +val;
    try {
      await api("/api/leads/bulk-action", {
        method: "POST",
        json: { lead_ids: ids, action: "assign", assigned_to_id: assignedTo },
      });
      toast(`Assigned ${ids.length} lead(s)`, "ok");
      e.target.value = "";
      loadLeads();
    } catch (err) {
      toast(friendlyError(err), "error");
    }
  });

  $("#bulk-export-btn")?.addEventListener("click", () => {
    openExportModal(Array.from(state.selectedLeadIds));
  });

  $("#bulk-delete-btn")?.addEventListener("click", () => {
    const ids = Array.from(state.selectedLeadIds);
    showConfirm({
      title: `Delete ${ids.length} Lead(s)?`,
      message: "Permanently delete the selected leads from your workspace?",
      confirmLabel: "Delete Selected",
      danger: true,
      onConfirm: async () => {
        try {
          await api("/api/leads/bulk-action", {
            method: "POST",
            json: { lead_ids: ids, action: "delete" },
          });
          state.selectedLeadIds.clear();
          toast(`Deleted ${ids.length} lead(s)`, "ok");
          loadLeads();
        } catch (err) {
          toast(friendlyError(err), "error");
        }
      },
    });
  });

  $("#bulk-clear-btn")?.addEventListener("click", () => {
    state.selectedLeadIds.clear();
    $$(".lead-cb").forEach((cb) => (cb.checked = false));
    $$("tbody tr").forEach((tr) => tr.classList.remove("row-selected"));
    const all = $("#leads-select-all");
    if (all) all.checked = false;
    updateBulkBar();
  });
}
