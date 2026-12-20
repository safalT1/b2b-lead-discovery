/** Crisp interactive SVG charts for the SaaS dashboard. */
import { esc } from "../utils.js";

function getTooltip() {
  let tip = document.getElementById("chart-tooltip");
  if (!tip) {
    tip = document.createElement("div");
    tip.id = "chart-tooltip";
    tip.className = "chart-tooltip hidden";
    document.body.appendChild(tip);
  }
  return tip;
}

export function renderTrendChart(container, points) {
  if (!container) return;
  if (!points || !points.length) {
    container.innerHTML = `<div class="empty-state"><p class="small">No extraction history yet.</p></div>`;
    return;
  }

  const w = 640;
  const h = 210;
  const pad = { top: 18, right: 16, bottom: 28, left: 36 };
  const innerW = w - pad.left - pad.right;
  const innerH = h - pad.top - pad.bottom;

  const maxVal = Math.max(4, ...points.map((p) => p.leads_added));
  const stepX = points.length > 1 ? innerW / (points.length - 1) : innerW;

  const coords = points.map((p, i) => {
    const x = pad.left + i * stepX;
    const y = pad.top + innerH - (p.leads_added / maxVal) * innerH;
    return { x, y, ...p };
  });

  const linePath = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${(pad.top + innerH).toFixed(1)} L${coords[0].x.toFixed(1)},${(pad.top + innerH).toFixed(1)} Z`;

  const gridLines = [0, 0.25, 0.5, 0.75, 1].map((r) => {
    const y = pad.top + innerH - r * innerH;
    const val = Math.round(r * maxVal);
    return `
      <line x1="${pad.left}" y1="${y}" x2="${w - pad.right}" y2="${y}" stroke="var(--border-subtle)" stroke-dasharray="3 3" />
      <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="var(--muted)" class="tabular">${val}</text>
    `;
  }).join("");

  const labelStep = Math.max(1, Math.ceil(points.length / 6));
  const xLabels = coords
    .filter((_, i) => i % labelStep === 0 || i === coords.length - 1)
    .map((c) => {
      const label = c.date.slice(5);
      return `<text x="${c.x}" y="${h - 6}" text-anchor="middle" font-size="10.5" fill="var(--muted)" class="tabular">${esc(label)}</text>`;
    })
    .join("");

  const dots = coords
    .map(
      (c, idx) => `
      <g class="trend-pt" data-idx="${idx}">
        <rect x="${c.x - stepX / 2}" y="${pad.top}" width="${Math.max(stepX, 16)}" height="${innerH}" fill="transparent" />
        <circle cx="${c.x}" cy="${c.y}" r="3.5" fill="var(--surface)" stroke="var(--accent)" stroke-width="2" />
      </g>`
    )
    .join("");

  container.innerHTML = `
    <div class="chart-wrap">
      <svg viewBox="0 0 ${w} ${h}" class="chart-svg" role="img" aria-label="14-day lead discovery trend">
        <defs>
          <linearGradient id="trendGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.24" />
            <stop offset="100%" stop-color="var(--accent)" stop-opacity="0.01" />
          </linearGradient>
        </defs>
        ${gridLines}
        <path d="${areaPath}" fill="url(#trendGrad)" />
        <path d="${linePath}" fill="none" stroke="var(--accent)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
        ${xLabels}
        ${dots}
      </svg>
    </div>
  `;

  const tip = getTooltip();
  container.querySelectorAll(".trend-pt").forEach((g) => {
    const pt = coords[+g.dataset.idx];
    g.addEventListener("mouseenter", (e) => {
      tip.innerHTML = `<strong>${esc(pt.date)}</strong><br>${pt.leads_added} leads added · ${pt.runs_completed} runs`;
      tip.classList.remove("hidden");
      tip.style.left = `${e.clientX + 12}px`;
      tip.style.top = `${e.clientY - 12}px`;
    });
    g.addEventListener("mousemove", (e) => {
      tip.style.left = `${e.clientX + 12}px`;
      tip.style.top = `${e.clientY - 12}px`;
    });
    g.addEventListener("mouseleave", () => tip.classList.add("hidden"));
  });
}

export function renderDonutChart(container, segments, onSelect) {
  if (!container) return;
  const total = segments.reduce((acc, s) => acc + s.value, 0);
  if (!total) {
    container.innerHTML = `<div class="empty-state"><p class="small">No data yet.</p></div>`;
    return;
  }

  const size = 136;
  const r = 48;
  const cx = size / 2;
  const cy = size / 2;
  const circ = 2 * Math.PI * r;
  let offset = 0;

  const arcs = segments
    .filter((s) => s.value > 0)
    .map((s) => {
      const len = (s.value / total) * circ;
      const dash = `${len.toFixed(2)} ${(circ - len).toFixed(2)}`;
      const arc = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${s.color}" stroke-width="15" stroke-dasharray="${dash}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 ${cx} ${cy})" />`;
      offset += len;
      return arc;
    })
    .join("");

  container.innerHTML = `
    <div class="donut-layout">
      <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" style="flex-shrink:0">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--bg-subtle)" stroke-width="15" />
        ${arcs}
        <text x="${cx}" y="${cy - 2}" text-anchor="middle" font-size="18" font-weight="700" fill="var(--text)" class="tabular">${total}</text>
        <text x="${cx}" y="${cy + 14}" text-anchor="middle" font-size="10.5" fill="var(--muted)">Total</text>
      </svg>
      <div class="donut-legend">
        ${segments
          .map(
            (s) => `
          <div class="legend-item" data-seg="${esc(s.key)}">
            <div class="legend-left">
              <span class="legend-dot" style="background:${s.color}"></span>
              <span>${esc(s.label)}</span>
            </div>
            <span class="tabular" style="font-weight:600">${s.value} <span class="muted xs">(${Math.round((s.value / total) * 100)}%)</span></span>
          </div>`
          )
          .join("")}
      </div>
    </div>
  `;

  if (onSelect) {
    container.querySelectorAll(".legend-item").forEach((el) => {
      el.onclick = () => onSelect(el.dataset.seg);
    });
  }
}
