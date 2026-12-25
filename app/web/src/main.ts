import type { Actions, Config, SavedSearch } from "./types";
import "./analytics";
import "./ask";
import "./browse";
import "./connections";
import "./deadlines";
import "./addons-page";
import "./cleanup";
import "./drive";
import "./changes";
import "./events";
import "./home";
import "./items";
import "./music";
import "./palette";
import "./photos";
import "./rename";
import "./safety";
import "./review";
import "./scan";
import "./search";
import "./security";
import "./settings";
import "./similar";
import "./status";
import "./trash";
import "./updates";

import * as browse from "./browse";
import * as deadlines from "./deadlines";
import * as dom from "./dom";
import * as events from "./events";
import * as addons from "./addons";
import * as home from "./home";
import * as items from "./items";
import * as prefs from "./prefs";
import * as preview from "./preview";
import * as router from "./router";
import * as search from "./search";
import * as state from "./state";
import { applyTheme } from "./appearance";
import { type PrefValues, applyUi, inTurn } from "./prefs";
import { startOffline } from "./offline";
import { refreshTasks } from "./tasks";
import { loadAddons } from "./addons";
import { $, $$, $maybe, api, guard, toast } from "./dom";
import { closePreview } from "./preview";
import { meRole, parseHash, render, renderNav, renderSaved, renderSideFoot } from "./router";
import { S } from "./state";

export async function loadSaved() { S.saved = await api<SavedSearch[]>("/api/saved").catch((): SavedSearch[] => []); renderSaved(); }

export async function refreshPending() { const s = await api<{ pending: number; due_30: number; due_counts: Record<string, number> }>("/api/stats").catch(() => null); if (s) { S.pending = s.pending; S.due = s.due_30; S.dueCounts = s.due_counts; renderNav(parseHash().route); } }

/** Another page opens, and what lay over the last one goes with it: Back is how a box is closed on a phone. Each is closed the way a click beside it
 *  closes it, so a box that waits for an answer gets its no. One with something that's shown only once (data-once) stays until its own button is pressed. */
function closeBoxes() {
  $$(".modal-bg:not([data-once]), .lightbox").forEach(b => { b.click(); b.remove(); });
  $maybe(".optpop")?.remove(); $maybe("#vtip")?.classList.add("hidden");
  const colors = $maybe(".themepop"); if (colors) { colors.remove(); $("#themeBtn").classList.remove("on"); }
}

window.addEventListener("hashchange", () => { closeBoxes(); if (S.cleanup) { S.cleanup(); S.cleanup = null; } closePreview(); render(); });

// What add-ons' web.js may use (their "@core/<name>" imports; see app/web/build.mjs)
(window as unknown as { OneNAS: unknown }).OneNAS = { mods: { browse, deadlines, dom, events, addons, home, items, prefs, preview, router, search, state }, register: addons.register };

(async () => {
  applyTheme();   // also moves an older saved theme to the new accent colors
  startOffline();  // the service worker, for files kept offline (offline.ts)
  // asked together: over a VPN each round trip is felt (the second is refused for other accounts)
  const locked = api<{ folders: string[] }>("/api/locked").then(v => v.folders).catch((): string[] => []);
  S.cfg = await api<Config>("/api/config").catch(() => S.cfg);
  if (!navigator.onLine && !location.hash.startsWith("#/offline")) location.hash = "#/offline";
  applyUi();      // density, text size, date style… (prefs.ts)
  await loadAddons(S.cfg.addons);
  if (meRole() === "owner") S.locked = await locked;
  loadSaved(); refreshPending(); renderSideFoot().then(refreshTasks);   // the version is in the sidebar's footer
  if (S.cfg.setup_done === false && !location.hash.startsWith("#/setup")) location.hash = "#/setup"; else render();
  const seen = (f: () => unknown) => () => { if (!document.hidden) f(); };      // a tab in the background asks nothing
  setInterval(seen(refreshPending), 60000);
  setInterval(seen(renderSideFoot), 120000);
  document.addEventListener("visibilitychange", seen(refreshPending));
  setInterval(refreshTasks, 8000);      // what OneNAS is working on (tasks.ts)
})();

// What this page's buttons and links do (see events.ts)
export const actions = {
  navFold: () => guard(() => inTurn(async () => {
    const small = !S.cfg.ui?.["menu.compact"];
    await api("/api/prefs", { method: "PUT", body: { "menu.compact": small } });
    if (S.cfg.ui) S.cfg.ui["menu.compact"] = small;
    prefs.applyUi(); router.renderNav(router.parseHash().route);
  })),
  navGroup: el => guard(async () => {
    const g = el.dataset.g ?? "", shut = !el.classList.contains("shut");
    // a screen reader is told as well, as when the menu is drawn (router.ts): the heading went on saying "expanded" once it was folded
    el.nextElementSibling?.toggleAttribute("hidden", shut); el.classList.toggle("shut", shut); el.setAttribute("aria-expanded", String(!shut));
    // this one, in the list as the NAS has it now: another tab may have folded others since this one was opened
    await inTurn(async () => {
      const rest = (await api<{ prefs: PrefValues }>("/api/prefs")).prefs["menu.collapsed"].filter(x => x !== g), c = shut ? [...rest, g] : rest;
      await api("/api/prefs", { method: "PUT", body: { "menu.collapsed": c } });
      if (S.cfg.ui) S.cfg.ui["menu.collapsed"] = c;
    });
  }),
  saveSearch: async () => {
    const name = prompt("Name this search:", S.params.q || ""); if (!name) return;
    await guard(async () => { await api("/api/saved", { method: "POST", body: { name, params: S.params } }); await loadSaved(); toast("Saved"); });
  },
  watchSaved: async (el, e) => { e.stopPropagation(); const s = S.saved.find(x => x.id === Number(el.dataset.id)); if (!s) return;
    await guard(async () => { await api(`/api/saved/${s.id}/watch`, { method: "PUT", body: { on: !s.watch } }); await loadSaved();
      toast(!s.watch ? `You'll get an alert when something new matches “${s.name}”${(S.cfg && S.cfg.alerts === false) ? meRole() === "owner" ? ". Turn on Alerts in Settings → Connections to get it" : ". Alerts are off: the owner has to turn them on first" : ""}` : "Alerts off for this search", 3600); }); },
  delSaved: async (el, e) => { e.stopPropagation(); if (!confirm("Delete this saved search?")) return; await guard(() => api("/api/saved/" + el.dataset.id, { method: "DELETE" })); loadSaved(); },
  ruleApply: el => guard(async () => {
    const r = await api<{ matched: number; updated: number; suggested: number }>(`/api/rules/${el.dataset.id}/apply`, { method: "POST" });
    toast(`Matched ${r.matched} · tagged ${r.updated} · ${r.suggested} moves sent to Review`, 4000); refreshPending();
  }),
} satisfies Actions;
