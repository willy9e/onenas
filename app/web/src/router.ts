import type { Me, Params, Sidebar } from "./types";
import { drawMe, viewMe } from "./accounts-page";
import { viewAnalytics } from "./analytics";
import { viewAsk } from "./ask";
import { viewBrowse } from "./browse";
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
import { asksProfile, viewProfile } from "./profile";
import { viewPdf } from "./pdf";
import { viewForm } from "./form";
import { viewCheck } from "./check";
import { showTip } from "./tips";
import { openPreview } from "./preview";
import { viewDupes, viewReview, viewRules } from "./review";
import { viewRecycle } from "./recycle";
import { viewScan } from "./scan";
import { closeFacets, viewSearch } from "./search";
import { viewSettings } from "./settings";
import { viewSimilar } from "./similar";
import { S, arrived, onPage, opening } from "./state";
import { PAGE_SECTION, onPrefsChange, optsButton, pref } from "./prefs";
import { viewHistory, viewStatus } from "./status";
import { viewTrash } from "./trash";
import { refreshUpdatePill } from "./updates";

export const NAV = [
  ["home", "Home", "home"], ["search", "Search", "search"], ["ask", "Ask", "ask"], ["deadlines", "Coming up", "cal"], ["review", "Review", "review"], ["rules", "Rules", "rules"], ["automations", "Automations", "wand"],
  ["browse", "Browse", "folder"], ["shared", "Shared", "link"], ["offline", "Offline", "offline"], ["scan", "Scan", "camera"],
  ["dupes", "Duplicates", "dupes"], ["similar", "Similar photos", "similar"], ["cleanup", "Free up space", "drive"], ["trash", "Trash", "trash"], ["recycle", "Recycle bin", "trash"],
  ["history", "History", "history"], ["changes", "What changed", "history"],
  ["photos", "Photos", "photo"], ["videos", "Videos", "video"], ["map", "Map", "map"], ["people", "People", "users"], ["albums", "Albums", "album"], ["music", "Music", "music"], ["library", "Movies & books", "shelf"],
  ["addons", "Manage add-ons", "puzzle"],
  ["status", "Status", "status"], ["tasks", "Tasks", "tasks"], ["apps", "Apps", "box"], ["analytics", "Analytics", "chart"],
];

/** Add-on pages that are for setting something up: they open from Settings (settings.ts) */
export const SETUP_PAGES = ["ai", "remote"];
/** Not listed in the menu: the search box is on every page (Search can still be one of the phone's tabs) */
const NOT_LISTED = ["search", ...SETUP_PAGES];

type Right = Me["rights"][number];
/** What an account may do, as far as the pages go by it: whoever is signed in, or one whose options the owner is setting up */
export type Who = Pick<Me, "admin" | "rights" | "folders">;
export const EVERYTHING: Who = { admin: true, rights: ["add", "organize", "delete", "share", "ask", "addons"], folders: [] };

/** The owner, and nobody else: for what somebody could take over the owner's account with, and locked folders */
export const isOwner = () => !S.cfg.me || S.cfg.me.owner;
/** Whoever runs OneNAS: the owner, and Admins */
export const runsIt = () => !S.cfg.me || S.cfg.me.admin;
const inside = (path: string, folder: string | null | undefined) => !!folder && (path === folder || path.startsWith(`${folder}/`));
/** Whether the account that's signed in may do this: to these files or folders, or without any, at all. As the NAS decides it (accounts.why_not):
 *  in one's own private folder everything goes, and what somebody shared from theirs is for looking at. */
export const can = (right: Right, ...paths: (string | null | undefined)[]): boolean => {
  const me = S.cfg.me;
  if (!me || me.admin) return true;
  const on = me.rights.includes(right), homes = me.home?.split("/").slice(0, -1).join("/");
  return paths.length ? paths.every(p => p != null && (inside(p, me.home) || (on && !inside(p, homes)))) : on;
};
/** Whether it's kept to some folders */
export const limited = (who: Who = S.cfg.me ?? EVERYTHING) => !who.admin && who.folders.length > 0;

/** For what isn't about one file but about everybody's: people's names, saved searches, playlists. Not for an account that's kept to some folders */
export const canAll = (right: Right) => can(right) && !limited();

// Which pages an account can open: these, whatever it may do; more when it isn't kept to some folders; and some only with a switch
const PAGES = ["search", "browse", "albums", "shared", "offline", "library", "scan", "trash", "pdf", "form", "me"];
const FULL_PAGES = [...PAGES, "home", "photos", "videos", "map", "people", "music", "deadlines", "history"];
const SWITCHED: Record<string, Right[]> = { ask: ["ask"], review: ["organize"], dupes: ["organize", "delete"], similar: ["organize", "delete"] };

/** What the add-ons' own lists (AddonWeb.roles) call an account: null for one that doesn't open them */
export const addonRole = (who: Who = S.cfg.me ?? EVERYTHING) => who.admin ? "owner" as const : limited(who) || !who.rights.includes("addons") ? null : who.rights.includes("organize") ? "editor" as const : "viewer" as const;

/** Whether an account can open a page */
export const opens = (who: Who, r: string): boolean => {
  if (who.admin) return true;
  if (SWITCHED[r]) return SWITCHED[r].every(x => who.rights.includes(x)) && (r === "ask" || !limited(who));
  const role = addonRole(who);
  return (limited(who) ? PAGES : FULL_PAGES).includes(r) || (role !== null && role !== "owner" && addonRoles(role).includes(r));
};
/** @deprecated for add-ons from before there were switches */
export const meRole = () => runsIt() ? "owner" : limited() ? "limited" : can("organize") ? "editor" : "viewer";
/** The same for whoever is signed in. The menu and render() both ask this. */
export const mayOpen = (r: string) => opens(S.cfg.me ?? EVERYTHING, r);

/** Pages that can share one menu item, as tabs (Settings → Personalize → Menu): [option, label, icon, pages] */
export const MERGES: [k: "menu.merge_files" | "menu.merge_photos" | "menu.merge_cleanup" | "menu.merge_history" | "menu.merge_system" | "menu.merge_review", label: string, icon: string, routes: string[]][] = [
  ["menu.merge_files", "Browse", "folder", ["browse", "shared", "offline"]],
  ["menu.merge_photos", "Photos", "photo", ["photos", "videos", "map", "people", "albums"]], ["menu.merge_cleanup", "Clean up", "dupes", ["dupes", "similar", "cleanup", "trash", "recycle"]],
  ["menu.merge_history", "History", "history", ["history", "changes"]], ["menu.merge_system", "System", "status", ["status", "tasks", "apps", "analytics"]],
  ["menu.merge_review", "Review", "review", ["review", "rules", "automations"]]];
export const MERGE_TAB: Record<string, string> = { browse: "Browse", shared: "Shared", offline: "Offline", photos: "Photos", videos: "Videos", map: "Map", people: "People", albums: "Albums", dupes: "Duplicates", similar: "Similar photos", cleanup: "Free up space",
  history: "History", changes: "What changed", trash: "Trash", recycle: "Recycle bin", status: "Status", tasks: "Tasks", apps: "Apps", analytics: "Analytics", review: "Review", rules: "Rules", automations: "Automations" };

// The menu's groups, in order, by the names accounts' options are saved under. What's shown is
// GROUP_LABEL: these stay as they were, so nobody's own arrangement (or the iPhone app's) has to change.
export const GROUPS = ["Main", "Organize", "Library", "Add-ons", "System"];
export const GROUP_LABEL: Record<string, string> = { Main: "Top", Organize: "Files", Library: "Media", "Add-ons": "Add-ons", System: "System" };
const GROUP_OF: Record<string, string> = { home: "Main", search: "Main", ask: "Main", browse: "Organize", scan: "Organize", photos: "Library", videos: "Library", map: "Library",
  people: "Library", albums: "Library", shared: "Organize", offline: "Organize",
  music: "Library", library: "Library", deadlines: "Main", review: "Main", cleanup: "Organize", recycle: "Organize", changes: "Organize", dupes: "Organize", similar: "Organize", rules: "Main", automations: "Main", history: "Organize", trash: "Organize",
  analytics: "System", status: "System", tasks: "System", apps: "System", addons: "Add-ons" };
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
  const all = new Set(navAll().map(n => n[0]).filter(mayOpen));
  const pages = m[3].filter(r => all.has(r) && (!hidden.has(r) || r === route));
  return pages.length < 2 ? [] : pages;
}

/** Every item the menu could have for this account, in its order, before hiding */
export function navOrdered() {
  let items = navListed().filter(([r]) => mayOpen(r));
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
  const addons = new Set([...addonNav().map(n => n[0]), "addons"]);
  if (order.length) {
    const pos = (r: string) => { const i = order.indexOf(r); return i < 0 ? 1000 : i; };
    items = items.map((it, i) => [it, i] as const).sort((a, b) => pos(a[0][0]) - pos(b[0][0]) || a[1] - b[1]).map(x => x[0]);
  }
  if (pref("addons.group") && !pref("menu.groups")) items = [...items.filter(i => !addons.has(i[0])), ...items.filter(i => addons.has(i[0]))];
  return items;
}

/** The items under their groups, in order. The first group never has a heading, and System has one only
 *  when it's more than its one item; a group without a heading can't be folded away. */
export function menuGroups(items: string[][]) {
  const groups = pref("menu.groups"), addons = new Set([...addonNav().map(n => n[0]), "addons"]);
  const own = pref("addons.group") && items.some(i => addons.has(i[0]));
  if (!groups && !own) return [{ id: "", label: "", items }];
  const by = new Map<string, string[][]>();
  for (const it of items) { const g = groups ? groupOf(it[0]) : addons.has(it[0]) ? "Add-ons" : ""; by.set(g, [...(by.get(g) ?? []), it]); }
  return (groups ? GROUPS : ["", "Add-ons"]).flatMap(id => { const have = by.get(id); return have ? [{ id, items: have,
    label: !id || id === "Main" || (id === "System" && have.length === 1) ? "" : GROUP_LABEL[id] }] : []; });
}

export function navItems() {
  const hidden = new Set(pref("menu.hidden"));
  return navOrdered().filter(([r]) => !hidden.has(r));
}

export function navAll() {
  const out: string[][] = [];
  for (const n of NAV) {
    if (n[0] === "ask" && !hasAddon("ai")) continue;          // Ask needs the AI add-on
    if (n[0] === "videos" && S.cfg.media_tabs === "together") continue;
    if (n[0] === "music" && S.cfg.music_menu === false) continue;
    if (n[0] === "library" && S.cfg.library_menu === false) continue;
    if (n[0] === "addons") out.push(...addonNav());
    out.push(n);
  }
  return out;
}

/** Every page the menu can list (Settings → Personalize → Menu) */
export const navListed = () => navAll().filter(n => !NOT_LISTED.includes(n[0]));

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
  if (!runsIt()) {
    el.innerHTML = `<div class="sfstat"><span class="dot"></span><span class="muted">Online</span><a class="right small" href="javascript:void 0" data-act="signOut">Sign out</a></div>`;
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

/** The phone's tabs, before More: the saved ones this account can open and hasn't hidden (a page the owner locked off counts
 *  as hidden), then the next pages of its own menu until there are four. With fewer pages than that, fewer tabs. */
function barTabs() {
  // Search isn't among the menu's items, so there it can't be hidden, or be taken out of hiding again
  const all = new Map(navAll().filter(n => mayOpen(n[0])).map(n => [n[0], n] as const)), off = new Set(pref("menu.hidden").filter(r => !NOT_LISTED.includes(r)));
  const tabs = pref("menu.tabs").flatMap(r => all.has(r) && !off.has(r) ? [all.get(r)!] : []).slice(0, 4);
  for (const n of navItems()) { if (tabs.length >= 4) break; if (!tabs.some(t => t[0] === n[0])) tabs.push(n); }
  return tabs;
}

/** What More lists on a phone: every page of the menu that isn't one of its tabs, and Search when that isn't */
export function moreGroups() {
  const tabs = new Set(barTabs().map(t => t[0])), find = navAll().filter(n => n[0] === "search" && mayOpen("search"));
  return menuGroups([...find, ...navItems()].filter(i => !tabs.has(i[0]))).map(g => ({ ...g, items: g.items.map(([r, label, ic]) => ({ href: hrefOf(r), label, icon: ic, badge: badge(r) })) }));
}

export function renderNav(route: string) {
  const items = navItems(), set = mergeOf(route)?.[3];
  const cur = (set && !items.some(i => i[0] === route) && items.find(i => set.includes(i[0]))?.[0]) || route;
  const sub = mergePages(route), here = (r: string) => r === route ? ' class="on" aria-current="page"' : "";
  const link = ([r, label, ic]: string[]) => `<a href="${hrefOf(r)}" class="${r === cur || (r === "settings" && route === "setup") ? "on" : ""}" title="${esc(label)}"${r === cur && !sub.length ? ' aria-current="page"' : ""}>${icon(ic)}<span class="navl">${esc(label)}</span>${badge(r)}</a>${r === cur && sub.length
    ? `<div class="navsub">${sub.map(p => `<a href="${hrefOf(p)}"${here(p)}>${MERGE_TAB[p] ?? p}</a>`).join("")}</div>` : ""}`;
  const collapsed = new Set(pref("menu.collapsed"));
  $("#nav").innerHTML = menuGroups(items).map(({ id, label, items: its }) => {
    if (!label) return `<div class="navgrp${id === "System" ? " navlast" : ""}">${its.map(link).join("")}</div>`;
    // the pages of a folded group are there all the same while one of them is open: the heading's arrow shows it, and tells a screen reader so
    const away = collapsed.has(id) && !its.some(i => i[0] === cur);
    return `<button class="navgroup ${away ? "shut" : ""}" data-act="navGroup" data-g="${esc(id)}" aria-expanded="${away ? "false" : "true"}">${esc(label)}<span class="chev">▾</span></button>
       <div class="navgrp" ${away ? "hidden" : ""}>${its.map(link).join("")}</div>`;
  }).join("");
  renderMergeTabs(route);
  // More has the rest of the menu and the saved searches: an account kept to folders may have neither
  const mine = barTabs(), tabs = [...mine, ...(moreGroups().length || S.saved.length ? [["more", "More", "more"]] : [])];
  // Lit: the page's own tab, or the one of the item it is a tab of, and More for everything else but what the gear opens
  const lit = [route, cur].find(r => mine.some(t => t[0] === r)) ?? (["settings", "setup", "me", ...SETUP_PAGES].includes(route) ? "" : "more");
  $("#tabbar").innerHTML = tabs.map(([r, label, ic]) =>
    `<a href="${r === "more" ? "javascript:void 0" : hrefOf(r)}" ${r === "more" ? 'data-act="moreMenu"' : ""} class="${r === lit ? "on" : ""}">${icon(ic)}${esc(label)}${badge(r)}</a>`).join("");
  $("#filterBtn").innerHTML = icon("filter");
  const small = pref("menu.compact"), fold = $("#navFold");
  fold.innerHTML = icon("chevl"); fold.title = small ? "Show names in the menu" : "Fold the menu to icons";
  fold.setAttribute("aria-label", fold.title); fold.setAttribute("aria-expanded", String(!small));
  $("#themeBtn").innerHTML = icon("palette");
  $("#setBtn").innerHTML = icon("gear");
  $("#setBtn").classList.toggle("on", ["settings", "setup", ...SETUP_PAGES].includes(route));
  $("#setBtn").classList.toggle("hidden", !runsIt());         // everybody else's own options are on "Your account"
  drawMe(route);
  refreshUpdatePill();
  $("#filterBtn").classList.toggle("hidden", route !== "search");
  renderHello(route);
}

/** Home's greeting: in the bar at the top, in the middle, between the search box and the buttons. A phone has no side menu, so the squid
    stands beside it there (its arms' colors go by an id: a second drawing in the page needs its own). */
function renderHello(route: string) {
  const on = route === "home" && pref("home.greeting"), el = $("#hello"), now = new Date(), h = now.getHours();
  const me = S.cfg.me, name = me && !me.needs_profile ? me.name.trim().split(/\s+/)[0] : "";
  $(".top").classList.toggle("greets", on); el.classList.toggle("hidden", !on);
  el.innerHTML = on ? `${$(".brand .logo").outerHTML.replace(/\barm(?=\d[")])/g, "hello-arm")}<div><h2>${h >= 5 && h < 12 ? "Good morning" : h >= 12 && h < 18 ? "Good afternoon" : "Good evening"}${name ? `, <span>${esc(name)}</span>` : ""}</h2>
    <span class="muted">${now.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })}</span></div>` : "";
}

/** Each page's "Options" button, in its toolbar (pages that draw their own don't get a second) */
export function addOptsButton(route: string) {
  if (!PAGE_SECTION[route] || $maybe("#view .optbtn")) return;
  const bar = $maybe("#view .toolbar");
  if (bar) bar.insertAdjacentHTML("beforeend", `<span class="${bar.querySelector(".right") ? "" : "right"}">${optsButton(route)}</span>`);
  else $("#view").insertAdjacentHTML("afterbegin", `<div class="toolbar"><span class="right">${optsButton(route)}</span></div>`);
}

/** Tabs above a page that shares a menu item with others (Settings → Personalize → Menu), where the menu can't list them: phones, and a folded menu */
export function renderMergeTabs(route: string) {
  const el = $("#mergetabs"), tabs = mergePages(route), setup = SETUP_PAGES.includes(route);
  el.classList.toggle("back", setup);
  if (setup) { el.classList.remove("hidden"); el.innerHTML = `<a href="#/settings/${route === "ai" ? "aipage" : "remotepage"}">‹ Settings</a>`; return; }
  if (!tabs.length) { el.classList.add("hidden"); el.innerHTML = ""; return; }
  el.classList.remove("hidden");
  el.innerHTML = `<div class="segl">${tabs.map(r => `<a href="${hrefOf(r)}" class="${r === route ? "on" : ""}">${MERGE_TAB[r] ?? r}</a>`).join("")}</div>`;
}

export function renderSaved() {
  const where = S.saved.length ? pref("menu.saved") : "hide", side = $(".side"), h = $("#savedh"), box = $("#saved");
  // Not for an account kept to folders: it can't read them. A viewer runs the ones the others saved, without the bell and the ×.
  const off = where === "hide" || limited();
  h.classList.toggle("hidden", off); box.classList.toggle("hidden", off);
  if (where === "top") { side.insertBefore(box, $("#nav")); side.insertBefore(h, box); }
  else { side.insertBefore(h, $("#sidefoot")); side.insertBefore(box, $("#sidefoot")); }
  $("#saved").innerHTML = S.saved.map(s =>
    `<a href="javascript:void 0" data-act="runSaved" data-id="${s.id}">${icon("star")}<span class="grow">${esc(s.name)}</span>${can("organize") ? `<button class="x bell ${s.watch ? "on" : ""}" data-act="watchSaved" data-id="${s.id}" aria-pressed="${s.watch ? "true" : "false"}" aria-label="${s.watch ? "Stop alerts for new matches" : "Alert me when something new matches"}" title="${s.watch ? "Alerts on for new matches" : "Alert me when something new matches"}">${icon("bell")}</button><button class="x" data-act="delSaved" data-id="${s.id}" aria-label="Delete">${icon("x")}</button>` : ""}</a>`).join("");
}

export async function render() {
  if (asksProfile()) { viewProfile(render); return; }
  const { route, rest, params } = parseHash();
  // Only Settings changes another account's options (the owner's "Options for…"). Anywhere else a change is one's own.
  leaveTarget(params.account);
  closeFacets(); $(".popmenu")?.remove();
  if (route !== "search") $<HTMLInputElement>("#q").value = "";
  renderNav(route); showTip(route);
  S.sel.clear(); S.selecting = false; updateBulk();
  window.scrollTo(0, 0);
  if (!["me", "search"].includes(route) && !mayOpen(route)) { location.hash = limited() ? "#/browse" : "#/home"; return; }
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
