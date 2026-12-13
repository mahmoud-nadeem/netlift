// Page motion shared by every page: scroll progress, header state, scroll reveal,
// the hero spotlight, card tilt, magnetic buttons, the rotating headline word and count-ups.
// Content is complete in the HTML; this file only animates it, and stays still for reduced motion.
"use strict";

(() => {
  const header = document.querySelector("header.site");
  const bar = document.createElement("div");
  bar.className = "progress";
  bar.setAttribute("aria-hidden", "true");
  document.body.prepend(bar);
  const onScroll = () => {
    const max = document.documentElement.scrollHeight - window.innerHeight;
    bar.style.setProperty("--p", max > 0 ? String(window.scrollY / max) : "0");
    if (header) header.classList.toggle("scrolled", window.scrollY > 8);
  };
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const finePointer = window.matchMedia("(pointer: fine)").matches;

  // Scroll reveal, staggered inside each group.
  if ("IntersectionObserver" in window) {
    document.documentElement.classList.add("js");
    const groups = [
      ".section-head", ".split > *", ".matrix .cell", ".rules .rule", ".tour", ".sim",
      ".uses > div", ".facts > div", ".limits", ".chart-card", ".served-box", ".members li",
      ".glossary > div", ".prose > *", ".formula", ".checks li", ".workspace-head",
    ];
    const seen = new Set();
    groups.forEach((sel) => {
      document.querySelectorAll(sel).forEach((el, i) => {
        if (seen.has(el) || el.closest(".hero, .page-head")) return;
        seen.add(el);
        el.classList.add("reveal");
        el.style.setProperty("--d", `${Math.min(i % 6, 5) * 0.08}s`);
      });
    });
    const io = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add("in");
        io.unobserve(entry.target);
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
    seen.forEach((el) => io.observe(el));
  }

  // Spotlight that follows the pointer across the navy stages.
  if (finePointer) {
    document.querySelectorAll(".hero, .page-head").forEach((stage) => {
      stage.addEventListener("pointermove", (e) => {
        const r = stage.getBoundingClientRect();
        stage.style.setProperty("--mx", `${e.clientX - r.left}px`);
        stage.style.setProperty("--my", `${e.clientY - r.top}px`);
      });
    });

    // 3D tilt on the hero chart and the customer matrix.
    document.querySelectorAll(".liftchart, .matrix .cell").forEach((card) => {
      const max = card.classList.contains("liftchart") ? 6 : 4;
      card.addEventListener("pointermove", (e) => {
        const r = card.getBoundingClientRect();
        const x = (e.clientX - r.left) / r.width - 0.5;
        const y = (e.clientY - r.top) / r.height - 0.5;
        card.style.transform = `perspective(900px) rotateY(${x * max}deg) rotateX(${-y * max}deg) translateY(-4px)`;
      });
      card.addEventListener("pointerleave", () => { card.style.transform = ""; });
    });

    // Buttons lean toward the pointer.
    document.querySelectorAll(".btn, header.site nav a.cta").forEach((btn) => {
      btn.addEventListener("pointermove", (e) => {
        const r = btn.getBoundingClientRect();
        const x = e.clientX - r.left - r.width / 2;
        const y = e.clientY - r.top - r.height / 2;
        btn.style.transform = `translate(${x * 0.18}px, ${y * 0.28}px)`;
      });
      btn.addEventListener("pointerleave", () => { btn.style.transform = ""; });
    });
  }

  // The headline's last word cycles; screen readers keep the original sentence.
  const word = document.querySelector(".hero h1 em");
  if (word) {
    const h1 = word.closest("h1");
    h1.setAttribute("aria-label", h1.textContent.replace(/\s+/g, " ").trim());
    word.setAttribute("aria-hidden", "true");
    const words = [word.textContent, "pay off", "matter", "convert"];
    let n = 0;
    setInterval(() => {
      if (document.hidden) return;
      n = (n + 1) % words.length;
      word.classList.remove("swap");
      void word.offsetWidth;
      word.textContent = words[n];
      word.classList.add("swap");
    }, 2600);
  }

  // Count up the evidence figures when they come into view.
  const figures = [...document.querySelectorAll(".night .facts b")];
  if (figures.length && "IntersectionObserver" in window) {
    const run = (el) => {
      const text = el.textContent;
      const m = text.match(/^([^\d]*)([\d,]*\.?\d+)(.*)$/);
      if (!m) return;
      const [, prefix, raw, suffix] = m;
      const target = Number(raw.replace(/,/g, ""));
      const decimals = raw.includes(".") ? raw.split(".")[1].length : 0;
      const fmt = (v) => (raw.includes(",")
        ? v.toLocaleString("en-US", { maximumFractionDigits: decimals, minimumFractionDigits: decimals })
        : v.toFixed(decimals));
      const start = performance.now();
      const step = (now) => {
        const t = Math.min(1, (now - start) / 1600);
        const eased = 1 - Math.pow(1 - t, 4);
        el.textContent = t < 1 ? `${prefix}${fmt(target * eased)}${suffix}` : text;
        if (t < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    };
    const io = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        io.unobserve(entry.target);
        run(entry.target);
      });
    }, { threshold: 0.6 });
    figures.forEach((el) => io.observe(el));
  }
})();
