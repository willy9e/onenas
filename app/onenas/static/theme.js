/* OneNAS: built from web/src by esbuild. Edit the .ts files, not this. */
"use strict";
(() => {
  // src/theme-early.ts
  (function() {
    var d = document.documentElement, m = "auto", a = null;
    try {
      m = localStorage.getItem("onenas.mode") || localStorage.getItem("hub.mode") || m;
      a = JSON.parse(localStorage.getItem("onenas.accentCss") || "null");
    } catch (e) {
    }
    if (m === "auto") m = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    d.dataset.mode = m;
    if (a && /^#[0-9a-f]{6}$/i.test(a[m] || "")) {
      d.style.setProperty("--accent", a[m]);
      d.style.setProperty("--accent-ink", m === "dark" ? "#0d0d0f" : "#ffffff");
    } else if (m === "dark") {
      d.style.setProperty("--accent", "#a2b2fd");
      d.style.setProperty("--accent-ink", "#0d0d0f");
    }
  })();
})();
//# sourceMappingURL=theme.js.map
