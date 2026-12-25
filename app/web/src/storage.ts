// Drives & folders (Settings and the setup wizard): every volume on the NAS and whether OneNAS
// indexes it, folders to leave out, the drives and the RAID arrays and pools they're in. The pools
// also have a card on Status.
import type { Actions, DriveChoice, Storage, StoragePool } from "./types";
import { $, $$, $maybe, api, copyText, esc, fmtBytes, fmtDateTime, guard, icon, toast } from "./dom";
import { S } from "./state";

const POOL_STATE: Record<string, [string, string]> = { healthy: ["Healthy", ""], checking: ["Checking", "due soon"], rebuilding: ["Rebuilding", "due soon"],
  degraded: ["Degraded", "due over"], inactive: ["Not running", "due over"], failed: ["Failed", "due over"] };

export async function loadStorage() { S.stor = await api<Storage>("/api/storage").catch(() => null); }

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
    <div class="muted small" style="margin-top:6px">Read from the NAS every few minutes. OneNAS only watches pools; create, grow and repair them in your NAS's own storage manager. A degraded pool sends an alert if "Disk" alerts are on.</div></div>`;
}

const chosen = (): DriveChoice[] => $$<HTMLInputElement>("#drvtable input[data-drv]").filter(c => c.checked).map(c => ({
  path: c.dataset.drv ?? "", name: ($maybe<HTMLInputElement>(`#drvtable input[data-drvname="${CSS.escape(c.dataset.drv ?? "")}"]`)?.value ?? "").trim() }));

const same = (a: DriveChoice[], b: DriveChoice[]) => JSON.stringify([...a].sort((x, y) => x.path.localeCompare(y.path))) === JSON.stringify([...b].sort((x, y) => x.path.localeCompare(y.path)));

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
  const excl = (st?.exclude_folders ?? []).join("\n");
  const exclField = `<h3>Folders to leave out</h3>
    <div class="field"><label>Folders OneNAS doesn't index (one per line, from the top of the main folder or a drive, like <code>Backups/Old laptop</code>)</label>
      <textarea data-k="exclude_folders" data-list="lines" id="exclf" rows="4" placeholder="Downloads&#10;Backups/Old laptop">${esc(excl)}</textarea>
      ${(S.st?.top_folders || []).length ? `<div class="small muted" style="margin:6px 0 4px">Tap a folder to leave it out:</div><div class="chips">${(S.st?.top_folders ?? []).filter(f => !(st?.exclude_folders ?? []).includes(f)).map(f => `<button class="chip" data-act="drvExclude" data-v="${esc(f)}">+ ${esc(f)}</button>`).join("")}</div>` : ""}</div>
    <p class="small muted" style="margin-top:-4px">Files already indexed in a folder you leave out drop out of search and Browse at the next scan. Nothing on the disk changes. To skip names wherever they are (like <code>node_modules</code>), use Settings → Rules → Organizing.</p>${appFilesHTML()}`;
  if (!st || !st.available) return `<p class="small muted">${st && !st.available ? "The list of drives comes from OneNAS's drive health service, which hasn't reported yet (or is turned off with DRIVE_HEALTH=off). If you just installed or updated, give it a minute. If it's still empty, run install.sh on the NAS once to add the service." : "Couldn't load the drives."} ${st ? '<button class="sm" data-act="drvRefresh">Check again</button>' : ""}</p>
    <p class="small">The main folder is <code>${esc(st?.main ?? "")}</code>.</p>${exclField}`;
  const sys = st.volumes.filter(v => v.system), showSys = !!S._drvSys;
  const vols = st.volumes.filter(v => showSys || !v.system);
  const rows = vols.map(v => {
    const used = v.total && v.free != null ? v.total - v.free : null;
    const pct = v.total && used != null ? used / v.total * 100 : 0;
    const can = v.indexed === "no" || v.indexed === "added";
    const on = v.indexed !== "no";
    const off = st.offline.includes(v.name) && v.indexed === "added";
    return `<tr><td>${can ? `<input type="checkbox" data-drv="${esc(v.path)}" aria-label="Index ${esc(v.path)}" ${v.indexed === "added" ? "checked" : ""}>` : `<span title="${esc(v.how)}">${on ? "✓" : ""}</span>`}</td>
      <td><b>${esc(v.path)}</b>${v.label ? ` <span class="muted small">${esc(v.label)}</span>` : ""}${v.removable ? ' <span class="chip">USB</span>' : ""}${off ? ' <span class="chip due over">not connected</span>' : ""}
        <div class="small muted">${v.system ? `<span class="err">System volume.</span> ${esc(v.system)} · ` : ""}${esc(v.how)}${v.also.length ? ` · also at ${v.also.slice(0, 3).map(esc).join(", ")}` : ""}${v.disks.length ? ` · on ${v.disks.map(esc).join(", ")}` : ""} · ${esc(v.fstype)}</div></td>
      <td class="small">${v.total ? `${fmtBytes(used)} of ${fmtBytes(v.total)}<div class="sfbar ${pct > 90 ? "full" : ""}"><i style="width:${pct.toFixed(1)}%"></i></div>` : ""}</td>
      <td>${can ? `<input data-drvname="${esc(v.path)}" value="${esc(v.name)}" maxlength="48" aria-label="Folder name for ${esc(v.path)}" style="max-width:170px" ${v.indexed === "added" ? "" : "disabled"}>`
        : v.indexed === "inside" && v.rel ? ((st.exclude_folders.includes(v.rel)) ? '<span class="small muted">Left out</span>' : `<button class="sm" data-act="drvExclude" data-v="${esc(v.rel)}">Leave it out</button>`) : ""}</td></tr>`;
  }).join("");
  const disks = st.disks.map(d => `<div class="it"><div class="tn">${icon("drive")}</div><div class="grow"><div class="name">${esc(d.model || d.name)} <span class="muted small">${esc(d.kind)}${d.usb ? " · USB" : ""}</span></div>
      <div class="path">${[d.name, d.size && fmtBytes(d.size), d.serial && `serial …${d.serial.slice(-4)}`, d.pools.length && `in ${d.pools.join(", ")}`, d.volumes.length && `holds ${d.volumes.join(", ")}`].filter(Boolean).map(x => esc(x)).join(" · ")}</div></div>
      ${d.serial ? `<a class="small" href="#/drives/${encodeURIComponent(d.serial)}">Health</a>` : ""}</div>`).join("");
  return `<p class="small muted">The main folder is <code>${esc(st.main)}</code> (NAS_ROOT in .env). Tick another volume to index it too: it appears in Browse as a folder of that name at the top, and moving files between it and the rest works like any other move. Changing which volumes are indexed restarts OneNAS for a moment.</p>
    ${st.pending ? `<p class="small warn-note">Applying your choice of drives: OneNAS restarts once to mount them. ${st.updater ? "This page reloads by itself." : "This needs OneNAS's updater service, which isn't running: run install.sh on the NAS once."}</p>` : ""}
    <table id="drvtable" class="drvtable"><thead><tr><th>Index</th><th>Volume</th><th>Space</th><th>Folder name</th></tr></thead><tbody>${rows || `<tr><td colspan="4" class="muted small">No volumes found.</td></tr>`}</tbody></table>
    <div class="row wrap" style="margin:8px 0 14px"><button class="sm primary" data-act="drvApply">Index the ticked volumes</button><button class="sm" data-act="drvRefresh">Look again</button><button class="sm" data-act="drvDetails" title="For a bug report when a volume is missing or looks wrong: mount points, device names and sizes. No file names.">Copy details</button>
      <span class="small muted">${st.checked ? `Checked ${fmtDateTime(st.checked)}` : ""}</span></div>
    ${sys.length ? `<details class="small" style="margin:-6px 0 14px" ${showSys ? "open" : ""}><summary>Advanced: ${sys.length} system volume${sys.length === 1 ? "" : "s"} not shown</summary>
      <p class="warn-note" style="margin:8px 0">These hold the NAS's own system, not your files: ${sys.slice(0, 6).map(v => `<code>${esc(v.path)}</code>`).join(", ")}${sys.length > 6 ? "…" : ""}. Indexing one fills search with thousands of system files, and moving, renaming or deleting them from OneNAS can stop the NAS from starting. Leave them alone unless you know you need one.</p>
      <button class="sm" data-act="drvSys">${showSys ? "Hide them again" : "Show them in the list anyway"}</button></details>` : ""}
    ${exclField}
    <h3>Drives</h3><div class="list">${disks || '<div class="muted small">None found.</div>'}</div>
    ${st.pools.length ? `<h3>RAID and pools</h3><div class="list">${st.pools.map(poolRow).join("")}</div>` : ""}
    <p class="small muted">OneNAS reads how the drives are set up; it doesn't create or change RAID. Do that in your NAS's own storage manager.</p>`;
}

/** Saving the page also applies a changed choice of volumes */
export async function saveDrivesIfChanged() {
  if (!$maybe("#drvtable") || !S.stor) return;
  const want = chosen();
  if (!same(want, S.stor.drives)) await applyDrives(want);
}

async function applyDrives(want: DriveChoice[]) {
  for (const d of want) if (!d.name) throw new Error(`Give ${d.path} a folder name`);
  const risky = want.filter(d => S.stor?.volumes.some(v => v.path === d.path && v.system));
  if (risky.length && !confirm(`${risky.map(d => d.path).join(", ")} ${risky.length === 1 ? "looks like a system volume" : "look like system volumes"}. Indexing system files can't help you find anything, and changing them from OneNAS can stop the NAS from starting. Index anyway?`)) return;
  await api("/api/storage/drives", { method: "POST", body: { drives: want } });
  toast("Restarting OneNAS to mount the drives…", 5000);
  await loadStorage();
  waitForRestart();
}

function waitForRestart() {
  let n = 0;
  const t = setInterval(async () => {
    n++;
    const st = await api<Storage>("/api/storage").catch(() => null);
    if ((st && !st.pending) || n > 60) { clearInterval(t); if (st) { S.stor = st; toast(st.pending ? "Still waiting for the drives. Check again in a minute." : "Drives are ready. They'll be scanned now."); }
      if (st && !st.pending) await api("/api/scan", { method: "POST" }).catch(() => null);
      if ($maybe("#drvtable")) location.reload(); }
  }, 5000);
}

export const actions: Actions = {
  drvKeep: el => { const t = $<HTMLTextAreaElement>("#appkeep"), v = el.dataset.v ?? ""; const cur = t.value.split("\n").map(x => x.trim()).filter(Boolean); if (!cur.includes(v)) cur.push(v); t.value = cur.join("\n"); el.closest(".it")?.remove(); toast("Added. Save to apply at the next scan."); },
  drvApply: () => guard(() => applyDrives(chosen())),
  drvDetails: () => guard(async () => { const d = await api<{ text: string }>("/api/storage/details"); await copyText(d.text, "Copied. Paste it into an issue on GitHub if a volume is missing or looks wrong."); }),
  drvSys: () => { S._drvSys = !S._drvSys; const w = $maybe("#ws-drives") ?? $maybe("#wz"); if (w) w.innerHTML = drivesHTML(); },
  drvRefresh: () => guard(async () => { await api("/api/storage/refresh", { method: "POST" }); toast("Looking at the drives…"); setTimeout(() => guard(async () => { await loadStorage(); const w = $maybe("#ws-drives") ?? $maybe("#wz"); if (w) w.innerHTML = drivesHTML(); }), 6000); }),
  drvExclude: el => { const t = $<HTMLTextAreaElement>("#exclf"), v = el.dataset.v ?? ""; const cur = t.value.split("\n").map(x => x.trim()).filter(Boolean); if (!cur.includes(v)) cur.push(v); t.value = cur.join("\n"); el.remove(); toast("Added. Save to apply."); },
};

// Ticking a volume turns on its name box
document.addEventListener("change", e => {
  const c = e.target as HTMLInputElement;
  if (c.matches?.("#drvtable input[data-drv]")) { const n = $maybe<HTMLInputElement>(`#drvtable input[data-drvname="${CSS.escape(c.dataset.drv ?? "")}"]`); if (n) n.disabled = !c.checked; }
});
