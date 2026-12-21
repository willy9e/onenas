import type { Actions, Config, SavedSearch } from "./types";
import "./analytics";
import "./ask";
import "./bank";
import "./browse";
import "./connections";
import "./deadlines";
import "./events";
import "./home";
import "./inventory";
import "./items";
import "./music";
import "./palette";
import "./photos";
import "./properties";
import "./rename";
import "./safety";
import "./review";
import "./scan";
import "./search";
import "./security";
import "./settings";
import "./similar";
import "./status";
import "./taxes";
import "./trash";
import "./updates";

import { applyTheme } from "./appearance";
import { $, api, guard, toast } from "./dom";
import { closePreview } from "./preview";
import { meRole, parseHash, render, renderNav, renderSaved, renderSideFoot } from "./router";
import { S } from "./state";

export async function loadSaved() { S.saved = await api<SavedSearch[]>("/api/saved").catch((): SavedSearch[] => []); renderSaved(); }

export async function refreshPending() { const s = await api<{ pending: number; due_30: number }>("/api/stats").catch(() => null); if (s) { S.pending = s.pending; S.due = s.due_30; renderNav(parseHash().route); } }

window.addEventListener("hashchange", () => { if ($(".themepop")) { $(".themepop").remove(); $("#themeBtn").classList.remove("on"); } if (S.cleanup) { S.cleanup(); S.cleanup = null; } closePreview(); render(); });

(async () => {
  applyTheme();   // also moves an older saved theme to the new accent colors
  S.cfg = await api<Config>("/api/config").catch(() => S.cfg);
  if (meRole() === "owner") S.locked = await api<{ folders: string[] }>("/api/locked").then(v => v.folders).catch((): string[] => []);
  loadSaved(); refreshPending(); renderSideFoot();   // the version is in the sidebar's footer
  if (S.cfg.setup_done === false && !location.hash.startsWith("#/setup")) location.hash = "#/setup"; else render();
  setInterval(refreshPending, 60000);
  setInterval(renderSideFoot, 120000);
})();

// What this page's buttons and links do (see events.ts)
export const actions = {
  saveSearch: async () => {
    const name = prompt("Name this search:", S.params.q || ""); if (!name) return;
    await guard(async () => { await api("/api/saved", { method: "POST", body: { name, params: S.params } }); await loadSaved(); toast("Saved"); });
  },
  watchSaved: async (el, e) => { e.stopPropagation(); const s = S.saved.find(x => x.id === Number(el.dataset.id)); if (!s) return;
    await guard(async () => { await api(`/api/saved/${s.id}/watch`, { method: "PUT", body: { on: !s.watch } }); await loadSaved();
      toast(!s.watch ? `You'll get an alert when something new matches “${s.name}”${(S.cfg && S.cfg.alerts === false) ? ". Turn on Alerts in Settings → Connections to get it" : ""}` : "Alerts off for this search", 3600); }); },
  delSaved: async (el, e) => { e.stopPropagation(); if (!confirm("Delete this saved search?")) return; await guard(() => api("/api/saved/" + el.dataset.id, { method: "DELETE" })); loadSaved(); },
  ruleApply: el => guard(async () => {
    const r = await api<{ matched: number; updated: number; suggested: number }>(`/api/rules/${el.dataset.id}/apply`, { method: "POST" });
    toast(`Matched ${r.matched} · tagged ${r.updated} · ${r.suggested} moves sent to Review`, 4000); refreshPending();
  }),
} satisfies Actions;
