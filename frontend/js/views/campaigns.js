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
        ${can("sales") ? `<button class="btn primary hide-on-desktop" id="camp-new-btn">+ New Extraction</button>` : ""}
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
    root.innerHTML = `
      <div class="card empty-state">
        <div class="empty-icon">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        </div>
        <h3>No campaigns match your search</h3>
        <p class="small">Clear the search box to see all ${campaignsCache.length} campaigns.</p>
      </div>`;
    return;
  }

  if (!campaignsCache.length) {
    root.innerHTML = `
      <div class="card empty-state">
        <div class="empty-icon">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        </div>
        <h3>No extraction campaigns yet</h3>
        <p class="small" style="margin-bottom:14px;">Create your first automated search to discover businesses and extract verified contacts.</p>
        ${can("sales") ? `<button class="btn primary" id="camp-empty-new">+ New Extraction</button>` : ""}
      </div>`;
    $("#camp-empty-new")?.addEventListener("click", () => openExtractionModal(null, loadCampaigns));
    return;
  }

  root.innerHTML = visible.map((c) => renderCampaignCard(c)).join("");

  root.querySelectorAll("[data-view-leads]").forEach((btn) => {
    btn.onclick = () => {
      state.leadQuery = { page: 1, sort: "score", page_size: 50, campaign_id: +btn.dataset.viewLeads };
      location.hash = "#/leads";
    };
  });

  root.querySelectorAll("[data-run]").forEach((btn) => {
    btn.onclick = async () => {
      const label = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = `<span class="spinner sm" aria-hidden="true"></span>Starting…`;
      try {
        await api(`/api/campaigns/${btn.dataset.run}/run`, { method: "POST" });
        toast("Extraction started", "ok");
        await loadCampaigns();
      } catch (e) {
        toast(friendlyError(e), "error");
        btn.disabled = false;
        btn.innerHTML = label;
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

/** One campaign card: identity, status, run counters, progress and actions. */
function renderCampaignCard(c) {
  const r = c.latest_run;
  const isRunning = Boolean(r && ["queued", "discovering", "processing"].includes(r.status));
  const isFailed = Boolean(r && r.status === "failed");
  const isDone = Boolean(r && r.status === "completed");
  const cardState = isRunning ? "is-running" : isDone ? "is-completed" : isFailed ? "is-failed" : "is-idle";

  const counts = {
    discovered: r?.discovered || 0,
    created: r?.new_companies || 0,
    processed: r?.processed || 0,
    failed: r?.failed || 0,
  };

  let pct = 100;
  let progressLabel = "";
  if (isRunning) {
    if (r.status === "queued") {
      pct = 8;
      progressLabel = "Waiting to start";
    } else if (r.status === "discovering") {
      pct = 22;
      progressLabel = "Searching discovery sources";
    } else {
      const done = counts.processed + counts.failed;
      pct = Math.min(98, Math.max(30, Math.round((done / Math.max(1, r.total)) * 100)));
      progressLabel = `Crawling websites — ${done} of ${r.total} checked`;
    }
  }

  const statusText = isRunning
    ? friendlyStatus(r.status)
    : isDone
      ? "Completed"
      : isFailed
        ? "Failed"
        : "Ready";
  // One primary action per screen: completed campaigns get a quieter button.
  const runLabel = isRunning ? "Running…" : isDone ? "Run Again" : isFailed ? "Retry" : "Run Now";
  const runClass = isRunning || isDone ? "btn sm campaign-run" : "btn sm primary campaign-run";
  // Keep the alert short: the full message stays in Run History.
  const failureNote = r?.error ? String(friendlyError({ message: r.error })) : "";
  const firstSentence = (failureNote.split(/(?<=\.)\s/)[0] || failureNote).trim();
  const failureText = firstSentence.length > 120 ? `${firstSentence.slice(0, 120)}…` : firstSentence;
  const statusClass = isRunning ? "warn" : isDone ? "ok" : isFailed ? "bad" : "neutral";
  const location = [c.city, c.country].filter(Boolean).join(", ") || "Global";
  const sources = (c.sources || []).map((s) => s.toUpperCase()).join(" · ");

  const progressBlock = isRunning
    ? `
      <div class="campaign-progress">
        <div class="progress-meta">
          <span>${esc(progressLabel)}</span>
          <strong class="tabular">${pct}%</strong>
        </div>
        <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
      </div>`
    : isDone
      ? `
      <div class="campaign-progress">
        <div class="progress-meta">
          <span>Finished ${fmtDate(r.finished_at || r.started_at)}</span>
          <strong class="tabular ok-text">100%</strong>
        </div>
        <div class="progress-track"><div class="progress-fill ok" style="width:100%"></div></div>
      </div>`
      : isFailed
        ? `<div class="campaign-alert">
             <strong>Last run failed.</strong> ${esc(failureText || "Open Run History to see what happened.")}
           </div>`
        : `<div class="campaign-idle-line">Not run yet — start your first discovery for this search.</div>`;

  return `
    <article class="campaign-card ${cardState}" data-campaign-id="${c.id}">
      <div class="campaign-head">
        <div class="campaign-identity">
          <div class="campaign-title-row">
            <h2 class="campaign-name" title="${esc(c.name)}">${esc(c.name)}</h2>
            <span class="status-pill ${statusClass}">
              <span class="status-dot"></span>${esc(statusText)}
            </span>
            ${c.schedule_cron ? `<span class="badge mono schedule-badge" title="Cron schedule">↻ ${esc(c.schedule_cron)}</span>` : ""}
          </div>
          <div class="campaign-meta">
            <span class="meta-item">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M21 10c0 7-9 13-9 13S3 17 3 10a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>
              ${esc(location)}
            </span>
            <span class="meta-item">${esc(c.industry || "All industries")}</span>
            <span class="meta-item sources">${esc(sources || "Manual")}</span>
            <span class="meta-item">Up to ${c.max_companies} companies</span>
          </div>
        </div>
        ${
          can("sales")
            ? `<button class="${runClass}" data-run="${c.id}" ${isRunning ? "disabled" : ""} aria-label="${esc(runLabel)}: ${esc(c.name)}">
                 ${runLabel}
               </button>`
            : ""
        }
      </div>

      <div class="campaign-stats">
        <div class="campaign-stat">
          <span class="stat-label">Discovered</span>
          <span class="stat-value">${counts.discovered.toLocaleString()}</span>
        </div>
        <div class="campaign-stat">
          <span class="stat-label">New leads</span>
          <span class="stat-value">${counts.created.toLocaleString()}</span>
        </div>
        <div class="campaign-stat">
          <span class="stat-label">Processed</span>
          <span class="stat-value">${counts.processed.toLocaleString()}</span>
        </div>
        <div class="campaign-stat ${counts.failed ? "has-failed" : ""}">
          <span class="stat-label">Failed</span>
          <span class="stat-value">${counts.failed.toLocaleString()}</span>
        </div>
      </div>

      ${progressBlock}

      <div class="campaign-foot">
        <button class="btn sm" data-view-leads="${c.id}">
          View Leads
          <span class="count-pill">${c.lead_count}</span>
        </button>
        <button class="btn sm ghost" data-history="${c.id}">Run History</button>
        <span class="campaign-foot-spacer"></span>
        ${can("sales") ? `<button class="btn sm ghost" data-edit="${c.id}">Edit</button>` : ""}
        ${isRunning ? `<button class="btn sm danger-outline" data-reset="${c.id}">Reset</button>` : ""}
        ${
          state.me?.role === "admin"
            ? `<button class="btn-icon subtle-danger" data-del="${c.id}" title="Delete campaign" aria-label="Delete campaign ${esc(c.name)}">
                 <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>
               </button>`
            : ""
        }
      </div>
    </article>`;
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
