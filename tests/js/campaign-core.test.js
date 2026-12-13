// Tests for src/netlift/web/static/campaign-core.js. Run with: node tests/js/campaign-core.test.js
"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const core = require(path.join(__dirname, "..", "..", "src", "netlift", "web", "static", "campaign-core.js"));

// Display labels: the API's names stay, the page shows the product's words.
assert.equal(core.label("no_action"), "Save: no proven benefit");
assert.equal(core.label("suppress"), "Do not contact");
assert.equal(core.label("contact", { contact: "Contact" }), "Contact");

// Points, shares and money.
assert.equal(core.points(0.0279), "+2.79 pp");
assert.equal(core.points(-0.025, 1), "−2.5 pp");
assert.equal(core.points(0), "0.00 pp");
assert.equal(core.points(null), "–");
assert.equal(core.percent(0.202), "20.2%");

// The headline follows the kept model and takes its values from the report.
const report = {
  top_k: 0.2,
  targeting_model: { kept: "uplift_model" },
  model_labels: { uplift_model: "Uplift model", response_model: "Purchase likelihood" },
  models: { uplift_model: { uplift_at_k: { value: 0.0279 } }, response_model: { uplift_at_k: { value: 0.0051 } } },
};
assert.equal(core.headline(report), "NetLift's top 20%: +2.8 points. Purchase likelihood's top 20%: +0.5 points.");
report.targeting_model.kept = "response_model";
assert.equal(core.headline(report), "NetLift's top 20%: +0.5 points. Uplift model's top 20%: +2.8 points.");
assert.equal(core.money(1234.5), "EGP 1,234.50");
assert.equal(core.money(-20, "USD"), "USD −20.00");
assert.equal(core.money(5, "XYZ"), "EGP 5.00"); // unknown codes fall back to the default
assert.equal(core.DEFAULT_CURRENCY, "EGP");
assert.equal(core.interval({ ci_low: 0.01, ci_high: 0.03 }, core.points), "95% interval +1.00 pp to +3.00 pp");

// The curve geometry: three paths on one grid, y range including zero, ticks inside it.
const curve = {
  share_contacted: [0, 0.25, 0.5, 0.75, 1],
  uplift_model: [0, 6, 9, 10, 10],
  response_model: [0, 2, 4, 7, 10],
  random: [0, 2.5, 5, 7.5, 10],
};
const g = core.curveGeometry(curve, 760, 340);
for (const name of ["uplift_model", "response_model", "random"]) {
  assert.equal(g.paths[name].split(" ").length, 5);
  assert.ok(g.paths[name].startsWith("M52.0,"));
}
assert.ok(g.zeroY <= g.plot.bottom && g.zeroY >= g.plot.top);
assert.ok(g.y(10) < g.y(0)); // higher values are drawn higher
assert.equal(g.xTicks.length, 6);
g.yTicks.forEach((t) => assert.ok(t.y >= g.plot.top - 1e-9 && t.y <= g.plot.bottom + 1e-9));
const negative = core.curveGeometry({ ...curve, response_model: [0, -3, -2, 1, 10] }, 760, 340);
assert.ok(negative.y(-3) <= negative.plot.bottom);
assert.ok(Math.abs(core.curveAt(curve, "uplift_model", 0.2) - 4.8) < 1e-9);
assert.equal(core.curveAt(curve, "random", 1), 10);
assert.deepEqual(core.niceTicks(0, 10, 5), [0, 2, 4, 6, 8, 10]);
assert.ok(Object.is(core.niceTicks(-0.1, 6.8, 4)[0], 0)); // never -0, which prints as "-0.0"

// The target list: filter, sort by uplift, count, and the Contact CSV with quoting.
const customers = [
  { customer_id: "N1", uplift: 0.01, decile: 4, recommendation: "no_action", reason: "r1" },
  { customer_id: "N2", uplift: 0.03, decile: 1, recommendation: "contact", reason: 'adds "a lot", really' },
  { customer_id: "N3", uplift: -0.02, decile: 10, recommendation: "suppress", reason: "r3" },
  { customer_id: "N4", uplift: 0.02, decile: 2, recommendation: "contact", reason: "r4" },
];
assert.deepEqual(core.filterCustomers(customers, "contact").map((c) => c.customer_id), ["N2", "N4"]);
assert.deepEqual(core.filterCustomers(customers, "all").map((c) => c.customer_id), ["N2", "N4", "N1", "N3"]);
assert.deepEqual(
  core.filterCustomers([...customers, { ...customers[2], customer_id: "N5", uplift: -0.04 }], "suppress").map((c) => c.customer_id),
  ["N5", "N3"], // the most harmful first
);
assert.equal(customers[0].customer_id, "N1"); // the input is not reordered
assert.deepEqual(core.counts(customers), { all: 4, contact: 2, suppress: 1, no_action: 1 });
assert.equal(
  core.contactCsv(customers),
  'customer_id,action,uplift,decile,reason\nN2,Contact,0.03,1,"adds ""a lot"", really"\nN4,Contact,0.02,2,r4\n',
);

// Formula injection: text that starts with =, +, -, @, a tab or a carriage return opens as plain
// text (a leading single quote); the numbers, negative uplift included, are written as they are.
const risky = [
  { customer_id: '=HYPERLINK("http://x","y")', uplift: 0.05, decile: 1, recommendation: "contact", reason: "+ adds 3 pp" },
  { customer_id: "@SUM(A1)", uplift: 0.04, decile: 1, recommendation: "contact", reason: "-2 then =1+1" },
  { customer_id: "\tT1", uplift: 0.03, decile: 2, recommendation: "contact", reason: "\rcarriage" },
  { customer_id: "A1", uplift: 0.02, decile: 2, recommendation: "contact", reason: "a = b, fine" },
  { customer_id: "-7", uplift: -0.001, decile: 9, recommendation: "contact", reason: "plain" },
  { customer_id: "+20 100", uplift: 0.09, decile: 1, recommendation: "no_action", reason: "=not exported" },
];
assert.equal(
  core.contactCsv(risky),
  "customer_id,action,uplift,decile,reason\n" +
    '"\'=HYPERLINK(""http://x"",""y"")",Contact,0.05,1,\'+ adds 3 pp\n' +
    "'@SUM(A1),Contact,0.04,1,'-2 then =1+1\n" +
    "'\tT1,Contact,0.03,2,\"'\rcarriage\"\n" +
    'A1,Contact,0.02,2,"a = b, fine"\n' +
    "'-7,Contact,-0.001,9,plain\n",
);
for (const line of core.contactCsv(risky).split("\n").slice(1, -1)) {
  const first = line.replace(/^"/, "")[0];
  assert.ok(!"=+-@\t\r".includes(first), `a row starts with a formula character: ${JSON.stringify(line)}`);
}

// The plan request: numbers checked, the budget only when the goal needs it.
assert.deepEqual(
  core.planBody({ cost_per_contact: "1.5", margin: "150", offer_cost: "", budget: "", mode: "profit_maximising" }),
  { cost_per_contact: 1.5, margin: 150, offer_cost: 0, mode: "profit_maximising" },
);
assert.deepEqual(
  core.planBody({ cost_per_contact: "1", margin: "50", offer_cost: "2", budget: "300", mode: "fixed_budget" }),
  { cost_per_contact: 1, margin: 50, offer_cost: 2, mode: "fixed_budget", budget: 300 },
);
assert.throws(() => core.planBody({ cost_per_contact: "1", margin: "0", mode: "profit_maximising" }), /above 0/);
assert.throws(() => core.planBody({ cost_per_contact: "-1", margin: "5", mode: "profit_maximising" }), /0 or more/);
assert.throws(() => core.planBody({ cost_per_contact: "1", margin: "5", budget: "", mode: "fixed_budget" }), /budget/);

// The API's error envelope.
assert.deepEqual(
  core.errorText({ error: { message: "bad", details: [{ problem: "a" }, { problem: "b" }] } }, "x"),
  { message: "bad", problems: ["a", "b"] },
);
assert.deepEqual(core.errorText(null, "fallback"), { message: "fallback", problems: [] });

console.log("campaign-core: all tests passed");
