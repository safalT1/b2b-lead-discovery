/** New / Edit Extraction Campaign Modal. */
import { api } from "../api.js";
import { state } from "../state.js";
import { $, $$, COUNTRIES, esc, friendlyError } from "../utils.js";
import { toast } from "./toast.js";

const PRESETS = [
  { label: "IT in Kathmandu", name: "IT companies in Kathmandu", country: "NP", city: "Kathmandu", industry: "IT & Software", keywords: "software, web development, IT solutions", max: 50 },
  { label: "Marketing in New York", name: "Marketing agencies in New York", country: "US", city: "New York", industry: "Marketing & Advertising", keywords: "marketing agency, digital advertising, SEO", max: 50 },
  { label: "Clinics in London", name: "Healthcare clinics in London", country: "GB", city: "London", industry: "Healthcare", keywords: "medical clinic, dental, healthcare", max: 50 },
  { label: "Hotels in Sydney", name: "Hotels & Resorts in Sydney", country: "AU", city: "Sydney", industry: "Hospitality & Travel", keywords: "hotel, resort", max: 50 },
  { label: "Fintech in Singapore", name: "Fintech & Finance in Singapore", country: "SG", city: "Singapore", industry: "Finance & Accounting", keywords: "fintech, financial, accounting", max: 50 },
];

let editingCampaign = null;
let onSavedCallback = null;

export function closeExtractionModal() {
  $("#extraction-modal")?.classList.add("hidden");
  editingCampaign = null;
}

export function openExtractionModal(campaign = null, onSaved = null) {
  const modal = $("#extraction-modal");
  if (!modal) return;
  editingCampaign = campaign;
  onSavedCallback = onSaved;

  const isEdit = Boolean(campaign);
  $("#ext-modal-title").textContent = isEdit ? `Edit Extraction: ${campaign.name}` : "New Lead Extraction";
  $("#ext-modal-sub").textContent = isEdit
    ? "Update search targeting, discovery sources, or schedule."
    : "Configure target geography, industry, discovery sources, and data fields.";
  $("#ext-presets-wrap").classList.toggle("hidden", isEdit);
  $("#ext-submit-label").textContent = isEdit ? "Save Changes" : "Launch Extraction";

  // Populate selects
  $("#ext-country").innerHTML =
    `<option value="">Any / Global</option>` +
    COUNTRIES.map(([c, lbl]) => `<option value="${c}">${esc(lbl)}</option>`).join("");

  $("#ext-industry").innerHTML =
    `<option value="">Any Industry</option>` +
    (state.meta.industries || []).map((i) => `<option value="${esc(i)}">${esc(i)}</option>`).join("");

  // Populate values
  $("#ext-name").value = campaign?.name || "";
  $("#ext-country").value = campaign?.country || (isEdit ? "" : "NP");
  $("#ext-city").value = campaign?.city || "";
  $("#ext-industry").value = campaign?.industry || "";
  $("#ext-keywords").value = (campaign?.keywords || []).join(", ");
  const maxVal = campaign?.max_companies || 50;
  $("#ext-max").value = String(maxVal);
  syncMaxPills(maxVal);

  // Sources
  const srcs = state.meta.sources || {};
  const activeSrcs = new Set(campaign?.sources || ["osm"]);
  $$("#ext-sources-grid input[name=src]").forEach((cb) => {
    const val = cb.value;
    const configured = srcs[val] !== false;
    cb.disabled = !configured;
    cb.checked = configured && activeSrcs.has(val);
    cb.closest(".source-card-opt")?.classList.toggle("disabled", !configured);
  });

  // Update badge labels for Geoapify / Google Places
  updateSourceOptionBadges(srcs);

  // Seed URLs & Schedule
  $("#ext-seeds").value = (campaign?.seed_urls || []).join("\n");
  const cron = campaign?.schedule_cron || "";
  const presetCrons = ["", "0 2 * * 1", "0 2 * * *", "0 2 1 * *"];
  if (presetCrons.includes(cron)) {
    $("#ext-schedule").value = cron;
    $("#ext-custom-cron").classList.add("hidden");
    $("#ext-custom-cron").value = cron;
  } else {
    $("#ext-schedule").value = "custom";
    $("#ext-custom-cron").classList.remove("hidden");
    $("#ext-custom-cron").value = cron;
  }

  $("#ext-run-now").checked = !isEdit;
  $("#ext-run-now-wrap").classList.toggle("hidden", isEdit);

  renderFieldChecklist(campaign?.field_config?.collection_fields || state.fieldConfig.collection_fields);
  updateSummary();

  modal.classList.remove("hidden");
  $("#ext-name")?.focus();
}

function updateSourceOptionBadges(srcs) {
  const gStatus = $("#ext-src-google-status");
  if (gStatus) gStatus.textContent = srcs.google_places ? "API key active" : "Requires GOOGLE_PLACES_API_KEY";
  const geoStatus = $("#ext-src-geoapify-status");
  if (geoStatus) geoStatus.textContent = srcs.geoapify ? "API key active (Free tier 3k/day)" : "Requires GEOAPIFY_API_KEY";
}

function syncMaxPills(val) {
  $$("#ext-max-pills .preset-pill").forEach((p) => {
    p.classList.toggle("active", +p.dataset.val === +val);
  });
}

function renderFieldChecklist(selectedIds) {
  const box = $("#ext-fields-grid");
  if (!box) return;
  const active = new Set(selectedIds || []);
  box.innerHTML = (state.fieldDefs || [])
    .map((f) => {
      const req = Boolean(f.required || f.id === "name" || f.id === "website");
      const checked = req || active.has(f.id);
      return `
      <label class="check-tile" title="${esc(f.description || "")}">
        <input type="checkbox" name="ext_field" value="${esc(f.id)}" ${checked ? "checked" : ""} ${req ? "disabled checked" : ""}>
        <span>${esc(f.label)}</span>
      </label>`;
    })
    .join("");
  box.querySelectorAll("input").forEach((cb) => cb.addEventListener("change", updateSummary));
}

function updateSummary() {
  const el = $("#ext-summary-text");
  if (!el) return;
  const country = $("#ext-country")?.value || "";
  const city = $("#ext-city")?.value.trim() || "";
  const industry = $("#ext-industry")?.value || "All Industries";
  const max = $("#ext-max")?.value || "50";
  const srcs = $$("#ext-sources-grid input[name=src]:checked").map((cb) => cb.value.toUpperCase());
  const seeds = ($("#ext-seeds")?.value || "").split(/\s+/).filter(Boolean);
  if (seeds.length && !srcs.includes("MANUAL")) srcs.push("MANUAL");
  const fieldsCount = $$("#ext-fields-grid input:checked").length;
  const loc = [city, country].filter(Boolean).join(", ") || "Global / Seed URLs";
  el.innerHTML = `Up to <strong>${esc(max)} companies</strong> in <strong>${esc(loc)}</strong> · ${esc(industry)} · Sources: <strong>${esc(srcs.join(" + ") || "OSM")}</strong> · ${fieldsCount} fields`;
}

export function initExtractionModal(onCreatedOrSaved) {
  $("#ext-modal-close")?.addEventListener("click", closeExtractionModal);
  $("#ext-cancel")?.addEventListener("click", closeExtractionModal);
  $("#ext-modal-backdrop")?.addEventListener("click", closeExtractionModal);

  // Render presets
  const presetsBox = $("#ext-presets");
  if (presetsBox) {
    presetsBox.innerHTML = PRESETS.map(
      (p, idx) => `<button type="button" class="preset-pill" data-preset="${idx}">${esc(p.label)}</button>`
    ).join("");
    presetsBox.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.onclick = () => {
        const p = PRESETS[+btn.dataset.preset];
        $("#ext-name").value = p.name;
        $("#ext-country").value = p.country;
        $("#ext-city").value = p.city;
        $("#ext-industry").value = p.industry;
        $("#ext-keywords").value = p.keywords;
        $("#ext-max").value = String(p.max);
        syncMaxPills(p.max);
        updateSummary();
      };
    });
  }

  // Max companies pills + custom input
  $$("#ext-max-pills .preset-pill").forEach((btn) => {
    btn.onclick = () => {
      $("#ext-max").value = btn.dataset.val;
      syncMaxPills(btn.dataset.val);
      updateSummary();
    };
  });
  $("#ext-max")?.addEventListener("input", (e) => {
    syncMaxPills(e.target.value);
    updateSummary();
  });

  // Live summary triggers
  ["#ext-country", "#ext-city", "#ext-industry", "#ext-seeds"].forEach((s) => {
    $(s)?.addEventListener("input", updateSummary);
    $(s)?.addEventListener("change", updateSummary);
  });
  $$("#ext-sources-grid input[name=src]").forEach((cb) => cb.addEventListener("change", updateSummary));

  // Field quick buttons
  $("#ext-fields-all")?.addEventListener("click", () => {
    $$("#ext-fields-grid input").forEach((cb) => (cb.checked = true));
    updateSummary();
  });
  $("#ext-fields-default")?.addEventListener("click", () => {
    const def = new Set(state.fieldConfig.collection_fields || []);
    $$("#ext-fields-grid input").forEach((cb) => {
      if (!cb.disabled) cb.checked = def.has(cb.value);
    });
    updateSummary();
  });

  // Schedule dropdown
  $("#ext-schedule")?.addEventListener("change", (e) => {
    const custom = $("#ext-custom-cron");
    if (e.target.value === "custom") {
      custom.classList.remove("hidden");
      custom.focus();
    } else {
      custom.classList.add("hidden");
      custom.value = e.target.value;
    }
  });

  // Submit
  $("#extraction-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#ext-submit");
    btn.disabled = true;

    const sources = $$("#ext-sources-grid input[name=src]:checked").map((cb) => cb.value);
    const seedUrls = String($("#ext-seeds").value || "")
      .split(/\s+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (seedUrls.length && !sources.includes("manual")) sources.push("manual");
    if (!sources.length) sources.push("osm");

    const schedSel = $("#ext-schedule").value;
    const scheduleCron = (schedSel === "custom" ? $("#ext-custom-cron").value : schedSel).trim() || null;

    const collFields = $$("#ext-fields-grid input:checked").map((cb) => cb.value);
    const payload = {
      name: $("#ext-name").value.trim(),
      country: $("#ext-country").value || null,
      city: $("#ext-city").value.trim() || null,
      industry: $("#ext-industry").value || null,
      keywords: $("#ext-keywords").value
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      max_companies: Math.min(5000, Math.max(1, parseInt($("#ext-max").value, 10) || 50)),
      sources,
      seed_urls: seedUrls,
      schedule_cron: scheduleCron,
      field_config: { collection_fields: collFields },
    };

    try {
      if (editingCampaign) {
        await api(`/api/campaigns/${editingCampaign.id}`, { method: "PATCH", json: payload });
        toast("Campaign updated", "ok");
      } else {
        const created = await api("/api/campaigns", { method: "POST", json: payload });
        if ($("#ext-run-now").checked) {
          try {
            await api(`/api/campaigns/${created.id}/run`, { method: "POST" });
            toast("Extraction started! Discovering companies...", "ok");
          } catch (runErr) {
            toast(`Campaign saved (${friendlyError(runErr)})`, "info");
          }
        } else {
          toast("Campaign created", "ok");
        }
      }
      const cb = onSavedCallback || onCreatedOrSaved;
      closeExtractionModal();
      cb?.();
    } catch (err) {
      toast(friendlyError(err), "error");
    } finally {
      btn.disabled = false;
    }
  });
}
