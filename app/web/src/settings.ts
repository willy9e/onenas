import { hasAddon } from "./addons";
import { safetyHTML } from "./safety";
import type { VersionsSummary } from "./api-types";
import type { ConnectionsState, OffsiteState, PasskeyState, ResetSetup, SecurityState, UpdateState } from "./state";
import type { SecretSetting, SettingKey, SettingValues } from "./settings-types";
import type { Account, Actions, Backups, DriveHealth, FilesOffsite, Params, Rule, SettingsState, Share, TestResult } from "./types";
import { appearanceHTML } from "./appearance";
import { alertsHTML, cloudHTML, connectHTML, failed } from "./connections";
import { $, $$, $maybe, api, errText, esc, fmtBytes, fmtDate, fmtDateTime, guard, icon, need, toast } from "./dom";
import { isOwner, parseHash, runsIt } from "./router";
import { accountsHTML, loadMine, loadPerson, personHTML, wirePerson } from "./accounts-page";
import { actHTML, actLoad, linksHTML, offsiteHTML, passkeysHTML, resetHTML } from "./security";
import { S, onPage, view } from "./state";
import { addonsHTML, loadAddonsList } from "./addons-page";
import { followMove, loadMove, moveHTML } from "./movein";
import { loadPhones, loadUploads, phonesHTML, uploadsHTML } from "./phone";
import { followOffsite, offFilesHTML } from "./offfiles";
import { backupCard, drivesCard } from "./status";
import { pollUpdate, updatesHTML, watchSystem } from "./updates";
import { drivesHTML, loadStorage } from "./storage";
import { loadTarget, lockSensitiveHTML, menuHTML, pagesWrapHTML, wireDrag } from "./menu-settings";
import { pagesHTML, sectionHTML } from "./prefs";
import { bringUp, closeFound, searchBoxHTML, showField, tuck, wireSearch } from "./settings-search";

// One line under each page's title in Settings
export const SET_SUB: Record<string, string> = { welcome: "What OneNAS should know about you and your files.", ai: "What OneNAS recognizes by itself: what files are about, and who and what is in photos.",
  immich: "Show your Immich library in Photos, Videos and Map.", organize: "Where things go, and how sure to be.",
  inbox: "A drop folder, scans to searchable PDFs, and attachments from email.", alerts: "Notifications on your phone or anywhere else.",
  connect: "Calendars, Home Assistant, transcripts and photo descriptions.", cloud: "Copy cloud drives onto the NAS.",
  appearance: "Make OneNAS yours. Changes apply right away on this browser.", addons: "Pages for particular jobs, like rentals or taxes. Add only what you'll use; you can change this any time in Manage add-ons, in the menu.", updates: "New versions of OneNAS, and how often to look for them." };

export const STEPS: [step: string, label: string][] = [["welcome", "Welcome"], ["drives", "Drives & folders"], ["ai", "Smart features"], ["addons", "Add-ons"], ["immich", "Immich"], ["organize", "Organizing"], ["inbox", "Inbox & email"], ["alerts", "Alerts"], ["connect", "Connections"], ["cloud", "Cloud drives"], ["appearance", "Appearance"], ["updates", "Updates"], ["done", "Finish"]];

// Settings, grouped (the setup wizard still walks STEPS one at a time)
export const SET_GROUPS: [group: string, label: string, steps: string[], heading: string][] = [
  ["personalize", "Personalize", ["appearance", "uiopts", "menu", "pages"], "You"],
  ["drives", "Drives & folders", ["drives", "scanning", "trashdays"], "Files"], ["filing", "Filing", ["welcome", "organize", "myrules"], "Files"],
  ["photos", "Photos & media", ["immich", "photoset", "music", "library"], "Files"], ["ai", "AI", ["ai", "aipage"], "Files"],
  ["connections", "Connections", ["inbox", "alerts", "connect", "cloud", "remotepage"], "Access"],
  ["accounts", "Accounts", ["accounts", "homes"], "Access"], ["sharing", "Sharing", ["links", "uploads", "phones"], "Access"],
  ["security", "Security", ["password", "reset", "twofa", "passkeys", "sessions", "activity"], "Access"],
  ["backups", "Backups", ["backups", "offsite", "offfiles", "safety", "move", "cfgfile"], "System"], ["updates", "Updates", ["updates"], "System"]];
/** Sections that were split up or renamed: where their old addresses (bookmarks, older add-ons, the iPhone app) go */
const OLD_GROUPS: Record<string, string> = { general: "filing", rules: "filing", people: "sharing" };
/** First-time setup asks some questions together that Settings keeps in different places */
const SETUP_PARTS: Record<string, string[]> = { organize: ["organize", "scanning", "trashdays"], immich: ["immich", "photoset"] };

export const GROUP_SUB: Record<string, string> = { personalize: "How OneNAS looks and works for you: colors, text and dates, the menu, and options for each page.",
  drives: "Which volumes and folders OneNAS indexes, how often it looks for new files, and when the Trash empties.",
  filing: "What OneNAS should know about you, how it sorts files, and your filing rules.",
  photos: "Immich, your photo folders, music, movies and books.",
  ai: "What OneNAS recognizes by itself, and the AI add-on.",
  connections: "The inbox and email, alerts, calendars and other apps, cloud drives, and opening OneNAS away from home.",
  updates: SET_SUB.updates,
  backups: "OneNAS's own backups, off-site copies, the bit-rot check and earlier versions of documents.",
  security: "How to reset your password, two-step sign-in, passkeys, the browsers signed in, and everything that happened.",
  accounts: "You, and everyone else who can sign in to this OneNAS.",
  sharing: "Links that share a file or folder with anyone, links for getting files from someone, and sending from your phone." };

export const STEP_LABEL: Record<string, string> = Object.fromEntries([...STEPS, ["welcome", "About you"], ["password", "Password"], ["music", "Music & audio"], ["myrules", "Filing rules"], ["library", "Movies & books"], ["uploads", "Upload links"], ["phones", "Send from your phone"], ["move", "Move to a new NAS"], ["twofa", "Two-step sign-in"], ["sessions", "Signed-in browsers"], ["activity", "Activity"], ["backups", "Backups"], ["cfgfile", "Settings file"], ["safety", "Bit-rot check and versions"], ["passkeys", "Passkeys"], ["reset", "Password reset by email"], ["accounts", "People"], ["links", "Share links"], ["offsite", "Off-site copy"], ["offfiles", "Your files off-site"], ["homes", "Private folders"], ["menu", "Menu"], ["pages", "Pages"], ["uiopts", "Everywhere"], ["drives", "Volumes and folders"], ["scanning", "Scanning"], ["trashdays", "Trash"], ["photoset", "Photos and videos"], ["connect", "Calendars and other apps"], ["aipage", "AI add-on"], ["remotepage", "Remote access"]]);

SET_SUB["drives"] = "Which volumes and folders OneNAS indexes, and how the NAS's drives and RAID pools are doing.";
SET_SUB["scanning"] = "How often OneNAS looks for new files, how many it reads at once, and names to skip.";
SET_SUB["trashdays"] = "When things in the Trash are deleted for good.";
SET_SUB["photoset"] = "Where your photos are, and how they show.";
SET_SUB["aipage"] = "Summaries, better filing, messy scans, and Ask.";
SET_SUB["remotepage"] = "Open OneNAS away from home, without opening ports on your router.";
SET_SUB["menu"] = "What the menu shows, in what order and groups, which pages share one item, the phone's tabs, the start page and badges.";
SET_SUB["pages"] = "Options for each page: how Search sorts, where Browse starts, how Photos groups and whether it shows sensitive photos, and more. Each page's ⋯ Options button has the same.";
SET_SUB["uiopts"] = "Spacing, text size, dates and times, currency, “are you sure?” questions, animations and keyboard shortcuts.";
SET_SUB["music"] = "A Music page, and where music and recordings get filed.";
SET_SUB["library"] = "Movies, TV, books and audiobooks: which folders they're in, and where posters come from.";
SET_SUB["move"] = "Take everything OneNAS knows to new hardware, or put a backup back.";
SET_SUB["safety"] = "Catch files that get damaged, and keep earlier versions of documents to put back.";

/** The parts that are the owner's alone: an Admin's Settings are without them */
const OWNER_PARTS = ["password", "reset", "twofa", "passkeys", "sessions", "offsite", "move"];
/** The groups, with what whoever is signed in can open of each */
export const groups = () => isOwner() ? SET_GROUPS : SET_GROUPS.map(([k, l, parts, h]): typeof SET_GROUPS[number] => [k, l, parts.filter(p => !OWNER_PARTS.includes(p)), h]);
export const groupOf = (k: string) => { const to = OLD_GROUPS[k] ?? k, all = groups(); return all.find(g => g[0] === to) ?? all.find(g => g[2].includes(to)) ?? all[0]; };

// The boxes of a part of Settings that somebody can fill in. One is known by the setting it is for, or by its id; one that picks a file
// can't be filled in by a page.
type Box = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
const BOXES = "input[data-k]:not([type=file]), select[data-k], textarea[data-k], input[id]:not([type=file]), select[id], textarea[id]";
const nameOf = (b: Box) => b.dataset.k ? `setting ${b.dataset.k}` : `id ${b.id}`;
/** What a box was drawn with, which is what is saved: for a list, the choice marked in it, or its first */
const drawnWith = (b: Box) => b instanceof HTMLSelectElement ? ([...b.options].find(o => o.defaultSelected) ?? b.options[0])?.value ?? "" : b.defaultValue;
/** Whether a box holds something else than that: typed, and not saved yet */
const typedIn = (b: Box) => b instanceof HTMLInputElement && b.type === "checkbox" ? b.checked !== b.defaultChecked : b.value !== drawnWith(b);
/** Boxes back to what they were drawn with: what was typed in them has been dealt with, and isn't kept when their part is drawn again */
export const settle = (boxes: string) => $$<Box>(boxes).forEach(b => { b.value = drawnWith(b); });

/** Draws a part of Settings again, below its heading: in its section on a Settings page, or on the setup's card while that step is the open one.
 *  The NAS may only have answered once another page was opened. That part isn't on the screen then, and what is stays as it is.
 *  What was typed in the part and isn't saved yet stays in its box, as in Drives & folders (storage.ts). The part is drawn from what is saved:
 *  a token typed just before "Check now", or a cloud drive half filled in when another was taken off, was emptied. */
export function drawPart(k: string, html: () => string) {
  const box = $maybe(`#ws-${k}`) ?? (parseHash().route === "setup" && S.step === k ? $maybe("#wz") : null);
  if (!box) return;
  const head = $$(":scope > .wsech, :scope > .wsecsub", box).map(x => x.outerHTML).join("");
  const typed = new Map($$<Box>(BOXES, box).filter(typedIn).map(b => [nameOf(b), b]));
  box.innerHTML = head + html();
  for (const now of $$<Box>(BOXES, box)) {
    const was = typed.get(nameOf(now));
    if (!was || was.tagName !== now.tagName) continue;
    if (now instanceof HTMLInputElement && was instanceof HTMLInputElement && now.type === "checkbox") now.checked = was.checked; else now.value = was.value;
  }
}

// Boxes with a button of their own that sends them, which Save doesn't: a new cloud drive, and the address and the code for password resets
const OWN = "#cdName, #cdType, #cdFolder, #cdDest, #cdTok, #rsEmail, #rsCode";

/** A setting's current value, typed by name (see settings-types.ts) */
export const V = <K extends SettingKey>(k: K): SettingValues[K] => need(S.st, "Settings").values[k];
/** Whether a secret setting has been filled in */
export const isSet = (k: SettingKey): boolean => { const v: unknown = need(S.st, "Settings").values[k]; return typeof v === "object" && v !== null && (v as SecretSetting).set === true; };

export async function viewSettings(params: Params, rest?: string) {
  if (parseHash().route === "settings") return viewSettingsGroup(rest, params);
  const here = onPage("setup");
  S.st = await api<SettingsState>("/api/settings");
  if (!here()) return;
  const wizard = parseHash().route === "setup";
  S.step = rest || "welcome";
  if (S.step === "updates") S.upd = await api<UpdateState>("/api/updates");
  if (S.step === "addons") await loadAddonsList();
  if (S.step === "drives") await loadStorage();
  if (["alerts", "connect", "cloud"].includes(S.step)) S.conn = await api<ConnectionsState>("/api/connections");
  if (!here()) return;
  const steps = wizard ? STEPS.filter(s => s[0] !== "appearance") : STEPS.filter(s => s[0] !== "done");
  const i = Math.max(0, steps.findIndex(s => s[0] === S.step));
  const base = wizard ? "setup" : "settings";
  const buttons = S.step === "appearance" ? "" : `<div class="row wrap setbtns">
      ${wizard && i > 0 ? `<button data-act="wzGo" data-to="${steps[i - 1][0]}">Back</button>` : ""}
      <span class="right row">
        ${wizard && !["welcome", "done"].includes(S.step) ? `<button class="ghost" data-act="wzGo" data-to="${steps[i + 1][0]}">Skip</button>` : ""}
        ${S.step === "appearance" ? "" : S.step === "done" ? `<button class="primary" data-act="wzFinish">Start scanning</button>`
          : `<button class="primary" data-act="wzSave" data-next="${wizard ? steps[i + 1][0] : ""}">${wizard ? "Save & continue" : "Save"}</button>`}
      </span></div>${wizard && S.step !== "done" ? `<p class="small muted" style="text-align:right;margin-top:10px"><a href="javascript:void 0" data-act="wzLater">Not now: take me to OneNAS</a>. Everything here is in Settings too.</p>` : ""}`;
  view().innerHTML = wizard ? `<div class="wizard">
    <h2>Set up OneNAS</h2><p class="muted">A few quick steps. You can change any of this later in Settings.</p>
    <div class="steps">${steps.map(([k, l], j) => `<a href="#/${base}/${k}" class="${k === S.step ? "on" : ""} ${j < i ? "done" : ""}"><span class="num">${j < i ? "✓" : j + 1}</span>${l}</a>`).join("")}</div>
    <div class="card wz" id="wz">${(SETUP_PARTS[S.step] ?? [S.step]).map(p => WZ[p]()).join("")}</div>${buttons}</div>`
    : `<div class="setwrap">
    <nav class="setnav" aria-label="Settings"><div class="setnav-h">Settings</div>
      ${steps.map(([k, l]) => `<a href="#/settings/${k}" class="${k === S.step ? "on" : ""}" ${k === S.step ? 'aria-current="page"' : ""}>${l}</a>`).join("")}
      <div class="setnav-v">OneNAS v${esc(S.st?.version ?? "")}</div></nav>
    <div class="setmain"><h2>${steps[i][1]}</h2>${SET_SUB[S.step] ? `<p class="muted setsub">${SET_SUB[S.step]}</p>` : ""}
      <div class="wz" id="wz">${WZ[S.step]()}</div>${buttons}</div></div>`;
  tabInView();
  tuck();
  if (wizard && S.step === "welcome") loadMove().then(() => { if (here()) $maybe("#wz")?.insertAdjacentHTML("beforeend", `<details class="mvwiz"><summary>Moving from another NAS? Bring everything over</summary>${moveHTML(true)}</details>`); }).then(followMove);
  if (S.step === "ai") smartDraw();
  if (S.step === "done") doneChecks();
  if (S.step === "updates") { const lp = $(".upd-log pre"); if (lp) lp.scrollTop = lp.scrollHeight; }
  if (S.step === "updates" && S.upd && S.upd.status && ["queued", "running"].includes(S.upd.status.state ?? "")) pollUpdate();
  if (S.step === "updates") watchSystem();
}

let shown = "";          // the address the page of Settings that's on the screen was opened for

/** On a phone the groups are a row that's wider than the screen: the one that's open is brought into it */
const tabInView = () => { const on = $(".setnav a.on"); if (on && matchMedia("(max-width:820px)").matches) on.scrollIntoView({ inline: "center", block: "nearest" }); };
const setNavHTML = (gk: string) => `<nav class="setnav" aria-label="Settings"><div class="setnav-h">Settings</div>
      ${SET_GROUPS.map(([k, l, , h], i) => `${h !== SET_GROUPS[i - 1]?.[3] ? `<div class="setnav-g">${h}</div>` : ""}<a href="#/settings/${k}" class="${k === gk ? "on" : ""}" ${k === gk ? 'aria-current="page"' : ""}>${l}</a>`).join("")}
      <div class="setnav-v">OneNAS v${esc(S.st?.version ?? "")}</div></nav>`;

// Settings: one page per group, its sections one under another, saved together
export async function viewSettingsGroup(rest?: string, params: Params = {}) {
  if (rest === "addons") { location.hash = "#/addons"; return; }      // moved to its own page
  const [gk, label, all] = groupOf(rest || SET_GROUPS[0][0]), part = rest && all.includes(rest) ? rest : null;
  // Someone else's options are only their menu and pages: the rest of this page is this browser's and yours
  const parts = params.account && gk === "personalize" ? ["menu", "pages"] : all;
  S.step = gk; S.wizard = false;
  // Another address of the page that's open: one of the links under its title, a setting that was looked for, or Back from there. While something is typed
  // on it and not saved yet, that part is only brought into view: drawn again, the page lost it, and Save at its end says it saves everything on it.
  // (Under Personalize every choice is saved as it's made.)
  const at = part ?? parts[0], moved = location.hash !== shown; shown = location.hash;
  if (moved && gk !== "personalize" && $maybe(`.wsec#ws-${at}`) && $$<Box>("#wz input, #wz select, #wz textarea").some(typedIn)) {
    closeFound(); if (part && params.f) showField(part, params.f); else if (part) $(`#ws-${part}`).scrollIntoView({ block: "start" });
    return;
  }
  const here = onPage("settings");
  const loads: Promise<unknown>[] = [api<SettingsState>("/api/settings").then(v => { S.st = v; })];
  if (parts.includes("updates")) loads.push(api<UpdateState>("/api/updates").then(v => { S.upd = v; }));
  if (parts.includes("drives")) loads.push(loadStorage());
  S.prefTarget = null;
  if (parts.some(p => p === "menu" || p === "pages") && runsIt()) {
    loads.push(api<Account[]>("/api/accounts").then(v => { S.accts = v; }).catch(() => { S.accts = []; }));
    loads.push(loadTarget(params.account));
  }
  if (parts.some(p => ["alerts", "connect", "cloud"].includes(p))) loads.push(api<ConnectionsState>("/api/connections").then(v => { S.conn = v; }));
  if (parts.includes("myrules")) loads.push(api<Rule[]>("/api/rules").then(v => { S.rulesList = v; }).catch(() => { S.rulesList = []; }));
  if (parts.includes("twofa")) loads.push(api<SecurityState>("/api/security").then(v => { S.sec = v; }));
  if (parts.includes("passkeys")) loads.push(api<PasskeyState>("/api/passkeys").then(v => { S.pk = v; }));
  if (parts.includes("reset")) loads.push(api<ResetSetup>("/api/reset/setup").then(v => { S.rs = v; }));
  if (parts.includes("accounts")) loads.push(params.person ? loadPerson(params.person) : Promise.all([loadMine(), api<Account[]>("/api/accounts").then(v => { S.accts = v; })]));
  if (parts.includes("links")) loads.push(api<Share[]>("/api/shares").then(v => { S.links = v; }));
  if (parts.includes("uploads")) loads.push(loadUploads());
  if (parts.includes("phones")) loads.push(loadPhones());
  if (parts.includes("move")) loads.push(loadMove());
  if (parts.includes("offfiles")) loads.push(api<FilesOffsite>("/api/offsite/files").then(v => { S.offf = v; }).catch(() => { S.offf = null; }));
  if (parts.includes("offsite")) loads.push(api<OffsiteState>("/api/offsite").then(v => { S.off = v; }));
  if (parts.includes("activity")) loads.push(actLoad());
  if (parts.includes("safety")) loads.push(api<VersionsSummary>("/api/versions").then(v => { S.verSum = v; }).catch(() => { S.verSum = null; }));
  if (parts.includes("backups")) loads.push(Promise.all([api<Backups>("/api/backups").catch(() => null), api<DriveHealth>("/api/drives").catch(() => null)]).then(([b, h]) => { S.bk = b; S.hl = h; }));
  await Promise.all(loads);
  if (!here()) return;
  if (parts.includes("accounts") && params.person) {
    view().innerHTML = `<div class="setwrap">${setNavHTML(gk)}<div class="setmain">${personHTML()}</div></div>`;
    wirePerson(); tabInView(); return;
  }
  const multi = parts.length > 1, saves = !["personalize", "backups", "security", "accounts", "sharing"].includes(gk);
  const own = $$<Box>(OWN).filter(typedIn);        // the same page again, after Save: what that didn't send stays typed
  view().innerHTML = `<div class="setwrap">
    ${setNavHTML(gk)}
    <div class="setmain">${searchBoxHTML()}<h2>${label}</h2><p class="muted setsub">${GROUP_SUB[gk]}</p>
      ${multi ? `<div class="setjump">${parts.map(p => `<a href="#/settings/${p}${params.account ? `?account=${encodeURIComponent(params.account)}` : ""}">${STEP_LABEL[p]}</a>`).join("")}</div>` : ""}
      <div class="wz" id="wz">${parts.map(p => `<section class="wsec" id="ws-${p}">${multi ? `<h3 class="wsech">${STEP_LABEL[p]}</h3>${SET_SUB[p] ? `<p class="muted small wsecsub">${SET_SUB[p]}</p>` : ""}` : ""}${WZ[p]()}</section>`).join("")}</div>
      ${saves ? `<div class="row wrap setbtns"><span class="muted small">Saves everything on this page.</span><span class="right row"><button class="primary" data-act="wzSave">Save</button></span></div>` : ""}</div></div>`;
  for (const was of own) { const now = $maybe<Box>(`#${was.id}`); if (now) now.value = was.value; }
  tabInView();
  if (parts.includes("menu")) wireDrag();
  tuck(); wireSearch();
  if (part && params.f) showField(part, params.f);
  else if (part && part !== parts[0]) { const sec = $maybe(`#ws-${part}`); if (sec) setTimeout(() => sec.scrollIntoView({ block: "start" }), 30); }
  if (parts.includes("ai")) smartDraw();
  if (parts.includes("updates")) { const lp = $(".upd-log pre"); if (lp) lp.scrollTop = lp.scrollHeight;
    if (S.upd && S.upd.status && ["queued", "running"].includes(S.upd.status.state ?? "")) pollUpdate(); watchSystem(); }
  if (parts.includes("offfiles")) followOffsite();
  if (parts.includes("move")) followMove();
}

/** Settings → Backups a moment after a backup was asked for, a try of one, or a look at the drives: what's said of those, and of the copy that's on
 *  its way off-site. Nothing else is drawn, as in followOffsite: where the copies go may be being typed below. */
export async function backupsReload() {
  [S.bk, S.hl] = await Promise.all([api<Backups>("/api/backups").catch(() => null), api<DriveHealth>("/api/drives").catch(() => null)]);
  drawPart("backups", WZ.backups); followOffsite(true);
}

export function svcStep(svc: string, ku: "immich_url", kp: "immich_public_url", kt: "immich_api_key", label: string, help: string, port: number) {
  const saved = V(kt).set;
  return `<p class="muted small">Optional. Shows your Immich photos on the Photos page.</p>
    <div class="row wrap" style="margin-bottom:8px"><button data-act="detect" data-svc="${svc}" data-port="${port}">Find it on this NAS</button><span id="detectMsg" class="small muted"></span></div>
    <div class="field"><label>Address OneNAS uses to reach it</label><input data-k="${ku}" value="${esc(V(ku))}" placeholder="http://host.docker.internal:${port}"></div>
    <div class="field"><label>Address you open in your browser (for links)</label><input data-k="${kp}" value="${esc(V(kp))}" placeholder="${esc(location.protocol + "//" + location.hostname + ":" + port)}"></div>
    <div class="field"><label>${label}</label><input type="password" data-k="${kt}" autocomplete="off" placeholder="${saved ? "Saved. Leave blank to keep it" : "Paste it here"}"><div class="small muted" style="margin-top:4px">${help}</div></div>
    <div class="row wrap"><button data-act="testSvc" data-svc="${svc}">Test connection</button><span id="svcMsg" class="small"></span></div>`;
}

export const WZ: Record<string, () => string> = {
  drives: () => drivesHTML(),
  menu: () => menuHTML(),
  pages: () => pagesWrapHTML(pagesHTML() + lockSensitiveHTML()),
  uiopts: () => sectionHTML("ui") + `<div class="row"><button class="sm" data-act="tipsAgain">Show the first-time tips again</button></div>`,
  welcome: () => `<h3 style="margin-top:0">About your files</h3>
    <div class="field"><label>Describe yourself and what's on this NAS. The AI add-on uses this to file things the way you think.</label>
      <textarea data-k="about" rows="3" placeholder="e.g. Family NAS. Household bills, taxes, the kids' school papers, my small business's invoices, and family photos.">${esc(V("about") || "")}</textarea></div>`,
  password: () => `<div id="pwbox"><p class="small muted">A password protects OneNAS. Changing it signs out every other browser${S.sec?.sessions.some(x => x.who) ? ", the other accounts' too" : ""}.</p>
      <div class="grid2"><div class="field"><label>Current password</label><input type="password" id="pw0" autocomplete="current-password" maxlength="1024"></div><div></div>
      <div class="field"><label>New password</label><input type="password" id="pw1" autocomplete="new-password" maxlength="128"></div><div class="field"><label>Type it again</label><input type="password" id="pw2" autocomplete="new-password" maxlength="128"></div></div>
      <p class="small muted">At least 12 characters. A few unrelated words make a strong password that's easy to remember.</p>
      <div class="row wrap"><button class="primary sm" data-act="pwChange">Change password</button><button class="sm" data-act="signOut">Sign out</button></div></div>`,
  ai: () => `<p class="muted small">These run on the NAS itself, on any processor, while nobody's using OneNAS. Nothing leaves your network.</p>
    <div class="list" id="smart"><div class="muted small">Looking…</div></div>
    <div class="field" style="margin-top:14px"><label>Find faces in photos and group them by person (People, in the menu)</label><select data-k="faces" data-bool="1"><option value="true" ${V("faces") !== false ? "selected" : ""}>On</option><option value="false" ${V("faces") === false ? "selected" : ""}>Off</option></select></div>
    ${hasAddon("ai") ? `<div class="field"><label>Check photos and videos for nudity (so accounts can blur or hide them, in Photos' options)</label><select data-k="sensitive_check" data-bool="1"><option value="true" ${V("sensitive_check") !== false ? "selected" : ""}>On: the AI looks at each one once</option><option value="false" ${V("sensitive_check") === false ? "selected" : ""}>Off</option></select></div>` : ""}`,
  aipage: () => hasAddon("ai") ? `<p class="small">The AI add-on writes summaries, reads hard scans and answers questions in Ask.</p><a class="btn sm" href="#/ai">Open the AI add-on's page</a>`
    : `<p class="small">OneNAS reads common bills, receipts and statements by rules. For summaries, messy scans, better filing and <b>Ask</b> (questions answered from your files), add the AI add-on: it runs on this NAS or on another computer.</p><a class="btn sm" href="#/addons">Add it</a>`,
  remotepage: () => hasAddon("remote") ? `<p class="small">Tailscale, Cloudflare Tunnel or Pangolin, set up in a container of its own.</p><a class="btn sm" href="#/remote">Open Remote access</a>`
    : `<p class="small">The Remote access add-on sets up Tailscale, Cloudflare Tunnel or Pangolin for you.</p><a class="btn sm" href="#/addons">Add it</a>`,
  immich: () => svcStep("immich", "immich_url", "immich_public_url", "immich_api_key", "API key", "In Immich: profile icon → Account Settings → API Keys → New API Key.", 2283),
  organize: () => `<div class="field"><label>Categories (one per line)</label><textarea data-k="categories" data-list="lines" rows="8">${esc((V("categories") || []).join("\n"))}</textarea></div>
    <div class="field"><label>Only suggest moves when it's at least <b id="confv">${Math.round(V("suggest_min_confidence") * 100)}%</b> sure</label>
      <input type="range" min="0.5" max="0.98" step="0.01" data-k="suggest_min_confidence" data-num="1" value="${V("suggest_min_confidence")}" oninput="document.getElementById('confv').textContent=Math.round(this.value*100)+'%'"></div>
    <div class="field"><label>Tidy names</label><select data-k="tidy_names" data-bool="1"><option value="true" ${V("tidy_names") !== false ? "selected" : ""}>Suggest names like “2026-03 Duke Energy bill.pdf” for scan0001.pdf and the like</option><option value="false" ${V("tidy_names") === false ? "selected" : ""}>Leave names alone</option></select></div>
    <p class="small muted" style="margin-top:-4px">New names go to Review like moves: nothing is renamed until you approve it.</p>`,
  scanning: () => `<div class="field"><label>Skip files and folders with these names, wherever they are (comma separated, * wildcards ok)</label><textarea data-k="exclude_patterns" id="excl" rows="3">${esc((V("exclude_patterns") || []).join(", "))}</textarea>
      <div class="small muted" style="margin-top:4px">To leave out one particular folder, or a whole drive, use <a href="#/settings/drives">Volumes and folders</a>.</div></div>
    <p class="small muted" data-adv style="margin:-4px 0 14px">Always left alone, as one piece: app libraries such as Lightroom catalogs and their previews, Apple Photos and Final Cut libraries, Capture One catalogs, <code>.git</code> and <code>node_modules</code> folders, and Time Machine backups. Moving a file inside one would break the app.</p>
    <div class="grid2"><div class="field"><label>Look for new files every (minutes)</label><input type="number" min="5" data-k="scan_interval_min" data-num="1" value="${V("scan_interval_min")}"></div>
      <div class="field"><label>Files to read at once</label><input type="number" min="1" max="16" data-k="extract_workers" data-num="1" value="${V("extract_workers")}"></div></div>
    <div class="field" data-adv><label>The document reader (Tika) while there's nothing to read</label><select data-k="reader_rests" data-bool="1"><option value="true" ${V("reader_rests") !== false ? "selected" : ""}>Stops, and starts again when a file needs it (saves memory; the first file waits half a minute)</option><option value="false" ${V("reader_rests") === false ? "selected" : ""}>Always running</option></select></div>`,
  trashdays: () => `<div class="field"><label>Empty the Trash of things older than (days; 0 keeps everything)</label><input type="number" min="0" max="3650" data-k="trash_days" data-num="1" value="${V("trash_days") ?? 30}" style="max-width:140px"></div>`,
  photoset: () => `<div class="field"><label>Photo folders (not read as documents)</label><input data-k="photo_folders" value="${esc((V("photo_folders") || []).join(", "))}"></div>
    <div class="grid2"><div class="field"><label>Words in photos</label><select data-k="photo_text" data-bool="1"><option value="true" ${V("photo_text") !== false ? "selected" : ""}>Read them, so search finds receipts and signs you photographed</option><option value="false" ${V("photo_text") === false ? "selected" : ""}>Don't</option></select></div>
      <div class="field"><label>Show them as</label><select data-k="media_tabs">
        <option value="separate" ${V("media_tabs") !== "together" ? "selected" : ""}>Separate Photos and Videos tabs</option>
        <option value="together" ${V("media_tabs") === "together" ? "selected" : ""}>One Photos tab with both (filter with All / Photos / Videos)</option></select></div></div>`,
  inbox: () => inboxHTML(),
  alerts: () => alertsHTML(),
  connect: () => connectHTML(),
  cloud: () => cloudHTML(),
  appearance: () => appearanceHTML(true),
  music: () => {
    const yn = (k: "music_menu" | "music_organize", on: string, off: string) => `<select data-k="${k}" data-bool="1"><option value="true" ${V(k) ? "selected" : ""}>${on}</option><option value="false" ${V(k) ? "" : "selected"}>${off}</option></select>`;
    return `<div class="grid2"><div class="field"><label>Music page</label>${yn("music_menu", "Show Music in the menu", "Hide it")}</div>
        <div class="field"><label>File music and recordings</label>${yn("music_organize", "Suggest where they go, in Review", "Leave audio files alone")}</div></div>
      <div class="grid2"><div class="field"><label>Music folder</label><input data-k="music_folder" value="${esc(V("music_folder") || "Music")}" list="folderlist"></div>
        <div class="field"><label>Recordings folder</label><input data-k="recordings_folder" value="${esc(V("recordings_folder") || "Audio/Recordings")}" list="folderlist"></div></div>
      <p class="small muted">Tagged music is filed as <code>${esc(V("music_folder") || "Music")}/Artist/Album/01 Title.mp3</code>, using the artist, album, track number and title in the file. Audio with no tags (voice memos, recordings) goes to <code>${esc(V("recordings_folder") || "Audio/Recordings")}/2026</code> by year. Files already in the music folder, or in iTunes or Apple Music's library, are never moved, and nothing moves until you approve it in Review.</p>`;
  },
  library: () => {
    const f = (k: "movie_folders" | "tv_folders" | "book_folders" | "audiobook_folders", label: string, usual: string) => `<div class="field"><label>${label}</label><input data-k="${k}" data-list="1" value="${esc((V(k) || []).join(", "))}" list="folderlist" placeholder="Any folder named ${usual}"></div>`;
    return `<div class="field" style="max-width:420px"><label>Movies & books page</label>${yesNo("library_menu", "Show Movies & books in the menu", "Hide it")}</div>
      <div class="field" style="max-width:420px"><label>Movies and TV shows in other folders</label>${yesNo("movies_organize", "Find them and suggest where they go, in Review", "Leave them alone")}</div>
      <div class="grid2">${f("movie_folders", "Movies", "Movies or Films")}${f("tv_folders", "TV shows", "TV Shows, TV or Series")}${f("book_folders", "Books and comics (PDFs count only in here)", "Books or Comics")}${f("audiobook_folders", "Audiobooks", "Audiobooks")}</div>
      <p class="small muted" style="margin-top:-6px">Leave these empty to find folders by their usual names. Separate several with commas. Nothing is moved.</p>
      <div class="field" style="max-width:420px"><label>TMDB key, for posters and descriptions (optional)</label><input type="password" data-k="tmdb_key" autocomplete="off" placeholder="${isSet("tmdb_key") ? "Saved. Leave blank to keep it" : "API key from themoviedb.org"}"></div>
      <div class="field" style="max-width:420px"><label>Converting videos your browser can't play</label>${yesNo("video_hw", "On the graphics chip when there is one (faster)", "Always on the processor")}</div>
      <p class="small muted">Posters: the key is free from <a href="https://www.themoviedb.org/settings/api" target="_blank" rel="noopener">themoviedb.org</a>. Only a movie's or show's title and year are sent. Without a key, OneNAS uses posters and <code>.nfo</code> files beside your videos (Jellyfin, Plex and Kodi can save them), or a frame of the video. This product uses the TMDB API but is not endorsed or certified by TMDB.</p>`;
  },
  uploads: () => uploadsHTML(),
  phones: () => phonesHTML(),
  move: () => moveHTML(),
  passkeys: () => passkeysHTML(),
  reset: () => resetHTML(),
  accounts: () => accountsHTML(),
  links: () => linksHTML(S.links, false),
  offsite: () => offsiteHTML(),
  twofa: () => {
    const s: Partial<SecurityState> = S.sec || {};
    return `<div id="twofa">${s.twofa
      ? `<p><span class="chip">On</span> Signing in needs your password and a code from your authenticator app. ${s.recovery_left} recovery code${s.recovery_left === 1 ? "" : "s"} left.</p>
         <div class="row wrap"><button class="sm" data-act="tfRecovery">New recovery codes</button><button class="sm" data-act="tfOff">Turn off</button></div>`
      : `<p class="small muted">Add a second step to signing in: a 6-digit code from an authenticator app on your phone (Google Authenticator, 1Password, Authy, Microsoft Authenticator…). Someone who learns your password still can't get in.</p>
         <button class="primary sm" data-act="tfStart">Turn on two-step sign-in</button>`}
      ${S.pk?.usable === false ? `<p class="small muted" style="margin-top:10px">Passkeys need OneNAS on an https address (the Remote access add-on gives it one), so they aren't offered on <code>${esc(location.host)}</code>.</p>` : ""}</div>`;
  },
  sessions: () => {
    const ss = S.sec?.sessions || [];
    return `<div class="list">${ss.map(x => `<div class="it"><div class="grow"><div class="name">${esc(x.agent || "Unknown browser")}${x.current ? ' <span class="chip">this browser</span>' : ""}</div>
        <div class="path">${x.who ? `${esc(x.who)} · ` : ""}${esc(x.ip || "")} · signed in ${fmtDate(x.created)} · last used ${fmtDateTime(x.last_seen)}</div></div>
        ${x.current ? "" : `<button class="sm" data-act="sesEnd" data-id="${x.id}">Sign out</button>`}</div>`).join("")}</div>
      ${ss.filter(x => !x.current).length ? `<button class="sm" data-act="sesOthers" style="margin-top:10px">Sign out everywhere else</button>` : ""}`;
  },
  activity: () => actHTML(),
  myrules: () => {
    const r = S.rulesList || [];
    return `${r.length ? `<div class="list">${r.slice(0, 12).map(x => `<div class="it"><div class="grow"><div class="name">${esc(x.name)}${x.enabled ? "" : ' <span class="chip lock">off</span>'}</div>
        <div class="path">${esc(({ any: "Name, folder or text", name: "Name", path: "Folder", text: "Text" } as Record<string, string>)[x.field] || x.field)} ${x.match_type === "ext" ? "is" : x.match_type === "regex" ? "matches" : "contains"} “${esc(x.pattern)}”${x.target_folder ? ` → ${esc(x.target_folder)}` : ""}${x.set_category ? ` · category ${esc(x.set_category)}` : ""}</div></div></div>`).join("")}</div>
        ${r.length > 12 ? `<div class="muted small">…and ${r.length - 12} more</div>` : ""}`
      : `<p class="muted small">No filing rules yet. Make one here, or from a correction in Review.</p>`}
      <a class="btn sm" href="#/rules" style="margin-top:10px">Manage rules</a>`;
  },
  backups: () => `${S.bk ? backupCard(S.bk) : '<div class="card muted small">Backups aren\'t reachable right now.</div>'}${S.hl ? drivesCard(S.hl) : ""}
    <p class="small muted">Where backups go (<code>BACKUP_DIR</code>), when they run (<code>BACKUP_HOUR</code>), how many are kept (<code>BACKUP_KEEP</code>) and how often one is test-restored (<code>BACKUP_VERIFY_DAYS</code>) are set in <code>.env</code> on the NAS. Run <code>install.sh</code> again after changing them.</p>`,
  safety: () => safetyHTML(S.verSum ?? null),
  addons: () => `<div id="xbox">${addonsHTML()}</div>`,
  offfiles: () => offFilesHTML(),
  homes: () => `<p class="small muted">Each person has a private folder in <code>${esc(V("homes_folder") || "Users")}</code> (for example <code>${esc(V("homes_folder") || "Users")}/Ann</code>). Other people can't see what's in it anywhere in OneNAS; the owner and Admins can.</p>
    <div class="field"><label>Folder they're kept in</label><input data-k="homes_folder" value="${esc(V("homes_folder") || "Users")}" style="max-width:240px"></div>
    <div class="row"><button class="primary sm" data-act="wzSave">Save</button></div>`,
  cfgfile: () => `<p class="small muted">One file with your settings, filing rules, saved searches, Review views, properties, playlists and how OneNAS looks: to keep somewhere safe, or to load into a new or rebuilt OneNAS. It has no files and no history (the backups above have those). Every backup also keeps one of these, without passwords and keys.</p>
    <div class="card" style="padding:16px">
      ${isOwner() ? "" : `<p class="small muted">Passwords and keys can only be put in the file by the owner, and only the owner can load one.</p>`}
      <label class="row" style="gap:8px" ${isOwner() ? "" : "hidden"}><input type="checkbox" id="cfgSecrets"> Include passwords and keys (mail, Immich, GitHub, calendar link…), locked with a passphrase</label>
      <div id="cfgPhrase" hidden style="margin-top:10px"><div class="field"><label>Passphrase for this file (8+ characters; you'll need it to load them)</label><input id="cfgP1" type="password" autocomplete="new-password" maxlength="256"></div>
        <div class="field"><label>Type it again</label><input id="cfgP2" type="password" autocomplete="new-password" maxlength="256"></div></div>
      <div class="row wrap" style="margin-top:12px"><button class="primary sm" data-act="cfgExport">${icon("download")} Download settings file</button>
        ${isOwner() ? `<button class="sm" data-act="cfgPick">Load a settings file…</button>` : ""}<input type="file" id="cfgFile" accept=".json,application/json" hidden></div>
      <div id="cfgPlan"></div></div>`,
  updates: () => updatesHTML(),
  done: () => `<h3 style="margin-top:0">Ready</h3><p>OneNAS will scan your folders, read your documents, and start putting filing suggestions in Review. The first pass over a big NAS takes a while; the Status page shows progress.</p><div id="doneChecks"></div>`,
};

/** Every setting on the page, read from its field (data-k names the setting; data-list, data-num and data-bool say how to read it) */
export function wzCollect() {
  const o: Partial<Record<SettingKey, string | number | boolean | string[]>> = {};
  $$<HTMLInputElement>("#wz [data-k]").forEach(el => {
    // Only what can hold a value. The Turn off buttons of Search by meaning and Photo search carried
    // data-k too, so every Save of that page sent both as "" and turned them off.
    if (!el.matches("input, select, textarea, [data-list]")) return;
    const raw = el.value;
    let v: string | number | boolean | string[] = raw;
    // A box to tick holds "on", ticked or not: every Save under Connections turned the weekly email on, and none could turn it off
    if (el.type === "checkbox") v = el.checked;
    else if (el.dataset.list === "lines") v = raw.split("\n").map(x => x.trim()).filter(Boolean);
    else if (el.dataset.list === "checks") v = [...el.querySelectorAll<HTMLInputElement>("input:checked")].map(i => i.value);
    else if (el.dataset.num) v = Number(raw);
    else if (el.dataset.bool) v = raw === "true";
    o[el.dataset.k as SettingKey] = v;
  });
  return o;
}

/** Save what the page holds. A value the NAS can't use is refused with the setting's inner name ("bad value for reset_email"),
 *  which stands on no page: the name beside its box is said instead, and the box is brought into sight. */
export async function saveSettings(vals: ReturnType<typeof wzCollect>) {
  if (!Object.keys(vals).length) return;
  try { S.st = await api<SettingsState>("/api/settings", { method: "PUT", body: vals }); }
  catch (e) {
    const key = /^bad value for (\w+)$/.exec(errText(e))?.[1], field = key && $maybe(`#wz [data-k="${key}"]`)?.closest<HTMLElement>(".field"), name = field && field.querySelector("label")?.textContent?.trim();
    if (!field || !name) throw e;
    bringUp(field); throw new Error(`OneNAS can't use what's in “${name}”. Nothing was saved.`);
  }
}

export async function doneChecks() {
  const m = await api<Smart>("/api/meaning").catch(() => null);
  const out = [`Search by meaning: ${m?.ready && m.on ? "on" : m?.downloading ? "downloading" : '<span class="muted">off</span>'}`, `AI: ${hasAddon("ai") ? "added" : '<span class="muted">not added (you can later, in Add-ons)</span>'}`,
    `Immich: ${V("immich_url") ? "set" : '<span class="muted">skipped</span>'} · Password: on`];
  const el = $("#doneChecks"); if (el) el.innerHTML = out.map(x => `<div class="small" style="margin:4px 0">${x}</div>`).join("");
}

/** The parts of OneNAS that recognize things by themselves, each turned on by a one-time download (meaning.py, pictures.py) */
interface Smart { on: boolean; ready: boolean; downloading: boolean; percent: number | null; error: string | null; left: number | null; bytes: number }
async function smartDraw() {
  const [m, p] = await Promise.all([api<Smart>("/api/meaning").catch(() => null), api<Smart>("/api/pictures").catch(() => null)]), box = $maybe("#smart");
  if (!box) return;
  // The NAS keeps what went wrong at the last Turn on until the next one: beside a part that's on and working it's old news
  const row = (d: Smart | null, name: string, what: string, act: string, key: string) => !d ? "" : `<div class="it"><div class="grow"><div class="name">${name}</div><div class="small muted">${what}${d.error && !(d.ready && d.on) ? ` <span class="err">${esc(d.error)}</span>` : ""}</div></div>
    ${d.downloading ? `<span class="small muted"><span class="spin"></span> ${d.percent ?? 0}%</span>` : d.ready && d.on ? `<span class="chip">On${d.left ? `, ${d.left.toLocaleString()} to go` : ""}</span><button class="sm" data-act="smartOff" data-key="${key}">Turn off</button>`
      : `<button class="sm primary" data-act="smartOn" data-w="${act}">Turn on${d.ready ? "" : ` (${fmtBytes(d.bytes)})`}</button>`}</div>`;
  box.innerHTML = row(m, "Search by meaning", "Finds “what I paid the roofer” even if the file never says roofer, and suggests folders from where files like it already are.", "meaning", "meaning_search")
    + row(p, "Photo search and tags", "Search photos by what's in them, like “dog on the beach”, and tag the clear ones: beach, dog, birthday, food.", "pictures", "picture_search");
  if (m?.downloading || p?.downloading) setTimeout(smartDraw, 1500);
  if (p?.ready && p.on) void chipDraw();
}

/** Photo search on an Intel graphics chip (pictures.py): opt-in, and only kept if it measures faster on this NAS */
interface Chip { there: boolean; on: boolean; building: boolean; failed: boolean; test: { use: boolean; cpu_ms: number | null; chip_ms: number | null; why: string; waiting?: boolean } | null }
async function chipDraw() {
  const c = await api<Chip>("/api/pictures/chip").catch(() => null), box = $maybe("#smart");
  if (!box || !c || !(c.there || c.on || c.building)) return;
  const t = c.test, times = t?.cpu_ms != null && t.chip_ms != null ? ` (8 photos: ${t.cpu_ms} ms on the processor, ${t.chip_ms} ms on the chip)` : "";
  const said = c.building ? `<span class="spin"></span> Rebuilding the worker for it. This takes a few minutes; photo search carries on afterwards.`
    : c.failed ? `<span class="err">The worker couldn't be built for it, so nothing changed.</span> The end of the update log (Settings → Updates) says why.`
    : !c.on ? "Makes photos searchable faster on a big library. OneNAS rebuilds its worker for it (a few minutes, about 750 MB more on the drive with the model the chip uses, more memory while it runs), measures the chip against the processor on this NAS, and only uses it if it's clearly faster."
    : !t ? `<span class="spin"></span> On. Measuring it against the processor…`
    : t.waiting ? `<span class="spin"></span> On. ${esc(t.why)}. Photos are learned on the processor meanwhile.`
    : t.use ? `In use: about ${(t.cpu_ms! / Math.max(1, t.chip_ms!)).toFixed(1)}× as fast as the processor here${times}.`
    : `Built, but not used. ${esc(t.why)}${times}`;
  $maybe("#chiprow")?.remove();
  box.insertAdjacentHTML("beforeend", `<div class="it" id="chiprow"><div class="grow"><div class="name">Photo search on the graphics chip <span class="small muted">Intel, optional</span></div><div class="small muted">${said}</div></div>
    ${c.on && t?.use && !c.building && !c.failed ? `<span class="chip">On</span>` : ""}${c.building ? "" : `<button class="sm ${c.on ? "" : "primary"}" data-act="chipSet" data-on="${c.on ? "" : "1"}">${c.on ? "Turn off" : "Try it"}</button>`}</div>`);
  if (c.building || (c.on && (!t || t.waiting))) setTimeout(() => { if ($maybe("#chiprow")) void chipDraw(); }, 5000);
}

export const yesNo = (k: SettingKey, yes: string, no: string) => `<select data-k="${k}" data-bool="1"><option value="true" ${V(k) ? "selected" : ""}>${yes}</option><option value="false" ${V(k) ? "" : "selected"}>${no}</option></select>`;

export function inboxHTML() {
  const pw = V("mail_password").set;
  return `<p class="muted small">Drop anything into the inbox folder: scans from your scanner, phone photos of receipts, downloads. OneNAS reads it, suggests where it belongs in Review, and turns scans into searchable PDFs.</p>
    <div class="grid2"><div class="field"><label>Inbox folder (inside your NAS folder)</label><input data-k="inbox_folder" value="${esc(V("inbox_folder") || "")}" placeholder="Inbox"><div class="small muted" style="margin-top:4px">Leave blank to turn the inbox off. Created if it doesn't exist.</div></div>
      <div class="field"><label>Turn scans into searchable PDFs</label>${yesNo("ocr_inbox", "Yes (original kept in _originals)", "No")}</div></div>
    <div class="grid2"><div class="field"><label>File inbox items without asking</label>${yesNo("auto_file", "Yes, when OneNAS is sure enough", "No, wait for me in Review")}</div>
      <div class="field"><label>…when it's at least <b id="afv">${Math.round((V("auto_file_min") || 0.9) * 100)}%</b> sure</label>
        <input type="range" min="0.75" max="0.99" step="0.01" data-k="auto_file_min" data-num="1" value="${V("auto_file_min") || 0.9}" oninput="document.getElementById('afv').textContent=Math.round(this.value*100)+'%'"></div></div>
    <h3>Email import</h3>
    ${isOwner() ? "" : `<p class="small muted">The owner sets this up: the codes for resetting the owner's password can go through the same account.</p><div hidden>`}
    <p class="muted small">Saves attachments (bills, statements, receipts) from your email into the inbox. Gmail: <code>imap.gmail.com</code> with an <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">app password</a>. iCloud: <code>imap.mail.me.com</code> with an app-specific password. Email is never deleted.</p>
    <div class="field"><label>Import email attachments</label>${yesNo("mail_enabled", "On", "Off")}</div>
    <div class="grid2"><div class="field"><label>Mail server (IMAP)</label><input data-k="mail_host" value="${esc(V("mail_host") || "")}" placeholder="imap.gmail.com"></div>
      <div class="field"><label>Port</label><input type="number" data-k="mail_port" data-num="1" value="${V("mail_port") || 993}"></div>
      <div class="field"><label>Email address / username</label><input data-k="mail_user" autocomplete="off" value="${esc(V("mail_user") || "")}"></div>
      <div class="field"><label>App password</label><input type="password" data-k="mail_password" autocomplete="off" placeholder="${pw ? "Saved. Leave blank to keep it" : "Paste it here"}"></div>
      <div class="field"><label>Mail folder to read</label><input data-k="mail_folder" value="${esc(V("mail_folder") || "INBOX")}"></div>
      <div class="field"><label>Which emails</label>${yesNo("mail_only_unread", "Unread only", "Everything from the last 30 days")}</div></div>
    <div class="field"><label>Only from these senders (optional, comma separated: addresses, domains, or a word in the address)</label><input data-k="mail_from" value="${esc((V("mail_from") || []).join(", "))}" placeholder="power-company.com, statements@bank.com, duke"><div class="muted small">Matched against the sender\'s address, not their name, and only when your mail provider has verified the sender, so a fake look-alike can\'t get attachments in.</div></div>
    <div class="grid2"><div class="field"><label>After importing an email</label><select data-k="mail_after">
        ${[["read", "Mark it as read"], ["move", "Move it to a folder"], ["none", "Leave it alone"]].map(([v, l]) => `<option value="${v}" ${V("mail_after") === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label>Folder to move it to</label><input data-k="mail_move_to" value="${esc(V("mail_move_to") || "OneNAS")}"></div>
      <div class="field"><label>Check every (minutes)</label><input type="number" min="2" data-k="mail_interval_min" data-num="1" value="${V("mail_interval_min") || 10}"></div></div>
    <div class="row wrap"><button data-act="testMail">Test connection</button><span id="mailMsg" class="small"></span></div>${isOwner() ? "" : "</div>"}`;
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  chipSet: el => guard(async () => {
    const on = !!el.dataset.on;
    if (on && !confirm("Try photo search on the graphics chip?\n\nOneNAS rebuilds its worker (a few minutes; background work pauses meanwhile), then measures the chip against the processor and only uses it if it's faster. You can turn it off again here.")) return;
    await api("/api/pictures/chip", { method: "POST", body: { on } });
    await chipDraw();
  }),
  smartOn: el => guard(async () => { await api(`/api/${el.dataset.w}/setup`, { method: "POST" }); await smartDraw(); }),
  smartOff: el => guard(async () => { await api("/api/settings", { method: "PUT", body: { [el.dataset.key ?? ""]: false } }); await smartDraw(); }),
  rotate: el => guard(async () => { if (!confirm("Make a new private link? The old one stops working, so anything using it needs the new one.")) return; await api("/api/connections/rotate", { method: "POST", body: { which: el.dataset.which } }); S.conn = await api<ConnectionsState>("/api/connections"); drawPart("connect", connectHTML); toast("New link made"); }),
  cloudAdd: () => guard(async () => { const name = $<HTMLInputElement>("#cdName").value.trim(), msg = $("#cdMsg");
    msg.innerHTML = '<span class="muted">Checking…</span>';
    try { await api("/api/cloud", { method: "POST", body: { name, type: $<HTMLInputElement>("#cdType").value, folder: $<HTMLInputElement>("#cdFolder").value, dest: $<HTMLInputElement>("#cdDest").value || "", token: $<HTMLInputElement>("#cdTok").value } }); }
    catch (e) { msg.innerHTML = ""; throw e; }
    // It's added now, so the page shows it, however the test goes or even if it can't be asked for
    const t = await api<TestResult>(`/api/cloud/${encodeURIComponent(name)}/test`, { method: "POST" }).catch(failed);
    const conn = await api<ConnectionsState>("/api/connections").catch(() => null);
    if (conn) S.conn = conn;
    if (msg.isConnected) {                       // the test can take a minute: another page may be open by now
      // the drive is on the list now: what was typed for it is done with, and its boxes are empty again when the part is drawn
      if (conn && $<HTMLInputElement>("#cdName").value.trim() === name) settle("#cdName, #cdType, #cdFolder, #cdDest, #cdTok");
      if (conn) drawPart("cloud", cloudHTML); else msg.textContent = "Added. Reload the page to see it.";
    }
    toast(t.ok ? `Added. ${t.message}. Starting the first copy.` : `Added, but the test failed: ${t.message}`, 5000);
    if (t.ok) await api("/api/cloud/sync", { method: "POST" }); }),
  cloudRemove: el => guard(async () => { if (!confirm(`Stop copying ${el.dataset.n}? Files already copied stay on the NAS.${S.conn?.cloud_running ? " A copy is running now: a file that's on its way goes to the Trash as far as it has come, and Activity, under Security, says which. Look there before you delete anything in the cloud." : ""}`)) return; await api(`/api/cloud/${encodeURIComponent(el.dataset.n ?? "")}`, { method: "DELETE" }); S.conn = await api<ConnectionsState>("/api/connections"); drawPart("cloud", cloudHTML); }),
  cloudSync: () => guard(async () => { await api("/api/cloud/sync", { method: "POST" }); toast("Copying in the background. New files show up as they arrive."); S.conn = await api<ConnectionsState>("/api/connections"); drawPart("cloud", cloudHTML); }),
} satisfies Actions;
