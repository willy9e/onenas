import type { Params, Sidebar } from "./types";
import { viewAnalytics } from "./analytics";
import { viewAsk } from "./ask";
import { viewBrowse } from "./browse";
import { viewDeadlines } from "./deadlines";
import { $, api, esc, fmtBytes, guard, icon } from "./dom";
import { extraNav, extraPages, extraRoles } from "./extras";
import { viewAddons } from "./extras-page";
import { viewChanges } from "./changes";
import { viewCleanup } from "./cleanup";
import { viewApps } from "./apps";
import { viewImport } from "./import";
import { viewDrive } from "./drive";
import { viewHome } from "./home";
import { updateBulk } from "./items";
import { viewMusic } from "./music";
import { viewMap, viewPhotos } from "./photos";
import { viewDupes, viewReview, viewRules } from "./review";
import { viewScan } from "./scan";
import { closeFacets, viewSearch } from "./search";
import { viewMe } from "./security";
import { viewSettings } from "./settings";
import { viewSimilar } from "./similar";
import { S } from "./state";
import { viewHistory, viewStatus } from "./status";
import { viewTrash } from "./trash";
import { refreshUpdatePill } from "./updates";

export const NAV = [
  ["home", "Home", "home"], ["search", "Search", "search"], ["ask", "Ask", "ask"], ["browse", "Browse", "folder"], ["scan", "Scan", "camera"], ["photos", "Photos", "photo"],
  ["deadlines", "Coming up", "cal"], ["review", "Review", "review"],
  ["dupes", "Duplicates", "dupes"], ["similar", "Similar photos", "similar"], ["rules", "Rules", "rules"], ["history", "History", "history"], ["trash", "Trash", "trash"],
  ["analytics", "Analytics", "chart"], ["status", "Status", "status"], ["apps", "Apps", "box"], ["addons", "Add-ons", "puzzle"],
];

const CORE_MORE = ["home", "photos", "videos", "map", "music", "deadlines", "dupes", "similar", "rules", "history", "trash", "analytics", "status", "apps", "import", "addons"];
/** What the More menu (phones) lists: the core's, and every extra's */
export const more = () => [...CORE_MORE, ...extraNav().map(n => n[0])];

// Photos/Videos/Map depend on settings, so the menu is built from these.
export const ROLE_NAV: Record<"owner" | "viewer" | "editor" | "limited", string[]> = { owner: [], limited: ["search", "browse"], viewer: ["home", "search", "ask", "browse", "photos", "videos", "map", "music", "deadlines"],
  editor: ["home", "search", "ask", "browse", "scan", "photos", "videos", "map", "music", "deadlines", "review", "dupes", "similar", "history", "trash"] };

export const meRole = () => { const m = S.cfg && S.cfg.me; return !m || m.owner ? "owner" : m.folders.length ? "limited" : m.role; };

export function navItems() {
  const role = meRole();
  return navAll().filter(([r]) => role === "owner" || ROLE_NAV[role].includes(r) || (role !== "limited" && extraRoles(role).includes(r)));
}

export function navAll() {
  const out = [];
  for (const n of NAV) {
    out.push(n);
    if (n[0] === "deadlines") out.push(...extraNav());
    if (n[0] === "photos") {
      if (S.cfg.media_tabs !== "together") out.push(["videos", "Videos", "video"]);
      out.push(["map", "Map", "map"]);
      if (S.cfg.music_menu !== false) out.push(["music", "Music", "music"]);
    }
  }
  return out;
}

export function parseHash() {
  const h = location.hash.replace(/^#\/?/, "");
  const [path, qs] = h.split("?");
  const parts = (path || "home").split("/");
  return { route: parts[0] || "home", rest: decodeURIComponent(parts.slice(1).join("/")), params: Object.fromEntries(new URLSearchParams(qs || "")) };
}

export function go(route: string, params: Record<string, string | number | null | undefined> = {}, rest = "") {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null).map(([k, v]) => [k, String(v)])).toString();
  const h = `#/${route}${rest ? "/" + rest.split("/").map(encodeURIComponent).join("/") : ""}${qs ? "?" + qs : ""}`;
  if (location.hash === h) render(); else location.hash = h;
}

export function setParams(patch: Params) { go("search", { ...S.params, ...patch, }); }

// Bottom of the sidebar: space used on the NAS, OneNAS's backups, and whether everything's up
export async function renderSideFoot() {
  const el = $("#sidefoot"); if (!el) return;
  if (meRole() !== "owner") {
    el.innerHTML = `<div class="sfstat"><span class="dot"></span>${esc(S.cfg.me?.name)}<a class="right small" href="javascript:void 0" data-act="signOut">Sign out</a></div>`;
    return;
  }
  const d = await api<Sidebar>("/api/sidebar").catch(() => null);
  if (!d) { el.innerHTML = `<div class="sfstat"><span class="dot off"></span>Can't reach OneNAS</div>`; return; }
  const b = d.backup, bad = b.state === "off" || b.state === "failed";
  const ago = b.day ? (() => { const h = (Date.now() - new Date(`${b.day}T${b.time}`).getTime()) / 36e5;
    return h < 1 ? "just now" : h < 24 ? `${Math.round(h)}h ago` : `${Math.round(h / 24)}d ago`; })() : "";
  const stale = b.day && (Date.now() - new Date(`${b.day}T${b.time}`).getTime()) / 864e5 > 2;
  const pct = d.disk ? Math.min(100, d.disk.used / d.disk.total * 100) : 0;
  el.innerHTML = `${d.disk || b ? `<div class="sfcard">
      ${d.disk ? `<a class="sfdisk" href="#/analytics"><b>Storage space</b><span>${fmtBytes(d.disk.used)} of ${fmtBytes(d.disk.total)} used</span>
        <span class="sfbar ${pct > 90 ? "full" : ""}"><i style="width:${pct.toFixed(1)}%"></i></span></a>` : ""}
      <a class="sfbk ${bad || stale ? "warn" : ""}" href="#/status">${icon(bad || stale ? "cloudoff" : "cloud")}<span>${esc(b.label)}${ago ? ` <span class="muted">${ago}</span>` : ""}</span>${bad ? '<span class="sfgo">Set up ›</span>' : ""}</a>
    </div>` : ""}
    <div class="sfstat"><span class="dot ${d.ai_ok ? "" : "warn"}"></span>${d.ai_ok ? "Online" : "Online · AI offline"}<span class="right muted">v${esc(d.version)}</span></div>`;
}

export function renderNav(route: string) {
  $("#nav").innerHTML = navItems().map(([r, label, ic]) =>
    `<a href="#/${r}" class="${r === route || (r === "settings" && route === "setup") ? "on" : ""}">${icon(ic)}${label}${r === "review" && S.pending ? `<span class="badge">${S.pending}</span>` : ""}${r === "deadlines" && S.due ? `<span class="badge">${S.due}</span>` : ""}</a>`).join("");
  const tabs = [["search", "Search", "search"], ["ask", "Ask", "ask"], ["browse", "Browse", "folder"], ["review", "Review", "review"], ["more", "More", "more"]];
  $("#tabbar").innerHTML = tabs.map(([r, label, ic]) => {
    const on = r === route || (r === "more" && more().includes(route));
    return `<a href="${r === "more" ? "javascript:void 0" : "#/" + r}" ${r === "more" ? 'data-act="moreMenu"' : ""} class="${on ? "on" : ""}">${icon(ic)}${label}${r === "review" && S.pending ? `<span class="badge">${S.pending}</span>` : ""}</a>`;
  }).join("");
  $("#filterBtn").innerHTML = icon("filter");
  $("#themeBtn").innerHTML = icon("palette");
  $("#setBtn").innerHTML = icon("gear");
  $("#setBtn").classList.toggle("on", route === "settings" || route === "setup" || route === "me");
  $("#setBtn").setAttribute("href", meRole() === "owner" ? "#/settings" : "#/me");
  $("#setBtn").setAttribute("title", meRole() === "owner" ? "Settings" : "Your account");
  refreshUpdatePill();
  $("#filterBtn").classList.toggle("hidden", route !== "search");
}

export function renderSaved() {
  $("#saved").innerHTML = S.saved.length ? S.saved.map(s =>
    `<a href="javascript:void 0" data-act="runSaved" data-id="${s.id}">${icon("star")}<span class="grow">${esc(s.name)}</span><button class="x bell ${s.watch ? "on" : ""}" data-act="watchSaved" data-id="${s.id}" aria-pressed="${s.watch ? "true" : "false"}" aria-label="${s.watch ? "Stop alerts for new matches" : "Alert me when something new matches"}" title="${s.watch ? "Alerts on for new matches" : "Alert me when something new matches"}">${icon("bell")}</button><button class="x" data-act="delSaved" data-id="${s.id}" aria-label="Delete">${icon("x")}</button></a>`).join("")
    : `<div class="muted small" style="padding:0 10px">Save a search to pin it here.</div>`;
}

export async function render() {
  const { route, rest, params } = parseHash();
  closeFacets(); $(".popmenu")?.remove();
  if (route !== "search") $<HTMLInputElement>("#q").value = "";
  renderNav(route);
  S.sel.clear(); S.selecting = false; updateBulk();
  window.scrollTo(0, 0);
  if (meRole() !== "owner" && !["me", "search"].includes(route) && !ROLE_NAV[meRole()].includes(route)) { location.hash = meRole() === "limited" ? "#/browse" : "#/home"; return; }
  const pages: Record<string, (params: Params, rest?: string) => unknown> = { ...extraPages(), me: viewMe, scan: viewScan, trash: viewTrash, similar: viewSimilar, home: viewHome, music: viewMusic, search: viewSearch, ask: viewAsk, browse: viewBrowse, photos: (p: Params) => viewPhotos({ ...p, kind: S.cfg.media_tabs === "together" ? (p.kind || "") : "photos" }), videos: (p: Params) => viewPhotos({ ...p, kind: "videos" }), map: viewMap, analytics: viewAnalytics, deadlines: viewDeadlines, review: viewReview, dupes: viewDupes, rules: viewRules, history: viewHistory, status: viewStatus, drives: viewDrive, addons: viewAddons, cleanup: viewCleanup, changes: viewChanges, apps: viewApps, import: viewImport, settings: viewSettings, setup: viewSettings };
  const fn = pages[route] ?? viewSearch;
  await guard(() => fn(params, rest));
}
