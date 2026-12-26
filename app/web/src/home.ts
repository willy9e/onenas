import { integrityHomeRow } from "./safety";
import { dueAct } from "./deadlines";
import type { Due, Integrity } from "./api-types";
import type { Actions, Analytics, Changes, DriveHealth, SearchResult, SuggestionGroups } from "./types";
import { addonHome } from "./addons";
import { holdHTML } from "./changes";
import { $maybe, api, errText, esc, fmtBytes, guard, icon, toast } from "./dom";
import { dueChip, thumbHTML } from "./items";
import { rvKeyLabel } from "./review";
import { addonRole, canAll, mayOpen, renderNav, sidebarData } from "./router";
import { S, onPage, view } from "./state";
import { HOME_LEADS, pref } from "./prefs";

/** A card on Home (add-ons use it for theirs) */
export const homeCard = (title: string, href: string, body: string, cls = "") => `<section class="hcard ${cls}"><a class="hhead" href="${href}"><h3>${title}</h3>${icon("arrow")}</a>${body}</section>`;

/** What's waiting for a yes, in the person's color across the top of Home */
function heroHTML(g: Pick<SuggestionGroups, "total" | "groups">) {
  const one = g.total === 1;
  return `<section class="hhero"><div class="hhero-t"><h3>${g.total.toLocaleString()} file${one ? " is" : "s are"} waiting for your yes</h3>
      <p>OneNAS worked out where ${one ? "it belongs" : "they belong"}. Nothing moves until you approve it.</p><a class="btn" href="#/review">Review ${one ? "it" : "them"}</a></div>
    <div class="hhero-l">${g.groups.slice(0, 4).map(x => `<a href="#/review" data-act="homeGroup" data-k="${esc(x.key)}"><span class="grow">${esc(rvKeyLabel(x.key))}</span><b>${x.n.toLocaleString()}</b></a>`).join("")}</div></section>`;
}

/** The kinds of file as the few people think in; anything else is Other */
const SPACE: [string, string[]][] = [["Photos", ["image"]], ["Videos", ["video"]], ["Music", ["audio"]], ["Papers", ["pdf", "document", "spreadsheet", "presentation", "email", "ebook"]]];

/** Space by kind of file, filled in once Home is showing: it can take a moment after files were added */
async function spaceBars() {
  if (!$maybe("#hspace")) return;
  const a = await api<Analytics>("/api/analytics").catch(() => null), el = $maybe("#hspace"); if (!el || !a) return;
  const size = (kinds: string[]) => a.index.kinds.filter(k => kinds.includes(k.kind ?? "")).reduce((t, k) => t + Number(k.bytes), 0);
  const rows = SPACE.map(([label, kinds]) => ({ label, bytes: size(kinds) })), all = a.index.kinds.reduce((t, k) => t + Number(k.bytes), 0);
  rows.push({ label: "Other", bytes: all - rows.reduce((t, x) => t + x.bytes, 0) });
  const max = Math.max(...rows.map(x => x.bytes)); if (max <= 0) return;
  el.innerHTML = `<div class="hbars5" role="img" aria-label="${esc(`Space by kind of file: ${rows.map(x => `${x.label} ${fmtBytes(x.bytes)}`).join(", ")}`)}">${rows.map(x => `<div title="${esc(`${x.label}: ${fmtBytes(x.bytes)}, ${(x.bytes / all * 100).toFixed(1)}% of your files`)}"><b>${fmtBytes(x.bytes).replace(/(\d{3})\.\d+/, "$1")}</b><i style="height:${x.bytes ? Math.max(3, x.bytes / max * 100).toFixed(1) : 0}%"></i><span>${x.label}</span></div>`).join("")}</div>`;
}

/** PDFs that need a password: opening one asks for it */
function lockedHTML(files: { id: number; name: string; path: string }[]) {
  const n = files.length;
  return n ? `<div class="card note"><div class="row"><span class="grow">${icon("lock")} <b>${n === 200 ? "200 or more" : n} PDF${n === 1 ? " needs" : "s need"} a password</b> <span class="muted small">Open one to type it, or skip ${n === 1 ? "it" : "them"} to leave ${n === 1 ? "it" : "them"} filed by name.</span></span><button class="sm" data-act="homeSkipLocked">Skip ${n === 1 ? "it" : "all"}</button></div>
    <div class="hlist">${files.slice(0, 5).map(f => `<a href="javascript:void 0" data-act="open" data-id="${f.id}" title="${esc(f.path)}"><span class="grow">${esc(f.name)}</span></a>`).join("")}</div>${n > 5 ? `<div class="muted small">and ${n - 5} more</div>` : ""}</div>` : "";
}

export async function viewHome() {
  const here = onPage("home"), hide = new Set(pref("home.hidden")), nRecent = pref("home.recent"), dueDays = pref("due.days");
  // A card is for an account that can open the page it leads to. Everyone got them all: "Storage & backups" and, for an account that only
  // looks, "Review" led straight back here, and what they're made of was asked for each time (the drives and the bit-rot check, to be refused).
  const mine = (c: string) => !HOME_LEADS[c] || mayOpen(HOME_LEADS[c]);
  // A card whose files didn't come says why. "All caught up", "Nothing in the next 60 days" and "Nothing indexed yet" stood there without a
  // connection, as if the NAS were empty.
  const lost: Record<string, string> = {}, or = <T>(card: string, none: T) => (e: unknown): T => { lost[card] = errText(e); return none; };
  const missing = (c: string) => `<div class="hempty">${icon("cloudoff")}<span>${esc(lost[c] ?? "")}</span></div>`;
  const [side, g, due, recent, addonCards, health] = await Promise.all([sidebarData(),
    mine("review") ? api<SuggestionGroups>("/api/suggestions/groups?by=to").catch(or<Pick<SuggestionGroups, "total" | "groups">>("review", { total: 0, groups: [] })) : Promise.resolve({ total: 0, groups: [] } as Pick<SuggestionGroups, "total" | "groups">),
    mine("due") ? api<Due[]>(`/api/deadlines?days=${dueDays}&past=0`).catch(or<Due[]>("due", [])) : Promise.resolve([] as Due[]),
    nRecent && !hide.has("recent") ? api<SearchResult>(`/api/search?sort=newest&limit=${nRecent}`).catch(or<Pick<SearchResult, "results">>("recent", { results: [] })) : Promise.resolve({ results: [] } as Pick<SearchResult, "results">),
    hide.has("addons") ? Promise.resolve("") : addonHome(pref("addons.home_hidden"), addonRole()), mine("storage") ? api<DriveHealth>("/api/drives").catch(or<DriveHealth | null>("storage", null)) : Promise.resolve(null)]);
  const [ig, lockedPdfs] = await Promise.all([mine("storage") ? api<Integrity>("/api/integrity").catch(() => null) : Promise.resolve(null),
    canAll("organize") ? api<{ files: { id: number; name: string; path: string }[] }>("/api/locked-pdfs").then(r => r.files).catch(() => []) : Promise.resolve([])]);
  const hold = S.cfg.move_waiting || S.cfg.hold ? (await api<Changes>("/api/changes?days=1&limit=1").catch(() => null))?.hold ?? null : null;
  if (!here()) return;
  if (mine("review") && !lost.review) S.pending = g.total;
  renderNav("home");
  const pct = side && side.disk ? side.disk.used / side.disk.total * 100 : 0;
  const drives = health && health.drives || [], badDrives = drives.filter(d => d.status !== "ok");
  const b = side && side.backup;
  const card = homeCard;
  const hidden = new Set(pref("due.hidden_sources")), dueShown = due.filter(r => !hidden.has(r.source));
  const cards: Record<string, string> = {};
  cards.review = card("Review", "#/review", g.total ? `<div class="hbig">${g.total.toLocaleString()}<span>filing suggestion${g.total === 1 ? "" : "s"} waiting</span></div>
        <div class="hlist">${g.groups.slice(0, 3).map(x => `<a href="#/review" data-act="homeGroup" data-k="${esc(x.key)}"><span class="grow">${esc(rvKeyLabel(x.key))}</span><span class="muted small">${x.n.toLocaleString()} · ${Math.round(x.avg_conf * 100)}% sure</span></a>`).join("")}</div>`
      : lost.review ? missing("review") : `<div class="hempty">${icon("review")}<span>All caught up. New files get a suggestion as the AI reads them.</span></div>`);
  cards.due = card("Coming up", "#/deadlines", dueShown.length ? `<div class="hlist">${dueShown.slice(0, 4).map(r => `<a href="javascript:void 0" ${dueAct(r)}><span class="hdate"><b>${new Date(r.expires + "T00:00:00").getDate()}</b>${new Date(r.expires + "T00:00:00").toLocaleDateString(undefined, { month: "short" })}</span><span class="grow">${esc(r.title || r.name)}</span>${dueChip(r.expires)}</a>`).join("")}</div>`
      : lost.due ? missing("due") : `<div class="hempty">${icon("cal")}<span>Nothing in the next ${dueDays} days.</span></div>`);
  cards.storage = card("Storage &amp; backups", "#/status", `<div class="hstore">${lost.storage && !side ? missing("storage") : ""}${S.cfg.me?.role === "owner" || !S.cfg.me ? `<div id="hspace"></div>` : ""}
        ${side && side.disk ? `<div><div class="row small"><b class="grow" style="font-weight:500">Storage</b><span class="muted">${fmtBytes(side.disk.used)} of ${fmtBytes(side.disk.total)}</span></div><span class="sfbar ${pct > 90 ? "full" : ""}"><i style="width:${pct.toFixed(1)}%"></i></span></div>` : ""}
        ${b ? `<div class="hrow">${icon(b.state === "off" || b.state === "failed" ? "cloudoff" : "cloud")}<span class="grow">${esc(b.label)}</span>${b.verified ? `<span class="chip ${b.verified.ok ? "" : "due over"}">${b.verified.ok ? "restore checked" : "restore check failed"}</span>` : ""}</div>` : ""}
        ${drives.length ? `<div class="hrow">${icon("drive")}<span class="grow">${badDrives.length ? `<b class="warnt">${badDrives.length} drive${badDrives.length === 1 ? "" : "s"} need${badDrives.length === 1 ? "s" : ""} attention</b>` : `${drives.length} drive${drives.length === 1 ? "" : "s"} healthy`}</span></div>`
          : health && health.note ? `<div class="hrow muted small">${icon("drive")}<span class="grow">${esc(health.note)}</span></div>` : ""}
        ${integrityHomeRow(ig)}
      </div>`, badDrives.length || ig?.issues.length ? "warn" : "");
  cards.addons = addonCards;
  cards.recent = `<section class="hrecent"><a class="hhead" href="#/search?sort=newest"><h3>Recently added</h3>${icon("arrow")}</a>
      ${(recent.results || []).length ? `<div class="hthumbs">${recent.results.map(it => `<a href="javascript:void 0" data-act="open" data-id="${it.id}" title="${esc(it.name)}"><span class="tn">${thumbHTML(it)}</span><span class="small">${esc(it.title || it.name)}</span></a>`).join("")}</div>`
        : lost.recent ? missing("recent") : `<div class="hempty">${icon("folder")}<span>Nothing indexed yet. OneNAS looks for new files every few minutes.</span></div>`}</section>`;
  const order = [...pref("home.cards").filter(c => c in cards), ...Object.keys(cards).filter(c => !pref("home.cards").includes(c))].filter(c => mine(c) && !hide.has(c) && !(c === "recent" && !nRecent));
  // Review leads the page while something waits, unless it was moved down (Options)
  const hero = order[0] === "review" && g.total > 0;
  const grid = order.filter(c => c !== "recent" && !(hero && c === "review")).map(c => cards[c]).join(""), wide = order.includes("recent") ? cards.recent : "";
  view().innerHTML = `<div class="home">
    ${holdHTML(hold)}
    ${lockedHTML(lockedPdfs)}
    ${hero ? heroHTML(g) : ""}<div class="hgrid">${grid}</div>${wide}
    <div class="hfoot">${pref("home.tip") && pref("ui.shortcuts") ? `<span class="muted small">Tip: press <kbd>${/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl"} K</kbd> to jump anywhere or run an action.</span>` : ""}<button class="sm ghost optbtn" data-act="pageOpts" data-route="home">${icon("gear")}Customize Home</button></div></div>`;
  (recent.results || []).forEach(r => S.byId.set(r.id, r)); due.forEach(r => { if (r.id) S.byId.set(r.id, { ...r, id: r.id }); });
  spaceBars();
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  homeSkipLocked: () => guard(async () => { const r = await api<{ skipped: number }>("/api/locked-pdfs/skip", { method: "POST" }); toast(`Skipped ${r.skipped}: they stay filed by name`); await viewHome(); }),
  homeGroup: el => { S.rv = { ...S.rv, by: "to", key: el.dataset.k ?? null, tab: "queue" }; },
} satisfies Actions;
