/** Extractions / Campaigns Management View with live progress, edit, and run history. */
import { api, apiCached } from "../api.js";
import { skeletonRows } from "../components/loading.js";
import { can, state } from "../state.js";
import { $, esc, fmtDate, friendlyError, friendlyStatus } from "../utils.js";
import { openExtractionModal } from "../components/extractionModal.js";
import { showConfirm } from "../components/modal.js";
import { toast } from "../components/toast.js";

let campaignsCache = [];
let lastSignature = "";
let campaignFilter = "";

export async function viewCampaigns() {
  lastSignature = "";
  $("#main").innerHTML = `
    <div class="page-header">
      <div>
        <h1>Extractions</h1>
        <p>Configure discovery campaigns, monitor live website crawling, and inspect run history.</p>
      </div>
      <div class="page-actions">
        ${can("sales") ? `<button class="btn primary" id="camp-new-btn">+ New Extraction</button>` : ""}
      </div>
    </div>
    <div class="toolbar-row">
      <label class="search-field" for="camp-search">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        <input id="camp-search" type="search" placeholder="Search campaigns by name, city, industry..." value="${campaignFilter.replace(/"/g, "&quot;")}">
      </label>
      <span class="small muted" id="camp-count"></span>
    </div>
    <div id="camp-list" class="campaign-list">
      <div class="card">${skeletonRows(3, 3)}</div>
    </div>
  `;

  $("#camp-new-btn")?.addEventListener("click", () => openExtractionModal(null, loadCampaigns));
  $("#camp-search")?.addEventListener("input", (e) => {
    campaignFilter = e.target.value.trim().toLowerCase();
    lastSignature = "";
    renderCampaigns();
  });

  await loadCampaigns();
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(() => {
    const hasRunning = campaignsCache.some(
      (c) => c.latest_run && ["queued", "discovering", "processing"].includes(c.latest_run.status)
    );
    if (hasRunning && state.activeView === "campaigns" && !document.hidden) {
      loadCampaigns().catch(() => {});
    }
  }, 6000);
}

async function loadCampaigns() {
  campaignsCache = await apiCached("/api/campaigns", 2000);
  state.campaigns = campaignsCache;
  renderCampaigns();
}

/** Skip the DOM work when polling returns exactly the same campaigns. */
function renderCampaigns() {
  const root = $("#camp-list");
  if (!root) return;

  const signature = JSON.stringify(campaignsCache);
  if (signature === lastSignature) return;
  lastSignature = signature;

  const input = $("#camp-search");
  const term = (input ? input.value.trim() : campaignFilter).toLowerCase();
  campaignFilter = term;
  const visible = term
    ? campaignsCache.filter((c) =>
        [c.name, c.city, c.country, c.industry, (c.keywords || []).join(" ")]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(term)
      )
    : campaignsCache;
  const countEl = $("#camp-count");
  if (countEl) {
    countEl.textContent = `${visible.length} of ${campaignsCache.length} campaigns`;
  }

  if (!visible.length && campaignsCache.length) {
    root.innerHTML = `<div class="card empty-state"><h3>No campaigns match your search</h3><p class="small">Clear the search box to see all ${campaignsCache.length} campaigns.</p></div>`;
    return;
  }

  if (!campaignsCache.length) {
    root.innerHTML = `
      <div class="card empty-state">
        <h3>No extraction campaigns yet</h3>
        <p class="small" style="margin-bottom:14px;">Create your first automated search to discover businesses and extract verified contacts.</p>
        ${can("sales") ? `<button class="btn primary" id="camp-empty-new">+ New Extraction</button>` : ""}
      </div>`;
    $("#camp-empty-new")?.addEventListener("click", () => openExtractionModal(null, loadCampaigns));
    return;
  }

  root.innerHTML = visible
    .map((c) => {
      const r = c.latest_run;
      const isRunning = r && ["queued", "discovering", "processing"].includes(r.status);
      const isFailed = r && r.status === "failed";
      const isDone = r && r.status === "completed";

      let pct = 100;
      let progressLabel = "";
      if (isRunning) {
        if (r.status === "queued") {
          pct = 10;
          progressLabel = "Queued for discovery...";
        } else if (r.status === "discovering") {
          pct = 25;
          progressLabel = "Querying discovery directories...";
        } else {
          const done = (r.processed || 0) + (r.failed || 0);
          pct = Math.min(98, Math.max(30, Math.round((done / Math.max(1, r.total)) * 100)));
          progressLabel = `Crawling company websites (${done}/${r.total} checked)`;
        }
      }

      const badgeCls = isRunning ? "warn" : isDone ? "ok" : isFailed ? "bad" : "";
      const badgeText = isRunning ? friendlyStatus(r.status) : isDone ? "Completed" : isFailed ? "Failed" : "Ready";

      return `
      <div class="campaign-card">
        <div class="campaign-top">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong style="font-size:15px;">${esc(c.name)}</strong>
              <span class="badge ${badgeCls}">
                ${isRunning ? `<span class="dot pulse"></span>` : ""}${badgeText}
              </span>
              ${c.schedule_cron ? `<span class="badge mono" title="Cron Schedule">${esc(c.schedule_cron)}</span>` : ""}
            </div>
            <div class="campaign-meta">
              <span>${esc([c.city, c.country].filter(Boolean).join(", ") || "Global / Seed URLs")}</span>
              <span>·</span>
              <span>${esc(c.industry || "All industries")}</span>
              <span>·</span>
              <span class="mono">${(c.sources || []).map((s) => s.toUpperCase()).join(", ")}</span>
              <span>·</span>
              <span>Limit ${c.max_companies}</span>
              ${c.keywords?.length ? `<span>· Keywords: ${c.keywords.map(esc).join(", ")}</span>` : ""}
            </div>
          </div>

          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <button class="btn sm" data-view-leads="${c.id}">Leads (${c.lead_count})</button>
            <button class="btn sm ghost" data-history="${c.id}">History</button>
            ${
              can("sales")
                ? `
              <button class="btn sm ghost" data-edit="${c.id}">Edit</button>
              <button class="btn sm primary" data-run="${c.id}" ${isRunning ? "disabled" : ""}>${isRunning ? "Running..." : "Run Now"}</button>
              ${isRunning ? `<button class="btn sm danger-outline" data-reset="${c.id}">Reset</button>` : ""}`
                : ""
            }
            ${state.me?.role === "admin" ? `<button class="btn sm danger-outline" data-del="${c.id}">Delete</button>` : ""}
          </div>
        </div>

        <div class="campaign-status-strip">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:12px;">
            <span class="muted">
              ${r ? `Last run: ${fmtDate(r.started_at)}${r.finished_at ? ` → ${fmtDate(r.finished_at)}` : ""}` : "Never run yet"}
            </span>
            ${
              r
                ? `<span class="tabular muted">
                    Discovered <strong>${r.discovered}</strong> · New <strong>${r.new_companies}</strong> · Processed <strong>${r.processed}</strong> · Failed <strong>${r.failed}</strong>
                   </span>`
                : ""
            }
          </div>
          ${
            isRunning
              ? `<div>
                  <div style="display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:4px;">
                    <span>${esc(progressLabel)}</span>
                    <span class="tabular">${pct}%</span>
                  </div>
                  <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
                 </div>`
              : ""
          }
          ${
            isFailed && r?.error
              ? `<div class="error-msg" style="margin:0;">${esc(friendlyError({ message: r.error }))}</div>`
              : ""
          }
        </div>
      </div>`;
    })
    .join("");

  root.querySelectorAll("[data-view-leads]").forEach((btn) => {
    btn.onclick = () => {
      state.leadQuery = { page: 1, sort: "score", page_size: 50, campaign_id: +btn.dataset.viewLeads };
      location.hash = "#/leads";
    };
  });

  root.querySelectorAll("[data-run]").forEach((btn) => {
    btn.onclick = async () => {
      btn.disabled = true;
      try {
        await api(`/api/campaigns/${btn.dataset.run}/run`, { method: "POST" });
        toast("Extraction started", "ok");
        await loadCampaigns();
      } catch (e) {
        toast(friendlyError(e), "error");
        btn.disabled = false;
      }
    };
  });

  root.querySelectorAll("[data-edit]").forEach((btn) => {
    btn.onclick = () => {
      const c = campaignsCache.find((x) => x.id === +btn.dataset.edit);
      if (c) openExtractionModal(c, loadCampaigns);
    };
  });

  root.querySelectorAll("[data-reset]").forEach((btn) => {
    btn.onclick = () => {
      showConfirm({
        title: "Reset Stuck Run?",
        message: "Marks active runs on this campaign as failed so you can launch a fresh run.",
        confirmLabel: "Reset Run",
        danger: false,
        onConfirm: async () => {
          await api(`/api/campaigns/${btn.dataset.reset}/reset`, { method: "POST" });
          toast("Campaign run reset", "info");
          loadCampaigns();
        },
      });
    };
  });

  root.querySelectorAll("[data-del]").forEach((btn) => {
    btn.onclick = () => {
      showConfirm({
        title: "Delete Campaign?",
        message: "Deletes the campaign configuration. Extracted leads remain safely stored in your Leads Directory.",
        confirmLabel: "Delete Campaign",
        danger: true,
        onConfirm: async () => {
          await api(`/api/campaigns/${btn.dataset.del}`, { method: "DELETE" });
          toast("Campaign deleted", "ok");
          loadCampaigns();
        },
      });
    };
  });

  root.querySelectorAll("[data-history]").forEach((btn) => {
    btn.onclick = async () => {
      const cid = +btn.dataset.history;
      const camp = campaignsCache.find((x) => x.id === cid);
      try {
        const runs = await api(`/api/campaigns/${cid}/runs`);
        showRunsHistoryModal(camp?.name || `Campaign #${cid}`, runs);
      } catch (e) {
        toast(friendlyError(e), "error");
      }
    };
  });
}

function showRunsHistoryModal(name, runs) {
  const overlay = $("#runs-modal");
  if (!overlay) return;
  $("#runs-modal-title").textContent = `Run History — ${name}`;
  $("#runs-modal-body").innerHTML = runs.length
    ? `<div class="table-scroll">
        <table>
          <thead><tr><th>ID</th><th>Trigger</th><th>Status</th><th>Discovered</th><th>New</th><th>Processed</th><th>Failed</th><th>Started</th></tr></thead>
          <tbody>
            ${runs
              .map(
                (r) => `
              <tr>
                <td class="mono">#${r.id}</td>
                <td>${esc(r.trigger)}</td>
                <td><span class="badge ${r.status === "completed" ? "ok" : r.status === "failed" ? "bad" : "warn"}">${friendlyStatus(r.status)}</span></td>
                <td class="tabular">${r.discovered}</td>
                <td class="tabular">${r.new_companies}</td>
                <td class="tabular">${r.processed}</td>
                <td class="tabular">${r.failed}</td>
                <td class="small muted">${fmtDate(r.started_at)}</td>
              </tr>
              ${r.error ? `<tr><td colspan="8" class="xs error-msg" style="background:var(--bad-bg);padding:6px 14px;">${esc(r.error)}</td></tr>` : ""}`
              )
              .join("")}
          </tbody>
        </table>
       </div>`
    : `<div class="empty-state"><p class="small">No runs recorded for this campaign yet.</p></div>`;

  const close = () => overlay.classList.add("hidden");
  $("#runs-modal-close").onclick = close;
  $("#runs-modal-backdrop").onclick = close;
  overlay.classList.remove("hidden");
}
