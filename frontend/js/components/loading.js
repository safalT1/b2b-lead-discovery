/** Skeleton placeholders so pages show progress instead of a blank screen. */

const card = (lines = 3) => `
  <div class="skeleton-card">
    <div class="skeleton skeleton-line w40"></div>
    ${Array.from({ length: lines }, (_, i) => `<div class="skeleton skeleton-line ${i % 2 ? "w80" : "w100"}"></div>`).join("")}
  </div>`;

export function skeletonPage({ kpis = 4, cards = 2 } = {}) {
  return `
    <div class="page-header">
      <div style="width:100%;">
        <div class="skeleton skeleton-line w30 lg"></div>
        <div class="skeleton skeleton-line w50"></div>
      </div>
    </div>
    ${kpis ? `<div class="kpi-grid">${Array.from({ length: kpis }, () => card(2)).join("")}</div>` : ""}
    <div class="content-grid-2">${Array.from({ length: cards }, () => `<div class="card">${card(4)}</div>`).join("")}</div>
  `;
}

export function skeletonRows(count = 8, columns = 6) {
  return `
    <table class="skeleton-table" aria-hidden="true">
      <tbody>
        ${Array.from(
          { length: count },
          () =>
            `<tr>${Array.from({ length: columns }, (_, c) => `<td><div class="skeleton skeleton-line ${c === 0 ? "w80" : "w60"}"></div></td>`).join("")}</tr>`
        ).join("")}
      </tbody>
    </table>`;
}

export function spinner(label = "Loading...") {
  return `<div class="loading-inline"><span class="spinner" aria-hidden="true"></span><span>${label}</span></div>`;
}

/** Small inline spinner for buttons that are waiting on a request. */
export function busy(button, on = true, label = null) {
  if (!button) return;
  if (on) {
    button.dataset.label = button.innerHTML;
    button.disabled = true;
    button.innerHTML = `<span class="spinner sm" aria-hidden="true"></span>${label ? `<span>${label}</span>` : ""}`;
  } else {
    button.disabled = false;
    if (button.dataset.label) button.innerHTML = button.dataset.label;
  }
}
