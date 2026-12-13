// The campaign page: choose a campaign, follow its training, read the report, score the next
// target list and plan the budget. Formatting and geometry live in campaign-core.js.
"use strict";

(() => {
  const C = CampaignCore;
  const $ = (id) => document.getElementById(id);
  const esc = (text) => NetLift.escape(text);
  const POLL_MS = 1000;
  const PHASES = {
    validate_and_encode: "Check and encode the data",
    split: "Split into train, calibration and holdout",
    train_uplift_model: "Train the uplift model",
    train_response_model: "Train purchase likelihood",
    score: "Score the calibration and held-out customers",
    choose_model: "Choose the ranking NetLift uses",
    deciles_and_verdicts: "Form ten groups and their advice",
    holdout_metrics: "Measure on held-out customers, with intervals",
    curves: "Draw the uplift curves",
    truth: "Check against the truth",
  };
  const SEGMENTS = {
    persuadable: "Persuadables",
    sleeping_dog: "Sleeping dogs",
    steady: "Steady (small effect)",
    sure_thing: "Sure things",
    lost_cause: "Lost causes",
  };
  const SEGMENT_ORDER = Object.keys(SEGMENTS);
  const ICONS = { contact: "i-check", suppress: "i-xcircle", no_action: "i-minus" };

  const state = {
    id: null,
    name: null,
    report: null,
    customers: [],
    filter: "all",
    plan: null,
    started: 0,
    timer: null,
    planRequest: 0,
    listRequest: 0,
  };

  // --- Requests -------------------------------------------------------------------------

  async function api(method, url, { body, type } = {}) {
    const init = { method, headers: { Accept: "application/json" } };
    if (body !== undefined) {
      init.body = body;
      init.headers["Content-Type"] = type;
    }
    let response;
    try {
      response = await fetch(url, init);
    } catch (error) {
      throw { message: "The NetLift API is not reachable.", problems: [] };
    }
    let payload = null;
    try {
      payload = await response.json();
    } catch (error) {
      payload = null;
    }
    if (!response.ok) throw C.errorText(payload, `The request failed (HTTP ${response.status}).`);
    return payload;
  }

  function problems(id, error) {
    const box = $(id);
    if (!error) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    const list = error.problems && error.problems.length
      ? `<ul>${error.problems.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>`
      : "";
    box.innerHTML = `<p>${esc(error.message || String(error))}</p>${list}`;
    box.hidden = false;
  }

  function pill(recommendation, labels) {
    const icon = ICONS[recommendation] || "i-minus";
    return `<span class="pill ${esc(recommendation)}"><svg class="i"><use href="#${icon}"/></svg>${esc(C.label(recommendation, labels))}</span>`;
  }

  // --- 1. Choose and 2. Progress --------------------------------------------------------

  function setBusy(busy) {
    ["run-simulated", "run-upload"].forEach((id) => { $(id).disabled = busy; });
  }

  function setStatus(kind, text) {
    const chip = $("job-status");
    const names = { queued: "Queued", training: "Training", ready: "Ready", failed: "Failed" };
    chip.className = `status ${kind === "ready" ? "live" : kind === "failed" ? "mock" : ""}`;
    chip.textContent = names[kind] || "Starting";
    $("job-text").textContent = text;
  }

  function resetResults() {
    ["report", "targets", "plan"].forEach((id) => { $(id).hidden = true; });
    $("list-results").hidden = true;
    $("job-phases").innerHTML = "";
    problems("job-error", null);
    problems("list-error", null);
    problems("plan-error", null);
    $("plan-result").innerHTML = '<p class="note">Make a plan to see what it is worth.</p>';
    $("plan-compare").hidden = true;
    state.report = null;
    state.customers = [];
    state.plan = null;
  }

  async function start(request, text) {
    problems("choose-error", null);
    resetResults();
    setBusy(true);
    $("progress").hidden = false;
    setStatus("queued", text);
    state.started = Date.now();
    try {
      const job = await request();
      state.id = job.campaign_id;
      state.name = job.name;
      poll(job.campaign_id);
    } catch (error) {
      $("progress").hidden = true;
      problems("choose-error", error);
      setBusy(false);
    }
  }

  async function poll(id) {
    if (id !== state.id) return; // a newer campaign was started
    let job;
    try {
      job = await api("GET", `/campaigns/${encodeURIComponent(id)}`);
    } catch (error) {
      problems("job-error", error);
      setBusy(false);
      return;
    }
    if (id !== state.id) return;
    const seconds = Math.round((Date.now() - state.started) / 1000);
    if (job.status === "ready") {
      setStatus("ready", `Trained in ${C.count(job.timings_seconds.total)} s.`);
      renderPhases(job.timings_seconds);
      await loadReport(id);
      setBusy(false);
      return;
    }
    if (job.status === "failed") {
      setStatus("failed", "Training failed.");
      problems("job-error", { message: "The campaign could not be trained.", problems: [job.error] });
      setBusy(false);
      return;
    }
    setStatus(job.status, job.status === "queued" ? `Waiting for a free slot… ${seconds} s` : `Training… ${seconds} s`);
    state.timer = setTimeout(() => poll(id), POLL_MS);
  }

  function renderPhases(timings) {
    $("job-phases").innerHTML = Object.entries(PHASES)
      .filter(([key]) => key in timings)
      .map(([key, text]) => `<li><span>${esc(text)}</span><b>${NetLift.number(timings[key], 1)} s</b></li>`)
      .join("");
  }

  // --- 3. Report ------------------------------------------------------------------------

  async function loadReport(id) {
    let report;
    try {
      report = await api("GET", `/campaigns/${encodeURIComponent(id)}/report`);
    } catch (error) {
      problems("job-error", error);
      return;
    }
    if (id !== state.id) return;
    state.report = report;
    renderReport(report);
    $("report").hidden = false;
    $("targets").hidden = false;
    $("plan").hidden = false;
    $("next-list").hidden = state.name !== "simulated";
    $("report").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderReport(report) {
    $("report-headline").textContent = C.headline(report);
    $("report-summary").textContent = report.summary;
    renderCurve(report);
    renderCompare(report);
    renderTargeting(report);
    renderTiles(report);
    renderDeciles(report);
    renderTruth(report);
    const rows = report.split.rows;
    const boot = report.bootstrap;
    $("report-footnote").textContent =
      `${C.count(report.data.rows)} customers, split ${C.count(rows.train)} to train, ${C.count(rows.calibration)} to ` +
      `set the groups' advice and ${C.count(rows.holdout)} held out to measure it (60/20/20, stratified on contact × ` +
      `outcome, seed ${report.split.seed}). Intervals: ${C.count(boot.n_resamples)} bootstrap resamples within the ` +
      `contacted and control groups, ${Math.round(boot.confidence_level * 100)}%, seed ${boot.seed}.`;
  }

  function renderCurve(report) {
    const curve = report.uplift_curve;
    const svg = $("curve");
    const g = C.curveGeometry(curve, 760, 340);
    const k = report.top_k;
    const at = (name) => C.curveAt(curve, name, k);
    const unit = `Extra ${report.outcome_label} per 1,000 customers`;
    const parts = [];
    g.yTicks.forEach((t) => {
      parts.push(`<line class="grid" x1="${g.plot.left}" x2="${g.plot.right}" y1="${t.y}" y2="${t.y}"/>`);
      parts.push(`<text class="tick" x="${g.plot.left - 8}" y="${t.y + 4}" text-anchor="end">${esc(NetLift.number(t.value, 1))}</text>`);
    });
    g.xTicks.forEach((t) => {
      parts.push(`<text class="tick" x="${t.x}" y="${g.plot.bottom + 18}" text-anchor="middle">${esc(t.label)}</text>`);
    });
    parts.push(`<line class="zero" x1="${g.plot.left}" x2="${g.plot.right}" y1="${g.zeroY}" y2="${g.zeroY}"/>`);
    const kx = g.x(k);
    parts.push(`<line class="marker" x1="${kx}" x2="${kx}" y1="${g.plot.top}" y2="${g.plot.bottom}"/>`);
    parts.push(`<text class="tick" x="${kx + 6}" y="${g.plot.top + 12}">top ${Math.round(k * 100)}%</text>`);
    parts.push(`<path class="line random" d="${g.paths.random}"/>`);
    parts.push(`<path class="line response" d="${g.paths.response_model}"/>`);
    parts.push(`<path class="line netlift" d="${g.paths.uplift_model}"/>`);
    [["uplift_model", "netlift"], ["response_model", "response"]].forEach(([name, cls]) => {
      parts.push(`<circle class="dot ${cls}" cx="${kx}" cy="${g.y(at(name))}" r="4.5"/>`);
    });
    parts.push(`<text class="axis-title" x="${(g.plot.left + g.plot.right) / 2}" y="${g.plot.bottom + 34}" text-anchor="middle">Share of customers contacted, best-ranked first</text>`);
    parts.push(`<text class="axis-title" transform="translate(18 ${(g.plot.top + g.plot.bottom) / 2}) rotate(-90)" text-anchor="middle">${esc(unit)}</text>`);
    const desc =
      `Contacting the top ${Math.round(k * 100)}% of customers: the uplift model's ranking gives ${NetLift.number(at("uplift_model"), 1)} ` +
      `extra ${report.outcome_label} per 1,000 customers, purchase likelihood ${NetLift.number(at("response_model"), 1)}, ` +
      `and random targeting ${NetLift.number(at("random"), 1)}.`;
    svg.innerHTML = `<desc id="curve-desc">${esc(desc)}</desc>${parts.join("")}`;
    $("curve-note").textContent =
      `${desc} Held-out customers, contacted in the order each method ranks them; the gap to the grey line is what ` +
      "targeting adds over contacting at random.";
  }

  function renderCompare(report) {
    const k = Math.round(report.top_k * 100);
    const up = report.models.uplift_model;
    const resp = report.models.response_model;
    const qini = (v) => NetLift.number(v, 4);
    const kept = (name) => (report.targeting_model.kept === name ? ' class="kept"' : "");
    const row = (title, help, a, b, format) =>
      `<tr><th scope="row">${esc(title)}<small>${esc(help)}</small></th>` +
      `<td${kept("uplift_model")}><b>${esc(format(a.value))}</b><small>${esc(C.interval(a, format))}</small></td>` +
      `<td${kept("response_model")}><b>${esc(format(b.value))}</b><small>${esc(C.interval(b, format))}</small></td></tr>`;
    $("compare-rows").innerHTML =
      row(`Effect of contact in the top ${k}%`, `${report.outcome_label} gained by contacting the ${k}% each method ranks highest`, up.uplift_at_k, resp.uplift_at_k, (v) => C.points(v)) +
      row("Qini coefficient", "how well the whole ranking finds the customers the contact moves (higher is better)", up.qini, resp.qini, qini);
  }

  function renderTargeting(report) {
    const t = report.targeting_model;
    const labels = report.model_labels;
    const q = (name) => NetLift.number(t.calibration_qini[name], 4);
    $("targeting-kept").textContent = t.label;
    $("targeting-rule").textContent = t.rule;
    $("targeting-qini").textContent =
      `Qini on the calibration customers: ${labels.uplift_model} ${q("uplift_model")}, ` +
      `${labels.response_model} ${q("response_model")}.`;
  }

  function renderTiles(report) {
    const help = {
      contact: "Their group's interval is above zero: the contact raised conversions.",
      suppress: "Their group's interval is below zero: the contact lowered conversions.",
      no_action: "The interval includes zero, or there were too few control conversions: no proven benefit, so the budget is saved.",
    };
    $("decision-tiles").innerHTML = C.ORDER.map((name) =>
      `<div class="tile ${name}"><span class="tile-label">${pill(name, report.decision_labels)}</span>` +
      `<b>${esc(C.percent(report.decisions[name]))}</b><small>${esc(help[name])}</small></div>`).join("");
  }

  function renderDeciles(report) {
    $("decile-rows").innerHTML = report.deciles.map((d) =>
      `<tr><td>${d.decile}</td><td class="num">${esc(C.points(d.calibration.uplift))}</td>` +
      `<td class="num">${esc(C.points(d.calibration.ci_low))} to ${esc(C.points(d.calibration.ci_high))}</td>` +
      `<td class="num">${esc(C.points(d.holdout.uplift))}</td><td>${pill(d.recommendation, report.decision_labels)}</td></tr>`).join("");
  }

  function renderTruth(report) {
    const truth = report.truth;
    $("truth").hidden = !truth;
    if (!truth) return;
    const rows = truth.segments.slice().sort((a, b) => SEGMENT_ORDER.indexOf(a.segment) - SEGMENT_ORDER.indexOf(b.segment));
    $("truth-rows").innerHTML = rows.map((s) =>
      `<tr><th scope="row">${esc(SEGMENTS[s.segment] || s.segment)}</th><td class="num">${esc(C.count(s.customers))}</td>` +
      `<td class="num">${esc(C.points(s.true_uplift, 1))}</td><td class="num">${esc(C.percent(s.contact))}</td>` +
      `<td class="num">${esc(C.percent(s.suppress))}</td><td class="num">${esc(C.percent(s.no_action))}</td></tr>`).join("");
    const k = Math.round(report.top_k * 100);
    const top = truth.mean_true_uplift_in_top_k;
    const rank = truth.rank_correlation_with_true_uplift;
    const stat = (label, value, note, key = false) =>
      `<div class="stat${key ? " key" : ""}"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div><div class="ci">${esc(note)}</div></div>`;
    $("truth-stats").innerHTML =
      stat(`True effect in the uplift model's top ${k}%`, C.points(top.uplift_model), "average over those customers", true) +
      stat(`True effect in the top ${k}% by purchase likelihood`, C.points(top.response_model), "average over those customers") +
      stat("Rank agreement with the truth", `${NetLift.number(rank.uplift_model, 2)} vs ${NetLift.number(rank.response_model, 2)}`, "Spearman: uplift model vs purchase likelihood (1 = perfect)");
  }

  // --- 4. Target list -------------------------------------------------------------------

  async function scoreList(request) {
    problems("list-error", null);
    const ticket = ++state.listRequest;
    const id = state.id;
    ["next-list", "score-list"].forEach((b) => { $(b).disabled = true; });
    try {
      const body = await request(id);
      if (ticket !== state.listRequest || id !== state.id) return;
      state.customers = body.customers;
      state.filter = "all";
      renderList();
      $("list-results").hidden = false;
    } catch (error) {
      if (ticket === state.listRequest) problems("list-error", error);
    } finally {
      if (ticket === state.listRequest) ["next-list", "score-list"].forEach((b) => { $(b).disabled = false; });
    }
  }

  function renderList() {
    const labels = state.report ? state.report.decision_labels : C.LABELS;
    const n = C.counts(state.customers);
    $("list-filters").innerHTML = ["all", ...C.ORDER].map((key) =>
      `<button type="button" data-filter="${key}" aria-pressed="${state.filter === key}">` +
      `${esc(key === "all" ? "All" : C.label(key, labels))} (${C.count(n[key])})</button>`).join("");
    const shown = C.filterCustomers(state.customers, state.filter);
    $("list-rows").innerHTML = shown.slice(0, C.MAX_ROWS_SHOWN).map((c) =>
      `<tr><td>${esc(c.customer_id)}</td><td>${pill(c.recommendation, labels)}</td><td class="num">${esc(C.points(c.uplift))}</td>` +
      `<td class="num">${esc(c.decile)}</td><td class="reason" title="${esc(c.reason)}">${esc(c.reason)}</td></tr>`).join("");
    const order = state.filter === "suppress" ? "most harmful contact first" : "largest effect first";
    $("list-note").textContent = shown.length > C.MAX_ROWS_SHOWN
      ? `Showing ${C.MAX_ROWS_SHOWN} of ${C.count(shown.length)} customers, ${order}. The download has every Contact customer.`
      : `${C.count(shown.length)} customers, ${order}.`;
    $("download-contacts").disabled = n.contact === 0;
  }

  function downloadContacts() {
    const blob = new Blob([C.contactCsv(state.customers)], { type: "text/csv" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "netlift-contact-list.csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  // --- 5. Budget plan -------------------------------------------------------------------

  function currency() {
    return $("currency").value || C.DEFAULT_CURRENCY;
  }

  async function makePlan(event) {
    event.preventDefault();
    problems("plan-error", null);
    let body;
    try {
      body = C.planBody({
        cost_per_contact: $("cost").value,
        margin: $("margin").value,
        offer_cost: $("offer").value,
        budget: $("budget").disabled ? "" : $("budget").value,
        mode: $("mode").value,
      });
    } catch (error) {
      problems("plan-error", { message: error.message, problems: [] });
      return;
    }
    const ticket = ++state.planRequest;
    const id = state.id;
    $("make-plan").disabled = true;
    try {
      const plan = await api("POST", `/campaigns/${encodeURIComponent(id)}/plan`, {
        body: JSON.stringify(body),
        type: "application/json",
      });
      if (ticket !== state.planRequest || id !== state.id) return;
      state.plan = plan;
      renderPlan();
    } catch (error) {
      if (ticket === state.planRequest) problems("plan-error", error);
    } finally {
      if (ticket === state.planRequest) $("make-plan").disabled = false;
    }
  }

  function renderPlan() {
    const result = state.plan;
    if (!result) return;
    const cur = currency();
    const p = result.plan;
    const m = (v) => C.money(v, cur, 0); // whole units for totals
    const perContact = (v) => C.money(v, cur); // per-contact amounts keep their cents
    const stat = (label, value, note, key = false, extra = "") =>
      `<div class="stat${key ? " key" : ""}"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div><div class="ci">${esc(note)}</div>${extra}</div>`;
    const outcome = state.report ? state.report.outcome_label : "conversions";
    const scale = result.comparison ? result.comparison.scale : null;
    const storeWide = scale && scale.factor !== 1 && p.profit.value !== null
      ? `<div class="ci store-wide">for all ${esc(C.count(scale.customers))} customers: about ${esc(m(Math.round(p.profit.value * scale.factor / 1000) * 1000))}</div>`
      : "";
    $("plan-result").innerHTML =
      `<div class="stats">` +
      stat("Customers to contact", C.count(p.contacts), `${C.percent(result.contacted_share)} of ${C.count(result.customers)} held-out customers`) +
      stat(`Expected extra ${outcome}`, NetLift.number(p.incremental_conversions.value, 0), C.interval(p.incremental_conversions, (v) => NetLift.number(v, 0))) +
      stat("Expected profit", m(p.profit.value), C.interval(p.profit, m), true, storeWide) +
      stat("Expected total cost", m(p.total_cost.value),
        p.total_cost.ci_low === p.total_cost.ci_high ? "set by the number of contacts" : C.interval(p.total_cost, m)) +
      stat("Break-even effect", C.points(result.break_even_uplift), "a contact pays only where it adds at least this") +
      stat("Highest cost per contact that still pays", perContact(result.max_cost_per_contact), "for this selection") +
      `</div><p class="note plan-note">Estimated on ${C.count(result.customers)} held-out customers, never used to train ` +
      "the models or to set the advice. Cost, offer cost and margin are your assumptions, in the currency you chose " +
      "(NetLift does not convert currencies). Estimates, not realised money.</p>";
    renderComparison(result.comparison, m, outcome);
  }

  function renderComparison(comparison, m, outcome) {
    const box = $("plan-compare");
    if (!comparison) {
      box.hidden = true;
      return;
    }
    const columns = comparison.policies;
    const cell = (e, format) => (e.value === null
      ? "–"
      : `<b>${esc(format(e.value))}</b><small>${esc(C.interval(e, format))}</small>`);
    $("plan-compare-head").innerHTML =
      `<tr><th scope="col">For all ${esc(C.count(comparison.scale.customers))} customers</th>` +
      columns.map((p) => `<th scope="col">${esc(p.label)}</th>`).join("") + "</tr>";
    const rows = [
      ["Customers contacted", columns.map((p) => `<b>${esc(C.count(p.scaled.contacts))}</b>`)],
      [`Extra ${outcome}`, columns.map((p) => cell(p.scaled.incremental_conversions, (v) => NetLift.number(v, 0)))],
      ["Expected profit", columns.map((p) => cell(p.scaled.profit, m))],
    ];
    const truth = comparison.truth;
    if (truth) {
      const known = (policy, key) => (truth[policy] ? `<b>${esc(m(truth[policy].scaled[key]))}</b>` : "–");
      rows.push(["Spent on contacts that could not pay (known truth)",
        columns.map((p) => known(p.policy, "spend_on_contacts_that_could_not_pay"))]);
      rows.push(["Margin lost to sleeping dogs (known truth)",
        columns.map((p) => known(p.policy, "margin_lost_to_sleeping_dogs"))]);
    }
    $("plan-compare-rows").innerHTML = rows.map(([title, cells]) =>
      `<tr><th scope="row">${esc(title)}</th>${cells.map((c, i) =>
        `<td${columns[i].policy === "netlift_plan" ? ' class="kept"' : ""}>${c}</td>`).join("")}</tr>`).join("");
    $("plan-compare-scale").textContent = comparison.scale.note;
    $("plan-compare-method").textContent = comparison.method + (truth ? ` ${truth.definition}` : "");
    box.hidden = false;
  }

  // --- Wiring ---------------------------------------------------------------------------

  function readCsvFile(input, what) {
    const file = input.files && input.files[0];
    if (!file) throw { message: `Choose a ${what} file first.`, problems: [] };
    if (file.size > 20 * 1024 * 1024) throw { message: "The file is larger than 20 MB.", problems: [] };
    return file.text();
  }

  document.addEventListener("DOMContentLoaded", () => {
    $("run-simulated").addEventListener("click", () =>
      start(() => api("POST", "/campaigns/builtin/simulated"), "Preparing the 1,000,000 customers…"));
    $("run-upload").addEventListener("click", async () => {
      let text;
      try {
        text = await readCsvFile($("campaign-file"), "campaign");
      } catch (error) {
        problems("choose-error", error);
        return;
      }
      start(() => api("POST", "/campaigns", { body: text, type: "text/csv" }), "Uploading and checking the file…");
    });
    $("next-list").addEventListener("click", () =>
      scoreList((id) => api("GET", `/campaigns/${encodeURIComponent(id)}/next-list`)));
    $("score-list").addEventListener("click", async () => {
      let text;
      try {
        text = await readCsvFile($("list-file"), "customer list");
      } catch (error) {
        problems("list-error", error);
        return;
      }
      scoreList((id) => api("POST", `/campaigns/${encodeURIComponent(id)}/score`, { body: text, type: "text/csv" }));
    });
    $("list-filters").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-filter]");
      if (!button) return;
      state.filter = button.dataset.filter;
      renderList();
    });
    $("download-contacts").addEventListener("click", downloadContacts);

    $("currency").innerHTML = C.CURRENCIES.map((code) =>
      `<option value="${code}"${code === C.DEFAULT_CURRENCY ? " selected" : ""}>${code}</option>`).join("");
    $("cost").value = C.EXAMPLE.cost_per_contact;
    $("margin").value = C.EXAMPLE.margin;
    $("offer").value = C.EXAMPLE.offer_cost;
    $("budget").value = C.EXAMPLE.budget;
    $("currency").addEventListener("change", renderPlan);
    $("mode").addEventListener("change", () => { $("budget").disabled = $("mode").value !== "fixed_budget"; });
    $("plan-form").addEventListener("submit", makePlan);
  });
})();
