// Keeping files safe: the bit-rot check and earlier versions of documents
import type { Actions, FileVersion, Integrity, Item, VersionsSummary } from "./types";
import { $, $maybe, api, esc, fmtBytes, fmtDate, fmtDateTime, guard, icon, toast } from "./dom";
import { ago } from "./analytics";
import { openPreview, stillOpen } from "./preview";
import { can, mayOpen } from "./router";
import { V, yesNo } from "./settings";
import { S } from "./state";

/** Status: how far the bit-rot check has got, and any file it found changed by itself */
export function integrityCard(g: Integrity) {
  if (!g.on) return `<div class="card"><b>Bit-rot check</b> <span class="muted small">· off (Settings → Backups)</span></div>`;
  const pct = g.files ? Math.round(g.checked / g.files * 100) : 100;
  return `<div class="card ${g.issues.length ? "intg" : ""}" id="intgcard"><div class="row"><b class="grow">Bit-rot check</b>${g.issues.length ? `<span class="chip due over">${g.issues.length} problem${g.issues.length === 1 ? "" : "s"}</span>` : '<span class="chip">no problems</span>'}</div>
    <div class="small" style="margin-top:4px">${g.checked.toLocaleString()} of ${g.files.toLocaleString()} files (${pct}%) re-read and matched in the last ${g.days} days${g.last ? ` · last ${ago(g.last)}` : ""}.
      <span class="muted">Each file is re-read every ${g.days} days, slowly, and compared with how it was when OneNAS first read it. A file that changed while its size and date didn't was damaged, not edited.</span></div>
    ${g.issues.length ? `<div class="list" style="margin-top:8px">${g.issues.map(x => `<div class="it"><div class="grow"><div class="name">${x.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${x.item_id}">${esc(x.path)}</a>` : esc(x.path)}</div>
        <div class="path">Found ${fmtDate(x.found_at)}${x.size != null ? ` · ${fmtBytes(x.size)}` : ""} · ${x.unreadable ? "can't be read · " : ""}${x.has_good_copy ? "OneNAS has a good copy" : "no copy kept: restore it from your backup"}</div></div>
        <div class="row" style="gap:6px">${x.has_good_copy ? `<button class="sm primary" data-act="intgRestore" data-id="${x.id}">Put back the good copy</button>` : ""}
          <button class="sm" data-act="intgAccept" data-id="${x.id}" title="${x.unreadable ? "You've put a good copy in its place" : "You changed it with something that kept its date"}">It's fine</button></div></div>`).join("")}</div>
      <p class="small muted" style="margin-top:8px">More than one or two of these, or new ones every month, usually means a disk or memory is failing: check Drives below and the NAS's own disk health.</p>` : ""}</div>`;
}

/** What the check found of its files: they changed without being saved, or the disk doesn't give them back */
const found = (g: Integrity) => { const n = g.issues.filter(x => x.unreadable).length; return !n ? "changed by itself" : n === g.issues.length ? "can't be read" : "changed by itself or can't be read"; };

/** Home: a line in Storage & backups when the check found something */
export const integrityHomeRow = (g: Integrity | null) => g && g.issues.length
  ? `<div class="hrow">${icon("shield")}<span class="grow"><b class="warnt">${g.issues.length} file${g.issues.length === 1 ? "" : "s"} ${found(g)}</b></span><a class="small" href="#/status">See</a></div>` : "";

/** A file's details: its kept versions */
export const versionsHTML = (it: Item) => (it.versions ?? 0) > 1
  ? `<h3>Earlier versions <span class="muted small">${(it.versions ?? 1) - 1}</span></h3><div id="pvver"><button class="sm" data-act="verShow" data-id="${it.id}">Show them</button></div>` : "";

export const damagedHTML = (it: Item) => it.damaged
  ? `<div class="note small err">${icon("shield")} The bit-rot check found this file changed without being saved, or couldn't read it: a sign of damage.${mayOpen("status") ? ' <a href="#/status">See Status</a>.' : ""}</div>` : "";

/** Settings → Backups: the bit-rot check and versions */
export function safetyHTML(vs: VersionsSummary | null) {
  return `<div class="grid2"><div class="field"><label>Re-check every file's contents every (days; 0 turns it off)</label>
      <input type="number" min="0" max="365" data-k="integrity_days" data-num="1" value="${V("integrity_days") ?? 30}" style="max-width:140px"></div></div>
    <p class="small muted">Reads slowly in the background so it never slows the NAS down. Files over 64 MB are checked in three places, as when they were first read.</p>
    <h3>Lots of changes at once</h3>
    <div class="grid2"><div class="field"><label>Alert when this many files change or disappear within an hour (0 turns it off)</label>
      <input type="number" min="0" max="100000" data-k="mass_change" data-num="1" value="${V("mass_change") ?? 200}" style="max-width:140px"></div></div>
    <div class="grid2"><div class="field"><label>And when that happens</label>${yesNo("hold_on_change", "Hold the off-site copy and clean-ups until I say", "Only alert me")}</div></div>
    <p class="small muted">Ransomware and syncs gone wrong change many files fast; names ransomware uses (<code>.locked</code>, <code>.encrypted</code>, “HOW_TO_DECRYPT”) alert you whatever the count. See <a href="#/changes">What changed</a>.</p>
    <h3>Earlier versions of documents</h3>
    <div class="grid2"><div class="field"><label>Keep earlier versions</label>${yesNo("versions", "Yes, of PDFs and Office documents", "No")}</div>
      <div class="field"><label>Versions to keep of each file</label><input type="number" min="1" max="100" data-k="versions_keep" data-num="1" value="${V("versions_keep") ?? 10}"></div>
      <div class="field"><label>Leave out documents bigger than (MB)</label><input type="number" min="1" max="500" data-k="versions_max_mb" data-num="1" value="${V("versions_max_mb") ?? 25}"></div></div>
    <p class="small muted">${vs ? `${vs.versions.toLocaleString()} versions of ${vs.files.toLocaleString()} files take ${fmtBytes(vs.bytes)}, in <code>.onenas-versions</code> in your NAS folder. ` : ""}Each content is stored once, so a file in two places or a version that comes back costs nothing extra. Open or put back a version from a file's details.</p>`;
}

// What these buttons and links do (see events.ts)
export const actions = {
  verShow: el => guard(async () => {
    const id = Number(el.dataset.id), vs = await api<FileVersion[]>(`/api/items/${id}/versions`);
    if (!stillOpen(id)) return;             // another file's details are open by now: its versions aren't these, and Put back is for this one
    $("#pvver").innerHTML = `<div class="list verlist">${vs.map(v => `<div class="it"><div class="grow"><div class="name small">${v.current ? "<b>Now</b>" : `Saved ${fmtDateTime(v.saved_at)}`}</div>
        <div class="path">${fmtBytes(v.size)}${v.mtime ? ` · dated ${fmtDateTime(v.mtime)}` : ""}</div></div>
        ${v.current ? "" : `<a class="btn sm" href="/api/items/${id}/versions/${v.id}/file" target="_blank" rel="noopener">${icon("eye")} Open</a>${can("organize", S.current?.path) ? `<button class="sm" data-act="verRestore" data-id="${id}" data-v="${v.id}">Put back</button>` : ""}`}</div>`).join("")}</div>`;
  }),
  verRestore: el => guard(async () => {
    if (!confirm("Put this version back? The file as it is now is kept as a version too, so you can undo it.")) return;
    const id = Number(el.dataset.id);
    await api(`/api/items/${id}/versions/${el.dataset.v}/restore`, { method: "POST" });
    toast("Put back"); if (stillOpen(id)) await openPreview(id);
  }),
  intgRestore: el => guard(async () => {
    if (!confirm("Put back the good copy OneNAS kept? The damaged file is replaced.")) return;
    await api(`/api/integrity/${el.dataset.id}/restore`, { method: "POST" }); toast("Good copy put back"); refreshIntegrity();
  }),
  intgAccept: el => guard(async () => {
    if (!confirm("Mark this file as changed on purpose? Its contents now become the ones it's checked against.")) return;
    await api(`/api/integrity/${el.dataset.id}/accept`, { method: "POST" }); refreshIntegrity();
  }),
} satisfies Actions;

async function refreshIntegrity() {
  const g = await api<Integrity>("/api/integrity"), card = $maybe("#intgcard");
  if (card) card.outerHTML = integrityCard(g);
}
