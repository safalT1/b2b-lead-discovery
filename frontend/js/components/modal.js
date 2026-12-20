/** Reusable Confirm Dialog & Add Website Modal. */
import { $ } from "../utils.js";
import { api } from "../api.js";
import { toast } from "./toast.js";

export function showConfirm({ title, message, confirmLabel = "Confirm", danger = true, onConfirm }) {
  const overlay = $("#confirm-modal");
  if (!overlay) return;
  $("#confirm-title").textContent = title;
  $("#confirm-message").textContent = message;
  const btn = $("#confirm-ok");
  btn.textContent = confirmLabel;
  btn.className = danger ? "btn danger" : "btn primary";
  btn.onclick = async () => {
    overlay.classList.add("hidden");
    await onConfirm?.();
  };
  $("#confirm-cancel").onclick = () => overlay.classList.add("hidden");
  $("#confirm-backdrop").onclick = () => overlay.classList.add("hidden");
  overlay.classList.remove("hidden");
}

export function openAddLeadModal(onCreated) {
  const overlay = $("#add-lead-modal");
  if (!overlay) return;
  const form = $("#add-lead-form");
  form.reset();
  $("#add-lead-error").textContent = "";

  const close = () => overlay.classList.add("hidden");
  $("#add-lead-close").onclick = close;
  $("#add-lead-cancel").onclick = close;
  $("#add-lead-backdrop").onclick = close;

  form.onsubmit = async (e) => {
    e.preventDefault();
    const btn = $("#add-lead-submit");
    const errEl = $("#add-lead-error");
    errEl.textContent = "";
    btn.disabled = true;
    const fd = new FormData(form);
    try {
      const lead = await api("/api/leads", {
        method: "POST",
        json: {
          website: String(fd.get("website") || "").trim(),
          name: String(fd.get("name") || "").trim() || null,
          country: String(fd.get("country") || "").trim().toUpperCase() || null,
        },
      });
      toast("Company added and crawled", "ok");
      close();
      onCreated?.(lead);
    } catch (err) {
      errEl.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  };

  overlay.classList.remove("hidden");
  $("#add-lead-website")?.focus();
}
