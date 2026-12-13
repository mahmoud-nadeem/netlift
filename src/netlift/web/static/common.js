// Shared by every page: the mock banner and number formatting. No external code.
"use strict";

const NetLift = {
  // Ask the API whether it serves the champion or the T45 mock, and say so.
  async health() {
    const banner = document.getElementById("mock-banner");
    try {
      const response = await fetch("/health", { headers: { Accept: "application/json" } });
      const body = await response.json();
      const mock = body.mode !== "live";
      NetLift.status(mock ? "mock" : "live", mock ? "Mock API: synthetic scores" : "Live: champion model");
      if (banner) {
        banner.hidden = !mock;
        banner.textContent = mock
          ? "Mock mode: the API is serving the T45 mock, not the champion. Every score and plan it returns is synthetic."
          : "";
      }
      return body;
    } catch (error) {
      NetLift.status("", "API not reachable");
      if (banner) {
        banner.hidden = false;
        banner.textContent = "The NetLift API is not reachable.";
      }
      return null;
    }
  },

  // The small status chip in the planner, if the page has one.
  status(kind, text) {
    const chip = document.getElementById("api-status");
    if (!chip) return;
    chip.className = `status ${kind}`;
    chip.textContent = text;
  },

  number(value, digits = 2) {
    if (value === null || value === undefined || Number.isNaN(value)) return "–";
    return Number(value).toLocaleString("en-US", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  },

  interval(estimate, digits = 2) {
    if (!estimate) return "";
    return `95% interval ${NetLift.number(estimate.ci_low, digits)} to ${NetLift.number(estimate.ci_high, digits)}`;
  },

  escape(text) {
    const span = document.createElement("span");
    span.textContent = String(text);
    return span.innerHTML;
  },
};

document.addEventListener("DOMContentLoaded", () => {
  NetLift.health();
});
