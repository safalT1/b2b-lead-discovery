/** Dynamic Export Modal with live 5-row backend preview & selected-ID filtering. */
import { api } from "../api.js";
import { mapFieldIdToTableCol, state } from "../state.js";
import { $, $$, esc, friendlyError } from "../utils.js";
import { toast } from "./toast.js";

let targetLeadIds = null;
let debounceTimer = null;

export function closeExportModal() {
  $("#export-modal")?.classList.add("hidden");
}

export function openExportModal(leadIds = null) {
  const modal = $("#export-modal");
  if (!modal) return;
  targetLeadIds = Array.isArray(leadIds) && leadIds.length ? leadIds : null;

  $("#export-scope-note").textContent = targetLeadIds
    ? `Exporting ${targetLeadIds.length} selected lead${targetLeadIds.length === 1 ? "" : "s"}.`
    : "Exporting all leads matching your current directory filters (excluding Do Not Contact).";

  renderExportColumns();
  modal.classList.remove("hidden");
  updateExportPreview();
}

function renderExportColumns() {
  const box = $("#export-cols-grid");
  if (!box) return;
  const defaults = new Set(
    state.fieldConfig.export_fields?.length ? state.fieldConfig.export_fields : ["name", "website", "email", "phone", "city", "country", "industry", "score", "sales_status"]
  );

  const extraFields = [
    { id: "assigned_to", label: "Assigned Owner", category: "intelligence", required: false },
  ];
  const allFields = [...(state.fieldDefs || []), ...extraFields];

  box.innerHTML = allFields
    .map((f) => {
      const req = Boolean(f.required || f.id === "name");
      const checked = req || defaults.has(f.id);
      return `
      <label class="check-tile">
        <input type="checkbox" name="exp_col" value="${esc(f.id)}" ${checked ? "checked" : ""} ${req ? "disabled checked" : ""}>
        <span>${esc(f.label)}</span>
      </label>`;
    })
    .join("");

  box.querySelectorAll("input[name=exp_col]").forEach((cb) => {
    cb.onchange = () => {
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(updateExportPreview, 200);
    };
  });
}

function selectedFields() {
  const cols = $$("#export-cols-grid input[name=exp_col]:checked").map((cb) => cb.value);
  if (!cols.includes("name")) cols.unshift("name");
  return cols;
}

function buildExportParams(fmt) {
  const p = new URLSearchParams();
  const q = state.leadQuery || {};
  Object.entries(q).forEach(([k, v]) => {
    if (["page", "page_size", "sort"].includes(k)) return;
    if (v !== "" && v !== null && v !== undefined) p.set(k, String(v));
  });
  p.set("fmt", fmt);
  p.set("fields", selectedFields().join(","));
  if (targetLeadIds) p.set("ids", targetLeadIds.join(","));
  return p;
}

async function updateExportPreview() {
  const wrap = $("#export-preview-wrap");
  const countEl = $("#export-preview-count");
  if (!wrap) return;
  countEl.textContent = "Loading preview...";

  try {
    const fmt = $('input[name="export-fmt"]:checked')?.value || "xlsx";
    const p = buildExportParams(fmt);
    const preview = await api("/api/leads/export/preview?" + p.toString());
    const headers = preview.headers || preview.columns || [];
    const rows = preview.preview_rows || [];
    const total = preview.total_matching ?? 0;

    countEl.textContent = `Previewing ${rows.length} of ${total.toLocaleString()} matching leads (${headers.length} columns)`;
    if (!rows.length) {
      wrap.innerHTML = `<div class="empty-state" style="padding:20px;"><p class="small">No matching leads to preview.</p></div>`;
      return;
    }
    wrap.innerHTML = `
      <div class="table-scroll">
        <table>
          <thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
          <tbody>
            ${rows
              .map((row) => `<tr>${row.map((cell) => `<td class="small">${esc(cell === "" || cell === null ? "—" : cell)}</td>`).join("")}</tr>`)
              .join("")}
          </tbody>
        </table>
      </div>`;
  } catch (e) {
    wrap.innerHTML = `<div class="empty-state" style="padding:20px;"><p class="error-msg">${esc(friendlyError(e))}</p></div>`;
    countEl.textContent = "Preview unavailable";
  }
}

export function initExportModal() {
  $("#export-modal-close")?.addEventListener("click", closeExportModal);
  $("#export-cancel")?.addEventListener("click", closeExportModal);
  $("#export-modal-backdrop")?.addEventListener("click", closeExportModal);

  $$('input[name="export-fmt"]').forEach((r) => (r.onchange = updateExportPreview));

  $("#exp-select-all")?.addEventListener("click", () => {
    $$("#export-cols-grid input[name=exp_col]").forEach((cb) => (cb.checked = true));
    updateExportPreview();
  });
  $("#exp-select-none")?.addEventListener("click", () => {
    $$("#export-cols-grid input[name=exp_col]").forEach((cb) => {
      if (!cb.disabled) cb.checked = false;
    });
    updateExportPreview();
  });
  $("#exp-match-table")?.addEventListener("click", () => {
    const tableCols = new Set(state.activeDisplayCols || []);
    $$("#export-cols-grid input[name=exp_col]").forEach((cb) => {
      if (!cb.disabled) {
        cb.checked = tableCols.has(cb.value) || tableCols.has(mapFieldIdToTableCol(cb.value));
      }
    });
    updateExportPreview();
  });

  $("#export-confirm")?.addEventListener("click", async () => {
    const btn = $("#export-confirm");
    btn.disabled = true;
    const fmt = $('input[name="export-fmt"]:checked')?.value || "xlsx";
    try {
      toast(`Preparing ${fmt.toUpperCase()} export...`, "info");
      const res = await api("/api/leads/export?" + buildExportParams(fmt).toString());
      const blob = await res.blob();
      const a = document.createElement("a");
      const filename = `gurkha-leads-${new Date().toISOString().slice(0, 10)}.${fmt}`;
      a.href = URL.createObjectURL(blob);
      a.download = filename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
      toast(`Downloaded ${filename}`, "ok");
      closeExportModal();
    } catch (e) {
      toast(friendlyError(e), "error");
    } finally {
      btn.disabled = false;
    }
  });
}
