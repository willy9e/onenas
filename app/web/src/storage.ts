// Drives & folders (Settings and the setup wizard): every volume on the NAS and whether OneNAS
// indexes it, folders to leave out, the drives and the RAID arrays and pools they're in. The pools
// also have a card on Status.
import { parseHash } from "./router";
import { drawPart } from "./settings";
import type { Actions, DriveChoice, Storage, StoragePool } from "./types";
import { $, $$, $maybe, api, copyText, esc, fmtBytes, fmtDateTime, guard, icon, toast } from "./dom";
import { S } from "./state";

const POOL_STATE: Record<string, [string, string]> = { healthy: ["Healthy", ""], checking: ["Checking", "due soon"], rebuilding: ["Rebuilding", "due soon"],
  degraded: ["Degraded", "due over"], inactive: ["Not running", "due over"], failed: ["Failed", "due over"] };

// Looking for OneNAS to be back with a new choice of drives: one wait at a time. After one that ran out, only another
// choice or a fresh page starts the next.
let wait: ReturnType<typeof setInterval> | undefined, ranOut = false;

// The NAS's list as the table was drawn from it: what's ticked and typed there is a change to that one, whatever S.stor has heard since
let drawn: DriveChoice[] = [];

/** What the page shows. A choice of drives that's still being applied is waited for, whoever made it and when. */
export async function loadStorage() {
  S.stor = await api<Storage>("/api/storage").catch(() => null);
  if (S.stor && !S.stor.pending) ranOut = false;
  if (S.stor?.pending && !S.stor.error && S.stor.updater && !wait && !ranOut) waitForRestart();
}

function poolRow(p: StoragePool) {
  const [label, cls] = POOL_STATE[p.state] ?? [p.state, "due soon"];
  const drives = p.drives.map(d => `<span class="chip ${d.state === "failed" ? "due over" : d.state === "spare" ? "lock" : ""}">${esc(d.disk)}${d.state !== "active" ? ` · ${esc(d.state)}` : ""}</span>`).join(" ");
  const missing = p.want != null && p.have != null && p.have < p.want ? p.want - p.have : 0;
  const act = p.progress != null ? `${p.action === "recovery" ? "Rebuilding" : p.action === "reshape" ? "Reshaping" : "Checking"} ${p.progress.toFixed(1)}%${p.finish_min != null ? `, about ${p.finish_min > 90 ? `${(p.finish_min / 60).toFixed(1)} hours` : `${Math.round(p.finish_min)} minutes`} left` : ""}` : "";
  return `<div class="it"><div class="tn">${icon("drive")}</div><div class="grow">
      <div class="name">${esc(p.name)} <span class="muted small">${esc(p.level)}</span> <span class="chip ${cls}">${label}</span></div>
      <div class="path">${[p.kind === "mdadm" ? "Software RAID (mdadm)" : p.kind === "btrfs" ? "btrfs" : "ZFS", p.size && fmtBytes(p.size), p.volumes.length && `holds ${p.volumes.join(", ")}`].filter(Boolean).map(x => esc(x)).join(" · ")}</div>
      ${drives ? `<div class="small" style="margin-top:4px">${drives}</div>` : ""}
      ${act ? `<div class="sfbar" style="margin-top:6px"><i style="width:${(p.progress ?? 0).toFixed(1)}%"></i></div><div class="small muted">${esc(act)}</div>` : ""}
      ${missing ? `<div class="small err" style="margin-top:4px">${missing} drive${missing === 1 ? " is" : "s are"} missing. The data is still there, but another failure ${p.level.startsWith("RAID 6") && missing === 1 ? "would leave no spare copy" : "could lose it"}. Replace the drive and repair the pool in your NAS's own storage manager.</div>` : ""}
      ${p.errors ? `<div class="small err" style="margin-top:4px">${p.errors.toLocaleString()} read or write errors recorded by btrfs.</div>` : ""}</div></div>`;
}

/** Status: the RAID arrays and pools, and their health */
export function poolsCard(st: Storage | null) {
  if (!st || !st.available) return "";
  return `<div class="card"><div class="row"><b class="grow">Storage pools</b><a class="small" href="#/settings/drives">Drives & folders</a></div>
    ${st.pools.length ? `<div class="list" style="margin-top:8px">${st.pools.map(poolRow).join("")}</div>`
      : `<div class="small muted" style="margin-top:4px">No RAID arrays or pools found: ${st.disks.length > 1 ? "each volume is on drives of its own, without a second copy" : "the volume is on one drive"}. A drive failure would lose what's on it, so keep a backup (Settings → Backups → Your files off-site).</div>`}
    <div class="muted small" style="margin-top:6px">Read from the NAS every few minutes. OneNAS only watches pools; create, grow and repair them in your NAS's own storage manager. A degraded pool sends an alert if alerts for “Trouble with the disks” are on.</div></div>`;
}

/** A volume's boxes in the table: its tick, and its folder's name, which can be typed while it's ticked */
const tickBox = (path = "") => $maybe<HTMLInputElement>(`#drvtable input[data-drv="${CSS.escape(path)}"]`);
const nameBox = (path = "") => $maybe<HTMLInputElement>(`#drvtable input[data-drvname="${CSS.escape(path)}"]`);
const nameGoesWith = (tick: HTMLInputElement) => { const n = nameBox(tick.dataset.drv); if (n) n.disabled = !tick.checked; };

/** The list as the table has it. A drive that isn't connected gives its folder up to a volume that's ticked under the same name: a stick
 *  is often mounted somewhere else when it's plugged in again, and the NAS, which goes by the names, takes each of them once. */
function chosen(): DriveChoice[] {
  const all = $$<HTMLInputElement>("#drvtable input[data-drv]").filter(c => c.checked).map(c => {
    const n = nameBox(c.dataset.drv);
    // a row without a box for the name (the volume can't be chosen any more, only be taken off) keeps the one the NAS has
    return { path: c.dataset.drv ?? "", name: (n?.value ?? drawn.find(d => d.path === c.dataset.drv)?.name ?? "").trim(), away: !!n?.readOnly };
  });
  return all.filter(d => !d.away || !all.some(o => !o.away && o.name === d.name)).map(({ path, name }) => ({ path, name }));
}

const same = (a: DriveChoice[], b: DriveChoice[]) => JSON.stringify([...a].sort((x, y) => x.path.localeCompare(y.path))) === JSON.stringify([...b].sort((x, y) => x.path.localeCompare(y.path)));

/** What becomes of a choice that's being applied, on the note about it */
const whatNext = (st: Storage) => !st.updater ? "This needs OneNAS's updater service, which isn't running: run install.sh on the NAS once."
  : wait ? "This page reloads by itself." : "It's taking longer than it should. Reload this page to look again, or press “Index the ticked volumes” to ask once more.";

/** Programs' own folders and files, which scans leave out (app/onenas/appfiles.py) */
function appFilesHTML() {
  const on = S.st?.values.app_files !== false, keep = S.st?.values.app_files_keep ?? [], a = S.stor?.app_files, list = (a?.folders ?? []).filter(f => !keep.includes(f.path));
  return `<h3>Files that belong to apps</h3>
    <div class="field"><label>A Mac's Library folder in a backup, Python installs, hidden folders, the data of apps on the NAS</label>
      <select data-k="app_files" data-bool="1"><option value="true" ${on ? "selected" : ""}>Leave them out of search, tags and filing</option><option value="false" ${on ? "" : "selected"}>Index them like everything else</option></select></div>
    <p class="small muted" style="margin-top:-4px">Nothing on the disk changes. Photos and documents in an app's folder on the NAS stay, and so does any file whose details you've edited or that's in an album.</p>
    ${on && a && (a.count || a.files) ? `<details class="small" style="margin-bottom:14px"><summary>The last scan left out ${a.count.toLocaleString()} folder${a.count === 1 ? "" : "s"} and ${a.files.toLocaleString()} single file${a.files === 1 ? "" : "s"}</summary>
      <div class="list" style="margin-top:8px">${list.map(f => `<div class="it"><div class="grow"><div class="name">${esc(f.path)}</div><div class="path">${esc(f.why)}</div></div><button class="sm" data-act="drvKeep" data-v="${esc(f.path)}">Index it anyway</button></div>`).join("")}</div>
      ${a.count > a.folders.length ? `<div class="muted" style="margin-top:6px">The first ${a.folders.length} are shown.</div>` : ""}</details>` : ""}
    <div class="field"><label>App folders to index anyway (one per line)</label><textarea data-k="app_files_keep" data-list="lines" id="appkeep" rows="2">${esc(keep.join("\n"))}</textarea></div>`;
}

/** Settings → Drives & folders, and the wizard's step */
export function drivesHTML() {
  const st = S.stor;
  // From the settings when the drives couldn't be read: drawn empty, the box would be saved empty
  const out = st?.exclude_folders ?? S.st?.values.exclude_folders ?? [];
  const exclField = `<h3>Folders to leave out</h3>
    <div class="field"><label>Folders OneNAS doesn't index (one per line, from the top of the main folder or a drive, like <code>Backups/Old laptop</code>)</label>
      <textarea data-k="exclude_folders" data-list="lines" id="exclf" rows="4" placeholder="Downloads&#10;Backups/Old laptop">${esc(out.join("\n"))}</textarea>
      ${(S.st?.top_folders || []).length ? `<div class="small muted" style="margin:6px 0 4px">Tap a folder to leave it out:</div><div class="chips">${(S.st?.top_folders ?? []).filter(f => !out.includes(f)).map(f => `<button class="chip" data-act="drvExclude" data-v="${esc(f)}">+ ${esc(f)}</button>`).join("")}</div>` : ""}</div>
    <p class="small muted" style="margin-top:-4px">Files already indexed in a folder you leave out drop out of search and Browse at the next scan. The tags, details and reminders you gave them, their places in albums and their earlier versions are gone for good then, also if you take the folder back in. Nothing on the disk changes. To skip names wherever they are (like <code>node_modules</code>), use ${parseHash().route === "setup" ? "the Organizing step" : "Scanning, further down"}.</p>${appFilesHTML()}`;
  if (!st || !st.available) return `<p class="small muted">${st && !st.available ? "The list of drives comes from OneNAS's drive health service, which hasn't reported yet (or is turned off with DRIVE_HEALTH=off). If you just installed or updated, give it a minute. If it's still empty, run install.sh on the NAS once to add the service." : "Couldn't load the drives."} ${st ? '<button class="sm" data-act="drvRefresh">Check again</button>' : ""}</p>
    ${st?.main ? `<p class="small">The main folder is <code>${esc(st.main)}</code>.</p>` : ""}${exclField}`;
  const sys = st.volumes.filter(v => v.system), showSys = !!S._drvSys;
  const vols = st.volumes.filter(v => showSys || !v.system);
  const rows = vols.map(v => {
    const used = v.total && v.free != null ? v.total - v.free : null;
    const pct = v.total && used != null ? used / v.total * 100 : 0;
    const can = v.indexed === "no" || v.indexed === "added";
    const on = v.indexed !== "no";
    const off = st.offline.includes(v.name) && v.indexed === "added";
    // On the list since before the main folder was moved (NAS_ROOT), and inside it now, or the volume it's on: it can't be chosen any more,
    // only be taken off. With a plain tick it wasn't in the list Save reads from the boxes, and every Save asked whether to stop indexing it.
    const stuck = !can && st.drives.some(d => d.path === v.path);
    return `<tr><td>${can || stuck ? `<input type="checkbox" data-drv="${esc(v.path)}" aria-label="Index ${esc(v.path)}" ${v.indexed === "added" || stuck ? "checked" : ""}>` : `<span title="${esc(v.how)}">${on ? "✓" : ""}</span>`}</td>
      <td><b>${esc(v.path)}</b>${v.label ? ` <span class="muted small">${esc(v.label)}</span>` : ""}${v.removable ? ' <span class="chip">USB</span>' : ""}${off ? ' <span class="chip due over">not connected</span>' : ""}
        <div class="small muted">${v.system ? `<span class="err">System volume.</span> ${esc(v.system)} · ` : ""}${esc(v.how)}${v.also.length ? ` · also at ${v.also.slice(0, 3).map(esc).join(", ")}` : ""}${v.disks.length ? ` · on ${v.disks.map(esc).join(", ")}` : ""} · ${esc(v.fstype)}</div>
        ${stuck ? `<div class="small">On the list as the folder “${esc(v.name)}” since before the main folder was moved. It can't be indexed as a folder of its own any more: untick it to take it off the list.</div>` : ""}
        ${v.other ? `<button class="sm" style="margin-top:4px" data-act="drvOther" data-v="${esc(v.path)}">It's the new “${esc(v.name)}”</button>` : ""}</td>
      <td class="small">${v.total ? `${fmtBytes(used)} of ${fmtBytes(v.total)}<div class="sfbar ${pct > 90 ? "full" : ""}"><i style="width:${pct.toFixed(1)}%"></i></div>` : ""}</td>
      <td>${can ? `<input data-drvname="${esc(v.path)}" value="${esc(v.name)}" maxlength="48" aria-label="Folder name for ${esc(v.path)}" style="max-width:170px" ${v.indexed === "added" ? "" : "disabled"}>`
        : v.indexed === "inside" && v.rel ? ((st.exclude_folders.includes(v.rel)) ? '<span class="small muted">Left out</span>' : `<button class="sm" data-act="drvExclude" data-v="${esc(v.rel)}">Leave it out</button>`) : ""}</td></tr>`;
  }).join("");
  drawn = st.drives;
  // A drive on the list that the NAS doesn't have right now (unplugged, or not mounted yet) isn't among its volumes, but
  // it needs a row: Save sends the list as the rows have it, and OneNAS forgets the files of a drive that's left off.
  // Its folder keeps its name till it's back, or OneNAS would look for its files under another.
  const away = st.drives.filter(d => !st.volumes.some(v => v.path === d.path)).map(d => `<tr><td><input type="checkbox" data-drv="${esc(d.path)}" aria-label="Index ${esc(d.path)}" checked></td>
      <td><b>${esc(d.path)}</b> <span class="chip due over">not connected</span>
        <div class="small muted">Indexed as the folder “${esc(d.name)}”. Its files stay in search and Browse while it's away.</div></td>
      <td></td>
      <td><input data-drvname="${esc(d.path)}" value="${esc(d.name)}" aria-label="Folder name for ${esc(d.path)}" style="max-width:170px" readonly title="Connect it to give its folder another name"></td></tr>`).join("");
  const disks = st.disks.map(d => `<div class="it"><div class="tn">${icon("drive")}</div><div class="grow"><div class="name">${esc(d.model || d.name)} <span class="muted small">${esc(d.kind)}${d.usb ? " · USB" : ""}</span></div>
      <div class="path">${[d.name, d.size && fmtBytes(d.size), d.serial && `serial …${d.serial.slice(-4)}`, d.pools.length && `in ${d.pools.join(", ")}`, d.volumes.length && `holds ${d.volumes.join(", ")}`].filter(Boolean).map(x => esc(x)).join(" · ")}</div></div>
      ${d.serial ? `<a class="small" href="#/drives/${encodeURIComponent(d.serial)}">Health</a>` : ""}</div>`).join("");
  return `<p class="small muted">The main folder is <code>${esc(st.main)}</code> (NAS_ROOT in .env). Tick another volume to index it too: it appears in Browse as a folder of that name at the top, and moving files between it and the rest works like any other move. Changing which volumes are indexed restarts OneNAS for a moment.</p>
    ${st.pending && st.error ? `<div class="small warn-note" style="margin-bottom:12px">OneNAS couldn't restart with your choice of drives. This is what went wrong:
      <div class="upd-log"><pre>${esc(st.error)}</pre></div>
      <div style="margin-top:8px">Press “Index the ticked volumes” to try again. The end of the update log has more: Settings → Updates → Details, or <code>state/update.log</code> in OneNAS's folder on the NAS.</div></div>`
      : st.pending ? `<p class="small warn-note">Applying your choice of drives: OneNAS restarts once to mount them. <span id="drvwait">${whatNext(st)}</span></p>` : ""}
    <table id="drvtable" class="drvtable"><thead><tr><th>Index</th><th>Volume</th><th>Space</th><th>Folder name</th></tr></thead><tbody>${rows + away || `<tr><td colspan="4" class="muted small">No volumes found.</td></tr>`}</tbody></table>
    <div class="row wrap" style="margin:8px 0 14px"><button class="sm primary" data-act="drvApply">Index the ticked volumes</button><button class="sm" data-act="drvRefresh">Look again</button><button class="sm" data-act="drvDetails" title="For a bug report when a volume is missing or looks wrong: mount points, device names and sizes. No file names.">Copy details</button>
      <span class="small muted">${st.checked ? `Checked ${fmtDateTime(st.checked)}` : ""}</span></div>
    ${sys.length ? `<details class="small" style="margin:-6px 0 14px" ${showSys ? "open" : ""}><summary>Advanced: ${sys.length} system volume${sys.length === 1 ? "" : "s"} ${showSys ? "shown in the list" : "not shown"}</summary>
      <p class="warn-note" style="margin:8px 0">These hold the NAS's own system, not your files: ${sys.slice(0, 6).map(v => `<code>${esc(v.path)}</code>`).join(", ")}${sys.length > 6 ? "…" : ""}. Indexing one fills search with thousands of system files, and moving, renaming or deleting them from OneNAS can stop the NAS from starting. Leave them alone unless you know you need one.</p>
      <button class="sm" data-act="drvSys">${showSys ? "Hide them again" : "Show them in the list anyway"}</button></details>` : ""}
    ${exclField}
    <h3>Drives</h3><div class="list">${disks || '<div class="muted small">None found.</div>'}</div>
    ${st.pools.length ? `<h3>RAID and pools</h3><div class="list">${st.pools.map(poolRow).join("")}</div>` : ""}
    <p class="small muted">OneNAS reads how the drives are set up; it doesn't create or change RAID. Do that in your NAS's own storage manager.</p>`;
}

/** The boxes in the table that were changed and aren't on the NAS yet */
const touched = () => $$<HTMLInputElement>("#drvtable input").filter(i => i.type === "checkbox" ? i.checked !== i.defaultChecked : i.value.trim() !== i.defaultValue);

/** Whether anything on the page was changed and isn't on the NAS yet: the folders to leave out, or the table */
const typed = () => { const t = $maybe<HTMLTextAreaElement>("#exclf"); return !!t && (t.value !== t.defaultValue || touched().length > 0); };

/** The page drawn again where it is, if it's still the one that's open. What was changed on it and isn't on the NAS yet stays as it was put. */
function redraw() {
  const was = $maybe<HTMLTextAreaElement>("#exclf");
  if (!was) return;
  const keep = was.value !== was.defaultValue, mine = touched(), here = document.activeElement;
  const twin = (i: HTMLInputElement) => i.dataset.drv ? tickBox(i.dataset.drv) : nameBox(i.dataset.drvname);      // the same box, if its row is still there
  drawPart("drives", drivesHTML);
  if (keep) $("#exclf").replaceWith(was);
  for (const i of mine) {
    const now = twin(i);
    if (now?.type === "checkbox") { now.checked = i.checked; nameGoesWith(now); }
    else if (now && !now.readOnly) now.value = i.value;
  }
  if (here === was) $("#exclf").focus();
  else if (here instanceof HTMLInputElement) twin(here)?.focus();
}

/** Saving the page also applies a changed choice of volumes */
export async function saveDrivesIfChanged() {
  if (!$maybe("#drvtable") || !S.stor) return;
  const want = chosen();
  if (!same(want, drawn)) await applyDrives(want);
}

const listed = (names: string[]) => names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

/** The question before a list that makes OneNAS forget files, or "" when it wouldn't. It goes by the folders' names: what it
 *  knows under one that's no longer on the list is gone at once (the iPhone app asks the same). A stick that's mounted somewhere
 *  else since it was plugged in again keeps its files when it's added there under its old name. But two drives can have the same
 *  label, and only the person knows whether it's that one: the next scan forgets the files that aren't on it. */
function forgets(want: DriveChoice[]) {
  const off = drawn.filter(d => !want.some(w => w.path === d.path || w.name === d.name)).map(d => d.name);
  const renamed = drawn.flatMap(d => want.filter(now => now.path === d.path && now.name !== d.name).map(now => ({ from: d.name, to: now.name })));
  const moved = drawn.filter(d => !want.some(w => w.path === d.path)).flatMap(d => want.filter(now => now.name === d.name).map(now => ({ ...d, to: now.path })));
  if (!off.length && !renamed.length && !moved.length) return "";
  const one = off.length === 1;
  return [off.length ? `Stop indexing ${listed(off)}?` : renamed.length === 1 ? `Rename ${renamed[0].from} to ${renamed[0].to}?` : renamed.length ? `Rename ${renamed.length} folders?` : "",
    off.length ? `OneNAS forgets the files on ${one ? "it" : "them"} at once: they leave search and Browse, with their tags and what else OneNAS knows about them. Nothing on the ${one ? "drive itself" : "drives themselves"} changes.` : "",
    ...renamed.map(r => `The files on ${r.from} are read in again as ${r.to}, and OneNAS forgets their tags and what else it knew about them under the old name.`),
    ...moved.map(m => `Is ${m.to} the drive that was at ${m.path}? Then it goes on as ${m.name}, and its files keep their tags.\n\nIf it's another one, press Cancel and give its folder another name: OneNAS would forget the files it knows as ${m.name}, with their tags.`)].filter(Boolean).join("\n\n");
}

async function applyDrives(want: (DriveChoice & { other?: boolean })[]) {
  for (const d of want) if (!d.name) throw new Error(`Give ${d.path} a folder name`);
  // The NAS takes no list with a volume that's inside the main folder now, or that the main folder is on: said here, in words that say what to do
  const stuck = want.find(d => S.stor?.volumes.some(v => v.path === d.path && v.indexed !== "no" && v.indexed !== "added"));
  if (stuck) throw new Error(`${stuck.path} can't be indexed as a folder of its own any more. Untick it, then press the button again.`);
  const risky = want.filter(d => S.stor?.volumes.some(v => v.path === d.path && v.system));
  if (risky.length && !confirm(`${risky.map(d => d.path).join(", ")} ${risky.length === 1 ? "looks like a system volume" : "look like system volumes"}. Indexing system files can't help you find anything, and moving or deleting them from OneNAS can stop the NAS from starting. Index anyway?`)) return;
  const ask = forgets(want);
  if (ask && !confirm(ask)) return;
  // The whole list is sent, and what was asked goes by the one this page shows. A volume that was added somewhere else meanwhile, with the
  // iPhone app say, is in neither: OneNAS would forget its files again, and nobody was asked. (If it's what was chosen here, all is well.)
  const now = await api<Storage>("/api/storage");
  if (!same(now.drives, drawn) && !same(now.drives, want)) {
    S.stor = now; redraw();
    throw new Error("The volumes were changed somewhere else meanwhile. Check the list as it is now, then press the button again.");
  }
  await api("/api/storage/drives", { method: "POST", body: { drives: want } });
  toast("Restarting OneNAS to mount the drives…", 5000);
  await loadStorage();
  waitForRestart();
  redraw();
}

function waitForRestart() {
  clearInterval(wait); ranOut = false;
  let n = 0;
  const mine = wait = setInterval(async () => {
    const last = ++n > 60;
    const st = await api<Storage>("/api/storage").catch(() => null);
    if (wait !== mine || (!last && (!st || (st.pending && !st.error)))) return;          // not yet, or a look that was quicker has seen to it
    clearInterval(mine); wait = undefined;
    if (st) S.stor = st;
    if (st && !st.pending) {
      toast("Drives are ready. They'll be scanned now.");
      await api("/api/scan", { method: "POST" }).catch(() => null);
      if (typed()) redraw();
      else if ($maybe("#exclf")) location.reload();                       // this page is open, even if it couldn't list the drives
      return;
    }
    if (st?.error) { toast("OneNAS couldn't restart with the drives. Settings → Drives & folders says why."); redraw(); return; }
    ranOut = true;
    toast("Still waiting for the drives. Check again in a minute.");
    const note = $maybe("#drvwait"); if (note && S.stor) note.textContent = whatNext(S.stor);
  }, 5000);
}

export const actions: Actions = {
  drvKeep: el => { const t = $<HTMLTextAreaElement>("#appkeep"), v = el.dataset.v ?? ""; const cur = t.value.split("\n").map(x => x.trim()).filter(Boolean); if (!cur.includes(v)) cur.push(v); t.value = cur.join("\n"); el.closest(".it")?.remove(); toast("Added. Save to apply at the next scan."); },
  drvApply: el => guard(async () => {
    el.disabled = true;                          // a second click would find the new folder made already and call its name taken
    try { await applyDrives(chosen()); } finally { el.disabled = false; }
  }),
  // Another disk is where a volume on the list was: it's the one to go on with (a stick that was replaced, or formatted anew)
  drvOther: el => guard(async () => {
    const d = drawn.find(x => x.path === el.dataset.v);
    if (!d || !confirm(`Go on with the disk that's at ${d.path} now as ${d.name}?\n\nOneNAS reads it in under that name. What it knows of the files that aren't on this disk is forgotten, with their tags. Nothing on either disk changes.\n\nIf the other one is only away for now, press Cancel: its files stay in search and Browse until it's back.`)) return;
    await applyDrives(drawn.map(x => x === d ? { ...x, other: true } : x));
  }),
  drvDetails: () => guard(async () => { const d = await api<{ text: string }>("/api/storage/details"); await copyText(d.text, "Copied. Paste it into an issue on GitHub if a volume is missing or looks wrong."); }),
  drvSys: () => { S._drvSys = !S._drvSys; redraw(); },
  drvRefresh: () => guard(async () => { await api("/api/storage/refresh", { method: "POST" }); toast("Looking at the drives…"); setTimeout(() => guard(async () => { await loadStorage(); redraw(); }), 6000); }),
  drvExclude: el => { const t = $<HTMLTextAreaElement>("#exclf"), v = el.dataset.v ?? ""; const cur = t.value.split("\n").map(x => x.trim()).filter(Boolean); if (!cur.includes(v)) cur.push(v); t.value = cur.join("\n"); el.remove(); toast("Added. Save to apply."); },
};

// Ticking a volume turns on its name box
document.addEventListener("change", e => {
  const c = e.target as HTMLInputElement;
  if (c.matches?.("#drvtable input[data-drv]")) nameGoesWith(c);
});
