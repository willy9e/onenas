/* OneNAS: built from web/src by esbuild. Edit the .ts files, not this. */
"use strict";
(() => {
  // src/theme-early.ts
  (function() {
    const d = document.documentElement;
    let mode = "auto", accent = null;
    try {
      mode = localStorage.getItem("onenas.mode") || localStorage.getItem("hub.mode") || mode;
      accent = JSON.parse(localStorage.getItem("onenas.accentCss") || "null");
    } catch {
    }
    if (mode === "auto") mode = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    d.dataset.mode = mode;
    const mine = accent?.[mode] ?? "";
    if (/^#[0-9a-f]{6}$/i.test(mine)) {
      d.style.setProperty("--accent", mine);
      d.style.setProperty("--accent-ink", mode === "dark" ? "#0d0d0f" : "#ffffff");
    } else if (mode === "dark") {
      d.style.setProperty("--accent", "#a2b2fd");
      d.style.setProperty("--accent-ink", "#0d0d0f");
    }
  })();
})();
//# sourceMappingURL=theme.js.map
