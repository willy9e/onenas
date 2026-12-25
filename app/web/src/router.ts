import type { Params, Sidebar } from "./types";
import { viewAnalytics } from "./analytics";
import { viewAsk } from "./ask";
import { canManage, viewBrowse } from "./browse";
import { viewDeadlines } from "./deadlines";
import { $, $maybe, api, esc, fmtBytes, guard, icon } from "./dom";
import { addonNav, addonPages, addonRoles, hasAddon } from "./addons";
import { viewAddons } from "./addons-page";
import { viewChanges } from "./changes";
import { viewCleanup } from "./cleanup";
import { viewApps } from "./apps";
import { viewImport } from "./import";
import { viewDrive } from "./drive";
import { viewHome } from "./home";
import { updateBulk } from "./items";
import { leaveTarget } from "./menu-settings";
import { viewMusic } from "./music";
import { viewMap, viewPhotos } from "./photos";
import { viewPeople } from "./people";
import { viewAlbums, viewShared } from "./albums";
import { viewOffline } from "./offline";
import { tasksRowHTML, viewTasks } from "./tasks";
import { viewAutomations } from "./automations";
import { viewLibrary } from "./library";
import { viewPdf } from "./pdf";
import { viewForm } from "./form";
import { viewCheck } from "./check";
import { showTip } from "./tips";
import { openPreview } from "./preview";
import { viewDupes, viewReview, viewRules } from "./review";
import { viewRecycle } from "./recycle";
import { viewScan } from "./scan";
import { closeFacets, viewSearch } from "./search";
import { viewMe } from "./security";
import { viewSettings } from "./settings";
import { viewSimilar } from "./similar";
import { S, arrived, onPage, opening } from "./state";
import { PAGE_SECTION, onPrefsChange, optsButton, pref } from "./prefs";
import { viewHistory, viewStatus } from "./status";
import { viewTrash } from "./trash";
import { refreshUpdatePill } from "./updates";

export const NAV = [
  ["home", "Home", "home"], ["search", "Search", "search"], ["ask", "Ask", "ask"], ["browse", "Browse", "folder"], ["scan", "Scan", "camera"], ["photos", "Photos", "photo"],
  ["deadlines", "Coming up", "cal"], ["review", "Review", "review"],
  ["dupes", "Duplicates", "dupes"], ["similar", "Similar photos", "similar"], ["rules", "Rules", "rules"], ["automations", "Automations", "wand"], ["history", "History", "history"], ["trash", "Trash", "trash"],
  ["analytics", "Analytics", "chart"], ["status", "Status", "status"], ["tasks", "Tasks", "tasks"], ["apps", "Apps", "box"], ["addons", "Add-ons", "puzzle"],
];

let inBar: string[] = [];         // the pages the phone's tab bar has now (renderNav)
/** What the More menu (phones) lists: the rest of the account's own menu */
export const more = () => navItems().filter(([r]) => !inBar.includes(r));

// Photos/Videos/Map depend on settings, so the menu is built from these.
export const ROLE_NAV: Record<"owner" | "viewer" | "editor" | "limited", string[]> = { owner: [], limited: ["search", "browse", "albums", "shared", "offline", "library"], viewer: ["home", "search", "ask", "browse", "photos", "videos", "map", "people", "albums", "shared", "offline", "music", "library", "deadlines"],
  editor: ["home", "search", "ask", "browse", "scan", "photos", "videos", "map", "people", "albums", "shared", "offline", "music", "library", "deadlines", "pdf", "form", "review", "dupes", "similar", "history", "trash"] };

export const meRole = () => { const m = S.cfg && S.cfg.me; return !m || m.owner ? "owner" : m.folders.length ? "limited" : m.role; };

/** Whether a kind of account can open a page: the owner any, the others their own list plus what the add-ons give
 *  that kind (none of those for an account kept to folders). */
export const opens = (role: ReturnType<typeof meRole>, r: string) => role === "owner" || ROLE_NAV[role].includes(r) || (role !== "limited" && addonRoles(role).includes(r));
/** The same for whoever is signed in. The menu and render() both ask this. */
export const mayOpen = (r: string) => opens(meRole(), r);

/** Pages that can share one menu item, as tabs (Settings → Menu): [option, label, icon, pages] */
export const MERGES: [k: "menu.merge_files" | "menu.merge_photos" | "menu.merge_cleanup" | "menu.merge_history" | "menu.merge_system" | "menu.merge_review", label: string, icon: string, routes: string[]][] = [
  ["menu.merge_files", "Browse", "folder", ["browse", "shared", "offline"]],
  ["menu.merge_photos", "Photos", "photo", ["photos", "videos", "map", "people", "albums"]], ["menu.merge_cleanup", "Clean up", "dupes", ["dupes", "similar", "cleanup"]],
  ["menu.merge_history", "History", "history", ["history", "trash"]], ["menu.merge_system", "System", "status", ["status", "tasks", "apps", "analytics"]],
  ["menu.merge_review", "Review", "review", ["review", "rules", "automations"]]];
export const MERGE_TAB: Record<string, string> = { browse: "Browse", shared: "Shared", offline: "Offline", photos: "Photos", videos: "Videos", map: "Map", people: "People", albums: "Albums", dupes: "Duplicates", similar: "Similar photos", cleanup: "Free up space",
  history: "History", trash: "Trash", status: "Status", tasks: "Tasks", apps: "Apps", analytics: "Analytics", review: "Review", rules: "Rules", automations: "Automations" };

export const GROUPS = ["Main", "Library", "Organize", "System", "Add-ons"];
const GROUP_OF: Record<string, string> = { home: "Main", search: "Main", ask: "Main", browse: "Main", scan: "Main", photos: "Library", videos: "Library", map: "Library",
  people: "Library", albums: "Library", shared: "Library", offline: "Library",
  music: "Library", library: "Library", deadlines: "Organize", review: "Organize", dupes: "Organize", similar: "Organize", rules: "Organize", automations: "Organize", history: "Organize", trash: "Organize",
  analytics: "System", status: "System", tasks: "System", apps: "System", addons: "System" };
/** The group an item is in for an account that hasn't moved it: an add-on's page goes by that account's "add-ons together" option */
export const usualGroup = (r: string, addonsTogether: boolean) => GROUP_OF[r] ?? (addonsTogether ? "Add-ons" : "Organize");
/** The group a menu item is in (its own choice, or the usual one) */
export const groupOf = (r: string) => { const g = pref("menu.group_of")[r]; return g && GROUPS.includes(g) ? g : usualGroup(r, pref("addons.group")); };

/** The merged set a page belongs to, when that merge is on */
export const mergeOf = (r: string) => MERGES.find(m => pref(m[0]) && m[3].includes(r));

/** The pages of that set this account can open and hasn't hidden; none when there'd be only one */
function mergePages(route: string) {
  const m = mergeOf(route); if (!m) return [];
  const hidden = new Set(pref("menu.hidden"));
  const all = new Set(navAll().map(n => n[0]).filter(mayOpen).concat(meRole() === "owner" ? ["cleanup"] : []));
  const pages = m[3].filter(r => all.has(r) && (!hidden.has(r) || r === route));
  return pages.length < 2 ? [] : pages;
}

/** Every item the menu could have for this account, in its order, before hiding */
export function navOrdered() {
  let items = navAll().filter(([r]) => mayOpen(r));
  const hidden = new Set(pref("menu.hidden"));
  for (const [k, label, ic, members] of MERGES) {
    if (!pref(k)) continue;
    // the pages of this set the account has and hasn't hidden; one left on its own keeps its name
    const have = members.filter(m => !hidden.has(m) && items.some(i => i[0] === m));
    if (have.length < 2) continue;
    const at = items.findIndex(i => have.includes(i[0]));
    items = items.map((i, n) => n === at ? [have[0], label, ic] : i).filter((i, n) => n === at || !have.includes(i[0]));
  }
  const order = pref("menu.order");
  const addons = new Set(addonNav().map(n => n[0]));
  if (order.length) {
    const pos = (r: string) => { const i = order.indexOf(r); return i < 0 ? 1000 : i; };
    items = items.map((it, i) => [it, i] as const).sort((a, b) => pos(a[0][0]) - pos(b[0][0]) || a[1] - b[1]).map(x => x[0]);
  }
  if (pref("addons.group") && !pref("menu.groups")) items = [...items.filter(i => !addons.has(i[0])), ...items.filter(i => addons.has(i[0]))];
  return items;
}

export function navItems() {
  const hidden = new Set(pref("menu.hidden"));
  return navOrdered().filter(([r]) => !hidden.has(r));
}

export function navAll() {
  const out = [];
  for (const n of NAV) {
    if (n[0] === "ask" && !hasAddon("ai")) continue;          // Ask needs the AI add-on
    out.push(n);
    if (n[0] === "deadlines") out.push(...addonNav());
    if (n[0] === "photos") {
      if (S.cfg.media_tabs !== "together") out.push(["videos", "Videos", "video"]);
      out.push(["map", "Map", "map"]);
      out.push(["people", "People", "users"], ["albums", "Albums", "album"], ["shared", "Shared", "link"], ["offline", "Offline", "offline"]);
      if (S.cfg.music_menu !== false) out.push(["music", "Music", "music"]);
      if (S.cfg.library_menu !== false) out.push(["library", "Library", "shelf"]);
    }
  }
  return out;
}

export function parseHash() {
  const h = location.hash.replace(/^#\/?/, "");
  const [path, qs] = h.split("?");
  const parts = (path || pref("menu.start") || "home").split("/");
  return { route: parts[0] || "home", rest: decodeURIComponent(parts.slice(1).join("/")), params: Object.fromEntries(new URLSearchParams(qs || "")) };
}

export function go(route: string, params: Record<string, string | number | null | undefined> = {}, rest = "") {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null).map(([k, v]) => [k, String(v)])).toString();
  const h = `#/${route}${rest ? "/" + rest.split("/").map(encodeURIComponent).join("/") : ""}${qs ? "?" + qs : ""}`;
  if (location.hash === h) render(); else location.hash = h;
}

export function setParams(patch: Params) { go("search", { ...S.params, ...patch, }); }

// Bottom of the sidebar: space used on the NAS, OneNAS's backups, and whether everything's up
let sideNow: Promise<Sidebar | null> | null = null;
/** The sidebar's numbers. Home and the sidebar ask at the same moment, so they share one request. */
export const sidebarData = () => sideNow ??= api<Sidebar>("/api/sidebar").catch(() => null).finally(() => { sideNow = null; });

export async function renderSideFoot() {
  const el = $("#sidefoot"); if (!el) return;
  if (meRole() !== "owner") {
    el.innerHTML = `<div class="sfstat"><span class="dot"></span>${esc(S.cfg.me?.name)}<a class="right small" href="javascript:void 0" data-act="signOut">Sign out</a></div>`;
    return;
  }
  const d = await sidebarData();
  if (!pref("menu.foot") && d) { el.innerHTML = `<div class="sfcard">${tasksRowHTML()}</div><div class="sfstat"><span class="dot ${d.ai_ok ? "" : "warn"}"></span>${d.ai_ok ? "Online" : "Online · AI offline"}<span class="right muted">v${esc(d.version)}</span></div>`; return; }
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
      ${tasksRowHTML()}
    </div>` : ""}
    <div class="sfstat"><span class="dot ${d.ai_ok ? "" : "warn"}"></span>${d.ai_ok ? "Online" : "Online · AI offline"}<span class="right muted">v${esc(d.version)}</span></div>`;
}

/** Where a menu item goes (Browse opens in its start folder) */
export const hrefOf = (r: string) => r === "browse" && pref("browse.start") ? `#/browse/${pref("browse.start").split("/").map(encodeURIComponent).join("/")}` : `#/${r}`;

function badge(r: string) {
  if (r === "review" && pref("menu.badge_review") && S.pending && S.pending >= pref("menu.badge_review_min")) return `<span class="badge">${S.pending}</span>`;
  if (r === "deadlines" && pref("menu.badge_due") !== "off" && S.dueCounts) {
    const n = S.dueCounts[pref("menu.badge_due")] ?? 0;
    return n ? `<span class="badge">${n}</span>` : "";
  }
  return "";
}

export function renderNav(route: string) {
  const items = navItems(), set = mergeOf(route)?.[3];
  const cur = (set && !items.some(i => i[0] === route) && items.find(i => set.includes(i[0]))?.[0]) || route;
  const addons = new Set(addonNav().map(n => n[0]));
  const sub = mergePages(route), here = (r: string) => r === route ? ' class="on" aria-current="page"' : "";
  const link = ([r, label, ic]: string[]) => `<a href="${hrefOf(r)}" class="${r === cur || (r === "settings" && route === "setup") ? "on" : ""}" title="${esc(label)}"${r === cur && !sub.length ? ' aria-current="page"' : ""}>${icon(ic)}<span class="navl">${label}</span>${badge(r)}</a>${r === cur && sub.length
    ? `<div class="navsub">${sub.map(p => `<a href="${hrefOf(p)}"${here(p)}>${MERGE_TAB[p] ?? p}</a>`).join("")}</div>` : ""}`;
  const groups = pref("menu.groups"), addonsOwn = pref("addons.group");
  if (groups || (addonsOwn && items.some(i => addons.has(i[0])))) {
    const collapsed = new Set(pref("menu.collapsed"));
    const by = new Map<string, string[][]>();
    for (const it of items) { const g = groups ? groupOf(it[0]) : addons.has(it[0]) ? "Add-ons" : ""; by.set(g, [...(by.get(g) ?? []), it]); }
    const names = groups ? GROUPS.filter(g => by.has(g)) : ["", "Add-ons"].filter(g => by.has(g));
    // the pages of a folded group are there all the same while one of them is open: the heading's arrow shows it, and tells a screen reader so
    const away = (g: string) => collapsed.has(g) && !by.get(g)!.some(i => i[0] === cur);
    $("#nav").innerHTML = names.map(g => !g ? by.get(g)!.map(link).join("")
      : `<button class="navgroup ${away(g) ? "shut" : ""}" data-act="navGroup" data-g="${esc(g)}" aria-expanded="${away(g) ? "false" : "true"}">${esc(g)}<span class="chev">▾</span></button>
         <div class="navgrp" ${away(g) ? "hidden" : ""}>${by.get(g)!.map(link).join("")}</div>`).join("");
  } else {
    $("#nav").innerHTML = items.map(link).join("");
  }
  renderMergeTabs(route);
  // The phone's tabs: the saved ones this account can open and hasn't hidden (a page the owner locked off counts
  // as hidden), then the next pages of its own menu until there are four. With fewer pages than that, fewer tabs.
  const all = new Map(navAll().map(n => [n[0], n] as const)), off = new Set(pref("menu.hidden"));
  const mine = pref("menu.tabs").filter(r => all.has(r) && mayOpen(r) && !off.has(r)).slice(0, 4);
  for (const [r] of items) { if (mine.length >= 4) break; if (!mine.includes(r)) mine.push(r); }
  inBar = mine;
  // More has the rest of the menu and the saved searches: an account kept to folders may have neither
  const tabs = [...mine.map(r => all.get(r) ?? ["home", "Home", "home"]), ...(more().length || meRole() !== "limited" ? [["more", "More", "more"]] : [])];
  // Lit: the page's own tab, or the one of the item it is a tab of, and More for what is found there
  const lit = [route, cur].find(r => mine.includes(r)) ?? (all.has(cur) || route === "import" ? "more" : "");
  $("#tabbar").innerHTML = tabs.map(([r, label, ic]) =>
    `<a href="${r === "more" ? "javascript:void 0" : hrefOf(r)}" ${r === "more" ? 'data-act="moreMenu"' : ""} class="${r === lit ? "on" : ""}">${icon(ic)}${label}${badge(r)}</a>`).join("");
  $("#filterBtn").innerHTML = icon("filter");
  const small = pref("menu.compact"), fold = $("#navFold");
  fold.innerHTML = icon("chevl"); fold.title = small ? "Show names in the menu" : "Fold the menu to icons";
  fold.setAttribute("aria-label", fold.title); fold.setAttribute("aria-expanded", String(!small));
  $("#themeBtn").innerHTML = icon("palette");
  $("#setBtn").innerHTML = icon("gear");
  $("#setBtn").classList.toggle("on", route === "settings" || route === "setup" || route === "me");
  $("#setBtn").setAttribute("href", meRole() === "owner" ? "#/settings" : "#/me");
  $("#setBtn").setAttribute("title", meRole() === "owner" ? "Settings" : "Your account");
  refreshUpdatePill();
  $("#filterBtn").classList.toggle("hidden", route !== "search");
}

/** Each page's "Options" button, in its toolbar (pages that draw their own don't get a second) */
export function addOptsButton(route: string) {
  if (!PAGE_SECTION[route] || $maybe("#view .optbtn")) return;
  const bar = $maybe("#view .toolbar");
  if (bar) bar.insertAdjacentHTML("beforeend", `<span class="${bar.querySelector(".right") ? "" : "right"}">${optsButton(route)}</span>`);
  else $("#view").insertAdjacentHTML("afterbegin", `<div class="toolbar"><span class="right">${optsButton(route)}</span></div>`);
}

/** Tabs above a page that shares a menu item with others (Settings → Menu → merge), where the menu can't list them: phones, and a folded menu */
export function renderMergeTabs(route: string) {
  const el = $("#mergetabs"), tabs = mergePages(route);
  if (!tabs.length) { el.classList.add("hidden"); el.innerHTML = ""; return; }
  el.classList.remove("hidden");
  el.innerHTML = `<div class="segl">${tabs.map(r => `<a href="${hrefOf(r)}" class="${r === route ? "on" : ""}">${MERGE_TAB[r] ?? r}</a>`).join("")}</div>`;
}

export function renderSaved() {
  const where = pref("menu.saved"), side = $(".side"), h = $("#savedh"), box = $("#saved");
  // Not for an account kept to folders: it can't read them. A viewer runs the ones the others saved, without the bell and the ×.
  const off = where === "hide" || meRole() === "limited";
  h.classList.toggle("hidden", off); box.classList.toggle("hidden", off);
  if (where === "top") { side.insertBefore(box, $("#nav")); side.insertBefore(h, box); }
  else { side.insertBefore(h, $("#sidefoot")); side.insertBefore(box, $("#sidefoot")); }
  $("#saved").innerHTML = S.saved.length ? S.saved.map(s =>
    `<a href="javascript:void 0" data-act="runSaved" data-id="${s.id}">${icon("star")}<span class="grow">${esc(s.name)}</span>${canManage() ? `<button class="x bell ${s.watch ? "on" : ""}" data-act="watchSaved" data-id="${s.id}" aria-pressed="${s.watch ? "true" : "false"}" aria-label="${s.watch ? "Stop alerts for new matches" : "Alert me when something new matches"}" title="${s.watch ? "Alerts on for new matches" : "Alert me when something new matches"}">${icon("bell")}</button><button class="x" data-act="delSaved" data-id="${s.id}" aria-label="Delete">${icon("x")}</button>` : ""}</a>`).join("")
    : `<div class="muted small" style="padding:0 10px">${canManage() ? "Save a search to pin it here." : "None yet."}</div>`;
}

export async function render() {
  const { route, rest, params } = parseHash();
  // Only Settings changes another account's options (the owner's "Options for…"). Anywhere else a change is one's own.
  leaveTarget(params.account);
  closeFacets(); $(".popmenu")?.remove();
  if (route !== "search") $<HTMLInputElement>("#q").value = "";
  renderNav(route); showTip(route);
  S.sel.clear(); S.selecting = false; updateBulk();
  window.scrollTo(0, 0);
  if (!["me", "search"].includes(route) && !mayOpen(route)) { location.hash = meRole() === "limited" ? "#/browse" : "#/home"; return; }
  const pages: Record<string, (params: Params, rest?: string) => unknown> = { ...addonPages(), me: viewMe, scan: viewScan, trash: viewTrash, similar: viewSimilar, home: viewHome, music: viewMusic, search: viewSearch, ask: viewAsk, browse: viewBrowse, photos: (p: Params) => viewPhotos({ ...p, kind: S.cfg.media_tabs === "together" ? (p.kind || "") : "photos" }), videos: (p: Params) => viewPhotos({ ...p, kind: "videos" }), map: viewMap, people: viewPeople, albums: viewAlbums, shared: viewShared, offline: viewOffline, tasks: viewTasks, automations: viewAutomations, library: viewLibrary, pdf: viewPdf, form: viewForm, check: viewCheck, analytics: viewAnalytics, deadlines: viewDeadlines, review: viewReview, dupes: viewDupes, rules: viewRules, history: viewHistory, status: viewStatus, drives: viewDrive, addons: viewAddons, cleanup: viewCleanup, recycle: viewRecycle, changes: viewChanges, apps: viewApps, import: viewImport, settings: viewSettings, setup: viewSettings };
  const name = pages[route] ? route : "search", fn = pages[name];
  opening(name);
  const here = onPage(name);
  onPrefsChange(() => guard(() => fn(params, rest)));
  await guard(() => fn(params, rest));
  // Left while it loaded: each page asks that itself (onPage), an add-on's too, and has drawn nothing. The page that's open now
  // isn't drawn again for it either: somebody may be typing there.
  if (!here()) return;
  arrived();
  addOptsButton(route);
  if (Number(params.open)) guard(() => openPreview(Number(params.open)));        // an alert's link to one file
}
