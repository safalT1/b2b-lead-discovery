/** Executive SaaS Dashboard powered by real backend analytics. */
import { api, apiCached } from "../api.js";
import { skeletonPage } from "../components/loading.js";
import { can, state } from "../state.js";
import { $, esc, fmtRelative, friendlyError, friendlyStatus } from "../utils.js";
import { renderDonutChart, renderTrendChart } from "../components/charts.js";
import { openLeadDrawer } from "../components/drawer.js";
import { openExportModal } from "../components/exportModal.js";
import { openExtractionModal } from "../components/extractionModal.js";
import { toast } from "../components/toast.js";

let dashSignature = "";

function renderBars(entries, colorClass = "", onClick = null) {
  if (!entries.length) return `<p class="muted small">No data yet.</p>`;
  const max = Math.max(1, ...entries.map(([, v]) => v));
  return entries
    .map(
      ([key, val]) => `
      <div class="bar-row" ${onClick ? `data-bar-key="${esc(key)}"` : ""}>
        <span class="bar-name" title="${esc(key)}">${friendlyStatus(key)}</span>
        <span class="bar-track"><span class="bar-fill ${colorClass}" style="width:${Math.round((val / max) * 100)}%"></span></span>
        <span class="bar-count">${val.toLocaleString()}</span>
      </div>`
    )
    .join("");
}

export async function viewDashboard() {
  const main = $("#main");
  const token = state.viewToken;
  // Paint a skeleton first so the page never looks frozen while data loads, but
  // keep the rendered dashboard during background refreshes (no flicker).
  if (!main.querySelector("#dash-trend-chart")) main.innerHTML = skeletonPage({ kpis: 4, cards: 4 });

  const [analytics, campaigns] = await Promise.all([
    api("/api/analytics/dashboard?days=14"),
    apiCached("/api/campaigns", 5000),
  ]);
  if (token !== state.viewToken) return; // user navigated away meanwhile

  // A poll that returns the same numbers should not rebuild the DOM.
  const signature = JSON.stringify([analytics, campaigns.map((c) => [c.id, c.lead_count, c.latest_run])]);
  if (signature === dashSignature && main.querySelector("#dash-trend-chart")) return;
  dashSignature = signature;
  state.campaigns = campaigns;

  const s = analytics.stats;
  const total = s.total_leads || 0;
  const emailPct = total ? Math.round((s.with_email / total) * 100) : 0;
  const phonePct = total ? Math.round((s.with_phone / total) * 100) : 0;
  const activeRuns = analytics.active_runs || [];

  main.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Overview</h1>
        <p>Live extraction pipeline, contact coverage, and team outreach velocity.</p>
      </div>
      <div class="page-actions">
        <button class="btn" id="dash-export-btn">Export Leads</button>
        ${can("sales") ? `<button class="btn primary" id="dash-new-ext-btn">+ New Extraction</button>` : ""}
      </div>
    </div>

    ${
      activeRuns.length
        ? `
      <div class="active-runs-strip">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;">
          <div style="display:flex;align-items:center;gap:8px;font-weight:700;font-size:13px;">
            <span class="dot pulse" style="color:var(--accent);"></span>
            <span>${activeRuns.length} Active Extraction${activeRuns.length > 1 ? "s" : ""} Running</span>
          </div>
          <a href="#/campaigns" class="small" style="font-weight:600;">Manage Extractions →</a>
        </div>
        ${activeRuns
          .map((r) => {
            const done = (r.processed || 0) + (r.failed || 0);
            const pct = r.status === "discovering" ? 20 : r.status === "queued" ? 8 : Math.min(98, Math.max(25, Math.round((done / Math.max(1, r.total)) * 100)));
            return `
            <div class="active-run-item">
              <div style="flex:1;min-width:220px;">
                <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:5px;">
                  <strong>${esc(r.campaign_name)}</strong>
                  <span class="muted tabular">${friendlyStatus(r.status)} · ${done}/${r.total || r.discovered || 0}</span>
                </div>
                <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
              </div>
            </div>`;
          })
          .join("")}
      </div>`
        : ""
    }

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-top">
          <span class="kpi-label">Total Companies</span>
          <span class="kpi-icon accent">
            <svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 21h18M5 21V7l8-4v18M19 21V11l-6-4"/></svg>
          </span>
        </div>
        <div class="kpi-value">${total.toLocaleString()}</div>
        <div class="kpi-sub">Across ${s.total_campaigns || campaigns.length} extraction campaigns</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-top">
          <span class="kpi-label">Usable Emails</span>
          <span class="kpi-icon ok">
            <svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 7-10 6L2 7"/></svg>
          </span>
        </div>
        <div class="kpi-value">${(s.with_email || 0).toLocaleString()}</div>
        <div class="kpi-sub"><span class="badge ok">${emailPct}% coverage</span> ${(s.verified_emails || 0).toLocaleString()} MX-verified</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-top">
          <span class="kpi-label">Direct Phones</span>
          <span class="kpi-icon info">
            <svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 16.92v3a2 2 0 0 1-2.18 2A19.79 19.79 0 0 1 3.09 5.18 2 2 0 0 1 5.06 3h3a2 2 0 0 1 2 1.72c.12.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L9.09 10.91a16 16 0 0 0 4 4l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.58 2.81.7A2 2 0 0 1 22 16.92z"/></svg>
          </span>
        </div>
        <div class="kpi-value">${(s.with_phone || 0).toLocaleString()}</div>
        <div class="kpi-sub"><span class="badge info">${phonePct}% coverage</span> International E.164</div>
      </div>

      <div class="kpi-card">
        <div class="kpi-top">
          <span class="kpi-label">High-Quality Leads</span>
          <span class="kpi-icon">
            <svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
          </span>
        </div>
        <div class="kpi-value">${(s.high_quality || 0).toLocaleString()}</div>
        <div class="kpi-sub">Score 60+ · Avg score <strong class="tabular">${s.avg_score || 0}</strong>/100</div>
      </div>
    </div>

    <div class="dash-grid-main">
      <div class="card">
        <div class="card-head">
          <div>
            <h2>Lead Discovery Velocity</h2>
            <p>Companies extracted and runs completed over the last 14 days.</p>
          </div>
          <span class="badge mono">14D</span>
        </div>
        <div id="dash-trend-chart"></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2>Lead Quality Distribution</h2>
            <p>Click a segment to filter the Leads Directory.</p>
          </div>
        </div>
        <div id="dash-score-donut"></div>
      </div>
    </div>

    <div class="dash-grid-3">
      <div class="card">
        <div class="card-head">
          <div>
            <h2>Sales Pipeline</h2>
            <p>Click any stage to view matching leads.</p>
          </div>
        </div>
        <div class="bar-list" id="dash-pipeline-bars">
          ${renderBars(Object.entries(s.by_status || {}), "", true)}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2>Top Industries</h2>
            <p>Discovered sector concentration.</p>
          </div>
        </div>
        <div class="bar-list" id="dash-industry-bars">
          ${renderBars(Object.entries(s.by_industry || {}).slice(0, 6), "info", true)}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2>Website Health</h2>
            <p>HTTP reachability across all crawled domains.</p>
          </div>
        </div>
        <div id="dash-site-donut"></div>
      </div>
    </div>

    <div class="dash-grid-2">
      <div class="card">
        <div class="card-head">
          <div>
            <h2>Recent Extractions</h2>
            <p>Latest discovery campaigns and run status.</p>
          </div>
          <a href="#/campaigns" class="btn sm">View All (${campaigns.length})</a>
        </div>
        ${
          campaigns.length
            ? `
          <div class="table-scroll">
            <table>
              <thead>
                <tr><th>Campaign</th><th>Target</th><th>Status</th><th>Leads</th><th></th></tr>
              </thead>
              <tbody>
                ${campaigns
                  .slice(0, 5)
                  .map((c) => {
                    const r = c.latest_run;
                    const running = r && ["queued", "discovering", "processing"].includes(r.status);
                    const chipCls = running ? "warn" : r?.status === "completed" ? "ok" : r?.status === "failed" ? "bad" : "";
                    return `
                    <tr>
                      <td>
                        <strong>${esc(c.name)}</strong>
                        <div class="muted xs">${esc(c.industry || "All industries")}</div>
                      </td>
                      <td class="small">${esc([c.city, c.country].filter(Boolean).join(", ") || "Global")}</td>
                      <td><span class="badge ${chipCls}">${r ? friendlyStatus(r.status) : "Ready"}</span></td>
                      <td class="tabular"><strong>${c.lead_count}</strong></td>
                      <td style="text-align:right;">
                        <div style="display:inline-flex;gap:6px;">
                          ${can("sales") ? `<button class="btn sm" data-dash-run="${c.id}" ${running ? "disabled" : ""}>Run</button>` : ""}
                          <button class="btn sm ghost" data-dash-leads="${c.id}">Leads →</button>
                        </div>
                      </td>
                    </tr>`;
                  })
                  .join("")}
              </tbody>
            </table>
          </div>`
            : `<div class="empty-state"><p class="small">No extraction campaigns yet.</p></div>`
        }
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2>Recent Activity & Tech Signals</h2>
            <p>Latest sales pipeline updates across your team.</p>
          </div>
        </div>
        ${
          analytics.recent_activities?.length
            ? `<div class="activity-list">
                ${analytics.recent_activities
                  .slice(0, 7)
                  .map(
                    (a) => `
                  <div class="activity-item" data-act-lead="${a.company_id}">
                    <div style="display:flex;gap:9px;min-width:0;">
                      <span class="activity-dot"></span>
                      <div style="min-width:0;">
                        <div class="small"><strong>${esc(a.company_name)}</strong> · ${friendlyStatus(a.action)}${a.to_value ? ` → <strong>${friendlyStatus(a.to_value)}</strong>` : ""}</div>
                        ${a.note ? `<div class="xs muted" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">"${esc(a.note)}"</div>` : ""}
                      </div>
                    </div>
                    <span class="xs muted" style="white-space:nowrap;">${fmtRelative(a.created_at)}</span>
                  </div>`
                  )
                  .join("")}
               </div>`
            : `<div class="empty-state"><p class="small">No pipeline activity yet. Open a lead to update its stage or add notes.</p></div>`
        }
        ${
          analytics.top_tech_stack?.length
            ? `<div style="margin-top:14px;padding-top:12px;border-top:1px solid var(--border-subtle);">
                <div class="xs muted" style="font-weight:700;margin-bottom:7px;">TOP DETECTED TECHNOLOGIES</div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  ${analytics.top_tech_stack.map((t) => `<span class="badge">${esc(t.name)} <strong class="tabular">${t.count}</strong></span>`).join("")}
                </div>
               </div>`
            : ""
        }
      </div>
    </div>
  `;

  // Render SVG Charts
  renderTrendChart($("#dash-trend-chart"), analytics.daily_trend);

  const buckets = analytics.score_buckets || {};
  renderDonutChart(
    $("#dash-score-donut"),
    [
      { key: "80", label: "80–100 (Hot)", value: buckets["80-100"] || 0, color: "#059669" },
      { key: "60", label: "60–79 (High)", value: buckets["60-79"] || 0, color: "#f97316" },
      { key: "35", label: "35–59 (Medium)", value: buckets["35-59"] || 0, color: "#2563eb" },
      { key: "0", label: "0–34 (Low)", value: buckets["0-34"] || 0, color: "#94a3b8" },
    ],
    (minScore) => {
      state.leadQuery = { page: 1, sort: "score", page_size: 50, min_score: +minScore || 0 };
      location.hash = "#/leads";
    }
  );

  const site = s.by_site_status || {};
  renderDonutChart(
    $("#dash-site-donut"),
    [
      { key: "live", label: "Live", value: site.live || 0, color: "#059669" },
      { key: "redirect", label: "Redirect", value: site.redirect || 0, color: "#d97706" },
      { key: "down", label: "Down / Error", value: (site.down || 0) + (site.error || 0), color: "#dc2626" },
      { key: "parked", label: "Parked / Blocked", value: (site.parked || 0) + (site.blocked || 0) + (site.unknown || 0), color: "#64748b" },
    ],
    (siteKey) => {
      state.leadQuery = { page: 1, sort: "score", page_size: 50, site_status: siteKey };
      location.hash = "#/leads";
    }
  );

  // Interactive click handlers
  $("#dash-export-btn")?.addEventListener("click", () => openExportModal());
  $("#dash-new-ext-btn")?.addEventListener("click", () =>
    openExtractionModal(null, () => {
      location.hash = "#/campaigns";
    })
  );

  $("#dash-pipeline-bars")?.querySelectorAll("[data-bar-key]").forEach((row) => {
    row.onclick = () => {
      state.leadQuery = { page: 1, sort: "score", page_size: 50, sales_status: row.dataset.barKey };
      location.hash = "#/leads";
    };
  });

  $("#dash-industry-bars")?.querySelectorAll("[data-bar-key]").forEach((row) => {
    row.onclick = () => {
      const ind = row.dataset.barKey;
      state.leadQuery = { page: 1, sort: "score", page_size: 50 };
      if (ind && ind !== "unknown") state.leadQuery.industry = ind;
      location.hash = "#/leads";
    };
  });

  main.querySelectorAll("[data-dash-leads]").forEach((btn) => {
    btn.onclick = () => {
      state.leadQuery = { page: 1, sort: "score", page_size: 50, campaign_id: +btn.dataset.dashLeads };
      location.hash = "#/leads";
    };
  });

  main.querySelectorAll("[data-dash-run]").forEach((btn) => {
    btn.onclick = async () => {
      btn.disabled = true;
      try {
        await api(`/api/campaigns/${btn.dataset.dashRun}/run`, { method: "POST" });
        toast("Extraction started", "ok");
        viewDashboard();
      } catch (e) {
        toast(friendlyError(e), "error");
        btn.disabled = false;
      }
    };
  });

  main.querySelectorAll("[data-act-lead]").forEach((item) => {
    item.onclick = () => openLeadDrawer(+item.dataset.actLead, () => viewDashboard());
  });

  // Auto-refresh while extraction runs are active
  if (activeRuns.length) {
    clearInterval(state.pollTimer);
    state.pollTimer = setInterval(() => {
      if (state.activeView === "dashboard" && !document.hidden) viewDashboard().catch(() => {});
    }, 12000);
  }
}
