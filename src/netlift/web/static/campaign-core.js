// Campaign page logic without the page: formatting, the uplift-curve geometry, the target-list
// filter and CSV, and the plan request. Loaded by campaign.html before campaign.js, and by
// tests/js/campaign-core.test.js in Node.
"use strict";

const CampaignCore = (() => {
  // Display labels only: the API's recommendation names (contact, suppress, no_action) stay.
  const LABELS = {
    contact: "Contact",
    suppress: "Do not contact",
    no_action: "Save: no proven benefit",
  };
  const ORDER = ["contact", "suppress", "no_action"];
  const CURRENCIES = ["EGP", "USD", "EUR", "SAR", "AED", "GBP"];
  const DEFAULT_CURRENCY = "EGP";
  // Example economics, prefilled and labelled as examples on the page.
  const EXAMPLE = { cost_per_contact: 1.5, margin: 150, offer_cost: 0, budget: 3000 };
  const MAX_ROWS_SHOWN = 200; // the table shows the first 200 customers of the filter

  function missing(value) {
    return value === null || value === undefined || Number.isNaN(Number(value));
  }

  // A rate difference in percentage points, signed: 0.0279 -> "+2.79 pp".
  function points(value, digits = 2) {
    if (missing(value)) return "–";
    const pp = Number(value) * 100;
    const sign = pp > 0 ? "+" : pp < 0 ? "−" : "";
    return `${sign}${Math.abs(pp).toFixed(digits)} pp`;
  }

  // The report's headline: the kept model's top-k effect, then the other model's, from the report data.
  function headline(report) {
    const k = Math.round(report.top_k * 100);
    const kept = report.targeting_model.kept;
    const other = kept === "uplift_model" ? "response_model" : "uplift_model";
    const pts = (name) => {
      const value = report.models[name].uplift_at_k.value;
      return missing(value) ? "–" : points(value, 1).replace(" pp", " points");
    };
    return `NetLift's top ${k}%: ${pts(kept)}. ${report.model_labels[other]}'s top ${k}%: ${pts(other)}.`;
  }

  // A share: 0.202 -> "20.2%".
  function percent(value, digits = 1) {
    if (missing(value)) return "–";
    return `${(Number(value) * 100).toFixed(digits)}%`;
  }

  function count(value) {
    if (missing(value)) return "–";
    return Math.round(Number(value)).toLocaleString("en-US");
  }

  // Money in the chosen currency: money(1234.5, "EGP") -> "EGP 1,234.50", money(-2) -> "EGP −2.00".
  function money(value, currency = DEFAULT_CURRENCY, digits = 2) {
    if (missing(value)) return "–";
    const code = CURRENCIES.includes(currency) ? currency : DEFAULT_CURRENCY;
    const amount = Math.abs(Number(value)).toLocaleString("en-US", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
    return `${code} ${Number(value) < 0 ? "−" : ""}${amount}`;
  }

  // "95% interval a to b" with any formatter.
  function interval(estimate, format) {
    if (!estimate) return "";
    return `95% interval ${format(estimate.ci_low)} to ${format(estimate.ci_high)}`;
  }

  function label(recommendation, labels = LABELS) {
    return labels[recommendation] || LABELS[recommendation] || String(recommendation);
  }

  // The uplift curve as SVG geometry. curve: the report's uplift_curve block. The y range
  // always includes 0, so a model that loses money below the line shows it.
  function curveGeometry(curve, width, height, pad = { top: 16, right: 16, bottom: 36, left: 52 }) {
    const names = ["uplift_model", "response_model", "random"];
    const xs = curve.share_contacted;
    const all = names.flatMap((name) => curve[name]);
    let low = Math.min(0, ...all);
    let high = Math.max(0, ...all);
    if (high === low) high = low + 1;
    const span = high - low;
    low -= span * 0.05;
    high += span * 0.08;
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    const x = (share) => pad.left + share * plotW;
    const y = (value) => pad.top + (1 - (value - low) / (high - low)) * plotH;
    const path = (values) =>
      values.map((v, i) => `${i === 0 ? "M" : "L"}${x(xs[i]).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const paths = {};
    names.forEach((name) => { paths[name] = path(curve[name]); });
    return {
      paths,
      zeroY: y(0),
      xTicks: [0, 0.2, 0.4, 0.6, 0.8, 1].map((share) => ({ share, x: x(share), label: `${share * 100}%` })),
      yTicks: niceTicks(low, high, 5).map((value) => ({ value, y: y(value) })),
      x,
      y,
      plot: { left: pad.left, top: pad.top, right: width - pad.right, bottom: height - pad.bottom },
    };
  }

  // About n round tick values between low and high.
  function niceTicks(low, high, n) {
    const raw = (high - low) / Math.max(1, n);
    const magnitude = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((s) => s >= raw) || raw;
    const ticks = [];
    for (let v = Math.ceil(low / step) * step; v <= high + 1e-12; v += step) {
      ticks.push(Math.round(v / step) * step + 0); // + 0 turns -0 into 0, so no "-0.0" label
    }
    return ticks;
  }

  // The value of each curve at a share contacted (the grid is regular).
  function curveAt(curve, name, share) {
    const xs = curve.share_contacted;
    const values = curve[name];
    if (share <= xs[0]) return values[0];
    for (let i = 1; i < xs.length; i += 1) {
      if (share <= xs[i]) {
        const f = (share - xs[i - 1]) / (xs[i] - xs[i - 1]);
        return values[i - 1] + f * (values[i] - values[i - 1]);
      }
    }
    return values[values.length - 1];
  }

  // Customers sorted by uplift (highest first), filtered by recommendation ("all" keeps all).
  function filterCustomers(customers, recommendation) {
    const kept = recommendation === "all"
      ? customers.slice()
      : customers.filter((c) => c.recommendation === recommendation);
    // Do not contact lists the most harmful contacts first; every other view the largest effect.
    return recommendation === "suppress"
      ? kept.sort((a, b) => a.uplift - b.uplift)
      : kept.sort((a, b) => b.uplift - a.uplift);
  }

  function counts(customers) {
    const out = { all: customers.length, contact: 0, suppress: 0, no_action: 0 };
    customers.forEach((c) => { if (c.recommendation in out) out[c.recommendation] += 1; });
    return out;
  }

  function csvField(value) {
    const text = String(value ?? "");
    return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  }

  // A text value that a spreadsheet would read as a formula (it starts with =, +, -, @, a tab or a
  // carriage return) gets a leading single quote, so it opens as plain text. Numbers never pass here.
  function plainText(value) {
    const text = String(value ?? "");
    return /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
  }

  // The customers to contact, highest uplift first, as CSV text. customer_id, the action and the
  // reason are text and are neutralised; uplift and decile are numbers and are written as they are.
  function contactCsv(customers) {
    const header = ["customer_id", "action", "uplift", "decile", "reason"];
    const lines = [header.join(",")];
    filterCustomers(customers, "contact").forEach((c) => {
      const fields = [plainText(c.customer_id), plainText(label(c.recommendation)), c.uplift, c.decile, plainText(c.reason)];
      lines.push(fields.map(csvField).join(","));
    });
    return `${lines.join("\n")}\n`;
  }

  // The plan request from the form's text values; throws an Error with a readable message.
  function planBody(values) {
    const number = (name, text, { required = true, positive = false } = {}) => {
      const trimmed = String(text ?? "").trim();
      if (trimmed === "") {
        if (required) throw new Error(`Enter the ${name}.`);
        return null;
      }
      const value = Number(trimmed);
      if (!Number.isFinite(value) || value < 0) throw new Error(`The ${name} must be a number of 0 or more.`);
      if (positive && value === 0) throw new Error(`The ${name} must be above 0.`);
      return value;
    };
    const mode = values.mode === "fixed_budget" ? "fixed_budget" : "profit_maximising";
    const body = {
      cost_per_contact: number("cost per contact", values.cost_per_contact),
      margin: number("margin per conversion", values.margin, { positive: true }),
      offer_cost: number("offer cost", values.offer_cost, { required: false }) ?? 0,
      mode,
    };
    const budget = number("budget", values.budget, { required: mode === "fixed_budget" });
    if (budget !== null) body.budget = budget;
    return body;
  }

  // The API's error envelope as one message and a list of problems.
  function errorText(payload, fallback) {
    const error = payload && payload.error;
    if (!error) return { message: fallback, problems: [] };
    const problems = Array.isArray(error.details)
      ? error.details.map((d) => d.problem || d.message || JSON.stringify(d)).filter(Boolean)
      : [];
    return { message: error.message || fallback, problems };
  }

  return {
    LABELS,
    ORDER,
    CURRENCIES,
    DEFAULT_CURRENCY,
    EXAMPLE,
    MAX_ROWS_SHOWN,
    points,
    headline,
    percent,
    count,
    money,
    interval,
    label,
    curveGeometry,
    niceTicks,
    curveAt,
    filterCustomers,
    counts,
    contactCsv,
    planBody,
    errorText,
  };
})();

if (typeof module !== "undefined") module.exports = CampaignCore;
