// Planner logic without the page: the request body and the stale-result guard.
// Loaded by index.html before planner.js, and by tests/js/planner-core.test.js in Node.
"use strict";

const PlannerCore = (() => {
  const RESERVED = ["contact_cost", "conversion_margin"];

  // Non-empty lines of a CSV text, without their line endings.
  function lines(text) {
    return text.replace(/^﻿/, "").split(/\r?\n/).filter((line) => line.trim() !== "");
  }

  // The header's column names. Header names are plain; quotes are stripped.
  function headerNames(text) {
    const first = lines(text)[0] || "";
    return first.split(",").map((name) => name.trim().replace(/^"(.*)"$/, "$1"));
  }

  // The uploaded file, unchanged, with the two economics columns put in front of every
  // line. Data lines are never split, so quoted fields with commas reach the server as
  // they are, and the server's CSV reader parses them.
  function withEconomics(text, contactCost, margin) {
    const all = lines(text);
    if (all.length < 2) throw new Error("The CSV needs a header row and at least one customer.");
    const names = headerNames(text);
    const clash = RESERVED.filter((name) => names.includes(name));
    if (clash.length) {
      throw new Error(`Remove the column(s) ${clash.join(", ")}: the planner adds the cost and margin you enter.`);
    }
    if (!names.includes("customer_id")) throw new Error("The CSV needs a customer_id column.");
    const body = all.slice(1).map((line) => `${contactCost},${margin},${line}`);
    return [`contact_cost,conversion_margin,${all[0]}`, ...body].join("\n") + "\n";
  }

  // Customer rows in the file (non-empty lines after the header).
  function rowCount(text) {
    return Math.max(0, lines(text).length - 1);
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
