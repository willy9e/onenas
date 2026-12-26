// Interface options: how each account wants the menu and each page (app/onenas/prefs.py). They come
// with /api/config (S.cfg.ui), are changed with PUT /api/prefs, and are edited in Settings → Personalize, and each page's "⋯ Options" button.
import type { PrefKey, PrefValues } from "./prefs-types";
import { PREF_DEFAULTS, PREF_RANGES } from "./prefs-types";
import type { Actions } from "./types";
import { $, $$, $maybe, KIND_LABEL, api, esc, guard, icon, localDay, setUiFormat, toast } from "./dom";
import { S } from "./state";

export type { PrefKey, PrefValues };
interface PrefsReply { prefs: PrefValues; defaults: PrefValues; locked: Record<string, unknown>; name?: string }

/** One of this account's options */
export const pref = <K extends PrefKey>(k: K): PrefValues[K] => (S.cfg.ui?.[k] ?? PREF_DEFAULTS[k]) as PrefValues[K];

/** Whether the owner locked this option on this account */
export const isLocked = (k: string) => !!S.cfg.ui_locked && Object.prototype.hasOwnProperty.call(S.cfg.ui_locked, k) && !!S.cfg.ui_locked[k];

let rerender: (() => unknown) | null = null;
/** What to redraw after an option changes (the page that's showing) */
export const onPrefsChange = (fn: (() => unknown) | null) => { rerender = fn; };

/** Change options (this account's, or another account's when the owner is editing it). What's saved a moment after it was
 *  changed says whose it is (`t`, null for one's own): its form may have been left by then. */
export async function setPrefs(patch: Partial<PrefValues>, t: typeof S.prefTarget = S.prefTarget) {
  if (t) {
    const r = await api<PrefsReply>(`/api/accounts/${t.id}/prefs`, { method: "PUT", body: { prefs: patch } });
    t.prefs = r.prefs; t.locked = r.locked;
    return;
  }
  const r = await api<PrefsReply>("/api/prefs", { method: "PUT", body: patch });
  S.cfg.ui = r.prefs; S.cfg.ui_locked = r.locked;
  applyUi();
  const { renderNav, renderSaved, renderSideFoot, parseHash } = await import("./router");
  renderNav(parseHash().route); renderSaved(); renderSideFoot();
}

/** Saves that start from what the NAS has: each reads that just before it changes it, and is through before the next begins. Two quick
 *  changes would otherwise both start from the same, and the second take the first one back. */
let saves: Promise<unknown> = Promise.resolve();
export const inTurn = <T>(save: () => Promise<T>): Promise<T> => { const p = saves.then(save); saves = p.catch(() => {}); return p; };

/** The values the form being edited shows: this account's, or the account the owner is editing */
const cur = <K extends PrefKey>(k: K): PrefValues[K] => (S.prefTarget ? (S.prefTarget.prefs[k] ?? PREF_DEFAULTS[k]) : pref(k)) as PrefValues[K];

// ---------------------------------------------------------------- everywhere: density, text, dates, motion…
let confirmWrapped = false;
const native = window.confirm.bind(window);          // as the browser has it, before applyUi puts its own in the way
/** A question with an option of its own ("Approving many at once: Ask first"). The one below asks only before something is deleted
    as it comes, and would answer it yes without showing it. This one is shown unless OneNAS is to ask nothing at all. */
export const askAnyway = (msg: string) => pref("ui.confirm") === "never" || native(msg);
export function applyUi() {
  const d = document.documentElement;
  d.dataset.density = pref("ui.density"); d.dataset.text = pref("ui.text");
  d.dataset.motion = pref("ui.motion") ? "reduce" : "";
  d.classList.toggle("navcompact", pref("menu.compact"));
  setUiFormat({ date: pref("ui.date"), clock: pref("ui.clock"), currency: pref("ui.currency"), toast: pref("ui.toast"), week: pref("ui.week") });
  if (!confirmWrapped) {
    confirmWrapped = true;
    // "Ask before" setting: always, only before deleting, or never. Which questions those are goes by their words: one that says
    // what OneNAS would delete or forget needs one of these in it, or it's answered yes without anybody seeing it.
    window.confirm = (msg?: string) => {
      const how = pref("ui.confirm");
      if (how === "never") return true;
      if (how === "deletes" && !/delet|remov|empty|trash|permanent|forg[eo]t|erase/i.test(msg ?? "")) return true;
      return native(msg);
    };
  }
}

// ---------------------------------------------------------------- the fields of each section
export type Opt = [value: string, label: string];
/** One option as a form field. ownerHelp: what only the owner can do about it, said after help */
export interface Field { k: PrefKey; label: string; help?: string; ownerHelp?: string; opts?: Opt[]; list?: "lines" | "check"; choices?: () => Opt[]; unit?: string; owner?: boolean }
const yes = (on: string, off: string): Opt[] => [["true", on], ["false", off]];

const KIND_OPTS = (): Opt[] => Object.entries(KIND_LABEL).filter(([k]) => k !== "other");
const DUE_SOURCES: Opt[] = [["document", "Documents"], ["inventory", "Warranties"], ["upkeep", "Upkeep"], ["lease", "Leases"], ["vehicle", "Vehicles"],
  ["family", "Family & pets"], ["travel", "Trips"], ["subscription", "Subscriptions"], ["business", "Invoices"], ["bank", "Bank"]];
export const DUE_LEADS: Opt[] = [["passport", "Passports"], ["license", "IDs and licenses"], ["vehicle", "Vehicle registration"], ["insurance", "Insurance"],
  ["warranty", "Warranties"], ["lease", "Leases"], ["membership", "Memberships"], ["card", "Cards"], ["vaccine", "Vaccines"], ["upkeep", "Upkeep"], ["trip", "Trips"]];
export const HOME_CARDS: Opt[] = [["review", "Review"], ["due", "Coming up"], ["storage", "Storage & backups"], ["addons", "Add-on cards"], ["recent", "Recently added"]];
/** The page each of Home's cards leads to, where that isn't a page everybody has. An account that can't open it gets no such card (home.ts),
 *  and no box to hide it with. */
export const HOME_LEADS: Record<string, string> = { review: "review", due: "deadlines", storage: "status" };
/** Whether the account a form is about can open a page: its own, or the one the owner is setting up. menu-settings.ts says, which knows the
 *  kinds of account and their pages. This module can't ask them itself: every page is loaded after it. */
let formOpens: (page: string) => boolean = () => true;
export const setFormOpens = (fn: typeof formOpens) => { formOpens = fn; };
export const STATUS_CARDS: Opt[] = [["stats", "Numbers at the top"], ["connections", "Connections"], ["inbox", "Inbox"], ["integrity", "Bit-rot check"], ["pools", "Storage pools"],
  ["drives", "Drives"], ["backups", "Backups"], ["details", "Key details"], ["kinds", "Storage by type"], ["categories", "Categories"], ["errors", "Recent errors"]];
export const ANALYTICS_PARTS: Opt[] = [["forecast", "When it will be full"], ["hero", "Space used"], ["tiles", "Numbers"], ["backups", "Backups"], ["cleanup", "Where to free space"], ["types", "By file type"],
  ["folders", "Biggest folders"], ["exts", "By extension"], ["age", "By age"], ["history", "Over time"], ["cameras", "Cameras"], ["largest", "Largest files"]];

export const SECTIONS: [id: string, label: string, fields: Field[]][] = [
  ["home", "Home", [
    { k: "home.greeting", label: "Greeting", opts: yes("Show “Good morning” and the date", "Hide it") },
    { k: "home.hidden", label: "Cards to hide", list: "check", choices: () => HOME_CARDS.filter(([c]) => !HOME_LEADS[c] || formOpens(HOME_LEADS[c])) },
    { k: "home.recent", label: "Recently added: how many", unit: "files (0 hides them)" },
    { k: "home.tip", label: "The keyboard tip at the bottom", opts: yes("Show it", "Hide it") },
    { k: "addons.home_hidden", label: "Add-ons' cards to hide", list: "check", choices: () => (S.cfg.addons ?? []).map(x => [x.id, x.name] as Opt) },
  ]],
  ["search", "Search", [
    { k: "search.sort", label: "Sort results by", opts: [["relevance", "Best match"], ["newest", "Newest"], ["oldest", "Oldest"], ["largest", "Largest"], ["name", "Name"]] },
    { k: "search.layout", label: "Show results as", opts: [["list", "A list"], ["grid", "A grid"]] },
    { k: "search.limit", label: "Results per page" },
    { k: "search.snippets", label: "Text matches under each result", opts: yes("Show them", "Hide them") },
    { k: "search.mode", label: "Search for", opts: [["smart", "Meaning too (smart, with the AI)"], ["exact", "The exact words only"]] },
    { k: "search.suggest", label: "Suggestions while you type", opts: yes("Show the best matches as you type", "Off") },
    { k: "search.suggest_count", label: "Suggestions: at most", unit: "files" },
    { k: "search.history", label: "Recent searches", opts: yes("Remember them (on this browser)", "Don't keep them") },
    { k: "search.exclude_kinds", label: "Never show these kinds (unless you filter for them)", list: "check", choices: KIND_OPTS },
    { k: "search.exclude_categories", label: "Never show these categories", list: "check", choices: () => (S.cfg.categories ?? []).map(c => [c, c] as Opt) },
  ]],
  ["ask", "Ask", [
    { k: "ask.scope", label: "Ask about (folder; empty for everything)", help: "Like Taxes or Properties/Main St" },
    { k: "ask.sources", label: "Sources under each answer", opts: [["open", "Shown"], ["folded", "Folded away"]] },
    { k: "ask.length", label: "Answers", opts: [["short", "Short"], ["detailed", "Detailed"]] },
    { k: "ask.keep", label: "The conversation", opts: yes("Keep it when you leave the page", "Start fresh each time") },
    { k: "ask.changes", label: "Changing files by asking (“move all 2024 bills to Taxes”)", opts: [["preview", "On, always shown first"], ["off", "Off: Ask only answers"]] },
  ]],
  ["browse", "Browse", [
    { k: "browse.start", label: "Start in this folder (empty for the top)" },
    { k: "browse.layout", label: "Show files as", opts: [["list", "A list"], ["grid", "A grid"]] },
    { k: "browse.sort", label: "Sort by", opts: [["name", "Name"], ["newest", "Newest"], ["oldest", "Oldest"], ["largest", "Largest"]] },
    { k: "browse.sizes", label: "Folder sizes and file counts", opts: yes("Show them", "Hide them (tidier)") },
    { k: "browse.hidden", label: "Hidden folders (starting with a dot)", opts: yes("Show them", "Hide them") },
    { k: "browse.click", label: "Clicking a file", opts: [["preview", "Opens its preview"], ["download", "Downloads it"]] },
    { k: "browse.drives", label: "Other drives", opts: [["mixed", "With the other folders"], ["group", "In their own row at the top"]] },
  ]],
  ["scan", "Scan", [
    { k: "scan.folder", label: "Save scans in (empty for the inbox)" },
    { k: "scan.name", label: "Name scans", help: "Leave empty to type a name each time. {date} becomes today's date, like “{date} Scan”." },
    { k: "scan.color", label: "Look", opts: [["bw", "Clean black and white"], ["gray", "Grayscale"], ["color", "Color, as photographed"]] },
    { k: "scan.enhance", label: "Find the page's edges and flatten it", opts: yes("Yes", "No, keep the whole photo") },
    { k: "scan.multipage", label: "After a page", opts: yes("Offer to add another page", "Save it right away") },
    { k: "scan.review", label: "Filing", opts: yes("Suggest where it goes, in Review", "Leave it in the scans folder") },
  ]],
  ["photos", "Photos & videos", [
    { k: "photos.sensitive", label: "Photos with nudity or sexual content", opts: [["show", "Show them"], ["blur", "Blur them until tapped"], ["hide", "Hide them everywhere"]],
      help: "Found by the AI (it can miss some or flag others); any photo can be marked by hand from its details.",
      ownerHelp: "Turn the checking off in Settings → AI." },
    { k: "photos.source", label: "Show photos from", opts: [["both", "Immich, or the NAS's folders without it"], ["immich", "Immich"], ["nas", "The NAS's own folders"]] },
    { k: "photos.group", label: "Group by", opts: [["day", "Day"], ["month", "Month"], ["year", "Year"]] },
    { k: "photos.tile", label: "Tile size", unit: "pixels" },
    { k: "photos.screenshots", label: "Screenshots", opts: yes("Show them", "Hide them") },
    { k: "photos.live", label: "Live Photos", opts: yes("Play their motion when you hover or press", "Show them as stills") },
    { k: "photos.autoplay", label: "Videos", opts: yes("Play a preview when you hover", "Don't") },
    { k: "photos.exclude", label: "Folders to leave out of Photos (one per line)", list: "lines" },
  ]],
  ["map", "Map", [
    { k: "map.layer", label: "Map style", opts: [["street", "Streets"], ["satellite", "Satellite"], ["dark", "Dark"]] },
    { k: "map.cluster", label: "Nearby pins", opts: yes("Group them", "Show each one") },
    { k: "map.show", label: "Show", opts: [["all", "Everything with a place"], ["media", "Photos and videos"], ["files", "Other files"]] },
  ]],
  ["music", "Music", [
    { k: "music.tab", label: "Open on", opts: [["albums", "Albums"], ["artists", "Artists"], ["tracks", "Songs"], ["playlists", "Playlists"], ["recent", "Recently played"]] },
    { k: "music.recordings", label: "Recordings and voice memos", opts: yes("Count them as music", "Keep them out") },
    { k: "music.resume", label: "When you come back", opts: yes("Pick up where you stopped", "Start fresh") },
  ]],
  ["library", "Movies & books", [
    { k: "library.tab", label: "Open on", opts: [["home", "What you're in the middle of, and what's new"], ["movies", "Movies"], ["shows", "TV shows"], ["books", "Books"], ["audiobooks", "Audiobooks"]] },
    { k: "library.sort", label: "Sort by", opts: [["title", "Title"], ["added", "Newest here"], ["year", "Year"]] },
    { k: "library.next", label: "When an episode ends", opts: yes("Play the next one", "Stop") },
    { k: "library.subs", label: "Subtitles", opts: yes("On, when a video has them", "Off until I pick some") },
  ]],
  ["due", "Coming up", [
    { k: "due.days", label: "Show the next", unit: "days" },
    { k: "due.view", label: "Show as", opts: [["list", "A list"], ["calendar", "A calendar"]] },
    { k: "due.hidden_sources", label: "Leave out", list: "check", choices: () => DUE_SOURCES },
  ]],
  ["review", "Review", [
    { k: "review.group", label: "Group suggestions by", opts: [["to", "Where they'd go"], ["from", "Where they are now"], ["category", "Category"]] },
    { k: "review.batch", label: "Show at a time" },
    { k: "review.reasons", label: "The AI's reasons", opts: yes("Show them", "Hide them") },
    { k: "review.confirm", label: "Approving many at once", opts: yes("Ask first", "Just do it") },
  ]],
  ["dupes", "Duplicates & similar photos", [
    { k: "dupes.keep", label: "Keep, by default", opts: [["organized", "The copy in a tidy folder"], ["oldest", "The oldest"], ["newest", "The newest"]] },
    { k: "dupes.strict", label: "Similar photos", opts: [["loose", "Loose: more groups"], ["normal", "Normal"], ["strict", "Strict: only near-identical"]] },
    { k: "dupes.exclude", label: "Folders that never count (backups…)", list: "lines" },
  ]],
  ["history", "History & Trash", [
    { k: "history.days", label: "History goes back", unit: "days" },
    { k: "trash.confirm", label: "Emptying the Trash", opts: yes("Ask first", "Just do it") },
  ]],
  ["analytics", "Analytics", [{ k: "analytics.hidden", label: "Parts to hide", list: "check", choices: () => ANALYTICS_PARTS }]],
  ["status", "Status", [
    { k: "status.hidden", label: "Cards to hide", list: "check", choices: () => STATUS_CARDS },
    { k: "status.refresh", label: "Refresh by itself every", unit: "seconds (0: never)" },
  ]],
  ["me", "Your details and addresses", [
    { k: "me.name", label: "Full name", help: "Kept on the NAS for this account. “Use my details” puts them in the matching boxes of a PDF form." },
    { k: "me.email", label: "Email" }, { k: "me.phone", label: "Phone" }, { k: "me.street", label: "Street address" },
    { k: "me.city", label: "City" }, { k: "me.state", label: "State (2 letters works best)" }, { k: "me.zip", label: "ZIP code" },
    { k: "me.addresses", label: "Other addresses of yours (one per line)", list: "lines", help: "A shop, a warehouse, an old home: “12 Main St, Reno, NV 89501”. Packages from any of your addresses count as sent, and to them as received." },
  ]],
  ["apps", "Apps", [
    { k: "apps.hide_stopped", label: "Stopped apps", opts: yes("Hide them", "Show them") },
    { k: "apps.hide_onenas", label: "OneNAS's own containers", opts: yes("Hide them", "Show them") },
    { k: "apps.group", label: "Group by", opts: yes("Their compose project", "Don't group") },
    { k: "apps.pins", label: "Pinned to the top (one name per line)", list: "lines" },
    { k: "apps.alerts", label: "A newer image is published", opts: yes("Send an alert", "Just show it here"), owner: true },
  ]],
  ["ui", "Everywhere", [
    { k: "ui.density", label: "Spacing", opts: [["comfortable", "Comfortable"], ["compact", "Compact"]] },
    { k: "ui.text", label: "Text size", opts: [["small", "Small"], ["normal", "Normal"], ["large", "Large"]] },
    { k: "ui.date", label: "Dates", opts: [["auto", "This browser's way"], ["iso", "2026-12-21"], ["us", "12/21/2026"], ["eu", "21/12/2026"]] },
    { k: "ui.clock", label: "Times", opts: [["auto", "This browser's way"], ["12", "3:15 PM"], ["24", "15:15"]] },
    { k: "ui.week", label: "Weeks start on", opts: [["sun", "Sunday"], ["mon", "Monday"]] },
    { k: "ui.currency", label: "Currency (3 letters)", help: "USD, EUR, GBP, CAD…" },
    { k: "ui.confirm", label: "Ask “are you sure?”", opts: [["always", "Always"], ["deletes", "Only before deleting or emptying"], ["never", "Never"]] },
    { k: "ui.motion", label: "Animations", opts: yes("Reduce them", "Normal") },
    { k: "ui.toast", label: "Messages stay for", unit: "milliseconds" },
    { k: "ui.tips", label: "First-time tips", opts: yes("One line, the first time a page is opened", "Off") },
    { k: "ui.shortcuts", label: "Keyboard shortcuts (⌘K / Ctrl K, / to search…)", opts: yes("On", "Off") },
  ]],
];

/** Which section a page's options are in */
export const PAGE_SECTION: Record<string, string> = { home: "home", search: "search", ask: "ask", browse: "browse", scan: "scan", photos: "photos", videos: "photos",
  map: "map", music: "music", library: "library", deadlines: "due", review: "review", rules: "review", dupes: "dupes", similar: "dupes", cleanup: "dupes", history: "history", trash: "history",
  analytics: "analytics", status: "status", apps: "apps", form: "me", pdf: "me" };

export function fieldHTML(f: Field) {
  const v = cur(f.k), id = `pf-${f.k.replace(/\./g, "-")}`, rng = PREF_RANGES[f.k];
  const lock = !S.prefTarget && isLocked(f.k);
  const dis = lock ? "disabled" : "";
  let input: string;
  if (f.list === "check") {
    const on = new Set(v as string[]);
    const ch = (f.choices ?? (() => []))();
    input = ch.length ? `<div class="chips">${ch.map(([val, lbl]) => `<label class="chip check"><input type="checkbox" data-pref="${f.k}" data-listv="${esc(val)}" ${on.has(val) ? "checked" : ""} ${dis}> ${esc(lbl)}</label>`).join("")}</div>`
      : `<span class="small muted">Nothing to choose from yet.</span>`;
  } else if (f.list === "lines") {
    input = `<textarea id="${id}" data-pref="${f.k}" data-list="lines" rows="3" ${dis}>${esc((v as string[]).join("\n"))}</textarea>`;
  } else if (f.opts) {
    input = `<select id="${id}" data-pref="${f.k}" ${dis}>${f.opts.map(([val, lbl]) => `<option value="${val}" ${String(v) === val ? "selected" : ""}>${esc(lbl)}</option>`).join("")}</select>`;
  } else if (rng) {
    input = `<div class="row"><input id="${id}" type="number" data-pref="${f.k}" data-num="1" min="${rng[0]}" max="${rng[1]}" value="${esc(v)}" style="max-width:130px" ${dis}>${f.unit ? `<span class="small muted">${esc(f.unit)}</span>` : ""}</div>`;
  } else {
    input = `<input id="${id}" data-pref="${f.k}" value="${esc(v)}" ${dis}>`;
  }
  const help = [f.help, !S.cfg.me || S.cfg.me.owner ? f.ownerHelp : ""].filter(Boolean).join(" ");
  return `<div class="field"><label for="${id}">${esc(f.label)}${lock ? ' <span class="chip lock">set by the owner</span>' : ""}</label>${input}${help ? `<div class="small muted" style="margin-top:4px">${esc(help)}</div>` : ""}</div>`;
}

/** The options a section's box shows to whoever is looking (a few are the owner's alone). "Back to the defaults" resets these, no others. */
function sectionFields(id: string): Field[] {
  const owner = !S.cfg.me || S.cfg.me.owner;
  return (SECTIONS.find(x => x[0] === id)?.[2] ?? []).filter(f => !f.owner || (owner && !S.prefTarget));
}

/** A section's options as form fields (they save as soon as they change) */
export function sectionHTML(id: string) {
  if (!SECTIONS.some(x => x[0] === id)) return "";
  return `<div class="prefsec" data-sec="${id}">${sectionFields(id).map(fieldHTML).join("")}
    <div class="row"><button class="sm ghost" data-act="prefReset" data-sec="${id}">Back to the defaults</button></div></div>`;
}

/** Settings → Personalize → Pages: every page's options */
export function pagesHTML() {
  return SECTIONS.filter(s => s[0] !== "ui").map(([id, label]) => `<details class="prefgroup" ${id === "photos" ? "open" : ""}><summary><b>${esc(label)}</b></summary>${sectionHTML(id)}</details>`).join("");
}

// ---------------------------------------------------------------- saving as soon as a field changes
function valueOf(el: HTMLInputElement): unknown {
  const k = el.dataset.pref as PrefKey;
  if (el.dataset.listv !== undefined) {
    return $$<HTMLInputElement>(`input[data-pref="${k}"][data-listv]`, el.closest(".prefsec") ?? document).filter(c => c.checked).map(c => c.dataset.listv ?? "");
  }
  if (el.dataset.list === "lines") return el.value.split("\n").map(x => x.trim()).filter(Boolean);
  if (el.type === "checkbox") return el.checked;        // a tick box on its own is a yes or a no (its value is always "on")
  if (el.dataset.num) return Number(el.value);
  if (el.value === "true" || el.value === "false") return el.value === "true";
  return el.value;
}

/** A choice that couldn't be saved goes back to what holds, as the owner's locks do (menu-settings.ts): a page that goes on showing
 *  "Hide them everywhere" is taken at its word. What was typed stays, to be put right, and so does another choice made since: that one is saved next. */
function putBack(box: HTMLInputElement, refused: unknown, t: typeof S.prefTarget) {
  if (JSON.stringify(valueOf(box)) !== JSON.stringify(refused)) return;
  const k = box.dataset.pref as PrefKey, v = t ? t.prefs[k] ?? PREF_DEFAULTS[k] : pref(k);
  if (box.dataset.listv !== undefined) $$<HTMLInputElement>(`input[data-pref="${k}"][data-listv]`, box.closest(".prefsec") ?? document).forEach(c => { c.checked = (v as string[]).includes(c.dataset.listv ?? ""); });
  else if (box.type === "checkbox") box.checked = v === true;
  else if (box.tagName === "SELECT") box.value = String(v);
}

/** The lists of ticks as they are now, in their boxes. A save takes along what was ticked meanwhile in another tab or on the phone, so the boxes
 *  have to show that too. And a tick that couldn't be saved is still in its box when the next one was made before that was known (putBack). */
const showTicks = (t: typeof S.prefTarget) => $$<HTMLInputElement>("input[data-pref][data-listv]").forEach(c => {
  const k = c.dataset.pref as PrefKey;
  c.checked = ((t ? t.prefs[k] ?? PREF_DEFAULTS[k] : pref(k)) as string[]).includes(c.dataset.listv ?? "");
});

let pend: ReturnType<typeof setTimeout> | undefined;
const changed = new Map<PrefKey, HTMLInputElement>();        // the boxes the next save takes
const ticked = new Map<HTMLInputElement, boolean>();         // and, of a list of ticks, each box that was ticked or unticked, with what it was set to
let turns = 0;                                               // the saves so far: the last of them, when it's through, shows the lists as they are then

/** What is sent for the lists of ticks among the options to save: each as the NAS has it now, with only the boxes that were ticked or
 *  unticked changed in it. What the boxes show is the list from when the page was drawn: sent whole, it took back a tick made since in
 *  another tab or on the phone, as the menu's lists did (changeList in menu-settings.ts). */
async function withTicks(patch: Record<string, unknown>, ticks: [HTMLInputElement, boolean][], t: typeof S.prefTarget) {
  if (!ticks.length) return patch;
  const now = (await api<PrefsReply>(t ? `/api/accounts/${t.id}/prefs` : "/api/prefs")).prefs, out: Record<string, unknown> = { ...patch };
  for (const [box] of ticks) { const k = box.dataset.pref as PrefKey; out[k] = now[k]; }
  for (const [box, on] of ticks) {
    const k = box.dataset.pref as PrefKey, v = box.dataset.listv ?? "";
    const rest = (out[k] as string[]).filter(x => x !== v);
    out[k] = on ? [...rest, v] : rest;
  }
  return out;
}

document.addEventListener("change", e => {
  const el = e.target as HTMLInputElement;
  if (!el.dataset?.pref) return;
  // Whose option it is now. The click that finishes a number being typed may be on the menu, and the page is left before this is saved.
  const whose = S.prefTarget ?? null;
  // Or it ticks the next box: then two change within a moment, and both are saved.
  changed.set(el.dataset.pref as PrefKey, el);
  if (el.dataset.listv !== undefined) ticked.set(el, el.checked);
  clearTimeout(pend);
  pend = setTimeout(() => guard(async () => {
    const ticks = [...ticked].filter(([box]) => changed.has(box.dataset.pref as PrefKey));
    ticked.clear();
    if (!changed.size) return;                                // put back to the defaults meanwhile (prefReset)
    const boxes = [...changed.values()], patch = Object.fromEntries([...changed].map(([k, box]) => [k, valueOf(box)]));
    changed.clear();
    const turn = ++turns;
    // In line with the menu's own changes: each answer brings all the options, and one that's late would show them as they were before the next change
    await inTurn(async () => {
      try { await setPrefs(await withTicks(patch, ticks, whose) as Partial<PrefValues>, whose); }
      catch (e) { boxes.forEach(b => putBack(b, patch[b.dataset.pref ?? ""], whose)); throw e; }
      // Not while another tick is on its way, which would go out of its box until it's saved, nor in somebody else's form that's open by now
      finally { if (turn === turns && !ticked.size && (S.prefTarget ?? null) === whose) showTicks(whose); }
    });
    toast("Saved", 1200);
    if (!whose && rerender && $maybe(".optpop")) rerender();
  }), 150);
});

// ---------------------------------------------------------------- "⋯ Options" on each page
/** The button a page puts in its toolbar */
export const optsButton = (route: string) => PAGE_SECTION[route] ? `<button class="sm ghost optbtn" data-act="pageOpts" data-route="${route}" title="Options for this page" aria-label="Options for this page">${icon("gear")}<span class="hide-sm">Options</span></button>` : "";

export const actions: Actions = {
  pageOpts: el => {
    const old = $maybe(".optpop"); if (old) { old.remove(); return; }
    const sec = PAGE_SECTION[el.dataset.route ?? ""]; if (!sec) return;
    S.prefTarget = null;
    const pop = document.createElement("div");
    pop.className = "optpop card";
    const label = SECTIONS.find(s => s[0] === sec)?.[1] ?? "";
    pop.innerHTML = `<div class="row"><b class="grow">${esc(label)} options</b><button class="x" data-act="pageOptsClose" aria-label="Close">${icon("x")}</button></div>${sectionHTML(sec)}
      <div class="small muted" style="margin-top:8px">${!S.cfg.me || S.cfg.me.owner ? `Every page's options are also in <a href="#/settings/pages" data-act="pageOptsClose">Settings → Personalize → Pages</a>.`
        : `Your menu and the options for everywhere are in <a href="#/me" data-act="pageOptsClose">Your account</a>.`}</div>`;
    document.body.appendChild(pop);
    const r = el.getBoundingClientRect();
    // Under the button, or over it when that's far down the page (Home's is at its foot), and never past an edge of the window
    const over = r.top > innerHeight / 2 && r.bottom + pop.offsetHeight > innerHeight;
    pop.style.top = `${window.scrollY + (over ? Math.max(8, r.top - pop.offsetHeight - 6) : Math.min(r.bottom + 6, innerHeight - 80))}px`;
    pop.style.right = `${Math.max(8, Math.min(innerWidth - r.right, innerWidth - pop.offsetWidth - 8))}px`;
  },
  pageOptsClose: () => { $maybe(".optpop")?.remove(); },
  prefReset: el => guard(async () => {
    if (!confirm("Put this section's options back to the defaults?")) return;
    const sec = el.dataset.sec ?? "", t = S.prefTarget ?? null;       // whose they are, now: this waits for what's still being saved
    // Exactly the options this box shows, each saved at its usual value. Going by the start of their names took
    // options set elsewhere with it (Coming up's reminder times) and missed ones named otherwise (Emptying the Trash).
    // What the owner fixed for this account is left out: the NAS would refuse the lot.
    const fields = sectionFields(sec).filter(f => S.prefTarget || !isLocked(f.k));
    fields.forEach(f => changed.delete(f.k));                 // a number typed right before this was pressed isn't saved after it
    const patch = Object.fromEntries(fields.map(f => [f.k, PREF_DEFAULTS[f.k]]));
    if (fields.length) await inTurn(async () => { await setPrefs(patch as Partial<PrefValues>, t); });
    toast("Back to the defaults");
    const box = el.closest(".prefsec"); if (box) box.outerHTML = sectionHTML(sec);
    if (rerender && $maybe(".optpop")) rerender();
  }),
};

// close the options box on a click elsewhere
document.addEventListener("click", e => {
  const pop = $maybe(".optpop"), t = e.target as HTMLElement;
  if (pop && !pop.contains(t) && !t.closest("[data-act=pageOpts]")) pop.remove();
});

/** For pages: whether a part is hidden by its options */
export const hiddenPart = (k: "status.hidden" | "analytics.hidden" | "home.hidden", part: string) => pref(k).includes(part);

/** Prefill helper for the scan name. {date} is today's date where the person is, not the day it is in London. */
export const scanName = () => { const p = pref("scan.name"); return p ? p.replace("{date}", localDay()) : ""; };

export const prefsReady = () => !!$("#view");
