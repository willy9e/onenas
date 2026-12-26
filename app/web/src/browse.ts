import type { Actions, BrowseResult, FsResult, LockedFile, LockedList, Params, Uploaded } from "./types";
import { $, $maybe, SORT_LABEL, api, esc, fmtBytes, fmtDate, guard, icon, ls, refusal, toast } from "./dom";
import { rerenderItems } from "./events";
import { itemsHTML, layoutButtons, updateBulk } from "./items";
import { closePreview, stillOpen } from "./preview";
import { can, canAll, go, isOwner, mayOpen, parseHash, render, runsIt } from "./router";
import { pref, setPrefs } from "./prefs";
import type { PrefValues } from "./prefs-types";
import { askPassword } from "./security";
import { toSignIn } from "./signed-out";
import { S, onPage, sameAddress, view } from "./state";

export async function viewBrowse(params: Params, rest?: string) {
  const path = rest || "";
  const sort = params.sort || pref("browse.sort");
  S.layout = pref("browse.layout");
  const here = onPage("browse");
  const d = await api<BrowseResult>(`/api/browse?path=${encodeURIComponent(path)}&sort=${sort}${pref("browse.hidden") ? "&hidden=1" : ""}`);
  if (!here()) return;
  if (d.locked) return viewLocked(path);
  S.results = d.files; S.browsePath = path;
  const sizes = pref("browse.sizes"), drives = new Set(!path && pref("browse.drives") === "group" ? S.cfg.drives ?? [] : []);
  const folderHTML = (f: BrowseResult["folders"][number]) => {
    const fp = (path ? path + "/" : "") + f.name;
    return `<div class="folder ${f.locked ? "locked" : ""}" data-act="cd" data-path="${esc(fp)}">${icon(f.locked ? "lock" : drives.has(f.name) ? "drive" : "folder")}<div class="grow"><div>${esc(f.name)}</div>${sizes || f.locked ? `<div class="meta">${f.locked ? "Locked" : `${f.files.toLocaleString()} files · ${fmtBytes(f.bytes)}`}</div>` : ""}</div>
      ${isOwner() || (["organize", "delete", "share"] as const).some(r => can(r, fp)) ? `<button class="x fmenu" data-act="folderMenu" data-path="${esc(fp)}" data-locked="${f.locked ? 1 : ""}" aria-label="More for ${esc(f.name)}">⋯</button>` : ""}</div>`;
  };
  const dfold = d.folders.filter(f => drives.has(f.name)), rest2 = d.folders.filter(f => !drives.has(f.name));
  const parts = path ? path.split("/") : [];
  const crumbs = [`<a href="#/browse">Home</a>`].concat(parts.map((p, i) =>
    `<span class="muted">/</span><a href="#/browse/${parts.slice(0, i + 1).map(encodeURIComponent).join("/")}">${esc(p)}</a>`)).join("");
  view().innerHTML = `
    <div class="crumbs">${icon("folder")}${crumbs}</div>
    <div class="toolbar"><span class="muted">${sizes ? `${d.folders.length} folders · ${d.files.length}${d.more ? "+" : ""} files` : ""}</span>
      <select data-act="bsort" aria-label="Sort">${["name", "newest", "oldest", "largest"].map(k => `<option value="${k}" ${sort === k ? "selected" : ""}>${SORT_LABEL[k]}</option>`).join("")}</select>
      <span class="right row">${layoutButtons()}${path ? `<button class="sm" data-act="searchHere" data-path="${esc(path)}">${icon("search")}<span class="hide-sm">Search here</span></button>` : ""}${path && can("share", path) ? `<button class="sm" data-act="shareFolderHere" data-path="${esc(path)}" title="Share this folder with other accounts on this NAS">${icon("users")}<span class="hide-sm">Share folder</span></button>` : ""}${path && mayOpen("ask") ? `<button class="sm" data-act="askHere" data-path="${esc(path)}">${icon("ask")}<span class="hide-sm">Ask</span></button>` : ""}${path && can("share", path) ? `<button class="sm" data-act="shareFolder" data-path="${esc(path)}">${icon("link")}<span class="hide-sm">Share</span></button>` : ""}${path && can("share", path) && can("add", path) ? `<button class="sm" data-act="ulHere" data-path="${esc(path)}" title="Get files from someone: a link for adding files to this folder">${icon("download")}<span class="hide-sm">Get files</span></button>` : ""}${!path && runsIt() ? `<button class="sm" data-act="goImport" title="Import a Google Takeout or iCloud export">${icon("download")}<span class="hide-sm">Import</span></button>` : ""}${can("add", path) ? `<button class="sm" data-act="fsNewFolder">${icon("plus")}<span class="hide-sm">New folder</span></button><button class="sm" data-act="fsUpload">${icon("upload")}<span class="hide-sm">Upload</span></button>` : ""}</span></div>
    ${dfold.length ? `<h3 class="small muted">Drives</h3><div class="folders">${dfold.map(folderHTML).join("")}</div>${rest2.length ? `<h3 class="small muted">Folders</h3>` : ""}` : ""}
    ${rest2.length ? `<div class="folders">${rest2.map(folderHTML).join("")}</div>` : ""}
    ${d.more ? `<div class="note small">This folder has more files than the ${d.files.length.toLocaleString()} shown here. Search to find the others.</div>` : ""}
    <div id="results">${d.files.length ? itemsHTML(d.files) : d.folders.length ? "" : `<div class="empty">${d.missing ? GONE : can("add", path) ? "Nothing here yet. Drop files on this page to upload them." : "Nothing indexed here yet."}</div>`}</div>
    <input type="file" id="fsFiles" multiple hidden>`;
  if (can("add", path)) dropUpload(view(), () => S.browsePath || "");
}

// Upload: the Upload button, or files dropped anywhere on the Browse page. The place that pages are drawn in stays when another one is
// opened, and this with it: a file dropped on Photos went into the folder that was seen last
export function dropUpload(el: HTMLElement, where: () => string) {
  // Its address is Browse's as soon as it's pressed: the page before is on the screen until the folder has come, or for good when it couldn't be read
  const browsing = () => onPage("browse")() && !!$maybe(".crumbs, .lockgate", el);
  el.ondragover = e => { if ([...(e.dataTransfer?.types ?? [])].includes("Files")) { e.preventDefault(); if (browsing()) el.classList.add("dropping"); } };
  el.ondragleave = e => { if (e.target === el) el.classList.remove("dropping"); };
  el.ondrop = e => {
    el.classList.remove("dropping");
    const files = [...(e.dataTransfer?.files ?? [])];
    if (!files.length) return;           // words dragged into a box are the box's
    e.preventDefault();
    if (browsing()) uploadFiles(files, where());
    else toast("Files are uploaded in Browse: open the folder they should go into and drop them there.", 5000);
  };
}

/** Why sending a file got no answer. The browser says no more than that it failed, also when it's the file that couldn't be
 *  read: a folder was dropped on the page, or the file was moved away since it was picked */
const unsent = (f: File) => (f.size ? f.slice(0, 1) : f).arrayBuffer().then(() => "The NAS didn't answer. Check the connection and try again.",
  () => "The browser couldn't read it. If it's a folder, make one here with New folder and drop its files in there.");

export async function uploadFiles(fs: File[], path: string) {
  let done = 0; const failed: string[] = [], unlisted: string[] = [], here = sameAddress();
  const t = document.createElement("div"); t.className = "toast"; document.body.appendChild(t);
  try {
    for (const [i, f] of fs.entries()) {
      t.textContent = `Uploading ${i + 1} of ${fs.length}: ${f.name}`;        // its place among them, also after one that wasn't taken
      // A request that gets no answer (the Wi-Fi dropped, the NAS is restarting) is a file that wasn't uploaded, like one the
      // NAS refuses: the next one is tried, and the end says how many went and why the first of the others didn't
      const r = await fetch(`/api/fs/upload?path=${encodeURIComponent(path)}&name=${encodeURIComponent(f.name)}`, { method: "POST", body: f, headers: { "Content-Type": "application/octet-stream" } }).catch(() => Response.error());
      if (r.status === 401) { await toSignIn(r); return; }           // the next one would be turned away too
      if (r.ok) done++; else { let m = r.status ? r.statusText : await unsent(f); try { m = refusal(((await r.json()) as { detail?: unknown }).detail, m); } catch { } failed.push(`${f.name}: ${m}`); }
      if (r.ok && ((await r.json().catch(() => null)) as Uploaded | null)?.id === null) unlisted.push(f.name);
    }
  } finally { t.remove(); }            // however it ends: the line doesn't stay as if the upload were still going
  // One that scans leave out isn't in the folder's list, which is drawn next: it would look lost
  const aside = unlisted.length ? ` ${unlisted.length === 1 ? `${unlisted[0]} is` : `${unlisted.length} of them are`} on the NAS, but not in the list here: OneNAS leaves out programs' own files, and what's left out in Settings.` : "";
  toast((failed.length ? `Uploaded ${done}; couldn't upload ${failed.length} (${failed[0]})${aside && "."}` : `Uploaded ${done} file${done === 1 ? "" : "s"}.`) + aside, 5000);
  if (here()) render();        // not another page, opened during a long upload: drawn again, it would lose what's half done there
}

/** How many of the files somebody picked stay where they are, and why the first one does. The NAS names 20 of them at most */
const stayed = (errors: string[], why: string) => errors.length ? `${errors.length < 20 ? errors.length : "20 or more"} ${why}: ${errors[0]}` : "";

/** For add-ons from before there were switches: the pages here ask can() for the right itself */
export const canManage = () => canAll("organize");

// A folder picker: type to filter every folder OneNAS knows
type FolderEntry = string | { path?: string; name?: string };
export async function pickFolder(title: string, start = ""): Promise<string | null> {
  const here = sameAddress("over"), all = await api<FolderEntry[] | { folders?: FolderEntry[] }>("/api/folders?depth=4");
  if (!here()) return null;            // the page was left while it was on its way: a box doesn't go along (main.ts)
  const list = (Array.isArray(all) ? all : all.folders) || [];
  const names = list.map(f => typeof f === "string" ? f : f.path || f.name || "").filter(Boolean);
  // The NAS lists 1,000 folders at most, the ones nearest the top. A list that long may not be all of them:
  // the picker says so, and offers a path typed in full though it isn't listed (the NAS refuses one that isn't there).
  const cut = names.length >= 1000;
  return new Promise<string | null>(resolve => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:480px"><h3 style="margin-top:0">${esc(title)}</h3>
      <input id="pfq" placeholder="Type to find a folder" value="${esc(start)}" autocomplete="off">${cut ? `<div class="small muted" style="margin-top:6px">Only 1,000 folders are listed, the ones nearest the top. To use one that isn't here, type its full path, like Photos/2019/Rome.</div>` : ""}<div class="list pflist" id="pfl"></div>
      <div class="row" style="justify-content:flex-end;margin-top:10px"><button id="pfx">Cancel</button></div></div>`;
    document.body.appendChild(bg);
    const draw = () => { const q = $<HTMLInputElement>("#pfq").value.trim().toLowerCase();
      const hits = ["", ...names].filter(n => !q || n.toLowerCase().includes(q)).slice(0, 60);
      const typed = $<HTMLInputElement>("#pfq").value.trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
      const own = cut && typed && !names.some(n => n.toLowerCase() === typed.toLowerCase())
        ? `<a class="it" href="javascript:void 0" data-p="${esc(typed)}">${icon("folder")}<span class="grow">${esc(typed)}</span><span class="small muted">as you typed it</span></a>` : "";
      $("#pfl").innerHTML = hits.map(n => `<a class="it" href="javascript:void 0" data-p="${esc(n)}">${icon("folder")}<span class="grow">${esc(n || "Top of the NAS")}</span></a>`).join("") + own; };
    draw(); $("#pfq").oninput = draw; $("#pfq").focus();
    $("#pfl").onclick = e => { const a = (e.target as HTMLElement).closest<HTMLElement>("[data-p]"); if (!a) return; bg.remove(); resolve(a.dataset.p ?? ""); };
    $("#pfx").onclick = () => { bg.remove(); resolve(null); };
  });
}

const GONE = "This folder isn't on the NAS. It may have been moved, renamed or deleted.";

export async function viewLocked(path: string) {
  const here = onPage("browse");
  dropUpload(view(), () => path);        // the NAS says no to that. It used to go into the folder seen before this one, for all to find
  const parts = path.split("/");
  const crumbs = [`<a href="#/browse">Home</a>`].concat(parts.map((p, i) => `<span class="muted">/</span><a href="#/browse/${parts.slice(0, i + 1).map(encodeURIComponent).join("/")}">${esc(p)}</a>`)).join("");
  let d: LockedList;
  try { d = await api<LockedList>(`/api/locked/list?path=${encodeURIComponent(path)}`); }
  catch (e) {
    const open = await api<{ open: boolean }>("/api/locked").then(l => l.open).catch(() => false);
    if (!here()) return;
    // With the lock open it isn't the password that's missing: it was asked for again after each try
    if (open) { view().innerHTML = `<div class="crumbs">${icon("lock")}${crumbs}</div><div class="empty">${GONE}</div>`; return; }
    view().innerHTML = `<div class="lockgate">${icon("lock")}<h2>${esc(path.split("/").pop())} is locked</h2>
      <p class="muted">Enter your password to open locked folders in this browser for 10 minutes. What's inside isn't indexed, searched or shared.</p>
      <form id="lkf" class="row" style="justify-content:center"><input type="password" id="lkpw" autocomplete="current-password" placeholder="Password" style="max-width:260px"><button class="primary">Open</button></form></div>`;
    $("#lkpw").focus();
    $("#lkf").onsubmit = ev => { ev.preventDefault(); guard(async () => { await api("/api/locked/open", { method: "POST", body: { password: $<HTMLInputElement>("#lkpw").value } }); if (here()) viewLocked(path); }); };
    return;
  }
  if (!here()) return;
  const url = (f: LockedFile) => `/api/locked/file?path=${encodeURIComponent(f.path)}`;
  view().innerHTML = `<div class="crumbs">${icon("lock")}${crumbs}</div>
    <div class="toolbar"><span class="muted">${d.folders.length} folders · ${d.files.length} files · open for 10 minutes</span><span class="right"><button class="sm" data-act="lockClose">Lock now</button></span></div>
    ${d.folders.length ? `<div class="folders">${d.folders.map(f => `<div class="folder" data-act="cd" data-path="${esc(path + "/" + f.name)}">${icon("folder")}<div class="grow">${esc(f.name)}</div></div>`).join("")}</div>` : ""}
    <div class="list">${d.files.map(f => `<div class="it"><div class="grow"><a class="name" href="${url(f)}" target="_blank" rel="noopener">${esc(f.name)}</a><div class="path">${fmtBytes(f.size)} · ${fmtDate(f.mtime * 1000)}</div></div>
      <a class="small" href="${url(f)}&download=true">Download</a></div>`).join("") || `<div class="empty">Nothing here.</div>`}</div>`;
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  layout: el => {
    S.layout = el.dataset.v === "grid" ? "grid" : "list"; ls("layout", S.layout); rerenderItems();
    const r = parseHash().route;
    if (r === "search" || r === "browse") guard(() => setPrefs({ [`${r}.layout`]: S.layout } as Partial<PrefValues>));
  },
  cd: el => { closePreview(); go("browse", {}, el.dataset.path); },
  searchHere: el => go("search", { folder: el.dataset.path }),
  fsNewFolder: () => guard(async () => { const n = prompt("Name the new folder"); if (!n || !n.trim()) return;
    await api("/api/fs/folder", { method: "POST", body: { path: S.browsePath || "", name: n.trim(), there: true } }); render(); }),
  fsUpload: () => { const i = $<HTMLInputElement>("#fsFiles"); i.onchange = () => { const fs = [...(i.files ?? [])]; i.value = ""; if (fs.length) uploadFiles(fs, S.browsePath || ""); }; i.click(); },
  // Pressing OK without changing the name asks for nothing, also when it ends in a space (what's typed is sent without it)
  fsRenameItem: el => guard(async () => { const id = Number(el.dataset.id), old = el.dataset.name, n = prompt("Rename to", old); if (!n || n === old || n.trim() === old) return;
    await api("/api/fs/rename", { method: "POST", body: { item_id: id, name: n.trim() } }); toast("Renamed. Undo it from History."); if (stillOpen(id)) closePreview(); render(); }),
  fsRenameFolder: el => guard(async () => { const old = (el.dataset.path ?? "").split("/").pop(), n = prompt("Rename the folder to", old); if (!n || n === old || n.trim() === old) return;
    await api("/api/fs/rename", { method: "POST", body: { path: el.dataset.path, name: n.trim() } }); render(); }),
  fsMoveFolder: el => guard(async () => { const to = await pickFolder(`Move ${(el.dataset.path ?? "").split("/").pop()} to…`); if (to === null) return;
    const r = await api<FsResult>("/api/fs/move", { method: "POST", body: { folders: [el.dataset.path], to } }); toast(r.errors.length ? r.errors[0] : r.moved ? "Moved" : r.missing ? "It isn't there any more" : "It's in that folder already"); render(); }),
  fsMoveSel: () => guard(async () => { const to = await pickFolder(`Move ${S.sel.size} file${S.sel.size === 1 ? "" : "s"} to…`, S.browsePath || ""); if (to === null) return;
    const r = await api<FsResult>("/api/fs/move", { method: "POST", body: { item_ids: [...S.sel], to } }), left = stayed(r.errors, "couldn't be moved");
    toast(r.moved ? `Moved ${r.moved}. Undo it from History. ${left}` : left || "Nothing was moved: it's in that folder already, or isn't there any more", left ? 6000 : 4000); S.sel.clear(); updateBulk(); render(); }),
  fsTrashItem: el => guard(async () => { const id = Number(el.dataset.id); if (!confirm("Move this file to the Trash? You can put it back from the Trash.")) return;
    const r = await api<FsResult>("/api/fs/trash", { method: "POST", body: { item_ids: [id] } });
    if (r.errors.length) { toast(r.errors[0], 6000); return; }            // it stays where it is, and its details open
    toast(r.trashed ? "In the Trash" : "It isn't there any more"); if (stillOpen(id)) closePreview(); render(); }),
  fsTrashSel: () => guard(async () => { if (!confirm(`Move ${S.sel.size} file${S.sel.size === 1 ? "" : "s"} to the Trash? You can put them back from the Trash.`)) return;
    const r = await api<FsResult>("/api/fs/trash", { method: "POST", body: { item_ids: [...S.sel] } }), left = stayed(r.errors, "couldn't go there");
    toast(`${r.trashed} in the Trash${left && `; ${left}`}`, left ? 6000 : undefined); S.sel.clear(); updateBulk(); render(); }),
  fsTrashFolder: el => guard(async () => { if (!confirm(`Move the folder ${el.dataset.path} and everything in it to the Trash? You can put it back from the Trash.`)) return;
    const r = await api<FsResult>("/api/fs/trash", { method: "POST", body: { folders: [el.dataset.path] } }); toast(r.errors.length ? r.errors[0] : r.trashed ? "In the Trash" : "It isn't there any more"); render(); }),
  lockFolder: el => guard(async () => {
    if (!confirm(`Lock ${el.dataset.path}?\n\nOneNAS will forget what it knows of the files inside: they won't be in search, Ask, Home or alerts. The tags, details and reminders you gave them, their places in albums and their earlier versions are gone for good, also if you stop locking the folder later.\n\nIts share links are turned off, and opening it asks for your password. The files themselves don't change.`)) return;
    const n = (await api<{ forgot?: number }>("/api/locked", { method: "POST", body: { path: el.dataset.path } })).forgot;
    toast(n === undefined ? "It was locked already" : `Locked. OneNAS forgot ${n} indexed file${n === 1 ? "" : "s"} inside.`, 4500); render(); }),
  unlockFolder: el => guard(async () => { const pw = await askPassword(`Stop locking ${el.dataset.path}? OneNAS will index it again, as new files.`); if (!pw) return;
    await api("/api/locked/remove", { method: "POST", body: { path: el.dataset.path, password: pw } }); render(); }),
  lockClose: () => guard(async () => { await api("/api/locked/close", { method: "POST" }); render(); }),
} satisfies Actions;
