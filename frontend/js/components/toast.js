/** Toast notification helper. */
import { $, esc } from "../utils.js";

let timer = null;

export function toast(message, type = "info") {
  const el = $("#toast");
  if (!el) return;
  el.className = `toast ${type}`;
  const icon = type === "ok" || type === "success" ? "✓" : type === "error" ? "!" : "i";
  el.innerHTML = `<span class="badge ${type === "error" ? "bad" : type === "ok" || type === "success" ? "ok" : "accent"}" style="padding:1px 6px;">${icon}</span><span>${esc(message)}</span>`;
  el.classList.remove("hidden");
  clearTimeout(timer);
  timer = setTimeout(() => el.classList.add("hidden"), 4000);
}
