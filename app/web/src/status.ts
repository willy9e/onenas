import { canManage } from "./browse";
import { hasAddon } from "./addons";
import { integrityCard } from "./safety";
import type { Integrity, Storage } from "./api-types";
import { poolsCard } from "./storage";
import type { Actions, Backups, DriveHealth, Intake, Move, Stats } from "./types";
import { KIND_LABEL, api, dirOf, esc, fmtBytes, fmtDateTime, guard, icon, toast } from "./dom";
import { mayOpen, parseHash, renderNav, renderSideFoot } from "./router";
import { backupsReload } from "./settings";
import { S, onPage, view } from "./state";
import { hiddenPart, pref } from "./prefs";
import { pathText } from "./trash";

/** A row of History: a move, or with `group` the moves of a rename or a move done in one go, the newest of them first */
type Past = Move & { group?: Move[] };
/** History as it's shown: the rows the NAS has sent so far, and whether it has older ones */
let past: { list: Past[]; more: boolean } = { list: [], more: false };
/** How many rows History gets at a time */
const PART = 300;

export async function viewHistory() { await historyPart(false); }

/** Gets a part of History from the NAS and shows it: the newest rows, or with `older` the ones before those that are shown. */
async function historyPart(older: boolean) {
  const here = onPage("history"), last = older ? past.list[past.list.length - 1] : undefined;
  // One row more than a part holds says whether there are older ones. A rename or a move done in one go counts as one row and comes
  // with all of its files (whole): counted file by file, a big one was all the page got, and every move before it was out of reach.
  const rows = await api<Move[]>(`/api/moves?days=${pref("history.days")}&whole=1&limit=${PART + 1}${last ? `&before=${last.id}` : ""}`);
  if (!here() || (older && past.list[past.list.length - 1] !== last)) return;          // pressed twice: the first answer is the one that's added
  for (const m of rows) { m.from_path = pathText(m.from_path); m.to_path = pathText(m.to_path); }
  // a bulk rename shows as one row that can be undone at once
  const seen = new Set<string>(), list: Past[] = [];
  for (const m of rows) {
    if (!m.batch) { list.push(m); continue; }
    if (seen.has(m.batch)) continue;
    seen.add(m.batch);
    list.push({ ...m, group: rows.filter(x => x.batch === m.batch) });
  }
  past = { list: [...(older ? past.list : []), ...list.slice(0, PART)], more: list.length > PART };
  drawHistory();
}

function drawHistory() {
  const list = past.list;
  // "What changed" is a page of its own, and on the web the owner's: its button is for whoever can open it
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">History</h2>${mayOpen("changes") ? `<span class="right"><a class="btn sm" href="#/changes">What changed on the NAS</a></span>` : ""}</div>${list.length ? `<div class="card" style="overflow:auto"><table><tr><th>When</th><th>From</th><th>To</th><th></th></tr>${list.map(m => m.group ? batchRow(m, m.group, m.group.filter(x => !x.undone_at).length) : `
    <tr><td class="small">${fmtDateTime(m.moved_at)}</td><td class="small">${esc(m.from_path)}</td><td class="small">${esc(m.to_path)}</td>
    <td>${m.undone_at ? '<span class="muted small">undone</span>' : `<button class="sm" data-act="undo" data-id="${m.id}">Undo</button>`}</td></tr>`).join("")}</table></div>
    ${past.more ? `<div class="row" style="justify-content:center"><button class="sm" data-act="historyOlder">Show older</button></div>` : ""}` : `<div class="empty">No files moved yet.</div>`}`;
}

/** After an Undo: the moves it took back are marked in the rows that are shown, and those are drawn again. Asked anew, the NAS would
 *  send the newest part alone, and the row that was just undone could be off the page, with the older ones that had been fetched. */
function historyUndone(which: (m: Move) => boolean, here: () => boolean) {
  const now = new Date().toISOString();
  for (const row of past.list) for (const m of row.group ?? [row]) if (which(m) && !m.undone_at) m.undone_at = now;
  if (here()) drawHistory();
}

/** Files renamed or moved in one go: by Rename, or by asking ("move all 2024 bills to Taxes"). Renamed ones stayed in their
 *  folders. Undo takes them all back: the page has all of them, however many there are. */
function batchRow(m: Move, all: Move[], open: number) {
  const moved = all.some(x => dirOf(x.from_path) !== dirOf(x.to_path));
  const name = (p: string) => esc(p.split("/").pop()), place = (p: string) => esc(dirOf(p) || "the top folder");
  return `
    <tr><td class="small">${fmtDateTime(m.moved_at)}</td><td class="small" colspan="2"><b>${moved ? "Moved" : "Renamed"} ${all.length.toLocaleString()} file${all.length === 1 ? "" : "s"}</b>, e.g. ${name(m.from_path)} → ${moved ? place(m.to_path) : name(m.to_path)}
      <details class="small"><summary class="muted">show all</summary>${all.map(x => `<div>${esc(x.from_path)} → ${moved ? esc(x.to_path) : name(x.to_path)}${x.undone_at ? ' <span class="muted">(undone)</span>' : ""}</div>`).join("")}</details></td>
    <td>${open ? `<button class="sm" data-act="undoBatch" data-b="${esc(m.batch)}" data-n="${open}"${moved ? ' data-moved="1"' : ""}>Undo${open > 1 ? ` all ${open.toLocaleString()}` : ""}</button>` : '<span class="muted small">undone</span>'}</td></tr>`;
}

let statusTimer: ReturnType<typeof setTimeout> | undefined;
export async function viewStatus() {
  clearTimeout(statusTimer);
  const here = onPage("status"), every = pref("status.refresh");
  if (every) statusTimer = setTimeout(() => { if (parseHash().route === "status" && !document.hidden) guard(viewStatus); }, Math.max(15, every) * 1000);
  const [s, ib, bk, hl, ig] = await Promise.all([api<Stats>("/api/stats"), api<Intake>("/api/intake").catch(() => null), api<Backups>("/api/backups").catch(() => null), api<DriveHealth>("/api/drives").catch(() => null),
    api<Integrity>("/api/integrity").catch(() => null)]);
  const stor = await api<Storage>("/api/storage").catch(() => null);
  if (!here()) return;
  const by = Object.fromEntries(s.status.map(x => [x.status, x.n]));
  const total = s.status.reduce((t: number, x) => t + x.n, 0), bytes = Number(s.totals.bytes);
  const maxK = Math.max(1, ...s.kinds.map(k => Number(k.bytes)));
  S.pending = s.pending; renderNav("status");
  const H = (p: string) => hiddenPart("status.hidden", p);
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Status</h2><span class="right row"><a class="btn" href="#/check">${icon("shield")} Check everything</a><button class="primary" data-act="scan">Scan now</button></span></div>
    ${H("stats") ? "" : `<div class="stats">
      <div class="card stat"><div class="muted">Indexed</div><div class="v">${total.toLocaleString()}</div><div class="muted">${fmtBytes(bytes)}</div></div>
      <div class="card stat"><div class="muted">Fully processed</div><div class="v">${(by.done || 0).toLocaleString()}</div><div class="muted">${(by.new || 0).toLocaleString()} to extract · ${(by.extracted || 0).toLocaleString()} to tag</div></div>
      <div class="card stat"><div class="muted">Waiting for review</div><div class="v">${s.pending}</div><div class="muted"><a href="#/review">Review now</a></div></div>
      <div class="card stat"><div class="muted">${hasAddon("ai") ? `<a href="#/ai">AI</a>` : "Reading files"}</div><div class="v">${s.state.ai_ok === "0" ? '<span class="err">Offline</span>' : "OK"}</div><div class="muted small">Last scan ${s.state.last_scan ? fmtDateTime(s.state.last_scan) : "never"}${s.state.scan_running === "1" ? " · scanning" : ""}</div></div>
    </div>`}
    ${H("connections") ? "" : `<div class="card"><b>Connections</b><div style="margin-top:4px">Immich: ${s.immich ? "connected" : '<span class="muted">not configured</span>'}</div></div>`}
    ${ib && !H("inbox") ? intakeCard(ib) : ""}
    ${ig && !H("integrity") ? integrityCard(ig) : ""}
    ${H("pools") ? "" : poolsCard(stor)}
    ${hl && !H("drives") ? drivesCard(hl) : ""}
    ${bk && !H("backups") ? backupCard(bk) : ""}
    ${H("details") ? "" : `<div class="card"><b>Key details</b> <span class="muted small">(title, type, sender, amount, dates)</span>
      <div class="small" style="margin-top:4px">${s.due_30 ? `<a href="#/deadlines">${s.due_30} things due or ending in the next 30 days</a> · ` : ""}${s.missing_details ? `${s.missing_details.toLocaleString()} documents were read before key details existed. <button class="sm" data-act="reprocess" data-scope="missing_details">Extract them now</button>` : "All documents have key details."}
      ${s.uncategorized ? ` · ${s.uncategorized.toLocaleString()} ${s.uncategorized === 1 ? "file has" : "files have"} no document type. <button class="sm" data-act="reprocess" data-scope="uncategorized">Sort them again</button>` : ""}
      ${by.error ? ` · <button class="sm" data-act="reprocess" data-scope="errors">Retry ${by.error.toLocaleString()} errors</button>` : ""}</div></div>`}
    ${H("kinds") ? "" : `<div class="card"><b>Storage by type</b>${s.kinds.map(k => `<div class="bar-row"><span>${esc(KIND_LABEL[k.kind ?? ""] || k.kind || "(none)")}</span><span class="b"><i style="width:${(Number(k.bytes) / maxK * 100).toFixed(1)}%"></i></span><span class="small muted">${fmtBytes(k.bytes)}</span></div>`).join("")}</div>`}
    ${H("categories") ? "" : `<div class="card"><b>Categories</b><table>${s.categories.map(c => `<tr><td><a href="#/search?category=${encodeURIComponent(c.category === "(untagged)" ? "__none__" : c.category)}">${esc(c.category)}</a></td><td>${c.n.toLocaleString()}</td></tr>`).join("")}</table></div>`}
    ${s.errors.length && !H("errors") ? `<div class="card"><b>Recent errors</b> <span class="muted">(${(by.error || s.errors.length).toLocaleString()} total)</span><table>${s.errors.map(e => `<tr><td class="small">${esc(e.path)}</td><td class="small err">${esc(e.error)}</td></tr>`).join("")}</table></div>` : ""}`;
}

// OneNAS's own backups (the database and .env), made by the backup container
export function backupCard(b: Backups) {
  const st = b.status || {}, last = b.files[0];
  const when = (d: string) => fmtDateTime(d);
  const head = !b.online ? '<span class="err small">· backup service not running (run install.sh on the NAS once to add it)</span>'
    : st.state === "running" ? '<span class="small muted">· backing up now…</span>'
    : st.state === "failed" ? `<span class="err small">· last backup failed: ${esc(st.message || "")}</span>` : "";
  const age = last ? (Date.now() - new Date(`${last.day}T${last.time}`).getTime()) / 864e5 : null;
  return `<div class="card"><b>Backups of OneNAS</b> ${head}
    <div class="small" style="margin-top:4px">${last
      ? `Last: <b>${esc(last.day)} ${esc(last.time)}</b> (${fmtBytes(last.bytes)})${age !== null && age > 2 ? ' <span class="err">· more than 2 days old</span>' : ""} · ${b.count} kept (newest ${b.keep}), ${fmtBytes(b.total_bytes)} in all`
      : "No backups yet."} ${b.online ? '<button class="sm" data-act="backupNow">Back up now</button>' : ""}</div>
    ${last ? `<div class="small" style="margin-top:6px">${b.verify ? (b.verify.ok
        ? `<span class="chip">restore checked</span> ${esc(b.verify.file)} restored into a scratch database on ${when(b.verify.at ?? "")}, with ${Number(b.verify.items).toLocaleString()} file records.`
        : `<span class="chip due over">restore check failed</span> ${esc(b.verify.message || "")} (${when(b.verify.at ?? "")})`)
      : "The newest backup hasn't been test-restored yet."} ${b.online ? '<button class="sm" data-act="verifyNow">Test a restore now</button>' : ""}
      <span class="muted">Checked by itself every ${b.verify_days || 30} days.</span></div>` : ""}
    <div class="muted small" style="margin-top:4px">Every night at ${esc(String(b.hour))}:00: OneNAS's database (tags, summaries, filing history, settings) and its <code>.env</code>, into ${esc(b.dir)}. Your files aren't copied. Set <code>BACKUP_DIR</code> in <code>.env</code> to another disk so a failed drive can't take them too.${st.at && st.state === "done" ? ` Last run ${when(st.at)}.` : ""}</div></div>`;
}

// Each drive's SMART health, read by the health container
export function drivesCard(h: DriveHealth) {
  const st: Record<string, [string, string]> = { ok: ["Healthy", ""], warn: ["Needs attention", "due soon"], fail: ["Failing", "due over"], unknown: ["No health data", "lock"] };
  const row = (d: DriveHealth["drives"][number]) => `<a class="it drive" href="#/drives/${encodeURIComponent(d.key)}" title="Details"><div class="tn">${icon("drive")}</div><div class="grow">
      <div class="name">${esc(d.name)} <span class="chip ${st[d.status][1]}">${st[d.status][0]}</span></div>
      <div class="path">${[d.device, d.size && fmtBytes(d.size), d.serial && `serial …${d.serial}`, d.temp != null && `${d.temp}°C`, d.hours != null && `${Math.round(d.hours / 24).toLocaleString()} days powered on`, d.wear != null && `${d.wear}% worn`].filter(Boolean).map(esc).join(" · ")}</div>
      ${d.notes.length ? `<div class="small ${d.status === "fail" ? "err" : "muted"}" style="margin-top:4px">${d.notes.map(esc).join(" · ")}</div>` : ""}</div><span class="muted">${icon("arrow")}</span></a>`;
  const list = (ds: DriveHealth["drives"]) => `<div class="list" style="margin-top:8px">${ds.map(row).join("")}</div>`;
  const usb = h.drives.filter(d => d.usb), rest = h.drives.filter(d => !d.usb);          // headings only when there's something to tell apart
  const part = (title: string, ds: DriveHealth["drives"]) => ds.length ? `<h4 class="muted small" style="margin:12px 0 0">${title} (${ds.length})</h4>${list(ds)}` : "";
  return `<div class="card"><div class="row"><b class="grow">Drives</b>${h.online ? '<button class="sm" data-act="healthNow">Check now</button>' : ""}</div>
    ${h.drives.length ? (usb.length ? part(rest.every(d => d.usb === false) ? "Inside the NAS" : "Other drives", rest) + part("Connected by USB", usb) : list(h.drives))
      : `<div class="small muted" style="margin-top:4px">${esc(h.note || "No drive reports yet.")}</div>`}
    <div class="muted small" style="margin-top:6px">${h.checked ? `Checked ${fmtDateTime(h.checked)}. ` : ""}Click a drive for its full report. Read once an hour. A drive that needs attention or is failing sends an alert if "Disk" alerts are on.</div></div>`;
}

export function intakeCard(ib: Intake) {
  const o = ib.ocr || {};
  const inbox = ib.inbox ? `<a href="#/browse/${ib.inbox.split("/").map(encodeURIComponent).join("/")}">${esc(ib.inbox)}</a>: ${ib.in_inbox.toLocaleString()} file${ib.in_inbox === 1 ? "" : "s"} waiting${ib.auto_file ? " · auto-filing on" : ""}` : '<span class="muted">Inbox off</span>';
  const mail = !ib.mail_enabled ? '<span class="muted">Email import off</span>'
    : `Email: ${ib.mail_files.toLocaleString()} attachment${ib.mail_files === 1 ? "" : "s"} from ${ib.mail_emails.toLocaleString()} email${ib.mail_emails === 1 ? "" : "s"} · ${ib.mail_last ? "checked " + fmtDateTime(ib.mail_last) : "not checked yet"} <button class="sm" data-act="mailCheck">Check now</button>${ib.mail_error ? `<div class="err small">${esc(ib.mail_error)}</div>` : ""}`;
  const pdf = `Searchable PDFs: ${(o.done || 0).toLocaleString()} made${o.queued ? ` · ${o.queued.toLocaleString()} in line` : ""}${ocrFailedLine(ib)}${ib.pdf_unchecked ? ` · <button class="sm" data-act="searchableAll">Check ${ib.pdf_unchecked.toLocaleString()} PDFs for scans</button>` : ""}`;
  return `<div class="card"><b>Inbox</b> ${ib.online ? "" : '<span class="err small">· intake container not running</span>'}
    <div class="small" style="margin-top:4px;line-height:1.9">${inbox}<br>${mail}<br>${pdf}</div>${ocrFailedList(ib)}</div>`;
}

// PDFs that couldn't be made searchable: how many and why, then which ones
const ocrWhy = (f: Intake["ocr_failed"][number]) => f.lock ? "You skipped its password" : `Couldn't be converted: ${f.why || "no reason given"}`;
function ocrFailedLine(ib: Intake) {
  const locked = ib.ocr_failed.filter(f => f.lock).length, other = ib.ocr_failed.length - locked;
  return `${locked ? ` · ${locked} need${locked === 1 ? "s" : ""} a password` : ""}${other ? ` · <span class="err">${other} couldn't be converted</span>` : ""}`;
}
function ocrFailedList(ib: Intake) {
  const fs = ib.ocr_failed, locked = fs.filter(f => f.lock).length;
  if (!fs.length) return "";
  return `<details class="small" style="margin-top:4px"><summary>${fs.length === 1 ? "Which one, and why" : "Which ones, and why"}</summary>
    ${locked ? `<div class="muted" style="margin:6px 0">These are locked with a password, so OneNAS can't open them to add searchable text. The files themselves are fine.${canManage() ? " Click one to type its password, or to skip it." : ""}</div>` : ""}
    ${fs.map(f => `<div style="margin:6px 0"><a href="javascript:void 0" data-act="open" data-id="${f.id}" title="${esc(f.path)}">${esc(f.name)}</a>${f.lock === "ask" ? "" : `<div class="${f.lock ? "muted" : "err"}">${esc(ocrWhy(f))}</div>`}</div>`).join("")}</details>`;
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  searchableAll: () => guard(async () => {
    if (!confirm("Check every PDF and turn scans into searchable PDFs? Files that already have text are left alone. Each original is kept in _originals/. This runs in the background and can take hours on a big NAS.")) return;
    const r = await api<{ queued: number }>("/api/searchable/all", { method: "POST" }); toast(`${r.queued.toLocaleString()} PDFs queued`); viewStatus();
  }),
  mailCheck: () => guard(async () => { await api("/api/mail/check", { method: "POST" }); toast("Checking email…"); setTimeout(() => parseHash().route === "status" && viewStatus(), 8000); }),
  reprocess: el => guard(async () => { const r = await api<{ queued: number }>("/api/reprocess", { method: "POST", body: { scope: el.dataset.scope } }); toast(`Queued ${r.queued.toLocaleString()} files`); viewStatus(); }),
  verifyNow: () => guard(async () => { await api("/api/backups/verify", { method: "POST" }); toast("Restoring the newest backup into a scratch database. It takes a minute or so."); setTimeout(() => { if (location.hash.startsWith("#/status")) viewStatus(); else if (location.hash.startsWith("#/settings/")) backupsReload(); }, 20000); }),
  healthNow: () => guard(async () => { await api("/api/drives/check", { method: "POST" }); toast("Reading the drives. This takes up to a minute."); setTimeout(() => { if (location.hash.startsWith("#/status")) viewStatus(); else if (location.hash.startsWith("#/settings/")) backupsReload(); }, 45000); }),
  backupNow: () => guard(async () => { await api("/api/backups/run", { method: "POST" }); toast("Backing up. It takes a minute or so."); setTimeout(() => { renderSideFoot(); if (location.hash.startsWith("#/status")) viewStatus(); else if (location.hash.startsWith("#/settings/")) backupsReload(); }, 8000); }),
  undoBatch: el => guard(async () => {
    const n = Number(el.dataset.n), moved = !!el.dataset.moved, here = onPage("history");
    const back = (one: boolean) => moved ? (one ? "where it was" : "where they were") : one ? "to its old name" : "to their old names";
    if (!confirm(`Put the ${n > 1 ? `${n.toLocaleString()} ` : ""}${moved ? "moved" : "renamed"} file${n === 1 ? "" : "s"} back ${back(n === 1)}?`)) return;
    const r = await api<{ done: number; skipped: { id: number; reason: string }[] }>(`/api/moves/batch/${encodeURIComponent(el.dataset.b ?? "")}/undo`, { method: "POST" });
    toast(`${r.done.toLocaleString()} back ${back(r.done === 1)}${r.skipped.length ? `, ${r.skipped.length} skipped (${r.skipped[0].reason})` : ""}`, 5000);
    const left = new Set(r.skipped.map(x => x.id));
    historyUndone(m => m.batch === el.dataset.b && !left.has(m.id), here);
  }),
  undo: el => guard(async () => {
    const here = onPage("history"), r = await api<{ path: string }>(`/api/moves/${el.dataset.id}/undo`, { method: "POST" });
    toast("Undone"); historyUndone(m => m.id === Number(el.dataset.id), here);
    // What had been put back from the Trash went there again, which is a move of its own with its own Undo: the newest row, and not on the page yet
    if (here() && pathText(r.path) !== r.path) await viewHistory();
  }),
  historyOlder: el => guard(async () => { el.disabled = true; try { await historyPart(true); } finally { el.disabled = false; } }),
} satisfies Actions;
