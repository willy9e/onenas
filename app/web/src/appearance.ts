import type { Actions } from "./types";
import { $, $$, ls, tgt } from "./dom";
import { meRole } from "./router";

// The ready-made colors: tameAccent keeps the hue, fixes the lightness for the mode and caps the
// chroma (OKLCH), so each reads as calm and passes contrast in light and dark. A color someone picks
// themselves is used exactly as it is on buttons, bars and badges (--fill). Words and icons (--accent)
// use it too, or the nearest shade that can be read on the page.
export const ACCENTS = [["Indigo", "#4f5bd5"], ["Sage", "#3f7d6b"], ["Ocean", "#2f7fa8"], ["Plum", "#8a5a9e"], ["Clay", "#b86a4b"],
  ["Rose", "#b23a6b"], ["Sand", "#8a6a1f"], ["Nord", "#5e81ac"], ["Graphite", "#3a3a40"]];

export const OLD_THEMES: Record<string, string> = { forest: "#3f7d6b", ocean: "#2f7fa8", sunset: "#b86a4b", lavender: "#8a5a9e", rose: "#b23a6b", sand: "#8a6a1f", nord: "#5e81ac", graphite: "#3a3a40" };

export const HEX = /^#[0-9a-f]{6}$/i;

export const accentPick = () => { const a = ls("accent"); return a && HEX.test(a) ? a.toLowerCase() : OLD_THEMES[ls("theme") ?? ""] || ACCENTS[0]![1]; };

const lin = (c: number) => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
const rgbOf = (hex: string) => { const n = parseInt(hex.slice(1), 16); return [n >> 16 & 255, n >> 8 & 255, n & 255]; };
const lum = (c: number[]) => 0.2126 * lin(c[0]!) + 0.7152 * lin(c[1]!) + 0.0722 * lin(c[2]!);
const contrast = (a: number[], b: number[]) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
const CARD = { light: [255, 255, 255], dark: [25, 24, 29] };          // --card, app.css

const hexOf = (c: number[]) => "#" + c.map(v => v.toString(16).padStart(2, "0")).join("");

/** What a switch that's on has under its knob, which is white: the color itself, or where the knob would be lost on so
 *  light a color, the first darker shade of it that the knob stands out on. The iPhone app does the same. */
export function trackOf(fill: string) {
  const own = rgbOf(fill); let c = own;
  // 1.9: a little less than the ready-made colors have, which stay as they are
  for (let i = 0.02; contrast(c, [255, 255, 255]) < 1.9; i += 0.02) c = own.map(v => Math.round(v * (1 - i)));
  return c === own ? fill : hexOf(c);
}

/** The colors a pick gives: what's filled with it, what's written on that, words in it, and a switch that's on */
export function accentColors(pick: string, dark: boolean) {
  if (ACCENTS.some(([, h]) => h === pick)) { const c = tameAccent(pick, dark); return { fill: c, ink: dark ? "#0d0d0f" : "#ffffff", text: c, track: c }; }
  const card = dark ? CARD.dark : CARD.light, own = rgbOf(pick);
  const inkOn = (c: number[]) => contrast(c, [255, 255, 255]) >= contrast(c, [13, 13, 15]) ? "#ffffff" : "#0d0d0f";
  // toward white (dark) or black (light) only as far as it takes to be read, on a card and on its own tint (--soft)
  for (let i = 0; ; i += 0.02) {
    const c = own.map(v => Math.round(v + ((dark ? 255 : 0) - v) * Math.min(1, i))), soft = card.map((v, k) => v + (c[k]! - v) * 0.12);
    if (i < 1 && contrast(c, soft) < 4.5) continue;
    const text = hexOf(c);
    // white on a white page (or black on a black one): a switch that's on couldn't be seen
    const fill = contrast(own, card) < 1.2 ? text : pick;
    return { fill, ink: inkOn(rgbOf(fill)), text, track: trackOf(fill) };
  }
}

export function tameAccent(hex: string, dark: boolean) {
  const n = parseInt(hex.slice(1), 16), r = lin(n >> 16 & 255), g = lin(n >> 8 & 255), b = lin(n & 255);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b),
    m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b),
    s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s, B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s;
  const L = dark ? 0.78 : 0.5, h = Math.atan2(B, A);
  for (let C = Math.min(Math.hypot(A, B), 0.12); ; C -= 0.004) {
    const a = C * Math.cos(h), bb = C * Math.sin(h);
    const l3 = (L + 0.3963377774 * a + 0.2158037573 * bb) ** 3, m3 = (L - 0.1055613458 * a - 0.0638541728 * bb) ** 3,
      s3 = (L - 0.0894841775 * a - 1.2914855480 * bb) ** 3;
    const rgb = [4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3, -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3,
      -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3];
    if (C <= 0.004 || rgb.every(v => v >= -1e-4 && v <= 1.0001))
      return "#" + rgb.map(v => { v = Math.min(1, Math.max(0, v)); v = v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055; return Math.round(v * 255).toString(16).padStart(2, "0"); }).join("");
  }
}

export function applyTheme() {
  let m = ls("mode") || "auto";
  if (m === "auto") m = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const pick = accentPick(), light = accentColors(pick, false), dark = accentColors(pick, true), d = document.documentElement, use = m === "dark" ? dark : light;
  ls("accentCss", JSON.stringify({ light, dark }));      // read before first paint by index.html
  d.dataset.mode = m;
  d.style.setProperty("--accent", use.text);
  d.style.setProperty("--fill", use.fill);
  d.style.setProperty("--track", use.track);
  d.style.setProperty("--accent-ink", use.ink);
  // the logo's arms are light on a color that takes white, deep on one that takes black (app.css)
  d.dataset.ink = use.ink === "#ffffff" ? "light" : "dark"; d.dataset.sideInk = dark.ink === "#ffffff" ? "light" : "dark";
  // the menu is dark in both modes
  d.style.setProperty("--side-accent", dark.text); d.style.setProperty("--side-fill", dark.fill); d.style.setProperty("--side-ink", dark.ink);
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]'); if (meta) meta.content = m === "dark" ? "#09090b" : "#ecebee";
}

matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if ((ls("mode") || "auto") === "auto") applyTheme(); });

/** Under the swatches in Settings: a color of the person's own, and the shade words get when it differs */
const chipsHTML = (pick: string, text: string) => ACCENTS.some(([, h]) => h === pick) ? ""
  : `<span><i style="background:${pick}"></i>Your color ${pick.toUpperCase()}</span>${text === pick ? "" : `<span><i style="background:${text}"></i>For words</span>`}`;

/** Marks the color in use in the menus that are showing. They're changed in place: the color picker belongs
    to its input, and replacing that while it's open cuts the picker off from the page. */
function markAccent() {
  const pick = accentPick(), preset = ACCENTS.some(([, h]) => h === pick), text = accentColors(pick, document.documentElement.dataset.mode === "dark").text;
  $$(".appear .sw").forEach(b => b.classList.toggle("on", b.dataset.hex === pick));
  $$(".appear .swcustom").forEach(l => l.classList.toggle("on", !preset));
  $$(".appear-chips").forEach(c => { c.innerHTML = chipsHTML(pick, text); });
}

let nextAccent: string | null = null, calm = 0;
/** A color from the picker, which sends one for every move of the pointer. Only the latest is used, once a
    frame, and without the fades buttons and cards have, which would all start over for each one. */
export function pickAccent(hex: string) {
  const waiting = nextAccent !== null;
  nextAccent = hex.toLowerCase();
  if (waiting) return;
  requestAnimationFrame(() => {
    const c = nextAccent; nextAccent = null;
    if (!c || c === accentPick()) return;
    const d = document.documentElement;
    d.classList.add("recolor"); clearTimeout(calm); calm = window.setTimeout(() => d.classList.remove("recolor"), 200);
    ls("accent", c); applyTheme(); markAccent();
  });
}

export function appearanceHTML(full?: boolean) {
  const mode = ls("mode") || "auto", pick = accentPick(), preset = ACCENTS.some(([, h]) => h === pick), dark = document.documentElement.dataset.mode === "dark";
  const text = accentColors(pick, dark).text;
  if (full) return `<div class="appear full"><div class="appear-controls">
    <h5>Mode</h5><div class="seg">${[["light", "Light"], ["dark", "Dark"], ["auto", "System"]].map(([m, l]) => `<button data-act="setMode" data-mode="${m}" class="${m === mode ? "on" : ""}">${l}</button>`).join("")}</div>
    <h5>Accent color</h5>
    <p class="appear-note" style="margin:0 0 12px">Choose one of these, or Custom for a color of your own. Your own is used exactly as you picked it; only words get a lighter or darker shade, when they couldn't be read otherwise.</p>
    <div class="swatches">${ACCENTS.map(([n, h]) => `<button class="sw ${h === pick ? "on" : ""}" data-act="setAccent" data-hex="${h}" title="${n}" aria-label="${n}" style="background:${tameAccent(h, dark)}"></button>`).join("")}
      <label class="swcustom ${preset ? "" : "on"}" title="Any color"><input type="color" data-act="accentPick" value="${pick}" aria-label="Custom accent color">Custom</label></div>
    <div class="appear-chips">${chipsHTML(pick, text)}</div>
  </div>
  <div class="appear-preview" aria-hidden="true"><div class="small muted" style="margin-bottom:8px">Preview</div>
    <div class="apv">
      <div class="apv-menu"><div class="apv-brand"><span class="apv-logo"></span>OneNAS</div>
      <div class="apv-nav on">Photos<span>18k</span></div>
      <div class="apv-nav">Review<span>12</span></div></div>
      <div class="apv-card"><div class="row small"><b class="grow" style="font-weight:500">Storage</b><span class="muted">34%</span></div><div class="apv-bar"><i></i></div></div>
      <div class="row"><button class="primary grow" tabindex="-1">Approve 8</button><button class="grow" tabindex="-1">Not now</button></div>
      <a class="small" style="font-weight:500">View history →</a>
    </div></div></div>`;
  return `<div class="appear">
    <h5>Mode</h5><div class="seg">${[["auto", "System"], ["light", "Light"], ["dark", "Dark"]].map(([m, l]) => `<button data-act="setMode" data-mode="${m}" class="${m === mode ? "on" : ""}">${l}</button>`).join("")}</div>
    <h5>Accent color</h5>
    <div class="swatches">${ACCENTS.map(([n, h]) => `<button class="sw ${h === pick ? "on" : ""}" data-act="setAccent" data-hex="${h}" title="${n}" aria-label="${n}" style="background:${tameAccent(h, dark)}"></button>`).join("")}
      <label class="swcustom ${preset ? "" : "on"}" title="Any color"><input type="color" data-act="accentPick" value="${pick}" aria-label="Custom accent color">Custom</label></div>
    <p class="appear-note">Custom uses the exact color you pick. ${meRole() === "owner" ? '<a href="#/settings/appearance">More in Settings</a>' : '<a href="#/me">More in your account</a>'}</p>
  </div>`;
}

export function refreshAppearance() {
  applyTheme();
  const pop = $(".themepop"); if (pop) pop.innerHTML = appearanceHTML(false);
  const wz = $("#wz .appear"); if (wz) wz.outerHTML = appearanceHTML(true);
}

export function themeMenu() {
  const old = $(".themepop"); if (old) { old.remove(); $("#themeBtn").classList.remove("on"); return; }
  const pop = document.createElement("div"); pop.className = "themepop";
  pop.innerHTML = appearanceHTML(false);
  $(".top-actions").appendChild(pop); $("#themeBtn").classList.add("on");
}

document.addEventListener("click", e => {
  if ($(".themepop") && !tgt(e).closest(".themepop") && !tgt(e).closest("#themeBtn")) { $(".themepop").remove(); $("#themeBtn").classList.remove("on"); }
});

// What this page's buttons and links do (see events.ts)
export const actions = {
  themeMenu: () => themeMenu(),
  setMode: el => { ls("mode", el.dataset.mode ?? "auto"); refreshAppearance(); },
  setAccent: el => { if (el.dataset.hex) ls("accent", el.dataset.hex); applyTheme(); markAccent(); },
} satisfies Actions;
