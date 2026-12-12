// Campaign planner: sends the customers to POST /score/batch and shows the plan.
// The request body and the stale-result guard are in planner-core.js (tested in Node).
"use strict";

const FEATURES = ["f0", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11"];
const SHOWN_ROWS = 200;
const gate = PlannerCore.createGate();
const state = { text: null, sourceLabel: "", result: null, filter: "all", ordered: [], sort: "uplift", dir: -1 };
const LABELS = { contact: "Contact", suppress: "Suppress", no_action: "No action" };
const ICONS = { contact: "i-check", suppress: "i-xcircle", no_action: "i-minus" };
const VERDICTS = {
  confident: "Confident",
  insufficient_evidence: "Insufficient evidence",
  insufficient_control_data: "Insufficient control data",
};

const $ = (id) => document.getElementById(id);

// Synthetic rows only: random numbers in the range of the Criteo features. Not customers.
function syntheticCsv(count) {
  const ranges = [
    [12, 27], [10, 16], [8, 9], [3, 5], [10, 11], [3, 5],
    [-9, 0], [3, 5], [3.5, 4], [12, 26], [5, 7], [-1, 0],
  ];
  const lines = [["customer_id", ...FEATURES].join(",")];
  for (let i = 0; i < count; i += 1) {
    const values = ranges.map(([low, high]) => (low + Math.random() * (high - low)).toFixed(4));
    lines.push([`synthetic-${String(i + 1).padStart(4, "0")}`, ...values].join(","));
  }
  return lines.join("\n") + "\n";
}

// Any change of input makes the shown result stale: clear it, disable the download,
// and invalidate a request still in flight (its response will be ignored).
function invalidate() {
  gate.next();
  state.result = null;
  $("results").hidden = true;
  $("empty").hidden = false;
  $("download").disabled = true;
}

function pill(recommendation) {
  const key = LABELS[recommendation] ? recommendation : "";
  const icon = key ? `<svg class="i"><use href="#${ICONS[key]}"/></svg>` : "";
  return `<span class="pill ${NetLift.escape(recommendation)}">${icon}${NetLift.escape(LABELS[recommendation] || recommendation)}</span>`;
}

function setInput(text, label) {
  invalidate();
  state.text = text;
  state.sourceLabel = label;
  const count = PlannerCore.rowCount(text);
  $("source").textContent = `${count.toLocaleString("en-US")} customers loaded: ${label}.`;
  $("plan").disabled = false;
  $("error").textContent = "";
}

function stat(label, value, estimate, digits = 2, key = false) {
  const ci = estimate ? `<div class="ci">${NetLift.interval(estimate, digits)}</div>` : "";
  return `<div class="stat${key ? " key" : ""}"><div class="label">${label}</div><div class="value">${value}</div>${ci}</div>`;
}

function showError(body, status) {
  const error = body && body.error ? body.error : null;
  if (!error) {
    $("error").textContent = `The API answered ${status}.`;
    return;
  }
  const details = (error.details || [])
    .map((item) => `• ${(item.location || []).join(" / ")}: ${item.message}`)
    .join("\n");
  $("error").textContent = `${error.message}${details ? "\n" + details : ""}`;
}

function render(body) {
  state.result = body;
  const { summary, rows, plan } = body;
  const mock = summary.is_mock;
  $("results").hidden = false;
  $("empty").hidden = true;
  const warnings = (summary.warnings || []).map((w) => `⚠ ${w}`).join(" ");
  $("result-note").textContent =
    `${mock ? "MOCK: " : ""}${summary.message} Model ${summary.model_version}. ` +
    `Data: ${state.sourceLabel}. ${warnings}`;

  if (plan) {
    const c = plan.assumptions;
    $("stats").innerHTML = [
      stat("Customers contacted", plan.contacts.toLocaleString("en-US")),
      stat("Expected incremental conversions", NetLift.number(plan.incremental_conversions.value, 2), plan.incremental_conversions),
      stat("Expected incremental revenue", NetLift.number(plan.incremental_revenue.value), plan.incremental_revenue),
      stat("Contact cost", NetLift.number(plan.contact_cost_total)),
      stat("Offer cost (expected)", NetLift.number(plan.offer_cost_total.value), plan.offer_cost_total),
      stat("Total cost (expected)", NetLift.number(plan.total_cost.value), plan.total_cost),
      stat("Expected profit", NetLift.number(plan.profit.value), plan.profit, 2, true),
    ].join("");
    $("stats").insertAdjacentHTML(
      "beforeend",
      `<p class="note" style="grid-column: 1 / -1">${mock ? "MOCK. " : ""}Your assumptions: ` +
      `cost per contact ${c.contact_cost}, offer cost per redemption ${c.offer_cost}, ` +
      `margin per conversion ${c.conversion_margin}${c.budget !== null ? `, budget ${c.budget}` : ""}. ` +
      `${plan.interval_method}</p>`,
    );
  } else {
    $("stats").innerHTML =
      `<p class="note">No plan: ${NetLift.escape((summary.warnings || []).join(" ") || "the API returned none.")}</p>`;
  }

  const byAction = {};
  rows.forEach((row) => { byAction[row.recommendation] = (byAction[row.recommendation] || 0) + 1; });
  const total = rows.length || 1;
  $("mix").innerHTML = ["contact", "no_action", "suppress"]
    .map((key) => `<span class="${key}" style="width:${((byAction[key] || 0) / total) * 100}%"></span>`).join("");
  const counts = summary.verdict_counts || {};
  $("verdicts").innerHTML =
    Object.entries(byAction).map(([key, n]) => `${pill(key)}<span class="note">${n.toLocaleString("en-US")}</span>`).join(" ") +
    `<span class="note" style="margin-left:auto">Evidence: ${Object.entries(counts)
      .map(([verdict, n]) => `${NetLift.escape(VERDICTS[verdict] || verdict)} ${n.toLocaleString("en-US")}`).join(" · ")}</span>`;

  state.ordered = [...rows];
  sortRows();
  renderRows();
  $("download").disabled = !plan;
}

function renderRows() {
  if (!state.result) return;
  const plan = state.result.plan;
  const list = state.ordered.filter((row) => state.filter === "all" || row.recommendation === state.filter);
  $("rows").innerHTML = list.slice(0, SHOWN_ROWS).map((row) => `
    <tr>
      <td>${NetLift.escape(row.customer_id)}</td>
      <td class="num">${NetLift.number(row.uplift_score, 5)}</td>
      <td class="num">${row.decile}</td>
      <td>${pill(row.recommendation)}</td>
      <td>${plan ? (row.selected ? "Yes" : "No") : "–"}</td>
      <td><button type="button" class="link" data-explain="${state.ordered.indexOf(row)}">Explain</button></td>
      <td class="reason" title="${NetLift.escape(row.reason)}">${NetLift.escape(row.reason)}</td>
    </tr>`).join("") || `<tr><td colspan="7" class="note">No customers with this decision.</td></tr>`;
  $("rows-note").textContent = list.length > SHOWN_ROWS
    ? `Showing the first ${SHOWN_ROWS} of ${list.length.toLocaleString("en-US")} in this order. The download has every contacted customer.`
    : "";
}

// The explain panel uses only what the API returned for this customer.
function explain(row) {
  const { summary, plan } = state.result;
  const mock = summary.is_mock;
  const pp = (value) => `${value >= 0 ? "+" : ""}${NetLift.number(value * 100, 2)} pp`;
  const [low, high] = row.uplift_ci_95 || [null, null];
  const position = low === null ? "unknown" : low > 0 ? "lies above zero" : high < 0 ? "lies below zero" : "contains zero";
  const drivers = row.top_drivers || [];
  const largest = Math.max(...drivers.map((d) => Math.abs(d.contribution)), 1e-12);
  const c = plan ? plan.assumptions : summary.campaign_economics || {};
  $("drawer-title").textContent = row.customer_id;
  $("drawer-tag").innerHTML = pill(row.recommendation);
  $("drawer-body").innerHTML = `
    <div class="layer"><h4><span>1</span>The estimate</h4>
      <p>How much contacting this customer is expected to change their chance of converting.</p>
      <dl><dt>Uplift score</dt><dd>${pp(row.uplift_score)}</dd>
      <dt>Score decile</dt><dd>${row.decile} of 10</dd>
      <dt>Segment</dt><dd>${NetLift.escape(String(row.segment_label || "–").replace(/_/g, " "))}</dd></dl></div>
    <div class="layer"><h4><span>2</span>The uncertainty</h4>
      <p>The 95% interval of the measured effect for this decile ${position}.</p>
      <dl><dt>95% interval</dt><dd>${low === null ? "–" : `${pp(low)} to ${pp(high)}`}</dd>
      <dt>Evidence</dt><dd>${NetLift.escape(VERDICTS[row.verdict] || row.verdict)}</dd></dl></div>
    <div class="layer"><h4><span>3</span>The decision rule</h4>
      <p>${NetLift.escape(row.reason)}</p></div>
    <div class="layer"><h4><span>4</span>Your economics</h4>
      <dl><dt>Cost per contact <span class="tag">assumption</span></dt><dd>${NetLift.escape(c.contact_cost ?? "–")}</dd>
      <dt>Margin per conversion <span class="tag">assumption</span></dt><dd>${NetLift.escape(c.conversion_margin ?? "–")}</dd>
      <dt>Expected incremental profit per contact</dt><dd>${NetLift.number(row.expected_incremental_profit, 2)}</dd></dl></div>
    <div class="layer"><h4><span>5</span>Policy and budget</h4>
      <p>${plan ? (row.selected
        ? "Selected: the policy contacts this customer within your constraints."
        : "Not selected by the policy under your constraints (for example the budget, or a decision other than contact).")
        : "No plan was made for this batch, so no policy selection applies."}</p></div>
    ${drivers.length ? "" : `<div class="layer"><h4><span>6</span>Feature drivers</h4><p>Not provided: the champion service returns no feature attributions yet (SHAP was planned under T61). NetLift shows none rather than invent them.</p></div>`}
    ${drivers.length ? `<div class="layer"><h4><span>6</span>Top drivers returned by the API</h4>
      <div class="drivers">${drivers.map((d) => {
        const width = (Math.abs(d.contribution) / largest) * 50;
        return `<div class="driver"><span>${NetLift.escape(d.feature)}</span><span class="rail"><span class="${d.contribution >= 0 ? "up" : "down"}" style="width:${width}%"></span></span><b>${d.contribution >= 0 ? "+" : ""}${NetLift.number(d.contribution, 4)}</b></div>`;
      }).join("")}</div>
      <p class="source-note"><svg class="i"><use href="#i-info"/></svg><span>They describe how the model's score moved, not proof that a feature causes buying.${mock ? " In mock mode these values are synthetic." : ""}</span></p></div>` : ""}
    <p class="source-note"><svg class="i"><use href="#i-info"/></svg><span>${mock ? "Mock mode: every value here is synthetic, not champion output. " : ""}Model ${NetLift.escape(row.model_version)}.</span></p>`;
  $("drawer").hidden = false;
  $("drawer-close").focus();
}

function closeDrawer() {
  if ($("drawer").hidden) return;
  $("drawer").hidden = true;
  if (state.lastExplain) state.lastExplain.focus();
}

// Check the business inputs before anything is sent, and say which field is wrong.
function validInputs() {
  const rules = [
    ["contact-cost", (v) => v > 0, "Enter a cost per contact above zero."],
    ["margin", (v) => v > 0, "Enter a margin per conversion above zero."],
    ["offer-cost", (v) => v >= 0, "Enter an offer cost of zero or more."],
  ];
  if ($("mode").value === "fixed_budget") rules.push(["budget", (v) => v >= 0, "Enter a budget of zero or more."]);
  let ok = true;
  document.querySelectorAll(".field-error").forEach((node) => node.remove());
  ["contact-cost", "margin", "offer-cost", "budget"].forEach((id) => $(id).removeAttribute("aria-invalid"));
  rules.forEach(([id, test, message]) => {
    const raw = $(id).value;
    if (raw === "" || !test(Number(raw))) {
      ok = false;
      $(id).setAttribute("aria-invalid", "true");
      $(id).insertAdjacentHTML("afterend", `<p class="field-error" id="${id}-error">${message}</p>`);
      $(id).setAttribute("aria-describedby", `${id}-error`);
    }
  });
  return ok;
}

function sortRows() {
  const key = state.sort === "decile" ? "decile" : "uplift_score";
  state.ordered.sort((a, b) => (a[key] - b[key]) * state.dir);
  document.querySelectorAll("[data-sort]").forEach((button) => {
    button.parentElement.setAttribute("aria-sort", button.dataset.sort === state.sort ? (state.dir < 0 ? "descending" : "ascending") : "none");
  });
}

function downloadTemplate() {
  const header = ["customer_id", ...FEATURES].join(",");
  const example = ["customer-0001", ...FEATURES.map(() => "0")].join(",");
  const blob = new Blob([`${header}\n${example}\n`], { type: "text/csv" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "netlift-customers-template.csv";
  link.click();
  URL.revokeObjectURL(link.href);
}

async function planCampaign() {
  if (!state.text) return;
  if (!validInputs()) {
    $("error").textContent = "Fix the highlighted campaign inputs, then plan again.";
    return;
  }
  invalidate();
  const token = gate.next();
  const button = $("plan");
  button.disabled = true;
  $("error").textContent = "";
  const params = new URLSearchParams({
    policy_mode: $("mode").value,
    offer_cost: $("offer-cost").value || "0",
  });
  if ($("mode").value === "fixed_budget") params.set("budget", $("budget").value || "0");
  try {
    const body = PlannerCore.withEconomics(state.text, $("contact-cost").value, $("margin").value);
    const response = await fetch(`/score/batch?${params}`, {
      method: "POST",
      headers: { "Content-Type": "text/csv", Accept: "application/json" },
      body,
    });
    const payload = await response.json();
    if (!gate.isCurrent(token)) return; // the input changed while this request was out
    if (!response.ok) {
      showError(payload, response.status);
      return;
    }
    render(payload);
  } catch (error) {
    if (gate.isCurrent(token)) $("error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function downloadTargets() {
  if (!state.result || !state.result.plan) return;
  const chosen = state.result.rows.filter((row) => row.selected);
  const header = ["customer_id", "uplift_score", "decile", "recommendation", "verdict", "reason", "model_version"];
  const quote = (value) => `"${String(value).replace(/"/g, '""')}"`;
  const lines = [header.join(",")].concat(chosen.map((row) => header.map((name) => quote(row[name])).join(",")));
  const mock = state.result.summary.is_mock;
  const blob = new Blob([lines.join("\n") + "\n"], { type: "text/csv" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = mock ? "mock-target-list.csv" : "target-list.csv";
  link.click();
  URL.revokeObjectURL(link.href);
}

document.addEventListener("DOMContentLoaded", () => {
  $("download").disabled = true;
  $("mode").addEventListener("change", () => {
    $("budget").disabled = $("mode").value !== "fixed_budget";
  });
  ["mode", "budget", "contact-cost", "offer-cost", "margin"].forEach((id) => {
    $(id).addEventListener("input", invalidate);
  });
  $("demo").addEventListener("click", () => {
    const size = Math.max(10, Math.min(5000, Number($("demo-size").value) || 500));
    setInput(syntheticCsv(size), "synthetic demo rows (random feature values, not real customers)");
  });
  $("file").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    invalidate();
    const text = await file.text();
    setInput(text, `uploaded file ${file.name}`);
  });
  $("plan").addEventListener("click", planCampaign);
  $("download").addEventListener("click", downloadTargets);
  $("template").addEventListener("click", downloadTemplate);
  document.querySelectorAll("[data-sort]").forEach((button) => {
    button.addEventListener("click", () => {
      if (!state.result) return;
      state.dir = state.sort === button.dataset.sort ? -state.dir : -1;
      state.sort = button.dataset.sort;
      sortRows();
      renderRows();
    });
  });
  document.querySelectorAll("[data-filter]").forEach((button) => {
    button.addEventListener("click", () => {
      state.filter = button.dataset.filter;
      document.querySelectorAll("[data-filter]").forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
      renderRows();
    });
  });
  $("rows").addEventListener("click", (event) => {
    const button = event.target.closest("[data-explain]");
    if (!button) return;
    state.lastExplain = button;
    explain(state.ordered[Number(button.dataset.explain)]);
  });
  $("drawer-close").addEventListener("click", closeDrawer);
  $("drawer").addEventListener("click", (event) => { if (event.target === $("drawer")) closeDrawer(); });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeDrawer(); });
});
