// Tests for src/netlift/web/static/planner-core.js. Run with: node tests/js/planner-core.test.js
"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const core = require(path.join(__dirname, "..", "..", "src", "netlift", "web", "static", "planner-core.js"));

// Quoted fields with commas and escaped quotes survive unchanged (#139, Mohammed's review).
const uploaded = 'customer_id,f0,f1\r\n"ACME, West",0.06,0.0\r\n"Smith ""Jr""",-0.05,0.0\r\n';
const sent = core.withEconomics(uploaded, "0.1", "50");
assert.equal(
  sent,
  'contact_cost,conversion_margin,customer_id,f0,f1\n0.1,50,"ACME, West",0.06,0.0\n0.1,50,"Smith ""Jr""",-0.05,0.0\n',
);
assert.equal(core.rowCount(uploaded), 2);

// A quoted ID with a line break inside is one customer, sent unchanged (#139, Mohammed's review:
// "ACME\nWest" was counted as 2 rows and became "ACME\n5,200,West").
const multiline = 'customer_id,f0,f1\n"ACME\nWest",0.06,0.015\n';
assert.equal(core.rowCount(multiline), 1);
assert.equal(
  core.withEconomics(multiline, "5", "200"),
  'contact_cost,conversion_margin,customer_id,f0,f1\n5,200,"ACME\nWest",0.06,0.015\n',
);

// The same with Windows line endings, next to an escaped quote: the break inside the quotes is
// kept as it is, and only the record endings become "\n".
const crlf = 'customer_id,f0,f1\r\n"ACME\r\nWest",0.06,0.015\r\n"B ""x""",1,2\r\n';
assert.equal(core.rowCount(crlf), 2);
assert.equal(
  core.withEconomics(crlf, "5", "200"),
  'contact_cost,conversion_margin,customer_id,f0,f1\n5,200,"ACME\r\nWest",0.06,0.015\n5,200,"B ""x""",1,2\n',
);

// As in Python's csv.reader, a quote inside an unquoted field is a plain character.
assert.equal(core.rowCount('customer_id,f0,f1\nab"c,1,2\nd,3,4\n'), 2);

// The planner refuses a file that already has the economics columns or lacks an ID.
assert.throws(() => core.withEconomics("customer_id,contact_cost,f0\nc1,1,2\n", "1", "2"), /Remove the column/);
assert.throws(() => core.withEconomics("f0,f1\n1,2\n", "1", "2"), /customer_id/);
assert.throws(() => core.withEconomics("customer_id,f0\n", "1", "2"), /at least one customer/);

// Switching files: a response for the old input is ignored (#139, Mohammed's review).
const gate = core.createGate();
const forFileA = gate.next();
const forFileB = gate.next();
assert.equal(gate.isCurrent(forFileA), false);
assert.equal(gate.isCurrent(forFileB), true);

console.log("planner-core: all tests passed");
