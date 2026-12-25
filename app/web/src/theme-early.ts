// Runs in <head>, before the page paints, so it never flashes the wrong colors:
// applies the saved light/dark mode and accent. The app keeps them up to date afterwards (appearance.ts).
(function () {
  const d = document.documentElement;
  let mode = "auto", accent: Record<string, Record<string, string>> | null = null;
  try {
    mode = localStorage.getItem("onenas.mode") || localStorage.getItem("hub.mode") || mode;
    accent = JSON.parse(localStorage.getItem("onenas.accentCss") || "null") as Record<string, Record<string, string>> | null;
  } catch { /* storage blocked: use the defaults */ }
  if (mode === "auto") mode = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  d.dataset.mode = mode;
  const mine = accent?.[mode], side = accent?.dark, ok = (c?: string) => /^#[0-9a-f]{6}$/i.test(c ?? "");
  if (side && ok(side.text) && ok(side.fill) && ok(side.ink)) { d.style.setProperty("--side-accent", side.text!); d.style.setProperty("--side-fill", side.fill!); d.style.setProperty("--side-ink", side.ink!); d.dataset.sideInk = side.ink === "#ffffff" ? "light" : "dark"; }
  if (mine && ok(mine.text) && ok(mine.fill) && ok(mine.ink)) { d.style.setProperty("--accent", mine.text!); d.style.setProperty("--fill", mine.fill!); d.style.setProperty("--accent-ink", mine.ink!); d.dataset.ink = mine.ink === "#ffffff" ? "light" : "dark"; }
  else if (mode === "dark") { d.style.setProperty("--accent", "#a2b2fd"); d.style.setProperty("--accent-ink", "#0d0d0f"); d.dataset.ink = "dark"; }
})();
