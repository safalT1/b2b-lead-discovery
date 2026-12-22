/** Discovery Sources & Field Capability Matrix View. */
import { apiCached } from "../api.js";
import { skeletonPage } from "../components/loading.js";
import { can, state } from "../state.js";
import { $, esc } from "../utils.js";
import { openExtractionModal } from "../components/extractionModal.js";

function capabilityBadge(mode) {
  if (!mode) return `<span class="muted">—</span>`;
  if (mode === "direct" || mode === "direct_and_crawl") return `<span class="badge ok">Direct</span>`;
  if (mode === "website_crawl" || mode === "crawl_classifier" || mode === "system_mx") {
    return `<span class="badge info">Deep Crawl</span>`;
  }
  return `<span class="badge">${esc(mode.replace(/_/g, " "))}</span>`;
}

export async function viewSources() {
  const main = $("#main");
  const token = state.viewToken;
  main.innerHTML = skeletonPage({ kpis: 0, cards: 4 });
  const [sources, fieldsResp] = await Promise.all([
    apiCached("/api/settings/sources", 120000),
    apiCached("/api/settings/fields", 60000),
  ]);
  if (token !== state.viewToken) return;
  const defs = fieldsResp.definitions || state.fieldDefs || [];

  $("#main").innerHTML = `
    <div class="page-header">
      <div>
        <h1>Discovery Sources</h1>
        <p>Free open business directories, optional commercial APIs, and autonomous crawler capabilities.</p>
      </div>
      <div class="page-actions">
        ${can("sales") ? `<button class="btn primary" id="src-launch-btn">+ New Extraction</button>` : ""}
      </div>
    </div>

    <div class="sources-grid" style="margin-bottom:20px;">
      ${sources
        .map(
          (s) => `
        <div class="card">
          <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px;margin-bottom:8px;">
            <div>
              <strong style="font-size:15px;">${esc(s.name)}</strong>
              <div class="xs muted mono" style="margin-top:2px;">${esc(s.id)} · ${esc(s.cost)}</div>
            </div>
            <span class="badge ${s.is_configured ? "ok" : "warn"}">
              ${s.is_configured ? "Ready" : "Key Needed"}
            </span>
          </div>
          <p class="small muted" style="margin-bottom:12px;">${esc(s.description)}</p>
          <div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:10px;">
            ${(s.direct_fields || []).map((f) => `<span class="badge">${esc(f)}</span>`).join("")}
          </div>
          <div class="xs muted">${esc(s.notes || "")}</div>
        </div>`
        )
        .join("")}
    </div>

    <div class="card">
      <div class="card-head">
        <div>
          <h2>Field Capability Matrix</h2>
          <p>How each field is sourced directly from discovery providers or enriched by the website crawler.</p>
        </div>
      </div>
      <div class="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Field</th>
              <th>Category</th>
              <th style="text-align:center;">OpenStreetMap</th>
              <th style="text-align:center;">Wikidata</th>
              <th style="text-align:center;">Geoapify</th>
              <th style="text-align:center;">Google Places</th>
              <th style="text-align:center;">Manual / CSV</th>
            </tr>
          </thead>
          <tbody>
            ${defs
              .map((f) => {
                const sup = f.supported_sources || {};
                return `
                <tr>
                  <td>
                    <strong>${esc(f.label)}</strong>
                    <code>${esc(f.id)}</code>
                  </td>
                  <td><span class="badge">${esc(f.category_label || f.category)}</span></td>
                  <td style="text-align:center;">${capabilityBadge(sup.osm)}</td>
                  <td style="text-align:center;">${capabilityBadge(sup.wikidata)}</td>
                  <td style="text-align:center;">${capabilityBadge(sup.geoapify)}</td>
                  <td style="text-align:center;">${capabilityBadge(sup.google_places)}</td>
                  <td style="text-align:center;">${capabilityBadge(sup.manual)}</td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  $("#src-launch-btn")?.addEventListener("click", () =>
    openExtractionModal(null, () => {
      location.hash = "#/campaigns";
    })
  );
}
