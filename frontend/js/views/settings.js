/** Data Settings & Field Configuration View. */
import { api, apiCached } from "../api.js";
import { skeletonPage } from "../components/loading.js";
import { mapFieldIdToTableCol, state, storeSet } from "../state.js";
import { $, $$, esc, friendlyError } from "../utils.js";
import { showConfirm } from "../components/modal.js";
import { toast } from "../components/toast.js";

export async function viewSettings() {
  const main = $("#main");
  const token = state.viewToken;
  if (!state.fieldDefs.length) main.innerHTML = skeletonPage({ kpis: 3, cards: 3 });
  const res = await apiCached("/api/settings/fields", 60000);
  if (token !== state.viewToken) return;
  state.fieldDefs = res.definitions || [];
  state.fieldConfig = {
    collection_fields: res.collection_fields || [],
    display_fields: res.display_fields || [],
    export_fields: res.export_fields || [],
  };

  const categories = [
    { id: "company", title: "Company Information", desc: "Core identity, geography, and website profile." },
    { id: "contact", title: "Contact Information", desc: "Direct emails, phones, social profiles, and decision makers." },
    { id: "intelligence", title: "Lead Intelligence", desc: "Quality scores, verification, and pipeline metadata." },
  ];

  $("#main").innerHTML = `
    <div class="page-header">
      <div>
        <h1>Data Fields</h1>
        <p>Control which fields are extracted during crawls, shown in your directory table, and included in exports.</p>
      </div>
      <div class="page-actions">
        <button class="btn" id="settings-reset-btn">Reset Defaults</button>
        <button class="btn primary" id="settings-save-btn">Save Configuration</button>
      </div>
    </div>

    <div class="kpi-grid" style="grid-template-columns:repeat(3,minmax(0,1fr));">
      <div class="kpi-card">
        <span class="kpi-label">Extraction Pipeline</span>
        <div class="kpi-value" id="cnt-coll">${state.fieldConfig.collection_fields.length}</div>
        <div class="kpi-sub">Fields collected per crawl</div>
      </div>
      <div class="kpi-card">
        <span class="kpi-label">Table Columns</span>
        <div class="kpi-value" id="cnt-disp">${state.fieldConfig.display_fields.length}</div>
        <div class="kpi-sub">Default visible directory columns</div>
      </div>
      <div class="kpi-card">
        <span class="kpi-label">Export Defaults</span>
        <div class="kpi-value" id="cnt-exp">${state.fieldConfig.export_fields.length}</div>
        <div class="kpi-sub">Default spreadsheet columns</div>
      </div>
    </div>

    <form id="settings-form" style="display:flex;flex-direction:column;gap:16px;">
      ${categories
        .map((cat) => {
          const fields = state.fieldDefs.filter((f) => f.category === cat.id);
          if (!fields.length) return "";
          return `
          <div class="card">
            <div class="card-head">
              <div>
                <h2>${esc(cat.title)}</h2>
                <p>${esc(cat.desc)}</p>
              </div>
              <div style="display:flex;gap:6px;">
                <button type="button" class="btn sm" data-cat-all="${cat.id}">Enable All</button>
                <button type="button" class="btn sm ghost" data-cat-min="${cat.id}">Required Only</button>
              </div>
            </div>
            <div class="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Field</th>
                    <th>Sources</th>
                    <th style="text-align:center;">Extract</th>
                    <th style="text-align:center;">Show in Table</th>
                    <th style="text-align:center;">Export</th>
                  </tr>
                </thead>
                <tbody>
                  ${fields
                    .map((f) => {
                      const req = Boolean(f.required);
                      const inColl = req || state.fieldConfig.collection_fields.includes(f.id);
                      const inDisp = req || state.fieldConfig.display_fields.includes(f.id);
                      const inExp = req || state.fieldConfig.export_fields.includes(f.id);
                      const srcs = Object.keys(f.supported_sources || {});
                      return `
                      <tr data-cat-row="${cat.id}">
                        <td>
                          <div style="display:flex;align-items:center;gap:6px;">
                            <strong>${esc(f.label)}</strong>
                            <code>${esc(f.id)}</code>
                            ${req ? `<span class="badge accent">Required</span>` : ""}
                          </div>
                          <div class="xs muted" style="margin-top:2px;">${esc(f.description)}</div>
                        </td>
                        <td>
                          <div style="display:flex;gap:4px;flex-wrap:wrap;">
                            ${srcs.map((s) => `<span class="badge xs">${esc(s)}</span>`).join("")}
                          </div>
                        </td>
                        <td style="text-align:center;">
                          <label class="switch">
                            <input type="checkbox" data-fid="${esc(f.id)}" data-scope="collection" ${inColl ? "checked" : ""} ${req ? "disabled checked" : ""}>
                            <span class="slider"></span>
                          </label>
                        </td>
                        <td style="text-align:center;">
                          <label class="switch">
                            <input type="checkbox" data-fid="${esc(f.id)}" data-scope="display" ${inDisp ? "checked" : ""} ${req ? "disabled checked" : ""}>
                            <span class="slider"></span>
                          </label>
                        </td>
                        <td style="text-align:center;">
                          <label class="switch">
                            <input type="checkbox" data-fid="${esc(f.id)}" data-scope="export" ${inExp ? "checked" : ""} ${req ? "disabled checked" : ""}>
                            <span class="slider"></span>
                          </label>
                        </td>
                      </tr>`;
                    })
                    .join("")}
                </tbody>
              </table>
            </div>
          </div>`;
        })
        .join("")}
    </form>
  `;

  const updateCounts = () => {
    $("#cnt-coll").textContent = String($$('input[data-scope="collection"]:checked').length);
    $("#cnt-disp").textContent = String($$('input[data-scope="display"]:checked').length);
    $("#cnt-exp").textContent = String($$('input[data-scope="export"]:checked').length);
  };

  $$("#settings-form input[type=checkbox]").forEach((cb) => cb.addEventListener("change", updateCounts));

  $$("[data-cat-all]").forEach((btn) => {
    btn.onclick = () => {
      $$(`tr[data-cat-row="${btn.dataset.catAll}"] input[type=checkbox]`).forEach((cb) => {
        if (!cb.disabled) cb.checked = true;
      });
      updateCounts();
    };
  });

  $$("[data-cat-min]").forEach((btn) => {
    btn.onclick = () => {
      $$(`tr[data-cat-row="${btn.dataset.catMin}"] input[type=checkbox]`).forEach((cb) => {
        if (!cb.disabled) cb.checked = false;
      });
      updateCounts();
    };
  });

  $("#settings-save-btn").onclick = async () => {
    const btn = $("#settings-save-btn");
    btn.disabled = true;
    const payload = {
      collection_fields: $$('input[data-scope="collection"]:checked').map((cb) => cb.dataset.fid),
      display_fields: $$('input[data-scope="display"]:checked').map((cb) => cb.dataset.fid),
      export_fields: $$('input[data-scope="export"]:checked').map((cb) => cb.dataset.fid),
    };
    try {
      const updated = await api("/api/settings/fields", { method: "PUT", json: payload });
      state.fieldConfig = {
        collection_fields: updated.collection_fields,
        display_fields: updated.display_fields,
        export_fields: updated.export_fields,
      };
      const mappedCols = [...new Set(["score", ...updated.display_fields.map(mapFieldIdToTableCol), "assigned_to"])];
      state.activeDisplayCols = mappedCols;
      storeSet("lb_display_cols", mappedCols);
      toast("Field configuration saved", "ok");
    } catch (e) {
      toast(friendlyError(e), "error");
    } finally {
      btn.disabled = false;
    }
  };

  $("#settings-reset-btn").onclick = () => {
    showConfirm({
      title: "Reset Field Defaults?",
      message: "Restores extraction, table, and export field selections to system defaults.",
      confirmLabel: "Reset",
      danger: false,
      onConfirm: async () => {
        const res = await api("/api/settings/fields/reset", { method: "POST" });
        state.fieldConfig = {
          collection_fields: res.collection_fields,
          display_fields: res.display_fields,
          export_fields: res.export_fields,
        };
        storeSet("lb_display_cols", null);
        toast("Defaults restored", "ok");
        viewSettings();
      },
    });
  };
}
