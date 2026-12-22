/** Admin Team Members Management View. */
import { api, apiCached } from "../api.js";
import { skeletonPage } from "../components/loading.js";
import { state } from "../state.js";
import { $, $$, esc, fmtDate, friendlyError } from "../utils.js";
import { showConfirm } from "../components/modal.js";
import { toast } from "../components/toast.js";

export async function viewUsers() {
  if (state.me?.role !== "admin") {
    location.hash = "#/dashboard";
    return;
  }
  const main = $("#main");
  const token = state.viewToken;
  main.innerHTML = skeletonPage({ kpis: 0, cards: 2 });
  state.users = await apiCached("/api/users", 60000);
  if (token !== state.viewToken) return;

  $("#main").innerHTML = `
    <div class="page-header">
      <div>
        <h1>Team Members</h1>
        <p>Manage workspace users, roles, and account access.</p>
      </div>
    </div>

    <form class="card" id="user-create-form" style="margin-bottom:16px;">
      <div class="card-head">
        <div>
          <h2>Invite / Add Member</h2>
          <p>Passwords must be at least 8 characters.</p>
        </div>
      </div>
      <div class="form-grid-2">
        <label class="field">
          <span class="field-label">Full Name <span class="req">*</span></span>
          <input name="full_name" required placeholder="e.g. Aarav Shrestha">
        </label>
        <label class="field">
          <span class="field-label">Work Email <span class="req">*</span></span>
          <input name="email" type="email" required placeholder="aarav@gurkhalabs.com">
        </label>
        <label class="field">
          <span class="field-label">Password <span class="req">*</span></span>
          <input name="password" type="password" autocomplete="new-password" minlength="8" required placeholder="Minimum 8 characters">
        </label>
        <label class="field">
          <span class="field-label">Role</span>
          <select name="role">
            <option value="sales">Sales (Run extractions, edit & export leads)</option>
            <option value="viewer">Viewer (Read-only)</option>
            <option value="admin">Administrator (Full access)</option>
          </select>
        </label>
      </div>
      <div style="margin-top:12px;display:flex;justify-content:flex-end;">
        <button class="btn primary" type="submit">+ Add Team Member</button>
      </div>
    </form>

    <div class="table-card">
      <div style="padding:14px 18px;border-bottom:1px solid var(--border);">
        <strong>Workspace Users (${state.users.length})</strong>
      </div>
      <div class="table-scroll">
        <table class="stack-on-mobile">
          <thead>
            <tr>
              <th>Member</th>
              <th>Email</th>
              <th>Role</th>
              <th>Status</th>
              <th>Joined</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            ${state.users
              .map((u) => {
                const isMe = u.id === state.me.id;
                return `
                <tr>
                  <td data-label="Member">
                    <span><strong>${esc(u.full_name || "Team Member")}</strong>
                    ${isMe ? `<span class="badge accent" style="margin-left:6px;">You</span>` : ""}</span>
                  </td>
                  <td data-label="Email" class="mono small">${esc(u.email)}</td>
                  <td data-label="Role">
                    ${
                      isMe
                        ? `<span class="badge">${esc(u.role)}</span>`
                        : `<select class="select user-role-sel" data-uid="${u.id}" aria-label="Role for ${esc(u.email)}" style="width:auto;padding:4px 8px;font-size:12px;">
                            <option value="sales" ${u.role === "sales" ? "selected" : ""}>sales</option>
                            <option value="viewer" ${u.role === "viewer" ? "selected" : ""}>viewer</option>
                            <option value="admin" ${u.role === "admin" ? "selected" : ""}>admin</option>
                           </select>`
                    }
                  </td>
                  <td data-label="Status"><span class="badge ${u.is_active ? "ok" : "bad"}">${u.is_active ? "Active" : "Deactivated"}</span></td>
                  <td data-label="Joined" class="small muted">${fmtDate(u.created_at)}</td>
                  <td data-label="Actions">
                    ${
                      !isMe
                        ? `<button class="btn sm ${u.is_active ? "danger-outline" : ""}" data-toggle-user="${u.id}" data-active="${u.is_active}">
                            ${u.is_active ? "Deactivate" : "Activate"}
                           </button>`
                        : `<span class="xs muted">Current session</span>`
                    }
                  </td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  $("#user-create-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    try {
      await api("/api/users", { method: "POST", json: fd });
      toast("Team member added", "ok");
      viewUsers();
    } catch (err) {
      toast(friendlyError(err), "error");
    }
  };

  $$(".user-role-sel").forEach((sel) => {
    sel.onchange = async () => {
      try {
        await api(`/api/users/${sel.dataset.uid}`, { method: "PATCH", json: { role: sel.value } });
        toast("User role updated", "ok");
        viewUsers();
      } catch (err) {
        toast(friendlyError(err), "error");
        viewUsers();
      }
    };
  });

  $$("[data-toggle-user]").forEach((btn) => {
    btn.onclick = () => {
      const active = btn.dataset.active === "true";
      showConfirm({
        title: `${active ? "Deactivate" : "Activate"} User?`,
        message: `${active ? "Deactivated users cannot sign in." : "Restores workspace sign-in for this user."}`,
        confirmLabel: active ? "Deactivate" : "Activate",
        danger: active,
        onConfirm: async () => {
          try {
            await api(`/api/users/${btn.dataset.toggleUser}`, {
              method: "PATCH",
              json: { is_active: !active },
            });
            toast(`User ${active ? "deactivated" : "activated"}`, "ok");
            viewUsers();
          } catch (err) {
            toast(friendlyError(err), "error");
          }
        },
      });
    };
  });
}
