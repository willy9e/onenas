import type { Config, SearchResult } from "./types";
import type { PaletteEntry, PaletteState, UpdateState } from "./state";
import { refreshAppearance } from "./appearance";
import { sendAsk } from "./ask";
import { $, $$, api, esc, guard, icon, ls, toast } from "./dom";
import { addonNav, addonPalette, hasAddon } from "./addons";
import { A } from "./events";
import { openPreview } from "./preview";
import { openRename } from "./rename";
import { addonRole, can, go, mayOpen, navItems, runsIt, SETUP_PAGES } from "./router";
import { STEP_LABEL, groups } from "./settings";
import { S } from "./state";
import { refreshUpdatePill } from "./updates";

/** label, icon, what it does, and when it shows: not to an account the NAS would refuse it to, or whose page it isn't */
export const ACTIONS: [label: string, icon: string, run: () => unknown, when?: () => boolean][] = [
  ["Back up OneNAS now", "bolt", () => A.backupNow(), () => runsIt()],
  ["Check for updates", "bolt", () => guard(async () => { const u = await api<UpdateState>("/api/updates/check", { method: "POST" }); S.cfg = await api<Config>("/api/config"); refreshUpdatePill();
    toast(u.available ? `OneNAS ${u.latest} is available: Settings → Updates` : u.check && !u.check.ok ? u.check.message ?? "Couldn't check for updates" : "OneNAS is up to date", 4000); }), () => runsIt()],
  ["Look for new files now", "bolt", () => A.scan(), () => runsIt()],
  ["Switch to dark mode", "bolt", () => { ls("mode", "dark"); refreshAppearance(); }, () => document.documentElement.dataset.mode !== "dark"],
  ["Switch to light mode", "bolt", () => { ls("mode", "light"); refreshAppearance(); }, () => document.documentElement.dataset.mode === "dark"],
  ["Rename files in bulk (select files in Search or Browse first)", "bolt", () => S.sel.size ? openRename([...S.sel]) : go("browse"), () => can("organize")],
  ["Review history (undo)", "history", () => { S.rv = { ...S.rv, tab: "history" }; go("review"); }, () => mayOpen("review")],
  ["Clean up: free space", "trash", () => go("cleanup"), () => mayOpen("cleanup")],
  ["Recycle bin: what's in it", "trash", () => go("recycle"), () => runsIt()],
  ["Import from Google Takeout or iCloud", "download", () => go("import"), () => mayOpen("import")],
  ["Apps: Docker containers", "box", () => go("apps"), () => mayOpen("apps")],
  ["Drives & folders", "drive", () => go("settings", {}, "drives"), () => runsIt()],
  ["What changed this week", "history", () => go("changes"), () => mayOpen("changes")],
];

export function paletteItems(q: string): PaletteEntry[] {
  const t = q.trim().toLowerCase(), has = (x: string) => !t || x.toLowerCase().includes(t);
  const out: PaletteEntry[] = [];
  [...navItems(), ...addonNav().filter(n => SETUP_PAGES.includes(n[0]) && mayOpen(n[0]))].forEach(([r, l, ic]) => has(l) && out.push({ label: l, hint: "Go to", ic, run: () => go(r) }));
  if (runsIt()) groups().forEach(([g, gl, parts]) => {
    if (has(`settings ${gl}`)) out.push({ label: `Settings › ${gl}`, hint: "Go to", ic: "gear", run: () => go("settings", {}, g) });
    if (parts.length > 1) parts.forEach(p => has(`settings ${STEP_LABEL[p]}`) && !has(`settings ${gl}`) && out.push({ label: `Settings › ${gl} › ${STEP_LABEL[p]}`, hint: "Go to", ic: "gear", run: () => go("settings", {}, p) }));
  });
  ACTIONS.forEach(([l, ic, run, when]) => (!when || when()) && has(l) && out.push({ label: l, hint: "Action", ic, run }));
  if (["owner", "editor"].includes(addonRole() ?? "")) addonPalette().forEach(([l, ic, run]) => has(l) && out.push({ label: l, hint: "Action", ic, run }));
  if (t) {
    out.push({ label: `Search files for “${q.trim()}”`, hint: "Search", ic: "search", run: () => go("search", { q: q.trim() }) });
    if (hasAddon("ai") && mayOpen("ask")) out.push({ label: `Ask: ${q.trim()}`, hint: "Ask", ic: "ask", run: () => { go("ask"); setTimeout(() => sendAsk(q.trim()), 50); } });
  }
  return out.slice(0, 40);
}

export function openPalette() {
  const bg = document.createElement("div"); bg.className = "modal-bg palette";
  bg.innerHTML = `<div class="pal" role="dialog" aria-label="Jump to or run"><div class="palq">${icon("search")}<input id="palq" placeholder="Go to a page, run an action, or find a file…" autocomplete="off" aria-label="Command"></div>
    <div class="pallist" id="pallist" role="listbox"></div><div class="palfoot muted small"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>↵</kbd> open</span><span><kbd>esc</kbd> close</span></div></div>`;
  bg.onclick = e => { if (e.target === bg) closePalette(); };
  document.body.appendChild(bg);
  const pal: PaletteState = S.pal = { i: 0, items: [], files: [], q: "" };
  const inp = $<HTMLInputElement>("#palq");
  inp.oninput = () => { pal.q = inp.value; pal.i = 0; drawPalette(); clearTimeout(pal.t);
    pal.t = setTimeout(async () => { const q = inp.value.trim(); if (q.length < 2) { pal.files = []; return drawPalette(); }
      const r = await api<SearchResult>(`/api/search?q=${encodeURIComponent(q)}&limit=6`).catch(() => ({ results: [] }));
      if (inp.value.trim() === q) { pal.files = r.results || []; r.results.forEach(x => S.byId.set(x.id, x)); drawPalette(); } }, 180); };
  drawPalette(); inp.focus();
}

export function drawPalette() {
  const p = S.pal; if (!p) return;
  const files: PaletteEntry[] = p.files.map(f => ({ label: f.title || f.name, sub: f.path, hint: "File", ic: "folder", run: () => openPreview(f.id) }));
  p.items = [...paletteItems(p.q).slice(0, p.q ? 8 : 40), ...files];
  if (p.q) p.items.push(...paletteItems(p.q).slice(8));
  p.i = Math.min(p.i, Math.max(0, p.items.length - 1));
  $("#pallist").innerHTML = p.items.length ? p.items.map((x, i) => `<div class="palit ${i === p.i ? "on" : ""}" role="option" aria-selected="${i === p.i}" data-i="${i}">${icon(x.ic)}<span class="grow">${esc(x.label)}${x.sub ? `<span class="muted small"> ${esc(x.sub)}</span>` : ""}</span><span class="muted small">${x.hint}</span></div>`).join("")
    : `<div class="muted small" style="padding:14px">Nothing matches.</div>`;
  $$("#pallist .palit").forEach(el => { el.onmousemove = () => { const i = Number(el.dataset.i); if (p.i !== i) { p.i = i; drawPalette(); } }; el.onclick = () => runPalette(Number(el.dataset.i)); });
  $("#pallist .palit.on")?.scrollIntoView({ block: "nearest" });
}

export function runPalette(i: number) { const x = S.pal?.items[i]; closePalette(); if (x) x.run(); }

export function closePalette() { $(".palette")?.remove(); S.pal = null; }

export function paletteKey(e: KeyboardEvent) {
  const p = S.pal; if (!p) return;
  if (e.key === "Escape") { e.preventDefault(); closePalette(); }
  else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); const n = p.items.length; if (n) { p.i = (p.i + (e.key === "ArrowDown" ? 1 : n - 1)) % n; drawPalette(); } }
  else if (e.key === "Enter") { e.preventDefault(); runPalette(p.i); }
}
