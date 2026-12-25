// Settings → People & sharing: upload links (uploads.py) and sending from a phone (phone.py). And the
// dialog for a folder's upload link, in Browse.
import type { Actions, Phones, UploadLink } from "./types";
import { $, $maybe, api, esc, fmtBytes, fmtDate, fmtDateTime, guard, icon, toast } from "./dom";
import { pickFolder } from "./browse";
import { meRole } from "./router";

let ups: UploadLink[] = [], ph: Phones | null = null;
export const loadUploads = async () => { ups = await api<UploadLink[]>("/api/upload-links").catch(() => []); };
export const loadPhones = async () => { ph = await api<Phones>("/api/phone").catch(() => null); };

export function uploadsHTML(): string {
  const live = ups.filter(x => x.live), old = ups.filter(x => !x.live);
  const row = (x: UploadLink) => `<div class="it"><div class="tn">${icon("upload")}</div><div class="grow"><div class="name">${esc(x.title)}</div><div class="path">into <code>${esc(x.folder)}</code> · ${x.files ? `${x.files} file${x.files === 1 ? "" : "s"}, ${fmtBytes(x.bytes)}, last ${fmtDateTime(x.last_used)}` : "nothing sent yet"} · ${x.live ? `until ${fmtDate(x.expires_at)}` : x.revoked_at ? `turned off ${fmtDate(x.revoked_at)}` : `ended ${fmtDate(x.expires_at)}`}</div>${x.stopped ? `<div class="err small">${esc(x.stopped)}</div>` : ""}</div>
    ${x.url ? `<button class="sm" data-act="copyText" data-v="${esc(x.url)}">Copy link</button>` : ""}${x.live ? `<button class="sm" data-act="ulEnd" data-id="${x.id}">Turn off</button>` : ""}</div>`;
  return `<div id="ulbox"><p class="small muted">A link someone without an account can use to put files into one folder: a tenant's move-in photos, a contractor's invoices, papers for a lender. They can add files and nothing else, and can't see what's already there.</p>
    ${live.length ? `<div class="list">${live.map(row).join("")}</div>` : ""}<button class="primary sm" data-act="ulNew" style="margin-top:10px">New upload link</button>
    ${old.length ? `<details style="margin-top:10px"><summary class="small muted">${old.length} ended</summary><div class="list">${old.slice(0, 50).map(row).join("")}</div></details>` : ""}</div>`;
}
const reUp = async () => { await loadUploads(); const b = $maybe("#ulbox"); if (b) b.outerHTML = uploadsHTML(); };

export function phonesHTML(): string {
  const p = ph; if (!p) return "";
  return `<div id="phbox"><p class="small muted">Send a photo, video or file to OneNAS from the iPhone's share menu, without opening it. Each phone gets its own key, which can only add files to one folder.</p>
    ${p.devices.length ? `<div class="list">${p.devices.map(d => `<div class="it"><div class="tn">${icon("phone")}</div><div class="grow"><div class="name">${esc(d.name)}</div><div class="path">into <code>${esc(d.folder)}</code> · ${d.files ? `${d.files} sent, last ${fmtDateTime(d.last_used)}` : "nothing sent yet"}</div></div><button class="sm" data-act="phDel" data-id="${d.id}" data-n="${esc(d.name)}">Turn off</button></div>`).join("")}</div>` : ""}
    <button class="primary sm" data-act="phNew" style="margin-top:10px">Add a phone</button></div>`;
}
const rePh = async () => { await loadPhones(); const b = $maybe("#phbox"); if (b) b.outerHTML = phonesHTML(); };

function stepsHTML(url: string, key: string) {
  const copy = (v: string) => `<div class="row"><code class="grow ellip">${esc(v)}</code><button class="sm" data-act="copyText" data-v="${esc(v)}">Copy</button></div>`;
  return `<h3 style="margin-top:0">Set it up on the iPhone</h3>
    ${/^https?:\/\/(localhost|127\.)/.test(url) ? `<div class="note err small">The phone can't reach <code>${esc(url)}</code>. Open OneNAS by the address the phone uses, then add the phone again.</div>` : ""}
    <p class="small">Easiest is to open this page on the iPhone, so you can copy and paste. The key is shown only now.</p>
    <ol class="small phsteps"><li>Open the <b>Shortcuts</b> app and tap <b>+</b>. Name it <b>Send to OneNAS</b>.</li>
      <li>Tap the <b>ⓘ</b> and turn on <b>Show in Share Sheet</b>.</li>
      <li>Add the action <b>Repeat with Each</b>. It fills in <b>Shortcut Input</b>.</li>
      <li>Inside the repeat, add <b>Get Contents of URL</b>, and paste this as the URL: ${copy(url)}</li>
      <li>Tap the arrow to show more. Set <b>Method</b> to <b>POST</b>.</li>
      <li>Under <b>Headers</b>, add one named ${copy("Authorization")} with the value ${copy("Bearer " + key)}</li>
      <li>Set <b>Request Body</b> to <b>Form</b>. Tap <b>Add new field</b>, choose <b>File</b>, type <code>file</code> as its key, and pick <b>Repeat Item</b> as its value.</li></ol>
    <p class="small">Then in Photos or Files: <b>Share → Send to OneNAS</b>. iPhone asks once whether it may connect. Away from home, the phone needs a way in, like Tailscale (the Remote access add-on).</p>
    <div class="row" style="justify-content:flex-end"><button class="primary" data-act="closeModal">Done</button></div>`;
}

export function uploadDialog(folder: string) {
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<form class="modal" style="max-width:480px"><h3 style="margin-top:0">Get files from someone</h3><p class="small muted">Files go into <code>${esc(folder)}</code>. They only see a page to send files, never what's in the folder.</p>
    <div class="field"><label>What it's for (they see this)</label><input name="title" maxlength="120" placeholder="Move-in photos for 12 Oak St" required></div><div class="field"><label>A note for them (optional)</label><input name="note" maxlength="500"></div>
    <div class="grid2"><div class="field"><label>Works for</label><select name="days"><option value="1">1 day</option><option value="7">7 days</option><option value="14" selected>2 weeks</option><option value="30">30 days</option><option value="365">1 year</option></select></div>
      <div class="field"><label>Takes up to</label><select name="max_mb"><option value="500">500 MB</option><option value="5120" selected>5 GB</option><option value="51200">50 GB</option></select></div></div>
    <label class="row small"><input type="checkbox" name="ask" checked> Ask their name, and give each person a folder of their own</label><div id="ulout"></div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button type="button" data-act="closeModal">Close</button><button class="primary" id="ulgo">Make link</button></div></form>`;
  document.body.appendChild(bg);
  $<HTMLFormElement>("form", bg).onsubmit = e => { e.preventDefault(); const d = Object.fromEntries(new FormData(e.target as HTMLFormElement)) as Record<string, string>;
    guard(async () => { const r = await api<{ url: string }>("/api/upload-links", { method: "POST", body: { folder, title: d.title, note: d.note, days: Number(d.days), max_mb: Number(d.max_mb), ask_name: d.ask === "on" } });
      $("#ulout", bg).innerHTML = `<div class="note small"><b>Send them this:</b><div class="row"><code class="grow ellip">${esc(r.url)}</code><button type="button" class="sm" data-act="copyText" data-v="${esc(r.url)}">Copy</button></div>${/\/\/(192\.168|10\.|172\.|localhost|127\.)|\.local[:/]|\.ts\.net/.test(r.url) ? `<div class="muted" style="margin-top:6px">This address only works on your home network or Tailscale. For someone outside, OneNAS needs a public address: ${meRole() === "owner" ? "set it in Settings → Connections → Alerts, “Address you open OneNAS at”" : "the owner can set one"}.</div>` : ""}</div>`;
      $("#ulgo", bg).hidden = true; reUp(); }); };
}

export const actions = {
  ulNew: () => guard(async () => { const f = await pickFolder("Which folder should the files go into?"); if (f) uploadDialog(f); else if (f === "") toast("Pick a folder, not the top of the NAS"); }),
  ulHere: el => uploadDialog(el.dataset.path ?? ""),
  ulEnd: el => guard(async () => { await api(`/api/upload-links/${el.dataset.id}/end`, { method: "POST" }); toast("Turned off"); reUp(); }),
  phNew: () => { const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:560px"><form><h3 style="margin-top:0">Add a phone</h3><div class="field"><label>Name</label><input name="name" maxlength="60" value="iPhone" required></div><div class="field"><label>Files go into</label><input name="folder" list="folderlist" value="${esc(ph?.folder ?? "Inbox")}" required></div>
      <div class="row" style="justify-content:flex-end"><button type="button" data-act="closeModal">Cancel</button><button class="primary">Next</button></div></form></div>`;
    document.body.appendChild(bg);
    $<HTMLFormElement>("form", bg).onsubmit = e => { e.preventDefault(); const d = Object.fromEntries(new FormData(e.target as HTMLFormElement));
      guard(async () => { const r = await api<{ key: string; url: string }>("/api/phone", { method: "POST", body: d });
        // The key is shown only now. Back doesn't take it away (main.ts), and when it took the question away while the key was being made, it's brought back
        bg.dataset.once = ""; $(".modal", bg).innerHTML = stepsHTML(r.url, r.key); document.body.appendChild(bg); rePh(); }); }; },
  phDel: el => guard(async () => { if (!confirm(`Turn off sending from ${el.dataset.n}? Its shortcut stops working.`)) return; await api(`/api/phone/${el.dataset.id}`, { method: "DELETE" }); rePh(); }),
} satisfies Actions;
