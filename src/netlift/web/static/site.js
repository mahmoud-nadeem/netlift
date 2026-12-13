// Landing-page interactions: the product tour tabs and the illustrative simulator.
"use strict";

(() => {
  const tabs = [...document.querySelectorAll('.tour-steps [role="tab"]')];
  const select = (tab) => {
    tabs.forEach((t) => {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
    });
  };
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => select(tab));
    tab.addEventListener("keydown", (event) => {
      const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      const next = tabs[(i + step + tabs.length) % tabs.length];
      select(next);
      next.focus();
    });
  });

  // Simplified scenario: 10,000 customers, one constant effect, no offer cost. Not model output.
  const sim = document.getElementById("simulator");
  if (!sim) return;
  const get = (id) => Number(document.getElementById(id).value);
  const put = (id, text) => { document.getElementById(id).textContent = text; };
  const money = (v) => v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const update = () => {
    const budget = get("sim-budget");
    const cost = get("sim-cost");
    const margin = get("sim-margin");
    const uplift = get("sim-uplift") / 100;
    const contacts = Math.min(10000, Math.floor(budget / cost + 1e-9));
    const conversions = contacts * uplift;
    const revenue = conversions * margin;
    const spend = contacts * cost;
    const profit = revenue - spend;
    put("sim-budget-out", budget.toLocaleString("en-US"));
    put("sim-cost-out", cost.toFixed(2));
    put("sim-margin-out", String(margin));
    put("sim-uplift-out", `${(uplift * 100).toFixed(1)} pp`);
    put("sim-contacts", contacts.toLocaleString("en-US"));
    put("sim-conv", conversions.toFixed(1));
    put("sim-rev", money(revenue));
    put("sim-spend", money(spend));
    const out = document.getElementById("sim-profit");
    out.textContent = `${profit < 0 ? "−" : ""}${money(Math.abs(profit))}`;
    out.className = profit < 0 ? "neg" : "pos";
    const top = Math.max(revenue, spend, 1);
    document.getElementById("sim-bar-rev").style.width = `${(revenue / top) * 100}%`;
    document.getElementById("sim-bar-cost").style.width = `${(spend / top) * 100}%`;
  };
  sim.addEventListener("input", update);
  update();
})();

