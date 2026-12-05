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
    table(document.getElementById("differences"), data.differences_vs_forest);
  } catch (error) {
    note.textContent = `The table is not available: ${error.message}.`;
  }
}

const $served = document.getElementById("served");
document.addEventListener("DOMContentLoaded", () => {
  served();
  evidence();
});
