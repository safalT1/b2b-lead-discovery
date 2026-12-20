/** Slide-over Lead Detail Drawer. */
import { api } from "../api.js";
import { can, state } from "../state.js";
import { $, copyText, esc, fmtDate, friendlyError, friendlyStatus, safeUrl, scoreCls, scoreLabel, siteCls } from "../utils.js";
import { showConfirm } from "./modal.js";
import { toast } from "./toast.js";

export function closeDrawer() {
  $("#drawer")?.classList.add("hidden");
}

export async function openLeadDrawer(id, onChanged) {
  const drawer = $("#drawer");
  const body = $("#drawer-body");
  if (!drawer || !body) return;

  try {
    const l = await api(`/api/leads/${id}`);
    const byType = (t) => (l.contacts || []).filter((c) => c.type === t);
    const emails = byType("email");
    const phones = byType("phone");
    const socials = byType("social");
    const forms = byType("form");

    const breakdownTags = Object.entries(l.score_breakdown || {})
      .map(([k, v]) => `<span class="badge">+${v} ${friendlyStatus(k)}</span>`)
      .join("");

    const oppsHtml = (l.opportunities || []).length
      ? l.opportunities.map((o) => `<div class="badge warn" style="white-space:normal;text-align:left;padding:5px 9px;">${esc(o)}</div>`).join("")
      : `<p class="muted small">No technical gaps detected.</p>`;

    body.innerHTML = `
      <div>
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;">
          <div>
            <h1 id="drawer-title" style="font-size:19px;">${esc(l.name || l.domain)}</h1>
            <a href="${esc(safeUrl(l.final_url || l.website_url))}" target="_blank" rel="noopener noreferrer" class="mono small">
              ${esc(l.final_url || l.website_url)} ↗
            </a>
          </div>
          <span class="score-pill ${scoreCls(l.score)}" title="${scoreLabel(l.score)}">${l.score}/100</span>
        </div>

        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px;">
          <span class="badge ${siteCls(l.site_status)}">${friendlyStatus(l.site_status)}</span>
          <span class="badge">${esc(l.industry || "Uncategorized")}</span>
          ${l.source ? `<span class="badge mono">${esc(l.source).toUpperCase()}</span>` : ""}
        </div>

        ${breakdownTags ? `<div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:10px;">${breakdownTags}</div>` : ""}
        ${l.description ? `<p class="muted small" style="margin-top:10px;line-height:1.55;">${esc(l.description)}</p>` : ""}
      </div>

      ${
        can("sales")
          ? `
        <div class="drawer-section">
          <h3>Sales Pipeline</h3>
          <div class="form-grid-2" style="margin-bottom:10px;">
            <label class="field">
              <span class="field-label">Stage</span>
              <select id="ld-status">
                ${state.meta.sales_statuses
                  .map((s) => `<option value="${s}" ${s === l.sales_status ? "selected" : ""}>${friendlyStatus(s)}</option>`)
                  .join("")}
              </select>
            </label>
            <label class="field">
              <span class="field-label">Owner</span>
              <select id="ld-owner">
                <option value="">Unassigned</option>
                ${state.users
                  .map((u) => `<option value="${u.id}" ${u.id === l.assigned_to_id ? "selected" : ""}>${esc(u.full_name || u.email)}</option>`)
                  .join("")}
              </select>
            </label>
          </div>
          <label class="field">
            <span class="field-label">Notes</span>
            <textarea id="ld-notes" rows="3" placeholder="Call summary, follow-up date, next step...">${esc(l.notes || "")}</textarea>
          </label>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:12px;flex-wrap:wrap;">
            <button class="btn primary sm" id="ld-save">Save Changes</button>
            <div style="display:flex;gap:6px;">
              <button class="btn sm" id="ld-recrawl">Re-crawl Site</button>
              ${state.me?.role === "admin" ? `<button class="btn danger-outline sm" id="ld-delete">Erase & Suppress</button>` : ""}
            </div>
          </div>
        </div>`
          : ""
      }

      <div class="drawer-section">
        <h3>Contacts</h3>
        <div style="margin-bottom:12px;">
          <div class="xs muted" style="font-weight:700;margin-bottom:4px;">EMAILS</div>
          ${
            emails.length
              ? emails
                  .map(
                    (c) => `
                <div class="contact-row">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <a href="mailto:${esc(c.value)}" class="mono small" style="font-weight:600;">${esc(c.value)}</a>
                    <span class="badge">${esc(c.label || "email")}</span>
                    ${
                      c.verified === true
                        ? `<span class="badge ok">MX Verified</span>`
                        : c.verified === false
                        ? `<span class="badge bad">Undeliverable</span>`
                        : ""
                    }
                  </div>
                  <button type="button" class="btn sm ghost copy-btn" data-copy="${esc(c.value)}">Copy</button>
                </div>`
                  )
                  .join("")
              : `<p class="muted small">No emails discovered.</p>`
          }
        </div>

        <div style="margin-bottom:12px;">
          <div class="xs muted" style="font-weight:700;margin-bottom:4px;">PHONES</div>
          ${
            phones.length
              ? phones
                  .map(
                    (p) => `
                <div class="contact-row">
                  <div style="display:flex;align-items:center;gap:6px;">
                    <a href="tel:${esc(p.value)}" class="mono small" style="font-weight:600;">${esc(p.value)}</a>
                    ${p.label ? `<span class="badge">${esc(p.label)}</span>` : ""}
                  </div>
                  <button type="button" class="btn sm ghost copy-btn" data-copy="${esc(p.value)}">Copy</button>
                </div>`
                  )
                  .join("")
              : `<p class="muted small">No phone numbers discovered.</p>`
          }
        </div>

        <div>
          <div class="xs muted" style="font-weight:700;margin-bottom:6px;">SOCIAL & FORMS</div>
          ${
            socials.length || forms.length
              ? `<div style="display:flex;gap:6px;flex-wrap:wrap;">
                  ${socials.map((s) => `<a href="${esc(safeUrl(s.value))}" target="_blank" rel="noopener noreferrer" class="btn sm">${esc(s.label || "Social")} ↗</a>`).join("")}
                  ${forms.map((f) => `<a href="${esc(safeUrl(f.value))}" target="_blank" rel="noopener noreferrer" class="btn sm">Contact Form ↗</a>`).join("")}
                 </div>`
              : `<p class="muted small">None found.</p>`
          }
        </div>
      </div>

      <div class="drawer-section">
        <h3>Decision Makers (${(l.people || []).length})</h3>
        ${
          (l.people || []).length
            ? l.people
                .map(
                  (p) => `
              <div class="contact-row">
                <div>
                  <strong>${esc(p.name)}</strong>
                  ${p.role ? `<div class="muted small">${esc(p.role)}</div>` : ""}
                </div>
                ${p.source_url ? `<a href="${esc(safeUrl(p.source_url))}" target="_blank" rel="noopener noreferrer" class="small">Source ↗</a>` : ""}
              </div>`
                )
                .join("")
            : `<p class="muted small">No team members identified.</p>`
        }
      </div>

      <div class="drawer-section">
        <h3>Sales Opportunities</h3>
        <div style="display:flex;flex-direction:column;gap:6px;">${oppsHtml}</div>
      </div>

      <div class="drawer-section">
        <h3>Technical & Location Profile</h3>
        <div class="kv-grid">
          <div class="kv-k">Location</div><div class="kv-v">${esc([l.city, l.country].filter(Boolean).join(", ") || "—")}</div>
          <div class="kv-k">Address</div><div class="kv-v">${esc(l.address || "—")}</div>
          <div class="kv-k">SSL / HTTPS</div><div class="kv-v">${l.has_ssl === true ? "Protected" : l.has_ssl === false ? "Missing SSL" : "—"}</div>
          <div class="kv-k">Response Time</div><div class="kv-v mono">${l.response_time_ms ? `${l.response_time_ms} ms` : "—"}</div>
          <div class="kv-k">Tech Stack</div>
          <div class="kv-v" style="display:flex;gap:4px;flex-wrap:wrap;">
            ${(l.tech_stack || []).length ? l.tech_stack.map((t) => `<span class="badge">${esc(t)}</span>`).join("") : "—"}
          </div>
          <div class="kv-k">Last Crawled</div><div class="kv-v">${fmtDate(l.last_crawled_at)}</div>
        </div>
      </div>

      <div class="drawer-section">
        <h3>Activity Timeline</h3>
        ${
          (l.activities || []).length
            ? l.activities
                .map(
                  (a) => `
              <div class="contact-row">
                <div>
                  <strong>${friendlyStatus(a.action)}</strong>
                  ${a.to_value ? `<span class="muted small"> → ${friendlyStatus(a.to_value)}</span>` : ""}
                  ${a.note ? `<div class="small muted" style="margin-top:2px;">"${esc(a.note)}"</div>` : ""}
                </div>
                <span class="muted xs">${fmtDate(a.created_at)}</span>
              </div>`
                )
                .join("")
            : `<p class="muted small">No activity recorded yet.</p>`
        }
      </div>
    `;

    body.querySelectorAll(".copy-btn").forEach((btn) => {
      btn.onclick = () => copyText(btn.dataset.copy, toast);
    });

    $("#ld-save")?.addEventListener("click", async () => {
      const saveBtn = $("#ld-save");
      saveBtn.disabled = true;
      try {
        const owner = $("#ld-owner").value;
        await api(`/api/leads/${id}`, {
          method: "PATCH",
          json: {
            sales_status: $("#ld-status").value,
            assigned_to_id: owner ? +owner : null,
            notes: $("#ld-notes").value,
          },
        });
        toast("Lead updated", "ok");
        await openLeadDrawer(id, onChanged);
        onChanged?.();
      } catch (e) {
        toast(friendlyError(e), "error");
      } finally {
        saveBtn.disabled = false;
      }
    });

    $("#ld-recrawl")?.addEventListener("click", async () => {
      const btn = $("#ld-recrawl");
      btn.disabled = true;
      try {
        await api(`/api/leads/${id}/recrawl`, { method: "POST" });
        toast("Re-crawl queued. Refresh shortly for updated data.", "info");
      } catch (e) {
        toast(friendlyError(e), "error");
      } finally {
        btn.disabled = false;
      }
    });

    $("#ld-delete")?.addEventListener("click", () => {
      showConfirm({
        title: "Erase Lead & Suppress Domain?",
        message: "This permanently deletes the lead and adds its domain to the suppression list.",
        confirmLabel: "Erase Lead",
        danger: true,
        onConfirm: async () => {
          try {
            await api(`/api/leads/${id}?suppress=true`, { method: "DELETE" });
            closeDrawer();
            toast("Lead erased and domain suppressed", "ok");
            onChanged?.();
          } catch (e) {
            toast(friendlyError(e), "error");
          }
        },
      });
    });

    drawer.classList.remove("hidden");
  } catch (e) {
    toast(friendlyError(e), "error");
  }
}
