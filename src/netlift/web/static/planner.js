// Campaign planner: sends the customers to POST /score/batch and shows the plan.
"use strict";

const FEATURES = ["f0", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11"];
const SHOWN_ROWS = 200;
const state = { rows: null, sourceLabel: "", result: null };

const $ = (id) => document.getElementById(id);

// Synthetic rows only: random numbers in the range of the Criteo features. Not customers.
function syntheticRows(count) {
  const ranges = [
    [12, 27], [10, 16], [8, 9], [3, 5], [10, 11], [3, 5],
    [-9, 0], [3, 5], [3.5, 4], [12, 26], [5, 7], [-1, 0],
  ];
  const rows = [];
  for (let i = 0; i < count; i += 1) {
    const row = { customer_id: `synthetic-${String(i + 1).padStart(4, "0")}` };
    FEATURES.forEach((name, j) => {
      const [low, high] = ranges[j];
      row[name] = (low + Math.random() * (high - low)).toFixed(4);
    });
    rows.push(row);
  }
  return rows;
}

// A simple CSV reader: comma-separated, no quoted commas, first line is the header.
function parseCsv(text) {
  const lines = text.replace(/^﻿/, "").split(/\r?\n/).filter((line) => line.trim() !== "");
  if (lines.length < 2) throw new Error("The CSV needs a header row and at least one customer.");
  const header = lines[0].split(",").map((name) => name.trim());
  return lines.slice(1).map((line, index) => {
    const cells = line.split(",");
    const row = {};
    header.forEach((name, j) => { row[name] = (cells[j] ?? "").trim(); });
    if (!row.customer_id) row.customer_id = `row-${index + 1}`;
    return row;
  });
}

function toCsv(rows, contactCost, margin) {
  const reserved = new Set(["customer_id", "contact_cost", "conversion_margin"]);
  const features = Object.keys(rows[0]).filter((name) => !reserved.has(name));
  const header = ["customer_id", "contact_cost", "conversion_margin", ...features];
  const lines = [header.join(",")];
  rows.forEach((row) => {
    lines.push([row.customer_id, contactCost, margin, ...features.map((name) => row[name])].join(","));
  });
  return lines.join("\n") + "\n";
}

function setRows(rows, label) {
  state.rows = rows;
  state.sourceLabel = label;
  $("source").textContent = `${rows.length.toLocaleString("en-US")} customers loaded: ${label}.`;
  $("plan").disabled = false;
  $("error").textContent = "";
}

function stat(label, value, estimate, digits = 2) {
  const ci = estimate ? `<div class="ci">${NetLift.interval(estimate, digits)}</div>` : "";
  return `<div class="stat"><div class="label">${label}</div><div class="value">${value}</div>${ci}</div>`;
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
      stat("Expected profit", NetLift.number(plan.profit.value), plan.profit),
    ].join("");
    $("stats").insertAdjacentHTML(
      "beforeend",
      `<p class="note" style="grid-column: 1 / -1">${mock ? "MOCK. " : ""}Your assumptions: ` +
      `cost per contact ${c.contact_cost}, offer cost per redemption ${c.offer_cost}, ` +
      `margin per conversion ${c.conversion_margin}${c.budget !== null ? `, budget ${c.budget}` : ""}. ` +
      `Each customer is valued with the validation results of their score decile. ` +
      `${plan.interval_method}</p>`,
    );
  } else {
    $("stats").innerHTML =
      `<p class="note">No plan: ${NetLift.escape((summary.warnings || []).join(" ") || "the API returned none.")}</p>`;
  }

  const counts = summary.verdict_counts || {};
  $("verdicts").innerHTML = Object.entries(counts)
    .map(([verdict, n]) => `<span class="pill">${NetLift.escape(verdict)}: ${n.toLocaleString("en-US")}</span>`)
    .join(" ");

  const ordered = [...rows].sort((a, b) => b.uplift_score - a.uplift_score);
  $("rows").innerHTML = ordered.slice(0, SHOWN_ROWS).map((row) => `
    <tr>
      <td>${NetLift.escape(row.customer_id)}</td>
      <td class="num">${NetLift.number(row.uplift_score, 5)}</td>
      <td class="num">${row.decile}</td>
      <td><span class="pill ${NetLift.escape(row.recommendation)}">${NetLift.escape(row.recommendation)}</span></td>
      <td>${plan ? (row.selected ? "Yes" : "No") : "–"}</td>
      <td>${NetLift.escape(row.reason)}</td>
    </tr>`).join("");
  $("rows-note").textContent = rows.length > SHOWN_ROWS
    ? `Showing the ${SHOWN_ROWS} highest uplift scores of ${rows.length.toLocaleString("en-US")}. The download has every contacted customer.`
    : "";
}

async function planCampaign() {
  if (!state.rows) return;
  const button = $("plan");
  button.disabled = true;
  $("error").textContent = "";
  const params = new URLSearchParams({
    policy_mode: $("mode").value,
    offer_cost: $("offer-cost").value || "0",
  });
  if ($("mode").value === "fixed_budget") params.set("budget", $("budget").value || "0");
  try {
    const response = await fetch(`/score/batch?${params}`, {
      method: "POST",
      headers: { "Content-Type": "text/csv", Accept: "application/json" },
      body: toCsv(state.rows, $("contact-cost").value, $("margin").value),
    });
    const body = await response.json();
    if (!response.ok) {
      $("results").hidden = true;
      showError(body, response.status);
      return;
    }
    render(body);
  } catch (error) {
    $("error").textContent = `The request failed: ${error.message}`;
  } finally {
    button.disabled = false;
  }
}

function downloadTargets() {
  if (!state.result) return;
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
  $("mode").addEventListener("change", () => {
    $("budget").disabled = $("mode").value !== "fixed_budget";
  });
  $("demo").addEventListener("click", () => {
    const size = Math.max(10, Math.min(5000, Number($("demo-size").value) || 500));
    setRows(syntheticRows(size), "synthetic demo rows (random feature values, not real customers)");
  });
  $("file").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    try {
      setRows(parseCsv(await file.text()), `uploaded file ${file.name}`);
    } catch (error) {
      $("error").textContent = error.message;
    }
  });
  $("plan").addEventListener("click", planCampaign);
  $("download").addEventListener("click", downloadTargets);
});
