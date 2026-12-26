import { hasAddon } from "./addons";
import type { ActEl, Actions, BulkResult, DupeGroup, Duplicates, FolderPairs, FoundFilms, QueueRow, ReviewView, Rule, SuggestionGroup, SuggestionGroups, HistoryRow } from "./types";
import { $, $$, $maybe, api, debounce, errText, esc, fmtBytes, fmtDate, fmtDateTime, guard, icon, need, tgtEl, toast, typeName } from "./dom";
import { thumbHTML } from "./items";
import { mayOpen, parseHash, renderNav, runsIt } from "./router";
import { ensureFolderList } from "./search";
import { askAnyway, inTurn, pref } from "./prefs";
import { S, onPage, view } from "./state";

export const RV_BY: Record<string, string> = { to: "Where they'd go", from: "Where they are now", category: "Category" };

export const rvKeyLabel = (k: string | null) => k === "" ? (S.rv.by === "category" ? "(no category)" : "(top folder)") : k;

// Review has two tabs: what's waiting, and what was decided (with Undo)
export const rvTabs = (tab: string, n: number | null) => `<div class="tabs rvtabs"><a href="javascript:void 0" data-act="rvTab" data-v="queue" class="${tab === "queue" ? "on" : ""}">Waiting${n != null ? ` <span class="badge">${n.toLocaleString()}</span>` : ""}</a><a href="javascript:void 0" data-act="rvTab" data-v="history" class="${tab === "history" ? "on" : ""}">History</a></div>`;

export const RV_STATUS: Record<string, string> = { approved: "Approved", rejected: "Rejected", failed: "Failed" };

/** Goes up each time one of Review's lists is asked for anew: by a filter, a tab, a group, or once files were decided. The
 *  page stays open through all of these, so onPage can't tell an answer that's still on its way from before. The NAS may
 *  take longer over that one: drawn when it came, it stood under the filters pressed since, the first press's files with
 *  buttons that take them. Only the newest answer is drawn */
let rvAsked = 0;
/** The one of them that's on History's page: what "Show more" there adds to */
let rvShown = 0;

/** What was decided, the newest 100 first. "Show more" sets `offset` to how many are on the page: the 100 after them are added.
 *  That goes for one time: opened again, or with another filter, the list starts with the newest */
export async function viewReviewHistory() {
  const here = onPage("review"), h = S.rvh ??= { status: "", q: "", rows: [], offset: 0 }, from = h.offset, n = from ? rvAsked : ++rvAsked;
  h.offset = 0;
  const d = await api<{ rows: HistoryRow[]; counts: Record<string, number>; total: number }>(`/api/suggestions/history?status=${h.status}&q=${encodeURIComponent(h.q || "")}&limit=100&offset=${from}`);
  if (!here()) return;
  if (n !== rvAsked) return;              // asked for anew meanwhile: that answer is the one to show
  if (from && h.rows.length !== from) return;          // pressed twice: they're there already
  rvShown = n;
  const sel = from && h.sel ? h.sel : (h.sel = new Set<number>());
  h.rows = from ? h.rows.concat(d.rows) : d.rows;
  h.total = d.total;
  const c = d.counts, all = Object.values(c).reduce((t, n) => t + n, 0);
  const undoable = h.rows.filter(r => r.can_undo), filtered = h.status || h.q;
  view().innerHTML = `<h2>Review</h2>${rvTabs("history", S.pending)}
    <div class="toolbar"><label class="small">Show <select data-act="rvhStatus">${[["", `All (${all.toLocaleString()})`], ["approved", `Approved (${(c.approved || 0).toLocaleString()})`], ["rejected", `Rejected (${(c.rejected || 0).toLocaleString()})`], ["failed", `Failed (${(c.failed || 0).toLocaleString()})`]].map(([v, l]) => `<option value="${v}" ${v === h.status ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <input type="search" class="rvhq" data-act="rvhQ" placeholder="Filter by folder or name" value="${esc(h.q || "")}" maxlength="300" aria-label="Filter History by folder or name">
      <span class="muted small">Undo an approval to move the file back; undo a rejection to see the suggestion again.</span></div>
    ${undoable.length ? `<div class="rvbulk"><label class="small"><input type="checkbox" data-act="rvhAll" ${sel.size && undoable.every(r => sel.has(r.id)) ? "checked" : ""}> Select all shown</label>
      <button class="sm" data-act="rvhUndoSel" ${sel.size ? "" : "disabled"}>Undo selected${sel.size ? ` (${sel.size.toLocaleString()})` : ""}</button>
      <button class="sm" data-act="rvhUndoAll">Undo ${d.total > RVH_MOST ? "" : "all "}${rvhSome(d.total)}${filtered ? " matching" : ""}</button></div>` : ""}
    <div class="list">${h.rows.length ? h.rows.map(s => `
      <div class="it" data-hid="${s.id}">
        ${s.can_undo ? `<input type="checkbox" class="rvck" data-act="rvhPick" data-id="${s.id}" aria-label="Select" ${sel.has(s.id) ? "checked" : ""}>` : `<span class="rvck"></span>`}
        <div class="tn" data-act="open" data-id="${s.item_id}">${thumbHTML({ id: s.item_id, kind: s.kind, ext: s.ext, sensitive: s.sensitive })}</div>
        <div class="grow"><div class="name"><a href="javascript:void 0" data-act="open" data-id="${s.item_id}">${esc((s.status === "approved" && !s.undone_at ? s.to_path : s.from_path).split("/").pop())}</a></div>
          <div class="path"><span class="rvst ${s.status}">${RV_STATUS[s.status] || esc(s.status)}</span> ${s.decided_at ? fmtDateTime(s.decided_at) : ""}${s.undone_at ? ` · <span class="muted">moved back ${fmtDateTime(s.undone_at)}</span>` : ""}</div>
          <div class="path" style="margin-top:4px">${esc(s.from_path)} → ${esc(s.to_path)}</div>
          ${s.error ? `<div class="err small">${esc(s.error)}</div>` : ""}</div>
        <div>${s.can_undo ? `<button class="sm" data-act="rvUndo" data-id="${s.id}" data-st="${s.status}" data-moved="${s.status === "approved" && !s.undone_at ? 1 : 0}">${s.status === "approved" && !s.undone_at ? "Undo move" : "Back to Review"}</button>` : `<span class="muted small">${s.has_pending ? "Has a newer suggestion" : ""}</span>`}</div>
      </div>`).join("") : `<div class="empty">${filtered ? "Nothing matches." : "No decisions yet."}</div>`}</div>
    ${d.rows.length === 100 ? `<div class="toolbar"><button class="sm" data-act="rvhMore">Show more</button></div>` : ""}`;
}

export function rvhBar() {
  const b = $maybe<HTMLButtonElement>('[data-act="rvhUndoSel"]'); if (!b) return;
  const n = S.rvh?.sel?.size ?? 0; b.disabled = !n; b.textContent = `Undo selected${n ? ` (${n.toLocaleString()})` : ""}`;
}

/** What one press of "Undo all" takes at most, the newest first (BULK_UNDO_MAX in routes/review.py) */
const RVH_MOST = 5000;
/** How many of `n` decisions that press takes, in words */
const rvhSome = (n: number) => n > RVH_MOST ? `the newest ${RVH_MOST.toLocaleString()} of ${n.toLocaleString()}` : n.toLocaleString();

// Undo many History decisions at once. rows: the ones picked (null: everything matching the filter).
export function rvhBulk(body: { ids: number[] } | { filter: { status: string; q: string } }, n: number | undefined, rows: HistoryRow[] | null) {
  return guard(async () => {
    if (!n) return;
    const moves = rows ? rows.filter(r => r.status === "approved" && !r.undone_at).length
      : S.rvh?.status === "approved" || !S.rvh?.status ? -1 : 0;
    const what = `${rows ? n.toLocaleString() : rvhSome(n)} decision${n === 1 ? "" : "s"}`;
    const msg = moves > 0 ? `Undo ${what}? ${moves.toLocaleString()} file${moves === 1 ? "" : "s"} will move back where ${moves === 1 ? "it was" : "they were"}, and everything goes back in Review.`
      : moves < 0 ? `Undo ${what}? Approved files move back where they were, and ${n > RVH_MOST ? `those ${RVH_MOST.toLocaleString()} go` : "everything goes"} back in Review.`
      : `Put ${what} back in Review?`;
    if (!confirm(msg)) return;
    toast("Undoing…");
    const r = await api<{ done: number; moved_back: number; skipped: number; why: { id: number; reason: string }[] }>("/api/suggestions/undo", { method: "POST", body: JSON.stringify(body) });
    toast(`${r.done.toLocaleString()} back in Review${r.moved_back ? `, ${r.moved_back.toLocaleString()} moved back` : ""}${r.skipped ? `. ${r.skipped.toLocaleString()} skipped (${r.why[0]?.reason ?? ""})` : ""}.`);
    S.pending = (S.pending || 0) + r.done; renderNav(parseHash().route);
    if (S.rvh) S.rvh.sel = new Set();
    viewReview();                       // the tab that's open by now: many files take a while
  });
}

// Review's filters, as sent to the API (a saved view stores the same things)
export const RV_SURE: [range: string, label: string][] = [["0-1", "Any confidence"], ["0.7-1", "70%+ sure"], ["0.8-1", "80%+ sure"], ["0.9-1", "90%+ sure"], ["0-0.7", "Under 70% sure"], ["0-0.5", "Under 50% sure"]];

export const RV_KIND: [kind: string, label: string][] = [["", "All types"], ["document", "Documents"], ["image", "Photos"], ["video", "Videos"], ["other", "Other"]];

export const rvFilt = () => ({ min_conf: S.rv.min, max_conf: S.rv.max, kind: S.rv.kind, src: S.rv.src, q: S.rv.q });

export const rvQS = (by = true) => Object.entries({ ...(by ? { by: S.rv.by } : {}), ...rvFilt() }).map(([k, v]) => `${k}=${encodeURIComponent(v ?? "")}`).join("&");

export const rvFiltered = () => S.rv.min > 0 || S.rv.max < 1 || S.rv.kind || S.rv.src || S.rv.q;

export const rvViewMatch = (v: ReviewView) => (v.by || "to") === S.rv.by && (v.min || 0) === S.rv.min && (v.max ?? 1) === S.rv.max && (v.kind || "") === S.rv.kind && (v.src || "") === S.rv.src && (v.q || "") === S.rv.q;

export function rvWhy(s: QueueRow) {
  const rule = /^Rule: /.test(s.reason || ""), like = /files like this one are in/.test(s.reason || "");
  const facts = [s.correspondent, s.doc_type && typeName(s.doc_type)].filter(Boolean).map(esc).join(" · "), name = esc((s.reason ?? "").slice(6));
  return `<div class="rvwhy"><span class="rvsrc ${rule ? "rule" : ""}">${rule ? "Rule" : s.found ? s.found === "show" ? "TV show" : "Movie" : like ? "Match" : hasAddon("ai") ? "AI" : "Read"}</span>
    ${pref("review.reasons") ? `<span>${rule ? `Matched rule ${mayOpen("rules") ? `<a href="#/rules">${name}</a>` : `<b>${name}</b>`}` : esc(s.reason || "No reason given")}${!rule && facts ? ` <span class="muted">(${facts})</span>` : ""}</span>` : `<span class="grow"></span>`}
    <span class="rvconf ${s.confidence < 0.7 ? "low" : ""}">${(s.confidence * 100).toFixed(0)}% sure</span></div>`;
}

// "Always file files like this in <folder>?" shown in place of a Review row: the folder a file went to, or the one that
// what's in its box (`to`) stands for, which may name a folder or a file in one: the NAS knows
export async function rvRulePrompt(id: string, where: { folder: string } | { to: string }, row: HTMLElement | null, done: boolean) {
  if (!row) return;
  let p: { describe: string; folder: string; waiting: number };
  try { p = await api<typeof p>(`/api/suggestions/${id}/rule?${new URLSearchParams(where)}`); }
  catch (e) { if (done) await rvGone(row); else toast(errText(e)); return; }
  const box = done ? null : $maybe(".rvto", row);          // the file still waits, and what's typed for it holds, whatever the answer
  row.classList.add("rvlearn"); if (done) row.dataset.done = "1";
  row.innerHTML = `<div class="grow">${done ? "<b>Moved.</b> " : ""}Always file <b>${esc(p.describe)}</b> in <b>${esc(p.folder)}</b>?
      <div class="small muted">${p.waiting ? `${p.waiting.toLocaleString()} more waiting in Review would go there too. ` : ""}You can change or delete it in Rules.</div></div>
    <div class="row"><button class="sm primary" data-act="rvMakeRule" data-id="${id}" data-folder="${esc(p.folder)}">Make a rule</button><button class="sm" data-act="rvLearnNo">${done ? "No thanks" : "Cancel"}</button></div>`;
  if (box) { box.hidden = true; row.append(box); }
}

const rvConfirm = (msg: string) => !pref("review.confirm") || askAnyway(msg);
let rvStarted = false;
/** What the page on the screen was drawn from. Its buttons say how many files they take, and take these: not what a
 *  filter changed since then lets in, nor the files that have come in since, until the page is drawn again */
let rvDrawn: ReturnType<typeof rvFilt> & { by: string; upto: number | null } | null = null;
/** And the numbers on it, which go down as files are decided one by one */
let rvCounts: SuggestionGroups | null = null;
/** The group a file is counted in, as the NAS sorts them (GROUP_BY in routes/review.py) */
const rvKey = (s: QueueRow, by: string) => by === "category" ? s.category || "(no category)" : (by === "to" ? s.to_path : s.from_path).replace(/\/?[^/]*$/, "");

/** What one press takes at most, the surest first (bulk in routes/review.py) */
const RV_MOST = 5000;
/** How many of `n` files that press takes, in words */
const rvSome = (n: number) => n > RV_MOST ? `the ${RV_MOST.toLocaleString()} surest of ${n.toLocaleString()}` : n.toLocaleString();
const rvAllOf = (n: number) => `${n > 1 && n <= RV_MOST ? "all " : ""}${rvSome(n)}`;

/** Another place typed for a file, kept by file for as long as it waits. In its box alone it lasted as long as the row stayed
 *  on the page: gone after a filter, a look at one group's list, at History or at another page, and when a rule gave the file a
 *  new suggestion. A row is drawn with it (viewReview). `sid`: the number of the file's suggestion, as last seen */
const rvPlaces = new Map<number, { sid: number; to: string }>();
// It goes in as it's typed, and out again when the box says the suggested place, or nothing
document.addEventListener("input", e => {
  const box = e.target as HTMLInputElement;
  if (!box.classList?.contains("rvto")) return;
  const file = Number(box.dataset.item);
  if (box.value.trim() && box.value !== box.dataset.orig) rvPlaces.set(file, { sid: Number(box.dataset.id), to: box.value }); else rvPlaces.delete(file);
});
/** Files were decided (their suggestions' numbers): what was typed for them is done with */
function rvForget(sids: number[]) {
  const gone = new Set(sids);
  for (const [file, p] of rvPlaces) if (gone.has(p.sid)) rvPlaces.delete(file);
}

/** Another place typed in a file's "To" box, by the suggestion's number: that's where it goes, whichever button approves it.
 *  An empty box means the place suggested */
function rvTyped(among: (row: HTMLElement) => boolean) {
  const typed = new Map<number, string>();
  for (const row of $$("[data-sid]").filter(among)) {
    const box = $maybe<HTMLInputElement>(".rvto", row);
    if (box?.value.trim() && box.value !== box.dataset.orig) typed.set(Number(row.dataset.sid), box.value);
  }
  return typed;
}

/** Sends those there, one by one, as the Approve button beside them does. What couldn't go, and why */
async function rvSend(typed: Map<number, string>) {
  const failed: BulkResult["failed"] = [];
  for (const [id, to_path] of typed) await api(`/api/suggestions/${id}/approve`, { method: "POST", body: { to_path } }).catch((e: unknown) => { failed.push({ id, error: errText(e) }); });
  rvForget([...typed.keys()].filter(id => !failed.some(f => f.id === id)));
  return failed;
}

/** The places kept for files whose rows aren't on the page, each with the file's number. Whether a button takes such a file along,
 *  only the NAS knows: it may be in another group, or not fit the filters */
const rvAway = () => [...rvPlaces].filter(([file]) => !$maybe(`.rvto[data-item="${file}"]`)).map(([file, p]) => [file, p.to] as const);

/** For the question before many go to the places suggested: how many of them don't */
const rvElsewhere = (typed: Map<number, string>) => rvAway().length ? " (those you typed another place for go there)"
  : typed.size ? ` (${typed.size} to the place${typed.size === 1 ? "" : "s"} you typed)` : "";

/** Decides on a whole group, or on everything, and says how it went. The NAS takes those to the places it suggested, so the
 *  files that are to go somewhere else go first. When one of them can't, the rest wait too: it would be taken along with
 *  them, to where it wasn't to go. What was typed for files that aren't on the page goes along (`places`) */
async function rvMany(action: string | undefined, group: Record<string, unknown>, typed: Map<number, string>) {
  const places = Object.fromEntries(rvAway());                // as they were when the button was pressed
  const stuck = await rvSend(typed), stop = stuck.length > 0;
  const r: BulkResult = stop ? { done: [], failed: stuck } : await api<BulkResult>("/api/suggestions/bulk", { method: "POST", body: { action, group, places } });
  rvForget(r.done);
  toast(`${action === "approve" ? "Moved" : "Rejected"} ${(typed.size - stuck.length + r.done.length).toLocaleString()}${r.failed.length ? `, ${r.failed.length} couldn't be` : ""}`, 5000);
  if (r.failed.length) alert(`${r.failed.length} failed:\n` + r.failed.slice(0, 20).map(f => f.error).join("\n") + (stop ? "\n\nThe rest are still waiting. Put that right first, then approve them again." : ""));
}

export async function viewReview() {
  if (!rvStarted) { rvStarted = true; S.rv = { ...S.rv, by: pref("review.group") }; }
    if (S.rv.tab === "history") return viewReviewHistory();
  const here = onPage("review"), n = ++rvAsked, q = rvQS(), asked = { by: S.rv.by, ...rvFilt() };
  const [g, rows, views] = await Promise.all([api<SuggestionGroups>(`/api/suggestions/groups?${q}`),
    api<QueueRow[]>(S.rv.key !== null ? `/api/suggestions?${q}&key=${encodeURIComponent(S.rv.key)}&limit=500` : `/api/suggestions?${rvQS(false)}&limit=${pref("review.batch")}`),
    S.rvViews ? Promise.resolve(S.rvViews) : api<ReviewView[]>("/api/review/views")]);
  if (!here()) return;
  if (n !== rvAsked) return;              // asked for anew meanwhile, by another filter or tab: that answer is the one to draw
  S.rvViews = views;
  S.pending = g.total; renderNav("review");
  rvDrawn = { ...asked, upto: g.newest };
  rvCounts = g;
  const active = views.find(rvViewMatch), typed = $$<HTMLInputElement>(".rvto").filter(b => b.value !== b.dataset.orig);
  for (const s of rows) { const p = rvPlaces.get(s.item_id); if (p) p.sid = s.id; }          // a rule may have given the file a new suggestion: the place is the file's
  view().innerHTML = `<h2>Review</h2>${rvTabs("queue", g.total)}
    <div class="rvviews"><button class="chip ${!rvFiltered() && S.rv.by === "to" ? "on" : ""}" data-act="rvView" data-i="-1">Everything</button>
      ${views.map((v, i) => `<span class="chip ${v === active ? "on" : ""}"><a href="javascript:void 0" data-act="rvView" data-i="${i}">${esc(v.name)}</a><button class="x" data-act="rvViewDel" data-i="${i}" aria-label="Delete view ${esc(v.name)}">×</button></span>`).join("")}
      ${rvFiltered() && !active ? `<button class="chip add" data-act="rvViewSave">+ Save this view</button>` : ""}</div>
    <div class="toolbar rvfilters"><label class="small">Group by <select data-act="rvBy">${Object.entries(RV_BY).map(([k, v]) => `<option value="${k}" ${k === S.rv.by ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <select data-act="rvSure" aria-label="Confidence">${RV_SURE.map(([v, l]) => `<option value="${v}" ${v === `${S.rv.min}-${S.rv.max}` ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select data-act="rvKind" aria-label="Type">${RV_KIND.map(([v, l]) => `<option value="${v}" ${v === S.rv.kind ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input type="search" data-act="rvSrc" placeholder="In folder…" value="${esc(S.rv.src)}" maxlength="200" aria-label="Only files in a folder">
      <input type="search" data-act="rvQ" placeholder="Name contains…" value="${esc(S.rv.q)}" maxlength="200" aria-label="Only names containing"></div>
    <div id="rvfound">${g.found.map(rvFoundHTML).join("")}</div>
    <div class="toolbar" id="rvn">${rvWaiting(g)}</div>
    ${g.groups.length ? `<div class="card rvgroups"><table>${g.groups.map(x => rvGroupHTML(x) + (x.key === S.rv.key ? rvPeekHTML(x, rows) : "")).join("")}</table>
      ${g.groups.length >= 200 ? '<div class="muted small">Showing the 200 biggest groups.</div>' : ""}</div>` : ""}
    <div class="toolbar" id="rvlist"><b>${S.rv.key !== null ? `${esc(rvKeyLabel(S.rv.key))} <a class="small" href="javascript:void 0" data-act="rvShow" data-k="__all__">show all</a>` : `Most confident first${g.total > rows.length ? ` (top ${rows.length})` : ""}`}</b>
      <button class="sm" data-act="rvAll">Select all</button><button class="sm primary" data-act="rvBulk" data-v="approve">Approve selected</button><button class="sm" data-act="rvBulk" data-v="reject">Reject selected</button></div>
    <div class="list">${rows.length ? rows.map(s => `
      <div class="it" data-sid="${s.id}" data-g="${esc(rvKey(s, asked.by))}"${s.folder && s.found ? ` data-found="${esc(rvFoundKey(s.found, rvKey(s, "to")))}"` : ""}${!s.folder && rvFolder(s.from_path) === rvFolder(s.to_path) ? ` data-stays="1"` : ""}>
        <input type="checkbox" class="ck rvck" value="${s.id}">
        <div class="tn" data-act="open" data-id="${s.item_id}">${thumbHTML({ id: s.item_id, kind: s.kind, ext: s.ext, sensitive: s.sensitive })}</div>
        <div class="grow"><div class="name"><a href="javascript:void 0" data-act="open" data-id="${s.item_id}">${esc(s.from_path.split("/").pop())}</a></div>
          ${s.summary ? `<div class="sum">${esc(s.summary)}</div>` : ""}
          <div class="path" style="margin-top:6px">${s.folder ? "Whole folder, from" : "From"} ${esc(s.from_path)}</div>
          <div class="row" style="margin-top:4px"><span class="small muted">To</span><input class="grow rvto" data-id="${s.id}" data-item="${s.item_id}" data-orig="${esc(s.to_path)}" value="${esc(rvPlaces.get(s.item_id)?.to ?? s.to_path)}" list="folderlist"></div>
          ${rvWhy(s)}</div>
        <div class="row wrap" style="flex-direction:column"><button class="sm primary" data-act="rvOne" data-v="approve" data-id="${s.id}">Approve</button><button class="sm" data-act="rvOne" data-v="reject" data-id="${s.id}">Reject</button>
          ${runsIt() && !s.folder ? `<button class="sm ghost" data-act="rvRule" data-id="${s.id}" title="Always file files like this here">Make a rule</button>` : ""}</div>
      </div>`).join("") : `<div class="empty">Nothing waiting for review.</div>`}</div>`;
  // The page is drawn again after others were decided or a rule was made. A file that still waits keeps what was typed for it,
  // also one that couldn't go there: not the suggested place again, without a word. (A box that was on the page is put back
  // just as it was, an emptied one too; a row that wasn't is drawn with the place kept for its file, above.)
  for (const was of typed) { const box = $maybe<HTMLInputElement>(`.rvto[data-id="${was.dataset.id}"]`); if (box) box.value = was.value; }
  ensureFolderList();
}

/** How many wait, and the button for every file that fits the filters: not for the sum of the groups, of which only the
 *  200 biggest are sent */
function rvWaiting(g: SuggestionGroups) {
  const fit = g.matching;
  return `<span class="muted small">${g.total.toLocaleString()} waiting${rvFiltered() ? ` · ${fit.toLocaleString()} match${fit === 1 ? "es" : ""} these filters` : ""}. Nothing moves until you approve it, and every move can be undone in History.</span>
      ${fit ? `<button class="sm right" data-act="rvEverything" data-n="${fit}">Approve ${rvAllOf(fit)}</button>` : ""}`;
}

/** Folders with movies or shows that lie outside the Library's folders: a card for each place they would go to, so that they
 *  don't have to be looked for among thousands of files */
const rvFoundKey = (kind: string, to: string) => `${kind}|${to}`;
const rvFoundName = (f: FoundFilms) => `${f.n.toLocaleString()} folder${f.n === 1 ? "" : "s"} with ${f.kind === "show" ? "TV shows" : "movies"}`;
const rvFoundHTML = (f: FoundFilms) => f.n < 1 ? "" : `<div class="card rvfound"><div class="row wrap"><div class="grow"><b>Found ${rvFoundName(f)}</b>
      <div class="small">Move ${f.n === 1 ? "it" : "them"} to <b>${esc(f.to)}</b>, and ${f.n === 1 ? "it shows" : "they show"} up in Movies &amp; books. Each folder goes whole, with its subtitles.</div>
      <div class="muted small">${esc(f.examples.join(", "))}${f.n > f.examples.length ? "…" : ""}</div></div>
    <button class="sm primary" data-act="rvFound" data-v="approve" data-k="${esc(rvFoundKey(f.kind, f.to))}">Move ${f.n === 1 ? "it" : `all ${f.n.toLocaleString()}`}</button>
    <button class="sm" data-act="rvFound" data-v="reject" data-k="${esc(rvFoundKey(f.kind, f.to))}">Leave ${f.n === 1 ? "it" : "them"} there</button></div></div>`;

/** What a group has in it: files, or whole folders too */
const rvThings = (x: SuggestionGroup) => [x.folders ? `${x.folders.toLocaleString()} folder${x.folders === 1 ? "" : "s"}` : "",
  x.n > x.folders ? `${(x.n - x.folders).toLocaleString()} file${x.n - x.folders === 1 ? "" : "s"}` : ""].filter(Boolean).join(", ") || "0 files";

const rvFolder = (p: string) => p.replace(/\/?[^/]*$/, ""), rvName = (p: string) => p.split("/").pop() ?? "";
const rvFiles = (n: number) => `${n.toLocaleString()} file${n === 1 ? "" : "s"}`;

/** What a group's Approve would do, in a line. Files that only get another name are often in the group of the folder they're in */
function rvPlan(x: SuggestionGroup) {
  const files = x.n - x.folders - x.renames, into = S.rv.by === "to" ? "into this folder" : "to another folder";
  const moves = [x.folders > 0 && `${x.folders.toLocaleString()} whole folder${x.folders === 1 ? "" : "s"}`, files > 0 && rvFiles(files)].filter(Boolean).join(" and ");
  return [moves && `Move ${moves} ${into}`, x.renames > 0 && `${moves ? "rename" : "Rename"} ${rvFiles(x.renames)} where ${x.renames === 1 ? "it is" : "they are"}`].filter(Boolean).join(", ");
}

/** How many files a group shows when it's opened. All of them are in the list under the groups, to change or decide one by one */
const RV_PEEK = 20;
/** An opened group: what would happen to its files, right under it. The list under the groups shows them too, but with many
 *  groups that's far down the page, and a click seemed to do nothing */
function rvPeekHTML(x: SuggestionGroup, rows: QueueRow[]) {
  const from = new Map<string, number>();
  for (const s of rows) from.set(rvFolder(s.from_path), (from.get(rvFolder(s.from_path)) ?? 0) + 1);
  const places = [...from].sort((a, b) => b[1] - a[1]), all = rows.length >= x.n;
  return `<tr class="rvpeek"><td colspan="3">
      ${S.rv.by !== "from" && places.length ? `<div class="small"><b>${all ? "They're now in" : `The ${rows.length.toLocaleString()} surest are now in`}</b> ${places.slice(0, 5).map(([f, n]) => `${esc(f || "(top folder)")} (${n.toLocaleString()})`).join(", ")}${places.length > 5 ? ` and ${(places.length - 5).toLocaleString()} more folder${places.length === 6 ? "" : "s"}` : ""}</div>` : ""}
      ${rows.slice(0, RV_PEEK).map(s => {
        const a = rvFolder(s.from_path), b = rvFolder(s.to_path), was = rvName(s.from_path), will = rvName(s.to_path);
        return `<div class="rvpk" data-peek="${s.id}"><a href="javascript:void 0" data-act="open" data-id="${s.item_id}">${esc(was)}</a>${s.folder ? ` <span class="muted small">whole folder</span>` : ""}
          ${a !== b ? `<div class="small"><span class="muted">Move from</span> ${esc(a || "(top folder)")} <span class="muted">to</span> ${esc(b || "(top folder)")}</div>` : ""}
          ${was !== will ? `<div class="small"><span class="muted">Rename to</span> ${esc(will)}</div>` : ""}
          ${rvWhy(s)}</div>`;
      }).join("")}
      <button class="sm" data-act="rvToList">${x.n > RV_PEEK ? `See ${all ? `all ${x.n.toLocaleString()}` : `the ${rows.length.toLocaleString()} surest`}, or change` : "Change"} where they go</button></td></tr>`;
}

const rvGroupHTML = (x: SuggestionGroup) => `<tr class="rvg ${x.key === S.rv.key ? "on" : ""}">
        <td><a href="javascript:void 0" data-act="rvShow" data-k="${esc(x.key ?? "")}" aria-expanded="${x.key === S.rv.key}"><b>${esc(rvKeyLabel(x.key))}</b></a>${x.n ? `<div class="small">${rvPlan(x)}</div>` : ""}<div class="muted small">${esc((x.examples || []).join(", "))}</div></td>
        <td class="small">${rvThings(x)}${x.n ? `<div class="muted">${Math.round(x.avg_conf * 100)}% sure</div>` : ""}</td>
        <td class="rvact">${x.n ? `<div class="row" style="justify-content:flex-end"><button class="sm primary" data-act="rvGroup" data-v="approve" data-k="${esc(x.key)}" data-n="${x.n}">Approve ${Math.min(x.n, RV_MOST).toLocaleString()}</button><button class="sm" data-act="rvGroup" data-v="reject" data-k="${esc(x.key)}" data-n="${x.n}">Reject</button></div>` : ""}</td></tr>`;

/** A file was decided by itself: the numbers above the list go down with it, and so do those that "Approve all" and its
 *  group's buttons say they take. A group that's done with keeps its line until the page is drawn again, so that nothing
 *  moves under a mouse on its way to the next file's Approve */
function rvLess(key: string, renamed: boolean, found?: string) {
  const g = rvCounts; if (!g) return;
  const f = g.found.find(x => rvFoundKey(x.kind, x.to) === found), cards = $maybe("#rvfound");
  if (f && cards) { f.n--; cards.innerHTML = g.found.map(rvFoundHTML).join(""); }
  g.total--; g.matching--;
  const i = g.groups.findIndex(x => (x.key ?? "") === key), x = g.groups[i], tr = $$(".rvgroups tr.rvg")[i], badge = $maybe(".rvtabs .badge"), head = $maybe("#rvn");
  if (badge) badge.textContent = g.total.toLocaleString();
  if (head) head.innerHTML = rvWaiting(g);
  if (x && tr) { x.n--; if (found) x.folders--; if (renamed) x.renames--; tr.outerHTML = rvGroupHTML(x); }
}

/** A decided file's row goes. After the last one on the page the next ones come, or the word that nothing waits */
async function rvGone(row: HTMLElement) {
  if (!row.isConnected) return;                                     // another page by now
  row.remove();
  if ($maybe("[data-sid]")) return;
  if (!rvCounts?.groups.some(x => x.key === S.rv.key && x.n)) S.rv.key = null;
  await viewReview();
}

/** Which copy Duplicates' options keep: in a tidy folder, the oldest, the newest */
const MESSY = /(^|\/)(downloads?|backups?|copy|copies|old|temp|tmp|desktop|duplicates?|_?to_delete|untitled folder)(\/|$)| \(\d+\)\.|copy\./i;
function keepIndex(g: DupeGroup) {
  const how = pref("dupes.keep"), t = (f: DupeGroup["files"][number]) => f.mtime ? new Date(f.mtime).getTime() : 0;
  let best = 0;
  g.files.forEach((f, i) => {
    const b = g.files[best];
    if (how === "newest" ? t(f) > t(b) : how === "organized" ? (MESSY.test(b.path) && !MESSY.test(f.path)) || (MESSY.test(b.path) === MESSY.test(f.path) && f.path.split("/").length < b.path.split("/").length) : t(f) < t(b)) best = i;
  });
  return best;
}
const KEEP_LABEL: Record<string, string> = { organized: "the copy in a tidy folder", oldest: "the oldest copy", newest: "the newest copy" };

/** The line at the top of Duplicates: how many sets there are, and what their extra copies take. The NAS counts them when the
 *  page is drawn. A set that's settled on the page is taken off here (resolveGroup), not only when the page is drawn anew */
let dupNow = { sets: 0, bytes: 0 };
const dupTop = () => `<b>${dupNow.sets.toLocaleString()}</b> set${dupNow.sets === 1 ? "" : "s"} of identical files · <b>${fmtBytes(dupNow.bytes)}</b> reclaimable.`;

export async function viewDupes() {
  const here = onPage("dupes"), d0 = await api<Duplicates>("/api/duplicates?limit=100");
  if (!here()) return;
  const ex = pref("dupes.exclude").map(f => f.replace(/^\/+|\/+$/g, "") + "/");
  const groups = d0.groups.map(g => ({ ...g, files: g.files.filter(f => !ex.some(e => f.path.startsWith(e))) })).filter(g => g.files.length > 1).map(g => ({ ...g, copies: g.files.length }));
  const d = { ...d0, groups };
  dupNow = { sets: d.total_groups, bytes: d.total_wasted };
  view().innerHTML = `<h2>Duplicates</h2>
    <div class="card"><span id="dtop">${dupTop()}</span>
      <div class="small muted" style="margin-top:4px">Extra copies go to the <a href="#/trash">Trash</a>. Put them back from there, or undo from History. ${!d.trash_days && !runsIt() ? "Nothing is deleted until the owner empties the Trash." : d.trash_days ? `Each is deleted for good ${d.trash_days} day${d.trash_days === 1 ? "" : "s"} after it went in${runsIt() ? " (change it in Settings → Drives & folders)" : ""}.` : "Nothing is deleted until you empty the Trash."}</div></div>
    ${d.groups.length ? `<div class="toolbar"><button class="sm" data-act="dupAuto">Keep ${KEEP_LABEL[pref("dupes.keep")]} in every set below</button></div>` : ""}
    <div id="dgroups">${d.groups.map(g => `
      <div class="card dgroup" data-hash="${esc(g.hash)}">
        <div class="row"><b>${g.copies} copies</b><span class="muted">${fmtBytes(g.size)} each</span><button class="sm right" data-act="dupResolve" data-hash="${esc(g.hash)}">Move extras to the Trash</button></div>
        ${g.files.map((f, i) => `<label class="row" style="margin-top:6px"><input type="radio" name="k-${esc(g.hash)}" value="${f.id}" ${i === keepIndex(g) ? "checked" : ""}>
          <span class="grow path" style="color:var(--ink)">${esc(f.path)}</span><span class="small muted">${fmtDate(f.mtime)}</span>
          <a href="javascript:void 0" class="small" data-act="open" data-id="${f.id}">view</a></label>`).join("")}
        <div class="small muted" style="margin-top:6px">The selected copy is kept.</div>
      </div>`).join("") || `<div class="empty">No duplicates found (files are hashed as they're processed).</div>`}</div>`;
  S.dupes = Object.fromEntries(d.groups.map(g => [g.hash, g]));
  folderPairs();
}

/** The page holds the first hundred sets. Once the last of them is settled the next ones come: it was empty under a line that said
 *  how many are left, until it was opened again */
const dupNext = async () => { if (dupNow.sets && $maybe("#dgroups") && !$maybe(".dgroup")) await viewDupes(); };

type FolderPair = FolderPairs["pairs"][number];
const pairName = (f: string) => esc(f || "(top folder)");
const pairHTML = (p: FolderPair) => {
  const note = p.a_inside_b && p.b_inside_a ? "The same files in both" : p.a_inside_b ? `Everything in the first is also in the second` : p.b_inside_a ? "Everything in the second is also in the first" : "Some files in both";
  return `<div class="card fpair" data-a="${esc(p.a)}" data-b="${esc(p.b)}"><div class="row"><b>${p.files.toLocaleString()} file${p.files === 1 ? "" : "s"} in both</b><span class="muted small">${fmtBytes(p.bytes)} · ${note}</span></div>
      <div class="small" style="margin-top:6px">${icon("folder")} ${pairName(p.a)} <span class="muted">(${p.a_files.toLocaleString()} files)</span><br>${icon("folder")} ${pairName(p.b)} <span class="muted">(${p.b_files.toLocaleString()} files)</span></div>
      <div class="row" style="margin-top:8px;flex-wrap:wrap"><button class="sm" data-act="fpKeep" data-keep="${esc(p.a)}" data-remove="${esc(p.b)}">Keep the first; set aside the second's copies</button>
      <button class="sm" data-act="fpKeep" data-keep="${esc(p.b)}" data-remove="${esc(p.a)}">Keep the second; set aside the first's copies</button></div></div>`;
};

/** Sets were settled below: the folders' cards say what's in both now. Asked for a moment later, once for sets settled one after the
 *  other. No card is taken off the page, or the sets would move under a mouse on its way to the next. One whose own button is at work
 *  stays as it is: at its end the page is drawn anew. */
let pairsSoon: ReturnType<typeof setTimeout> | undefined;
function pairsAgain() {
  clearTimeout(pairsSoon);
  const box = $maybe(".fpairs"); if (!box) return;
  pairsSoon = setTimeout(async () => {
    const d = await api<FolderPairs>("/api/duplicates/folders?limit=200").catch(() => null);
    if (!d || !box.isConnected) return;
    for (const card of $$(".fpair", box)) {
      if (card.querySelector("button:disabled")) continue;
      const p = d.pairs.find(x => x.a === card.dataset.a && x.b === card.dataset.b);
      if (p) card.outerHTML = pairHTML(p);
      else if (d.pairs.length < 200) {                    // (else it's only not among the ones that take the most)
        $("b", card).textContent = "No files in both any more"; $maybe("b + .muted", card)?.remove();
        card.querySelectorAll("button").forEach(b => { b.disabled = true; });
      }
    }
  }, 1500);
}

/** Folders that hold the same files (a backup copied twice, one phone imported into two places) */
async function folderPairs() {
  // They stand above the sets they were asked for with. The page left and opened again meanwhile asks for its own: with these too it had them twice
  const sets = $("#dgroups"), d = await api<FolderPairs>("/api/duplicates/folders").catch((): FolderPairs => ({ pairs: [] }));
  if (!d.pairs.length || !sets.isConnected) return;
  sets.insertAdjacentHTML("beforebegin", `<h3>Folders with the same files</h3><p class="muted small">Pairs of folders holding identical files, across drives too. Setting copies aside moves only the files the other folder also has to the Trash; anything only that folder has stays.</p>
    <div class="fpairs">${d.pairs.slice(0, 12).map(pairHTML).join("")}</div><h3>Each set of copies</h3>`);
}

/** A button that sets copies aside. Files over 64 MB are compared from start to end before one goes, which can take
 *  minutes: it says what it's doing meanwhile, and can't be pressed a second time. */
export async function comparing<T>(el: ActEl, run: () => Promise<T>): Promise<T> {
  const label = el.textContent; el.disabled = true; el.textContent = "Comparing and moving…";
  try { return await run(); } finally { el.disabled = false; el.textContent = label; }
}

/** What was moved, and why the rest stays where it is */
const asideText = (moved: number, failed: { error: string }[]) => `Moved ${moved.toLocaleString()} cop${moved === 1 ? "y" : "ies"} to the Trash` + (failed.length ? ` · ${failed.length.toLocaleString()} couldn't be moved: ${failed[0]?.error}` : "");

export async function resolveGroup(hash: string, keep = Number($<HTMLInputElement>(`input[name="k-${CSS.escape(hash)}"]:checked`).value), g = need(S.dupes[hash], "That set of copies")) {
  const res = await api<{ moved: string[]; failed: { id: number; error: string }[] }>("/api/duplicates/resolve", { method: "POST", body: { keep_id: keep, remove_ids: g.files.map(f => f.id).filter(id => id !== keep) } });
  const card = $maybe(`.dgroup[data-hash="${CSS.escape(hash)}"]`);
  // What went is off the line at the top: the room of each copy that was moved, and the set itself unless some of it stays.
  // (Without its card the page is another one by now, or was drawn anew with the NAS's own numbers.)
  if (card) { dupNow = { sets: Math.max(0, dupNow.sets - (res.failed.length ? 0 : 1)), bytes: Math.max(0, dupNow.bytes - res.moved.length * g.size) }; const top = $maybe("#dtop"); if (top) top.innerHTML = dupTop(); }
  if (!res.failed.length) { card?.remove(); return res; }
  // Some couldn't be moved: they stay on the card beside the one that's kept, and the page says why
  g.files = g.files.filter(f => f.id === keep || res.failed.some(x => x.id === f.id));
  card?.querySelectorAll<HTMLInputElement>("label input").forEach(i => { if (!g.files.some(f => f.id === Number(i.value))) i.closest("label")?.remove(); });
  const head = card?.querySelector("b"); if (head) head.textContent = `${g.files.length} copies`;
  return res;
}

export async function viewRules() {
  const here = onPage("rules"), rows = await api<Rule[]>("/api/rules");
  if (!here()) return;
  const desc = (r: Rule) => {
    const what = r.match_type === "ext" ? `extension is ${esc(r.pattern)}` : `${({ any: "name, path or text", name: "name", path: "path", text: "text" } as Record<string, string>)[r.field] ?? r.field} ${r.match_type === "regex" ? "matches" : "contains"} <b>${esc(r.pattern)}</b>`;
    const then = [r.set_category && `category <b>${esc(r.set_category)}</b>`, r.add_tags.length && `tags ${r.add_tags.map(t => "#" + esc(t)).join(" ")}`, r.target_folder && `file into <b>${esc(r.target_folder)}</b>`].filter(Boolean).join(", ");
    return `If ${what} → ${then || "nothing"}`;
  };
  view().innerHTML = `<h2>Filing rules</h2>
    <div class="toolbar"><button class="primary" data-act="ruleEdit">New rule</button><span class="muted small">Rules run before the AI and win over it. Moves still wait in Review.</span></div>
    ${rows.map(r => `<div class="card"><div class="row wrap">
      <button class="toggle ${r.enabled ? "on" : ""}" data-act="ruleToggle" data-id="${r.id}" aria-label="Enabled"></button>
      <b class="grow">${esc(r.name)}</b>
      <button class="sm" data-act="ruleApply" data-id="${r.id}">Apply to existing files</button><button class="sm" data-act="ruleEdit" data-id="${r.id}">Edit</button><button class="sm danger" data-act="ruleDel" data-id="${r.id}">Delete</button></div>
      <div class="small" style="margin-top:6px">${desc(r)}</div></div>`).join("") || `<div class="empty">No rules yet. Example: if the text contains "electric company", file into Bills/Utilities and tag #utility.</div>`}`;
  S.rules = Object.fromEntries(rows.map(r => [r.id, r]));
}

export function ruleForm(r: Partial<Rule> = {}) {
  ensureFolderList();
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<form class="modal" id="rform"><h2>${r.id ? "Edit rule" : "New rule"}</h2>
    <div class="field"><label>Name</label><input name="name" value="${esc(r.name || "")}" placeholder="Electric bills" required></div>
    <div class="grid2"><div class="field"><label>Look in</label><select name="field">${[["any", "Name, path or text"], ["name", "File name"], ["path", "Folder path"], ["text", "Document text"]].map(([v, l]) => `<option value="${v}" ${r.field === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label>Match</label><select name="match_type">${[["contains", "Contains"], ["regex", "Regex"], ["ext", "File extension(s)"]].map(([v, l]) => `<option value="${v}" ${r.match_type === v ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>
    <div class="field"><label>Pattern</label><input name="pattern" value="${esc(r.pattern || "")}" placeholder="power company   ·   or   pdf, docx" required></div>
    <div class="grid2"><div class="field"><label>Set category</label><select name="set_category"><option value="">(leave as is)</option>${S.cfg.categories.map(c => `<option ${r.set_category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></div>
      <div class="field"><label>Add tags (comma separated)</label><input name="add_tags" value="${esc((r.add_tags || []).join(", "))}" placeholder="utility, bills"></div></div>
    <div class="field"><label>File into folder (optional, goes to Review)</label><input name="target_folder" list="folderlist" value="${esc(r.target_folder || "")}" placeholder="Bills/Utilities"></div>
    <div class="field"><label>Priority (lower runs first)</label><input name="priority" type="number" value="${r.priority ?? 100}"></div>
    <div class="note small" id="rtest">Type a pattern to see how many files match.</div>
    <div class="actions" style="justify-content:flex-end"><button type="button" data-m="cancel">Cancel</button><button class="primary">Save rule</button></div></form>`;
  document.body.appendChild(bg);
  const form = $<HTMLFormElement>("#rform");
  const body = () => { const o: Record<string, unknown> = Object.fromEntries(new FormData(form)); o.add_tags = String(o.add_tags || "").split(",").map(s => s.trim()).filter(Boolean); o.enabled = r.enabled ?? true; return o; };
  // The count comes a moment after the typing, and then when the NAS has looked. By then the form may be closed, another
  // rule's may be open in its place, or more may be typed: the line is this form's own, and gets the newest count only
  let asked = 0;
  const unasked = $("#rtest", form).textContent;
  const test = debounce(async () => {
    const n = ++asked, line = $("#rtest", form), late = () => n !== asked || !form.isConnected;
    if (late()) return;
    if (!(form.elements.namedItem("pattern") as HTMLInputElement | null)?.value.trim()) { line.textContent = unasked; return; }          // emptied again
    try {
      const t = await api<{ matched: number; sample: { path: string }[] }>("/api/rules/test", { method: "POST", body: body() });
      if (!late()) line.innerHTML = `Matches <b>${t.matched.toLocaleString()}</b> files${t.sample.length ? `<div class="sample">${t.sample.map(s => esc(s.path)).join("<br>")}</div>` : ""}`;
    } catch (e) { if (!late()) line.innerHTML = `<span class="err">${esc(errText(e))}</span>`; }
  }, 400);
  form.oninput = test; test();
  bg.onclick = e => { if (e.target === bg || tgtEl(e).dataset.m === "cancel") bg.remove(); };
  form.onsubmit = async e => {
    e.preventDefault();
    await guard(async () => {
      await api(r.id ? `/api/rules/${r.id}` : "/api/rules", { method: r.id ? "PUT" : "POST", body: body() });
      bg.remove(); toast("Rule saved. It applies to newly tagged files; use Apply to run it on existing ones."); viewRules();
    });
  };
}

/** The views saved in Review are one list for everybody who has the page, and the NAS takes it whole. So it's read again first: one that
 *  was saved or deleted meanwhile, in another browser, on a phone or by somebody else, stays so */
const changeViews = (how: (now: ReviewView[]) => ReviewView[]) => inTurn(async () => {
  S.rvViews = await api<ReviewView[]>("/api/review/views", { method: "PUT", body: how(await api<ReviewView[]>("/api/review/views")) });
});

// What this page's buttons and links do (see events.ts)
export const actions = {
  fpKeep: el => guard(async () => {
    if (!confirm(`Move the files in “${el.dataset.remove || "the top folder"}” that “${el.dataset.keep || "the top folder"}” also has to the Trash? Files only it has stay.`)) return;
    const r = await comparing(el, () => api<{ moved: string[]; failed: { id: number; error: string }[] }>("/api/duplicates/folders/resolve", { method: "POST", body: { keep: el.dataset.keep, remove: el.dataset.remove } }));
    toast(asideText(r.moved.length, r.failed), r.failed.length ? 9000 : undefined); if (el.isConnected) viewDupes();       // not over another page, opened meanwhile
  }),
  addExclude: el => { const t = $<HTMLInputElement>("#excl"), v = el.dataset.v ?? ""; const cur = t.value.split(",").map(x => x.trim()).filter(Boolean); if (!cur.includes(v)) cur.push(v); t.value = cur.join(", "); el.remove(); },
  rvAll: () => $$<HTMLInputElement>(".rvck").forEach(c => { c.checked = true; }),
  rvTab: el => { S.rv.tab = el.dataset.v === "history" ? "history" : "queue"; return guard(viewReview); },
  // While another list is on its way, "Show more" and "Undo all" still stand on the one before it: they bring that other one then
  rvhMore: () => guard(() => { if (S.rvh && rvShown === rvAsked) S.rvh.offset = S.rvh.rows.length; return viewReview(); }),
  rvhUndoSel: () => { const h = S.rvh, sel = h?.sel; if (!h || !sel) return; return rvhBulk({ ids: [...sel] }, sel.size, h.rows.filter(r => sel.has(r.id))); },
  rvhUndoAll: () => rvShown !== rvAsked ? guard(viewReview) : S.rvh && rvhBulk({ filter: { status: S.rvh.status, q: S.rvh.q || "" } }, S.rvh.total, null),
  rvUndo: el => guard(async () => {
    const moved = el.dataset.moved === "1";
    if (moved && !confirm("Move this file back where it was and put the suggestion back in Review?")) return;
    const r = await api<{ result: string }>(`/api/suggestions/${el.dataset.id}/undo`, { method: "POST" });
    toast(r.result === "moved back and back in Review" ? "Moved back. It's waiting in Review again." : "It's waiting in Review again.");
    S.pending = (S.pending || 0) + 1; renderNav(parseHash().route);
    viewReview();
  }),
  rvShow: el => { const k = el.dataset.k ?? ""; S.rv.key = k === "__all__" || S.rv.key === k ? null : k; return guard(viewReview); },
  rvToList: () => $("#rvlist").scrollIntoView({ behavior: "smooth", block: "start" }),
  rvGroup: async el => {
    const v = el.dataset.v, n = Number(el.dataset.n), k = el.dataset.k ?? "";
    const what = `${rvSome(n)} file${n === 1 ? "" : "s"} in "${rvKeyLabel(k)}"${rvFiltered() ? " (matching your filters)" : ""}`;
    const typed = rvTyped(row => v === "approve" && row.dataset.g === k);
    if (!rvConfirm(v === "approve" ? `Move ${what} to their suggested locations${rvElsewhere(typed)}? You can undo each move in History.` : `Reject the suggestions for ${what}?`)) return;
    await guard(async () => {
      await rvMany(v, { ...need(rvDrawn, "The page"), key: k }, typed);
      if (S.rv.key === k) S.rv.key = null;
      viewReview();
    });
  },
  rvFound: async el => {
    const v = el.dataset.v, f = rvCounts?.found.find(x => rvFoundKey(x.kind, x.to) === el.dataset.k);
    if (!f) return;
    const typed = rvTyped(row => v === "approve" && row.dataset.found === el.dataset.k);
    if (!rvConfirm(v === "approve" ? `Move ${rvFoundName(f)} to "${f.to}"${rvElsewhere(typed)}? You can undo each move in History.`
      : `Leave ${rvFoundName(f)} where ${f.n === 1 ? "it is" : "they are"}? OneNAS won't suggest ${f.n === 1 ? "it" : "them"} again.`)) return;
    await guard(async () => {
      if (v === "approve") toast("Moving…");
      await rvMany(v, { by: "to", key: f.to, found: f.kind, upto: f.newest }, typed);
      viewReview();
    });
  },
  rvEverything: async el => {
    const n = Number(el.dataset.n), typed = rvTyped(() => true);
    if (!rvConfirm(`Move ${rvAllOf(n)} file${n === 1 ? "" : "s"}${rvFiltered() ? " (matching your filters)" : ""} to their suggested locations${rvElsewhere(typed)}? You can undo each move in History.`)) return;
    await guard(async () => {
      await rvMany("approve", { all: true, ...need(rvDrawn, "The page") }, typed);
      S.rv.key = null; viewReview();
    });
  },
  rvOne: async el => {
    const id = el.dataset.id ?? "", v = el.dataset.v;
    await guard(async () => {
      const to = $<HTMLInputElement>(`.rvto[data-id="${id}"]`), dir = (p: string) => p.replace(/\/?[^/]*$/, "");
      let went = "";                                    // where the file is now: a folder put in the box means into it
      if (v === "approve") went = (await api<{ to_path: string }>(`/api/suggestions/${id}/approve`, { method: "POST", body: { to_path: to.value } })).to_path;
      else await api(`/api/suggestions/${id}/reject`, { method: "POST" });
      rvForget([Number(id)]);
      S.pending = Math.max(0, (S.pending || 0) - 1); renderNav(parseHash().route);       // another page may be open by now
      toast(v === "approve" ? "Moved" : "Rejected");
      const row = $maybe(`[data-sid="${id}"]`);
      if (row) { rvLess(row.dataset.g ?? "", row.dataset.stays === "1", row.dataset.found); $maybe(`[data-peek="${id}"]`)?.remove(); }
      // a corrected folder: offer to make it a rule, so the next ones go there by themselves
      if (v === "approve" && runsIt() && !row?.dataset.found && dir(went) !== dir(to.dataset.orig ?? "")) await rvRulePrompt(id, { folder: dir(went) }, row, true);
      else if (row) await rvGone(row);
    });
  },
  rvRule: el => { const id = el.dataset.id ?? ""; return guard(() => rvRulePrompt(id, { to: $<HTMLInputElement>(`.rvto[data-id="${id}"]`).value }, $maybe(`[data-sid="${id}"]`), false)); },
  rvMakeRule: el => guard(async () => {
    const r = await api<{ id: number; name: string; retargeted: number }>(`/api/suggestions/${el.dataset.id}/rule`, { method: "POST", body: { folder: el.dataset.folder } });
    toast(`Rule made: ${r.name}.${r.retargeted ? ` ${r.retargeted.toLocaleString()} waiting now go there too.` : ""}`, 5000);
    viewReview();
  }),
  rvLearnNo: el => { const row = el.closest<HTMLElement>(".it"); return guard(() => row?.dataset.done ? rvGone(row) : viewReview()); },
  rvView: el => {
    const i = Number(el.dataset.i), v: ReviewView = (i < 0 ? undefined : S.rvViews?.[i]) ?? { name: "" };
    S.rv = { ...S.rv, by: v.by || "to", min: v.min || 0, max: v.max ?? 1, kind: v.kind || "", src: v.src || "", q: v.q || "", key: null };
    return guard(viewReview);
  },
  rvViewSave: () => guard(async () => {
    const name = (prompt("Name this view", [RV_KIND.find(k => k[0] === S.rv.kind && k[0])?.[1], S.rv.src && `in ${S.rv.src}`, S.rv.max < 1 && `under ${Math.round(S.rv.max * 100)}%`, S.rv.min > 0 && `${Math.round(S.rv.min * 100)}%+`, S.rv.q && `"${S.rv.q}"`].filter(Boolean).join(" ") || "My view") || "").trim();
    if (!name) return;
    const v = { name, by: S.rv.by, min: S.rv.min, max: S.rv.max, kind: S.rv.kind, src: S.rv.src, q: S.rv.q };
    await changeViews(now => [...now, v]);
    viewReview();
  }),
  rvViewDel: el => guard(async () => {
    const v = S.rvViews?.[Number(el.dataset.i)]; if (!v || !confirm(`Delete the view "${v.name}"? Nothing waiting changes.`)) return;
    await changeViews(now => { const at = now.findIndex(x => JSON.stringify(x) === JSON.stringify(v)); return now.filter((_, i) => i !== at); });
    viewReview();
  }),
  rvBulk: async el => {
    const v = el.dataset.v, ids = $$<HTMLInputElement>(".rvck:checked").map(c => Number(c.value)); if (!ids.length) return;
    const typed = rvTyped(row => v === "approve" && !!$maybe(".rvck:checked", row));
    if (v === "approve" && !rvConfirm(`Move ${ids.length.toLocaleString()} file${ids.length === 1 ? "" : "s"} to the place${ids.length === 1 ? "" : "s"} shown?`)) return;
    await guard(async () => {
      const failed: { error: string }[] = [], rest = ids.filter(id => !typed.has(id));
      if (rest.length) { const r = await api<BulkResult>("/api/suggestions/bulk", { method: "POST", body: { action: v, ids: rest } }); rvForget(r.done); failed.push(...r.failed); }
      failed.push(...await rvSend(typed));
      if (failed.length) alert(`${failed.length} failed:\n` + failed.map(f => f.error).join("\n"));
      await viewReview();
    });
  },
  dupResolve: el => guard(async () => { const r = await comparing(el, () => resolveGroup(el.dataset.hash ?? "")); toast(asideText(r.moved.length, r.failed), r.failed.length ? 9000 : undefined); pairsAgain(); await dupNext(); }),
  dupAuto: async el => {
    const hashes = $$(".dgroup").map(g => g.dataset.hash ?? ""); if (!hashes.length) return;
    if (!confirm(`Keep ${KEEP_LABEL[pref("dupes.keep")]} in ${hashes.length} sets and move the rest to the Trash?`)) return;
    // What stays of each is settled before the first goes: this can take minutes, and it goes on when you open another page meanwhile
    const sets = hashes.map(h => { const radios = $$<HTMLInputElement>(`input[name="k-${CSS.escape(h)}"]`), g = S.dupes[h], i = g ? keepIndex(g) : 0; if (radios[i]) radios[i].checked = true; return { h, keep: g?.files[i]?.id, g }; });
    let n = 0; const stuck: { error: string }[] = [];
    await comparing(el, async () => {
      for (const { h, keep, g } of sets) { const r = await resolveGroup(h, keep, g).catch((e: unknown) => ({ moved: [], failed: [{ error: errText(e) }] })); n += r.moved.length; stuck.push(...r.failed); }
    });
    toast(asideText(n, stuck), stuck.length ? 9000 : undefined);
    pairsAgain();
    // The next hundred, beside those that couldn't be moved. (With nothing moved at all they'd be the same ones again.)
    if (n && $maybe("#dgroups") && dupNow.sets > $$(".dgroup").length) await guard(viewDupes);
  },
  ruleEdit: el => ruleForm(el.dataset.id ? S.rules[el.dataset.id] : {}),
  ruleToggle: el => guard(async () => { const r = need(S.rules[el.dataset.id ?? ""], "The rule"); await api(`/api/rules/${r.id}`, { method: "PUT", body: { ...r, enabled: !r.enabled } }); viewRules(); }),
  ruleDel: el => guard(async () => { if (!confirm("Delete this rule?")) return; await api(`/api/rules/${el.dataset.id}`, { method: "DELETE" }); viewRules(); }),
} satisfies Actions;
