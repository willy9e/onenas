// Import a Google Takeout or iCloud export: pick the .zip files (or the folder they were unpacked
// into), and OneNAS unpacks them into Photos/Imported and Imports/, with photo dates fixed and
// anything already on the NAS skipped.
import type { Actions, ImportState } from "./types";
import { $$, api, esc, fmtBytes, guard, icon, toast } from "./dom";
import { S, onPage, view } from "./state";

let timer: ReturnType<typeof setTimeout> | undefined;

export async function viewImport() {
  const here = onPage("import");
  clearTimeout(timer);
  const d = S.imp = await api<ImportState>("/api/import");
  if (!here()) return;
  const st = d.status, running = st?.state === "running";
  const pct = st && st.total ? Math.min(100, st.done / st.total * 100) : 0;
  const failed = st?.failed ?? st?.errors.length ?? 0;      // fifty of them are listed (an older OneNAS didn't say how many there were)
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Import from Google or iCloud</h2></div>
    <div class="card small">
      <p style="margin-top:0">Get your export: Google at <a href="https://takeout.google.com" target="_blank" rel="noopener">takeout.google.com</a> (choose .zip files), Apple at <a href="https://privacy.apple.com" target="_blank" rel="noopener">privacy.apple.com</a> → Request a copy of your data, or iCloud Photos' download. Put the files anywhere on the NAS (Browse → Upload works too), then pick them here. A big export comes in several parts: import them all at once, or one after another.</p>
      <p style="margin-bottom:0" class="muted">Photos and videos go to <code>Photos/Imported/Google</code> or <code>…/iCloud</code>, in a folder per year and month, with the date each was taken (from Google's and Apple's own records, then the photo or video itself). Google Drive and iCloud Drive files go to <code>Imports/</code>, as they were organized there, and everything else to a folder each: <code>Imports/Google Mail</code>, <code>Imports/Google Keep</code>, <code>Imports/Google Contacts</code> and so on (iCloud's to <code>Imports/iCloud</code>). Only Google's own records of the photos and albums (the <code>.json</code> files beside them) are left out. A file that's already on the NAS is skipped, so importing again, or albums that repeat a photo, add nothing twice. The exports themselves stay where they are: delete them when you're happy.</p></div>
    ${st ? `<div class="card"><div class="row"><b class="grow">${running ? "Importing" : st.state === "done" ? "Last import" : st.state === "cancelled" ? "Stopped" : "Didn't finish"}</b>${running ? '<button class="sm" data-act="impCancel">Stop</button>' : ""}</div>
      <div class="small" style="margin-top:4px">${esc(st.message)}</div>
      ${running ? `<div class="sfbar" style="margin-top:8px"><i style="width:${pct.toFixed(1)}%"></i></div>` : ""}
      <div class="small muted" style="margin-top:6px">${st.done.toLocaleString()} of ${st.total.toLocaleString()} files looked at · ${st.imported.toLocaleString()} imported (${fmtBytes(st.bytes)}) · ${st.duplicates.toLocaleString()} already here · ${st.dated.toLocaleString()} photo dates set</div>
      ${st.folders.length ? `<div class="small" style="margin-top:6px">Into: ${st.folders.map(f => `<a href="#/browse/${f.split("/").map(encodeURIComponent).join("/")}">${esc(f)}</a>`).join(", ")}</div>` : ""}
      ${st.errors.length ? `<details style="margin-top:6px"><summary class="small err">${failed.toLocaleString()} file${failed === 1 ? "" : "s"} couldn't be imported${failed > st.errors.length ? ` (the first ${st.errors.length} are listed)` : ""}</summary><pre class="small" style="white-space:pre-wrap;overflow-wrap:anywhere">${st.errors.map(esc).join("\n")}</pre></details>` : ""}</div>` : ""}
    ${running ? "" : `<div class="card"><b>Exports on the NAS</b>
      ${d.candidates.length ? `<div class="list" style="margin-top:8px">${d.candidates.map(c => `<label class="it">${`<input type="checkbox" data-imp="${esc(c.path)}" checked>`}<div class="tn">${icon(c.folder ? "folder" : "box")}</div><div class="grow"><div class="name">${esc(c.path)}</div><div class="path">${c.folder ? "Unpacked folder" : fmtBytes(c.size)}</div></div></label>`).join("")}</div>
        <div class="row wrap" style="margin-top:10px"><button class="primary" data-act="impStart">Import the ticked ones</button><span class="small muted">Takes a while for a big export; you can leave this page.</span></div>`
        : `<div class="small muted" style="margin-top:4px">None found yet. OneNAS looks for files named <code>takeout-….zip</code> or <code>iCloud ….zip</code>, and the folders they were unpacked into (<code>Takeout</code>, <code>iCloud Photos Part 1 of 3</code>). They show up here after the next scan.</div>`}
      <div class="field" style="margin-top:12px"><label>Or type the path of an export (a .zip, .tgz or a folder, from the top of the NAS)</label><div class="row"><input id="impPath" class="grow" placeholder="Downloads/takeout-20261201T000000Z-001.zip"><button data-act="impStartPath">Import</button></div><div class="small muted" style="margin-top:4px">For an unpacked folder that's only called <code>iCloud Photos</code> or <code>iCloud Drive</code>, too: those aren't listed, since a computer that keeps up with iCloud has folders of the same names.</div></div></div>`}`;
  if (running) timer = setTimeout(() => { if (location.hash.startsWith("#/import")) guard(viewImport); }, 3000);
}

async function start(paths: string[]) {
  if (!paths.length) throw new Error("Tick an export to import");
  await api("/api/import", { method: "POST", body: { paths } });
  toast("Import started"); await viewImport();
}

export const actions: Actions = {
  goImport: () => { location.hash = "#/import"; },
  impStart: () => guard(() => start($$<HTMLInputElement>("input[data-imp]").filter(c => c.checked).map(c => c.dataset.imp ?? ""))),
  impStartPath: () => guard(() => start([(document.getElementById("impPath") as HTMLInputElement).value.trim()].filter(Boolean))),
  impCancel: () => guard(async () => { await api("/api/import/cancel", { method: "POST" }); toast("Stopping after the current file…"); setTimeout(() => guard(viewImport), 1500); }),
};
