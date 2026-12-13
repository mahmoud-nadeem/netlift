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
      `(SHA-256 ${data.source_sha256.slice(0, 12)}…). The locked test result is in the section below.`;
    table(document.getElementById("metrics"), data.metrics);
    charts(data.metrics);
    table(document.getElementById("differences"), data.differences_vs_forest);
    if (data.locked_test) locked(data.locked_test);
  } catch (error) {
    note.textContent = `The table is not available: ${error.message}.`;
  }
}

// The locked test split: every number from evidence.json's locked_test block.
const VERDICTS = {
  INCONCLUSIVE: "inconclusive",
  RESPONSE_BETTER: "the response model did better",
  UPLIFT_BETTER: "the uplift model did better",
};

function ci(e, digits) {
  return `${NetLift.number(e.value, digits)} [${NetLift.number(e.ci_low, digits)}, ${NetLift.number(e.ci_high, digits)}]`;
}

function pp(e) {
  const f = (v) => `${v > 0 ? "+" : ""}${NetLift.number(v * 100, 2)}`;
  return `${f(e.value)} pp<br><span class="note">[${f(e.ci_low)}, ${f(e.ci_high)}]</span>`;
}

function side(e) {
  if (e.ci_low > 0) return "above zero";
  if (e.ci_high < 0) return "below zero";
  return "contains zero";
}

function locked(lt) {
  const b = lt.bootstrap;
  document.getElementById("locked-note").textContent =
    `${NetLift.number(lt.rows, 0)} rows, ${b.n_resamples} within-arm bootstrap resamples, seed ${b.seed}, ` +
    `${Math.round(b.confidence_level * 100)}% percentile intervals in brackets. Copied by script from ${lt.source} ` +
    `(SHA-256 ${lt.source_sha256.slice(0, 12)}…). The split was opened once; it is not scored again.`;
  const forest = lt.metrics.uplift_forest.qini;
  const response = lt.metrics.response_model.qini;
  const d = lt.response_minus_champion_qini;
  const qiniSentence = d.ci_low > 0
    ? "the response model's Qini was higher than the champion's"
    : d.ci_high < 0 ? "the response model's Qini was lower than the champion's" : "the response model's and the champion's Qini could not be told apart";
  const k1 = lt.K1;
  const others = lt.K1_other_k.map((o) => `at the top ${Math.round(o.k * 100)}%, ${VERDICTS[o.verdict] || o.verdict}`).join("; ");
  document.getElementById("locked-statement").textContent =
    `On the locked test split, ${qiniSentence}: ${NetLift.number(response.value, 4)} against ${NetLift.number(forest.value, 4)}, ` +
    `a difference of ${ci(d, 4)} (its interval ${side(d)}). K1, the registered comparison at the top ${Math.round(k1.k * 100)}% ` +
    `(${NetLift.number(k1.contacts, 0)} contacts), is ${VERDICTS[k1.verdict] || k1.verdict}: the T-learner minus the response model is ` +
    `${ci(k1.difference, 1)} incremental conversions, an interval that ${side(k1.difference)}.` +
    (others ? ` The sensitivity checks, not the registered verdict: ${others}.` : "");
  const k2 = lt.K2;
  document.getElementById("locked-k2").textContent =
    `K2 ${k2.met ? "is met" : "is not met"}: the champion's Qini ${ci(k2.qini, 4)} (interval ${side(k2.qini)}) ` +
    `and AUUC ${ci(k2.auuc, 5)} (interval ${side(k2.auuc)}).`;
  table(document.getElementById("locked-metrics"), lt.metrics);

  const inside = lt.deciles.filter((r) => r.validation_inside_test_interval);
  const outside = lt.deciles.filter((r) => !r.validation_inside_test_interval).map((r) => r.decile);
  document.getElementById("locked-deciles-note").textContent =
    "The champion's ranking, cut into ten groups on validation; each group's uplift measured on validation and again on test. " +
    "Whether the validation uplift falls inside the test interval is a descriptive check chosen after the opening, " +
    "not a pre-registered criterion. " +
    `${inside.length} of ${lt.deciles.length} validation uplifts fall inside the test interval` +
    (outside.length ? `; outside: group${outside.length > 1 ? "s" : ""} ${outside.join(", ")}.` : ".");
  document.getElementById("locked-deciles").innerHTML =
    "<thead><tr><th>Group</th><th>Validation uplift</th><th>Test uplift</th><th>Validation inside the test interval (descriptive, chosen after the opening)</th></tr></thead><tbody>" +
    lt.deciles.map((r) => `<tr><th>${r.decile}</th><td class="num">${pp(r.validation)}</td><td class="num">${pp(r.test)}</td>` +
      `<td>${r.validation_inside_test_interval ? "Yes" : "No"}</td></tr>`).join("") + "</tbody>";

  const p = lt.profit;
  const money = (v) => `${p.currency} ${v < 0 ? "−" : ""}${NetLift.number(Math.abs(v), 0)}`;
  const zero = p.scenarios.filter((s) => side(s.champion_profit_max_minus_response_top_k) === "contains zero")
    .map((s) => s.impressions_per_contact);
  document.getElementById("locked-profit-note").textContent =
    `Incremental profit of the champion's profit-maximising rule minus contacting the top ${Math.round(p.k * 100)}% by purchase likelihood, ` +
    `paired on the same resamples, at a margin of ${p.currency} ${NetLift.number(p.margin_per_conversion, 2)} per conversion. ` +
    "The profit rule contacts far fewer customers (see the table), so the difference reflects where it stops contacting " +
    "as well as how it ranks." +
    (zero.length ? ` At ${zero.join(" and ")} impressions per contact the interval contains zero.` : "");
  document.getElementById("locked-profit").innerHTML =
    `<thead><tr><th>Impressions per contact</th><th>Cost per contact</th><th>Contacts: profit rule</th><th>Contacts: top ${Math.round(p.k * 100)}%</th><th>Profit rule minus top ${Math.round(p.k * 100)}%</th></tr></thead><tbody>` +
    p.scenarios.map((s) => {
      const e = s.champion_profit_max_minus_response_top_k;
      return `<tr><th>${s.impressions_per_contact}</th><td class="num">${p.currency} ${NetLift.number(s.cost_per_contact, 4)}</td>` +
        `<td class="num">${NetLift.number(s.contacts.champion_profit_max, 0)}</td><td class="num">${NetLift.number(s.contacts.response_top_k, 0)}</td>` +
        `<td class="num">${money(e.value)}<br><span class="note">[${money(e.ci_low)}, ${money(e.ci_high)}]</span></td></tr>`;
    }).join("") + "</tbody>";
}

const COLORS = {
  uplift_forest: "#d62839",
  t_learner: "#0b1f3a",
  x_learner: "#3b82f6",
  response_model: "#94a3b8",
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
      const c = COLORS[m] || "#2a3b57";
      inner += `<text x="0" y="${y + 4}" style="font-weight:${m === "uplift_forest" ? 700 : 500};fill:#0b1f3a">${NetLift.escape(NAMES[m] || m)}</text>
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
      inner += `<text x="${left + band * j + band / 2}" y="${H - 12}" text-anchor="middle" style="font-weight:600;fill:#0b1f3a">${label}</text>`;
      models.forEach((m, i) => {
        const e = metrics[m][k];
        if (!e) return;
        const cx = left + band * j + step * (i + 1);
        const c = COLORS[m] || "#2a3b57";
        inner += `<line x1="${cx}" x2="${cx}" y1="${y(e.ci_low)}" y2="${y(e.ci_high)}" stroke="${c}" stroke-width="6" stroke-linecap="round" opacity="0.3"/>
          <circle cx="${cx}" cy="${y(e.value)}" r="6" fill="${c}" stroke="#fff" stroke-width="2"><title>${NetLift.escape(NAMES[m] || m)}, ${label}: ${NetLift.number(e.value * 100, 2)} pp (95% interval ${NetLift.number(e.ci_low * 100, 2)} to ${NetLift.number(e.ci_high * 100, 2)})</title></circle>`;
      });
    });
    atk.innerHTML = svg(W, H, inner);
    document.getElementById("legend").innerHTML = models.map((m) => `<span><i style="background:${COLORS[m] || "#2a3b57"}"></i>${NetLift.escape(NAMES[m] || m)}</span>`).join("");
  }
}

const $served = document.getElementById("served");
document.addEventListener("DOMContentLoaded", () => {
  served();
  evidence();
});
