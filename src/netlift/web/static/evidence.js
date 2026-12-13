// Model evidence: the served model from GET /model/info, and the table from evidence.json.
"use strict";

const NAMES = {
  uplift_forest: "Uplift forest (champion)",
  t_learner: "T-learner",
  x_learner: "X-learner",
  response_model: "Response model (baseline)",
};
const METRICS = [
  ["qini", "Qini", 4],
  ["auuc", "AUUC", 5],
  ["uplift_at_10", "uplift@10%", 5],
  ["uplift_at_20", "uplift@20%", 5],
  ["uplift_at_30", "uplift@30%", 5],
];

function cell(entry, digits) {
  if (!entry) return "<td>–</td>";
  return `<td class="num">${NetLift.number(entry.value, digits)}<br><span class="note">[${NetLift.number(entry.ci_low, digits)}, ${NetLift.number(entry.ci_high, digits)}]</span></td>`;
}

function table(element, block) {
  const head = `<thead><tr><th>Model</th>${METRICS.map(([, label]) => `<th>${label}</th>`).join("")}</tr></thead>`;
  const body = Object.entries(block).map(([model, metrics]) =>
    `<tr><th>${NetLift.escape(NAMES[model] || model)}</th>${METRICS.map(([key, , digits]) => cell(metrics[key], digits)).join("")}</tr>`,
  ).join("");
  element.innerHTML = `${head}<tbody>${body}</tbody>`;
}

async function served() {
  try {
    const response = await fetch("/model/info", { headers: { Accept: "application/json" } });
    const info = await response.json();
    const mock = info.is_mock ? " This is the T45 mock, not a trained model." : "";
    $served.textContent = `${info.model_version}, trained ${info.training_date || "–"}, source ${info.source}.${mock}`;
  } catch (error) {
    $served.textContent = "The API is not reachable.";
  }
}

async function evidence() {
  const note = document.getElementById("table-note");
  try {
    const response = await fetch("evidence.json");
    if (!response.ok) throw new Error(`evidence.json answered ${response.status}`);
    const data = await response.json();
    const b = data.bootstrap || {};
    note.textContent =
      `Split: ${data.split}. ${data.library}. ${b.n_resamples} within-arm bootstrap resamples, seed ${b.seed}, ` +
      `95% percentile intervals in brackets. Copied by script from ${data.source} ` +
      `(SHA-256 ${data.source_sha256.slice(0, 12)}…). Preliminary until T70.`;
    table(document.getElementById("metrics"), data.metrics);
    charts(data.metrics);
    table(document.getElementById("differences"), data.differences_vs_forest);
  } catch (error) {
    note.textContent = `The table is not available: ${error.message}.`;
  }
}

const COLORS = {
  uplift_forest: "#2563eb",
  t_learner: "#0f766e",
  x_learner: "#9333ea",
  response_model: "#98a2b3",
};

// Dot-and-interval charts drawn from evidence.json only. Plain SVG, no library.
function charts(metrics) {
  const models = Object.keys(metrics);
  const svg = (w, h, inner) => `<svg class="chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMinYMin meet">${inner}</svg>`;
  const qini = document.getElementById("chart-qini");
  if (qini) {
    const W = 760, left = 210, right = 70, row = 46, H = models.length * row + 40;
    const top = Math.max(...models.map((m) => metrics[m].qini ? metrics[m].qini.ci_high : 0)) * 1.1;
    const x = (v) => left + (Math.max(0, v) / top) * (W - left - right);
    const ticks = [0, 0.05, 0.1, 0.15, 0.2].filter((t) => t <= top);
    let inner = `<g class="grid">${ticks.map((t) => `<line x1="${x(t)}" x2="${x(t)}" y1="6" y2="${H - 26}"/><text x="${x(t)}" y="${H - 8}" text-anchor="middle">${t.toFixed(2)}</text>`).join("")}</g>`;
    models.forEach((m, i) => {
      const q = metrics[m].qini;
      if (!q) return;
      const y = 24 + i * row;
      const c = COLORS[m] || "#344054";
      inner += `<text x="0" y="${y + 4}" style="font-weight:${m === "uplift_forest" ? 700 : 500};fill:#101828">${NetLift.escape(NAMES[m] || m)}</text>
        <line x1="${x(q.ci_low)}" x2="${x(q.ci_high)}" y1="${y}" y2="${y}" stroke="${c}" stroke-width="6" stroke-linecap="round" opacity="0.3"/>
        <circle cx="${x(q.value)}" cy="${y}" r="7" fill="${c}" stroke="#fff" stroke-width="2"/>
        <text x="${x(q.ci_high) + 12}" y="${y + 4}" style="font-weight:600">${NetLift.number(q.value, 3)}</text>`;
    });
    qini.innerHTML = svg(W, H, inner);
  }
  const atk = document.getElementById("chart-k");
  if (atk) {
    const keys = [["uplift_at_10", "Top 10%"], ["uplift_at_20", "Top 20%"], ["uplift_at_30", "Top 30%"]];
    const W = 760, H = 300, left = 56, right = 20, top = 16, bottom = 40;
    const max = Math.max(...models.flatMap((m) => keys.map(([k]) => metrics[m][k] ? metrics[m][k].ci_high : 0))) * 1.12;
    const min = Math.min(0, ...models.flatMap((m) => keys.map(([k]) => metrics[m][k] ? metrics[m][k].ci_low : 0)));
    const y = (v) => top + (1 - (v - min) / (max - min)) * (H - top - bottom);
    const band = (W - left - right) / keys.length;
    const step = band / (models.length + 1);
    const ticks = [];
    for (let t = 0; t <= max; t += 0.002) ticks.push(t);
    let inner = `<g class="grid">${ticks.map((t) => `<line x1="${left}" x2="${W - right}" y1="${y(t)}" y2="${y(t)}"/><text x="${left - 8}" y="${y(t) + 4}" text-anchor="end">${(t * 100).toFixed(1)} pp</text>`).join("")}</g>`;
    inner += `<line class="zero" x1="${left}" x2="${W - right}" y1="${y(0)}" y2="${y(0)}"/>`;
    keys.forEach(([k, label], j) => {
      inner += `<text x="${left + band * j + band / 2}" y="${H - 12}" text-anchor="middle" style="font-weight:600;fill:#101828">${label}</text>`;
      models.forEach((m, i) => {
        const e = metrics[m][k];
        if (!e) return;
        const cx = left + band * j + step * (i + 1);
        const c = COLORS[m] || "#344054";
        inner += `<line x1="${cx}" x2="${cx}" y1="${y(e.ci_low)}" y2="${y(e.ci_high)}" stroke="${c}" stroke-width="6" stroke-linecap="round" opacity="0.3"/>
          <circle cx="${cx}" cy="${y(e.value)}" r="6" fill="${c}" stroke="#fff" stroke-width="2"><title>${NetLift.escape(NAMES[m] || m)}, ${label}: ${NetLift.number(e.value * 100, 2)} pp (95% interval ${NetLift.number(e.ci_low * 100, 2)} to ${NetLift.number(e.ci_high * 100, 2)})</title></circle>`;
      });
    });
    atk.innerHTML = svg(W, H, inner);
    document.getElementById("legend").innerHTML = models.map((m) => `<span><i style="background:${COLORS[m] || "#344054"}"></i>${NetLift.escape(NAMES[m] || m)}</span>`).join("");
  }
}

const $served = document.getElementById("served");
document.addEventListener("DOMContentLoaded", () => {
  served();
  evidence();
});
