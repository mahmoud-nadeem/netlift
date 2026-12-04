// Planner logic without the page: the request body and the stale-result guard.
// Loaded by index.html before planner.js, and by tests/js/planner-core.test.js in Node.
"use strict";

const PlannerCore = (() => {
  const RESERVED = ["contact_cost", "conversion_margin"];

  // Non-empty logical CSV records, without their line endings. A line break inside a quoted
  // field belongs to the field, so a customer_id of "ACME<newline>West" stays one record. As in
  // Python's csv.reader, which parses the upload on the server, a quote opens a quoted field
  // only at the start of a field, and "" inside a quoted field is an escaped quote.
  function records(text) {
    const source = text.replace(/^\uFEFF/, "");
    const found = [];
    let start = 0;
    let quoted = false;
    let fieldStart = true;
    for (let i = 0; i < source.length; i += 1) {
      const ch = source[i];
      if (quoted) {
        if (ch === '"') {
          if (source[i + 1] === '"') i += 1;
          else quoted = false;
        }
      } else if (ch === '"' && fieldStart) {
        quoted = true;
        fieldStart = false;
      } else if (ch === ",") {
        fieldStart = true;
      } else if (ch === "\n") {
        const end = i > start && source[i - 1] === "\r" ? i - 1 : i;
        found.push(source.slice(start, end));
        start = i + 1;
        fieldStart = true;
      } else {
        fieldStart = false;
      }
    }
    found.push(source.slice(start));
    return found.filter((record) => record.trim() !== "");
  }

  // The header's column names. Header names are plain; quotes are stripped.
  function headerNames(text) {
    const first = records(text)[0] || "";
    return first.split(",").map((name) => name.trim().replace(/^"(.*)"$/, "$1"));
  }

  // The uploaded file, unchanged, with the two economics columns put in front of every
  // record. Records are never split into fields, so quoted fields with commas or line
  // breaks reach the server as they are, and the server's CSV reader parses them.
  function withEconomics(text, contactCost, margin) {
    const all = records(text);
    if (all.length < 2) throw new Error("The CSV needs a header row and at least one customer.");
    const names = headerNames(text);
    const clash = RESERVED.filter((name) => names.includes(name));
    if (clash.length) {
      throw new Error(`Remove the column(s) ${clash.join(", ")}: the planner adds the cost and margin you enter.`);
    }
    if (!names.includes("customer_id")) throw new Error("The CSV needs a customer_id column.");
    const body = all.slice(1).map((record) => `${contactCost},${margin},${record}`);
    return [`contact_cost,conversion_margin,${all[0]}`, ...body].join("\n") + "\n";
  }

  // Customers in the file: non-empty records after the header.
  function rowCount(text) {
    return Math.max(0, records(text).length - 1);
  }

  // One token per input: a response is used only if its token is still the current one.
  function createGate() {
    let current = 0;
    return {
      next() { current += 1; return current; },
      isCurrent(token) { return token === current; },
    };
  }

  return { withEconomics, headerNames, rowCount, createGate };
})();

if (typeof module !== "undefined") module.exports = PlannerCore;
