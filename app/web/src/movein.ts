// Moving to a new NAS, and putting a backup back (movein.py, backup/backup.sh)
import type { Actions, MoveState } from "./types";
import { $, $maybe, api, errText, esc, fmtBytes, guard, icon, toast } from "./dom";
import { render } from "./router";
import { toSignIn } from "./signed-out";

let mv: MoveState | null = null, timer: ReturnType<typeof setTimeout> | undefined, telling = false;
export const loadMove = async () => { mv = await api<MoveState>("/api/move").catch(() => null); };

function askPw(title: string, text: string, button: string): Promise<string | null> {
  return new Promise(res => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<form class="modal" style="max-width:440px"><h3 style="margin-top:0">${title}</h3><p class="small">${text}</p><div class="field"><label>Your OneNAS password, to be sure it's you</label><input name="p" type="password" autocomplete="current-password" required></div>
      <div class="row" style="justify-content:flex-end"><button type="button" data-m="x">Cancel</button><button class="primary">${button}</button></div></form>`;
    document.body.appendChild(bg); $<HTMLInputElement>("input", bg).focus();
    $<HTMLFormElement>("form", bg).onsubmit = e => { e.preventDefault(); const v = $<HTMLInputElement>("input", bg).value; bg.remove(); res(v); };
    bg.onclick = e => { if (e.target === bg || (e.target as HTMLElement).dataset.m) { bg.remove(); res(null); } };
  });
}

/** What a restore is waiting for: are the files here? */
function waitingHTML(d: MoveState): string {
  // A long list is cut, but never a folder that may have another name here: this is where that's told
  const shown = d.folders.filter((f, n) => n < 40 || f.found < 50), more = d.folders.length - shown.length;
  return `<div class="card note"><b>${icon("box")} Restored. Are your files on this NAS too?</b>
    <p class="small">OneNAS isn't scanning yet, because it would forget the tags of every file it can't find. About <b>${d.found}%</b> of them are here now. Copy your files into the same folders as before (inside <code>${esc(d.data_root)}</code>), then press the button.</p>
    <div class="list">${shown.map(f => `<div class="it"><div class="grow"><div class="name">${esc(f.folder || "Files at the top")}</div><div class="path">${f.files.toLocaleString()} files · ${f.found >= 99 ? "here" : f.found ? `about ${f.found}% here` : "not found"}</div></div>
      ${f.found < 50 && f.folder ? `<label class="small">Now in <select data-was="${esc(f.folder)}"><option value="">the same place</option>${d.here.filter(h => h !== f.folder).map(h => `<option value="${esc(h)}">${esc(h)}</option>`).join("")}</select></label>` : ""}</div>`).join("")}</div>${more ? `<p class="small muted">And ${more} more folder${more === 1 ? "" : "s"}</p>` : ""}
    <div class="row wrap" style="margin-top:12px"><button data-act="mvLook">Look again</button><button class="primary" data-act="mvReady">${d.found >= 95 ? "They're here: start scanning" : "Start scanning anyway"}</button></div></div>`;
}

export function moveHTML(wizard = false): string {
  // Named as the box below is, so redraw() finds it again and goes on asking: OneNAS doesn't answer while two databases change places
  const d = mv; if (!d) return `<div id="mvbox" class="card muted small">This isn't reachable right now.</div>`;
  // "swapped": the backup is in place, and OneNAS is bringing it up to this version, for a few seconds. That's busy for everything but the way
  // back: one that can't be brought up would never offer it (pressed in those seconds, the NAS finishes that step first)
  const st = d.status, busy = st?.state === "running", settling = st?.state === "swapped";
  // Going back to what was here before a restore, it's the password from then: told by the words of who's at it (movein.py, backup/backup.sh)
  const older = /what was here before|before the restore/.test(st?.message ?? "");
  return `<div id="mvbox">${st?.state === "failed" ? `<div class="note err">${esc(st.message)}</div>` : busy || settling ? `<div class="note">${icon("spin")} ${esc(st?.message)}… When it's done, sign in with the password from ${older ? "before the restore" : "the backup"}.</div>` : ""}
    ${d.waiting ? waitingHTML(d) : ""}
    ${wizard ? "" : `<div class="card"><h3 style="margin-top:0">1. On the old NAS</h3><p class="small muted">Download one file with everything OneNAS knows: tags, albums, people, accounts, reminders and settings. It holds private details, so keep it somewhere safe. Your own files aren't in it: copy those to the new NAS yourself, in the same folders.</p>
      ${d.backups.length ? `<button class="primary sm" data-act="mvGet">${icon("download")} Download the backup from ${esc(d.backups[0].day)} ${esc(d.backups[0].time)} (${fmtBytes(d.backups[0].bytes)})</button>` : `<p class="small">There's no backup yet. Press Back up now above first.</p>`}</div>`}
    <div class="card">${wizard ? "" : `<h3 style="margin-top:0">2. On the new NAS</h3>`}<p class="small muted">${wizard ? "On the old NAS, open Settings → Backups → Move to a new NAS and download its backup (<code>onenas-….dump</code>). Choose that file here, then" : "Install OneNAS there, then give it that file here, on this same page. It takes the place of what that OneNAS has now. Then"} sign in with your old password.</p>
      ${d.online ? `<div class="row wrap"><button class="sm ${wizard ? "primary" : ""}" data-act="mvPick" ${busy || settling ? "disabled" : ""}>${icon("upload")} Choose the backup file…</button><input type="file" id="mvFile" accept=".dump" hidden><span id="mvUp" class="small"></span></div>
        ${d.backups.length ? `<details style="margin-top:12px" class="small"><summary>Or put back one of the ${d.backups.length} backups on this NAS</summary><div class="list" style="margin-top:8px">${d.backups.map(b => `<div class="it"><div class="grow"><div class="name">${esc(b.day)} ${esc(b.time)}</div><div class="path">${fmtBytes(b.bytes)}</div></div><button class="sm" data-act="mvPut" data-f="${esc(b.file)}" ${busy || settling ? "disabled" : ""}>Put back</button></div>`).join("")}</div></details>` : ""}
        ${d.kept && !busy ? `<p class="small muted" style="margin-top:10px">${st?.state === "done" || settling || st?.stuck ? `${st.stuck ? "" : `${esc(st.message)}. `}${d.went_back ? "The backup you restored" : "What was here before"} is kept.` : `${d.went_back ? "The backup from" : "What was here before"} an earlier restore is still kept.`} <a href="javascript:void 0" data-act="mvUndo">${d.went_back ? "Go to it again" : "Go back to it"}</a></p>` : ""}`
      : `<p class="small">The backup service isn't running on this NAS, and it does the restoring. Run <code>install.sh</code> once to add it.</p>`}</div></div>`;
}

async function redraw() {
  clearTimeout(timer);
  if (!$maybe("#mvbox")) return;          // the page was left
  await loadMove(); const b = $maybe("#mvbox"); if (b) b.outerHTML = moveHTML(!!$maybe(".wizard"));
  followMove();
}

/** Asks how a restore goes until it has ended, for as long as the page is open: also one that was under way when it was opened */
export function followMove() {
  clearTimeout(timer);
  if (["running", "swapped"].includes(mv?.status?.state ?? "") || (mv === null && $maybe("#mvbox"))) timer = setTimeout(redraw, 3000);
}

async function put(file: string, title: string, text: string) {
  const p = await askPw(title, text, "Put it back"); if (p === null) return;
  await api("/api/move/restore", { method: "POST", body: { file, password: p } }); toast("Started"); await redraw();
}

export const actions = {
  mvGet: () => guard(async () => { const p = await askPw("Download everything OneNAS knows", "The file has your accounts and saved keys in it. Keep it private, and delete it once the new NAS is running.", "Download"); if (p === null) return;
    const r = await api<{ url: string }>("/api/move/ticket", { method: "POST", body: { password: p } }); location.href = r.url; }),
  mvPick: () => { if (sending) { toast("A backup file is on its way already. Wait for it to finish, or reload the page to stop it.", 5000); return; }
    const f = $<HTMLInputElement>("#mvFile"); f.onchange = () => { const x = f.files?.[0]; if (x) send(x); f.value = ""; }; f.click(); },
  mvPut: el => guard(() => put(el.dataset.f ?? "", "Put this backup back?", "OneNAS goes back to how it was then: tags, albums, settings and accounts from after it are gone from view, but kept, so you can go back. Your files aren't touched.")),
  mvUndo: () => guard(() => mv?.went_back ? put("undo", "Go to the restored backup again?", "The backup you restored takes the place of what OneNAS has now, which is kept, so you can go back to it.")
    : put("undo", "Go back to what was here?", "The backup you restored makes way for what OneNAS had before it.")),
  mvLook: () => redraw(),
  mvReady: () => guard(async () => {
    if (telling) return;          // pressed twice: the first press is still telling the NAS
    telling = true;
    try {
      // Told all at once, by the names the backup had: one after the other, a chain of new names or two folders that changed places would mix their files.
      // Then each choice goes back to "the same place", and the list is drawn again from what the NAS has now, whatever happens: pressed again after
      // something further on failed, a folder mustn't be told a second time. It would take along what has since come to its name.
      const told = [...document.querySelectorAll<HTMLSelectElement>("#mvbox [data-was]")].filter(s => s.value);
      if (told.length) { await api("/api/move/folder", { method: "POST", body: { pairs: told.map(s => ({ from: s.dataset.was, to: s.value })) } }); for (const s of told) s.value = ""; }
      // No answer here stops it: that's not "none of them are here", and going on would forget every file with its tags.
      // Not waiting any more (it was said on another device) counts 0% too, and there's nothing left to forget.
      mv = await api<MoveState>("/api/move"); const low = mv.waiting && mv.found < 95;
      if (low && !confirm(`Only about ${mv.found}% of the files are here. OneNAS forgets the others, with their tags. Go on?`)) return;
      await api("/api/move/ready", { method: "POST", body: { anyway: low } }); toast("Scanning. Welcome to your new NAS.", 4000);
    } finally { await redraw().finally(() => { telling = false; }); }
    render(); }),
} satisfies Actions;

let sending = false;      // one at a time: the NAS turns a second one down, and what it says to that was gone again under the first one's "Sending 40%"
function send(f: File) {
  const x = new XMLHttpRequest(), say = (t: string) => { const u = $maybe("#mvUp"); if (u) u.textContent = t; };
  x.open("PUT", "/api/move/upload"); x.upload.onprogress = e => say(`Sending ${Math.round(e.loaded / Math.max(1, e.total) * 100)}%`);
  sending = true; x.onloadend = () => { sending = false; };
  x.onerror = () => say("Didn't go through. Check the connection and try again.");
  x.onload = () => { if (x.status === 401) { void toSignIn(new Response(x.responseText)); return; }
    if (x.status >= 300) { let m = "Didn't work"; try { m = (JSON.parse(x.responseText) as { detail?: string }).detail ?? m; } catch (e) { m = errText(e); } say(m); return; }
    say("Received"); guard(() => put("upload", "Restore from this file?", `Everything OneNAS on this NAS knows now is replaced by what's in ${esc(f.name)}. What was here is kept, so you can go back. Your files aren't touched.`)); };
  x.send(f);
}
/** A banner on every page's top while a restore waits for the files (owner only) */
