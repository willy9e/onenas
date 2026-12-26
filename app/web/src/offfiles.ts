// Settings → Backups → Your files off-site: which folders, how long to keep earlier versions, and putting a folder back
import type { OffsiteState } from "./state";
import type { Actions, FilesOffsite } from "./types";
import { $maybe, api, esc, fmtDate, fmtDateTime, guard, toast } from "./dom";
import { sendingHTML } from "./security";
import { V } from "./settings";
import { S } from "./state";

/** How the copy stands, what's being put back, and how the folders put back lately went (two can have ended since the page was
 *  looked at): each with a time of its own. Last the volumes and folders whose copies are only added to, with the button that lets
 *  go of what isn't in them any more: the copy's own words say why when it went well (the iPhone app has only those), and otherwise
 *  it's said here */
function standing() {
  const o = S.offf, st = o?.status, other = o?.other_disk ?? [], [disk, it, copy] = other.length === 1 ? ["another disk's", "it", "its copy"] : ["other disks'", "them", "their copies"];
  const lines = [
    st?.state ? `${st.state === "done" ? "✓ " : st.state === "failed" ? "✕ " : "… "}${esc(st.message)} · ${fmtDateTime(st.at)}${st.check ? ` · ${st.check.checked} file${st.check.checked === 1 ? "" : "s"} read back ${st.check.ok ? "and matched" : "and didn't match"}` : ""}` : "",
    ...(o?.putting_back ?? []).map(p => `… Putting back ${esc(p.folder)} into <code>${esc(p.to)}</code> · since ${fmtDateTime(p.at)}`),
    ...(o?.put_back ?? []).map(back => `${back.ok ? `✓ Put back ${esc(back.folder)} into <code>${esc(back.to)}</code>` : `✕ Putting back ${esc(back.folder)} failed: ${esc(back.error)}`} · ${fmtDateTime(back.at)}`),
    other.length ? `${st?.state === "done" ? "" : `<div>What's in ${esc(other.join(", "))} may be ${disk} now: when OneNAS looked, not all of what was copied of ${it} before was in ${it}, or only as an older version. So nothing is cleared out of ${copy}. What's there now is added to ${it}, and files that this replaces are kept as earlier versions.</div>`}<button class="sm" data-act="offfFollow" style="margin-top:6px">The old files may go</button>` : "",
  ].filter(Boolean);
  return `<div id="offfst">${lines.length ? `<div class="card note small ${st?.state === "failed" ? "bad" : ""}" style="margin-bottom:12px">${lines.map(l => `<div>${l}</div>`).join("")}</div>` : ""}</div>`;
}

/** What to put back, once the storage has said which nights it has */
const backHTML = () => {
  const nights = S.offNights;
  return nights ? `<div class="card" style="padding:12px;margin-top:12px"><div class="grid2"><div class="field"><label>Folder</label><select id="offfFolder">${(S.offf?.folders ?? []).map(f => `<option>${esc(f)}</option>`).join("")}</select></div>
      <div class="field"><label>As it was</label><select id="offfNight"><option value="current">Last night (the latest copy)</option>${nights.map(n => `<option value="${n}">Changed or deleted on ${fmtDate(n + "T12:00:00")}</option>`).join("")}</select></div></div>
      <p class="small muted">It's copied into <code>_restored</code> on the NAS; nothing of yours is overwritten. Take what you need from there.</p><button class="primary sm" data-act="offfRestore">Put it back</button></div>` : "";
};

export function offFilesHTML() {
  const o = S.offf;
  if (o && !o.destination_ready) return `<p class="small muted">Set up <b>Off-site copy</b> above first (where copies go, and a passphrase). Then choose folders here to send there too.</p>`;
  return `<p class="small muted">Send the folders you choose there too, every night, encrypted with the same passphrase. File and folder names are encrypted as well. Changed and deleted files are kept as they were for the days you set, so one you changed by mistake, or ransomware got to, can be put back.</p>
    ${standing()}
    <div class="field"><label>Folders to copy (one per line)</label><textarea data-k="files_offsite" data-list="lines" rows="4" placeholder="Documents&#10;Photos/Family">${esc((V("files_offsite") || []).join("\n"))}</textarea>
      ${o?.missing.length ? `<div class="small warnt">Not on the NAS: ${o.missing.map(esc).join(", ")}</div>` : ""}</div>
    <div class="field"><label>Keep earlier versions and deleted files for (days)</label><input type="number" min="1" max="3650" data-k="files_offsite_days" data-num="1" value="${V("files_offsite_days") ?? 30}" style="max-width:140px"></div>
    <p class="small muted">The first copy sends everything and can take a long time; after that only what changed goes, at night. Storage companies charge for what's stored: check your plan.</p>
    <div class="row wrap"><button class="primary sm" data-act="wzSave">Save</button>${o?.configured ? `<button class="sm" data-act="offfRun">Copy now</button><button class="sm" data-act="offfNights">Put a folder back…</button>` : ""}</div>
    <div id="offfback">${backHTML()}</div>`;
}

let timer: ReturnType<typeof setTimeout> | undefined;
/** Asks how it goes for as long as something is on its way there or back (the newest backup, your folders) and the page is open; `pressed`:
 *  in a moment too, whatever the page knew. Only what's said of it is drawn: something may be typed below */
export function followOffsite(pressed = false) {
  clearTimeout(timer);
  if (!pressed && ![S.off?.status, S.offf?.status].some(s => s?.state === "running") && !S.offf?.putting_back.length) return;
  timer = setTimeout(async () => {
    if (!$maybe("#offst")) return;
    [S.off, S.offf] = await Promise.all([api<OffsiteState>("/api/offsite").catch(() => S.off), api<FilesOffsite>("/api/offsite/files").catch(() => S.offf)]);
    const backup = $maybe("#offst"), files = $maybe("#offfst");
    if (backup) backup.outerHTML = sendingHTML();
    if (files) files.outerHTML = standing();
    followOffsite();
  }, pressed ? 1000 : 5000);
}

export const actions = {
  offfRun: () => guard(async () => { await api("/api/offsite/files/run", { method: "POST" }).finally(() => followOffsite(true)); toast("Copying in the background. It's on this page when it's done.", 4000); }),
  // The storage may take minutes to answer: the button says so meanwhile, and something may be typed above it
  offfNights: el => guard(async () => {
    const label = el.textContent; el.disabled = true; el.textContent = "Asking the storage…";
    try { S.offNights = (await api<{ nights: string[] }>("/api/offsite/files/versions")).nights; }
    finally { el.disabled = false; el.textContent = label; }
    const b = $maybe("#offfback"); if (b) b.innerHTML = backHTML();
  }),
  // What was copied and isn't here now may be all that's left of the disk that was here before: only the owner knows
  offfFollow: () => guard(async () => {
    const volumes = S.offf?.other_disk ?? [], days = S.offf?.days ?? 30;
    if (!volumes.length || !confirm(`Let what isn't in ${volumes.join(", ")} any more go from the copy there?\n\nFrom the next copy on, the copy has what's here now. What goes is kept with that night's deleted files for ${days} day${days === 1 ? "" : "s"}, and is gone after that. The nights that were kept for longer because of this go with the next copy. If you still need something of it, put the folder back first.`)) return;
    await api("/api/offsite/files/follow", { method: "POST", body: { volumes } }).finally(() => followOffsite(true));
    toast("From the next copy on, the copy has what's here now", 4000);
  }),
  offfRestore: () => guard(async () => {
    const folder = (document.getElementById("offfFolder") as HTMLSelectElement).value, night = (document.getElementById("offfNight") as HTMLSelectElement).value;
    const r = await api<{ to: string }>("/api/offsite/files/restore", { method: "POST", body: { folder, night } });
    toast(`Putting it back into ${r.to}. Big folders take a while.`, 5000);
    followOffsite(true);
  }),
} satisfies Actions;
