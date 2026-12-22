/** Suppression / Opt-out Management View. */
import { api, apiCached } from "../api.js";
import { skeletonPage } from "../components/loading.js";
import { can, state } from "../state.js";
import { $, $$, esc, fmtDate, friendlyError } from "../utils.js";
import { showConfirm } from "../components/modal.js";
import { toast } from "../components/toast.js";

export async function viewSuppression() {
  const main = $("#main");
  const token = state.viewToken;
  main.innerHTML = skeletonPage({ kpis: 0, cards: 2 });
  const list = await apiCached("/api/suppression", 30000);
  if (token !== state.viewToken) return;

  $("#main").innerHTML = `
    <div class="page-header">
      <div>
        <h1>Suppression List</h1>
        <p>Blocked emails and domains are excluded from discovery, contact views, and all spreadsheet exports.</p>
      </div>
    </div>

    ${
      can("sales")
        ? `
      <form class="card" id="supp-form" style="margin-bottom:16px;">
        <div class="card-head">
          <div>
            <h2>Add Opt-Out Entry</h2>
            <p>Enter a specific email address (e.g. john@acme.com) or an entire domain (e.g. competitor.com).</p>
          </div>
        </div>
        <div class="form-grid-2">
          <label class="field">
            <span class="field-label">Email or Domain <span class="req">*</span></span>
            <input name="value" required placeholder="name@company.com or company.com">
          </label>
          <label class="field">
            <span class="field-label">Reason</span>
            <input name="reason" placeholder="Unsubscribed, competitor, GDPR request...">
          </label>
        </div>
        <div style="margin-top:12px;display:flex;justify-content:flex-end;">
          <button class="btn primary" type="submit">Add to Suppression List</button>
        </div>
      </form>`
        : ""
    }

    <div class="table-card">
      <div style="padding:14px 18px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;">
        <strong>Active Entries (${list.length})</strong>
      </div>
      ${
        list.length
          ? `<div class="table-scroll">
              <table class="stack-on-mobile">
                <thead>
                  <tr>
                    <th>Value</th>
                    <th>Type</th>
                    <th>Reason</th>
                    <th>Added</th>
                    ${can("admin") ? `<th style="width:90px;">Action</th>` : ""}
                  </tr>
                </thead>
                <tbody>
                  ${list
                    .map(
                      (s) => `
                    <tr>
                      <td data-label="Value" class="mono"><strong>${esc(s.value)}</strong></td>
                      <td data-label="Type"><span class="badge ${s.kind === "domain" ? "accent" : ""}">${s.kind === "domain" ? "Domain" : "Email"}</span></td>
                      <td data-label="Reason" class="small">${esc(s.reason || "Opt-out")}</td>
                      <td data-label="Added" class="small muted">${fmtDate(s.created_at)}</td>
                      ${
                        can("admin")
                          ? `<td data-label="Action"><button class="btn sm danger-outline" data-rm-supp="${s.id}">Remove</button></td>`
                          : ""
                      }
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
             </div>`
          : `<div class="empty-state">
               <div class="empty-icon">
                 <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/></svg>
               </div>
               <p class="small">No suppressed emails or domains.</p>
             </div>`
      }
    </div>
  `;

  $("#supp-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    try {
      await api("/api/suppression", { method: "POST", json: fd });
      toast("Added to suppression list", "ok");
      viewSuppression();
    } catch (err) {
      toast(friendlyError(err), "error");
    }
  });

  $$("[data-rm-supp]").forEach((btn) => {
    btn.onclick = () => {
      showConfirm({
        title: "Remove Suppression Rule?",
        message: "This email or domain will become eligible for future discovery and export.",
        confirmLabel: "Remove",
        danger: false,
        onConfirm: async () => {
          try {
            await api(`/api/suppression/${btn.dataset.rmSupp}`, { method: "DELETE" });
            toast("Suppression rule removed", "info");
            viewSuppression();
          } catch (err) {
            toast(friendlyError(err), "error");
          }
        },
      });
    };
  });
}
