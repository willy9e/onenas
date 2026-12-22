// Settings → Backups → Your files off-site: which folders, how long to keep earlier versions, and putting a folder back
import type { Actions } from "./types";
import { api, esc, guard, toast } from "./dom";
import { V } from "./settings";
import { S } from "./state";

export function offFilesHTML() {
  const o = S.offf, st = o?.status, nights = S.offNights;
  if (o && !o.destination_ready) return `<p class="small muted">Set up <b>Off-site copy</b> above first (where copies go, and a passphrase). Then choose folders here to send there too.</p>`;
  return `<div id="offfbox"><p class="small muted">Send the folders you choose there too, every night, encrypted with the same passphrase. File and folder names are encrypted as well. Changed and deleted files are kept as they were for the days you set, so one you changed by mistake, or ransomware got to, can be put back.</p>
    ${st ? `<div class="card note small ${st.state === "failed" ? "bad" : ""}" style="margin-bottom:12px">${st.state === "done" ? "✓ " : st.state === "failed" ? "✕ " : "… "}${esc(st.message)} · ${new Date(st.at).toLocaleString()}${st.check ? ` · ${st.check.checked} file${st.check.checked === 1 ? "" : "s"} read back ${st.check.ok ? "and matched" : "and didn't match"}` : ""}
      ${st.restored ? `<div>${st.restored.ok ? `Put back ${esc(st.restored.folder)} into <code>${esc(st.restored.to ?? "")}</code>` : `Putting back ${esc(st.restored.folder)} failed: ${esc(st.restored.error ?? "")}`}</div>` : ""}</div>` : ""}
    <div class="field"><label>Folders to copy (one per line)</label><textarea data-k="files_offsite" data-list="lines" rows="4" placeholder="Documents&#10;Photos/Family">${esc((V("files_offsite") || []).join("\n"))}</textarea>
      ${o?.missing.length ? `<div class="small warnt">Not on the NAS: ${o.missing.map(esc).join(", ")}</div>` : ""}</div>
    <div class="field"><label>Keep earlier versions and deleted files for (days)</label><input type="number" min="1" max="3650" data-k="files_offsite_days" data-num="1" value="${V("files_offsite_days") ?? 30}" style="max-width:140px"></div>
    <p class="small muted">The first copy sends everything and can take a long time; after that only what changed goes, at night. Storage companies charge for what's stored: check your plan.</p>
    <div class="row wrap"><button class="primary sm" data-act="wzSave">Save</button>${o?.configured ? `<button class="sm" data-act="offfRun">Copy now</button><button class="sm" data-act="offfNights">Put a folder back…</button>` : ""}</div>
    ${nights ? `<div class="card" style="padding:12px;margin-top:12px"><div class="grid2"><div class="field"><label>Folder</label><select id="offfFolder">${(o?.folders ?? []).map(f => `<option>${esc(f)}</option>`).join("")}</select></div>
      <div class="field"><label>As it was</label><select id="offfNight"><option value="current">Last night (the latest copy)</option>${nights.map(n => `<option value="${n}">Changed or deleted on ${new Date(n + "T12:00:00").toLocaleDateString()}</option>`).join("")}</select></div></div>
      <p class="small muted">It's copied into <code>_restored</code> on the NAS; nothing of yours is overwritten. Take what you need from there.</p><button class="primary sm" data-act="offfRestore">Put it back</button></div>` : ""}</div>`;
}

const redraw = () => { const b = document.getElementById("offfbox"); if (b) b.outerHTML = offFilesHTML(); };

export const actions = {
  offfRun: () => guard(async () => { await api("/api/offsite/files/run", { method: "POST" }); toast("Copying in the background. It's on this page when it's done.", 4000); }),
  offfNights: () => guard(async () => { S.offNights = (await api<{ nights: string[] }>("/api/offsite/files/versions")).nights; redraw(); }),
  offfRestore: () => guard(async () => {
    const folder = (document.getElementById("offfFolder") as HTMLSelectElement).value, night = (document.getElementById("offfNight") as HTMLSelectElement).value;
    const r = await api<{ to: string }>("/api/offsite/files/restore", { method: "POST", body: { folder, night } });
    toast(`Putting it back into ${r.to}. Big folders take a while.`, 5000);
  }),
} satisfies Actions;
