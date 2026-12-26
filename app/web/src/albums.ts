// Albums (picked by hand, or smart: a saved search that fills itself) and what's shared between
// the accounts on this NAS (albums.py)
import type { Actions, AlbumCard, AlbumPage, Item, SharedPage } from "./types";
import { $maybe, api, errText, esc, fmtDate, guard, icon, tgtEl, toast } from "./dom";
import { pref } from "./prefs";
import { parseHash, runsIt } from "./router";
import { S, onPage, sameAddress, view } from "./state";

const browseLink = (p: string) => `#/browse/${p.split("/").map(encodeURIComponent).join("/")}`;
const A: { page?: AlbumPage; shown: number; users?: { id: number; name: string }[] } = { shown: 0 };
// Every filter of the Search page (FILTER_KEYS in search.ts) is here, as in the NAS's SMART_KEYS: one that's missing is
// left out of the album without a word (the sizes were: "Large videos" kept as an album held every video)
const SMART_LABEL: Record<string, string> = { q: "words", kind: "kind", category: "category", tag: "tag", folder: "folder", ext: "type", date_from: "from",
  date_to: "to", size_min: "at least", size_max: "at most", doc_type: "document type", correspondent: "from", person: "person", sort: "order" };

function cover(a: AlbumCard) {
  const src = a.cover ? (a.mine ? `/api/thumb/${a.cover}` : `/api/albums/${a.id}/thumb/${a.cover}`) : "";
  // A sensitive cover is blurred for an account that blurs them. Not with Photos' "tap to show": a tap on the card opens the album.
  const blur = a.cover_sensitive && pref("photos.sensitive") === "blur";
  return src ? `<img src="${src}" alt="" loading="lazy" decoding="async" onerror="this.remove()"${blur ? ' class="blurred"' : ""}>` : `<span class="albumicon">${icon(a.smart ? "search" : "album")}</span>`;
}
const albumCard = (a: AlbumCard) => `<a class="albumcard" href="#/albums/${a.id}"><div class="acover">${cover(a)}</div>
  <b>${esc(a.name)}</b><span class="muted small">${a.smart ? "Smart album" : `${a.files.toLocaleString()} file${a.files === 1 ? "" : "s"}`}${a.shared_by ? ` · from ${esc(a.shared_by)}` : a.shared_with.length ? ` · shared with ${esc(a.shared_with.join(", "))}` : ""}</span></a>`;

export async function viewAlbums(_p: unknown, rest?: string) {
  if (rest) return viewAlbum(Number(rest));
  const here = onPage("albums"), list = await api<AlbumCard[]>("/api/albums");
  if (!here()) return;
  const mine = list.filter(a => a.mine), shared = list.filter(a => !a.mine);
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Albums</h2><span class="right row"><button class="sm primary" data-act="albumNew">${icon("plus")} New album</button><button class="sm" data-act="albumNewSmart">${icon("search")} New smart album</button></span></div>
    <p class="muted small">Pick photos and files for an album from Photos, Search or Browse (Select, then Add to album), or make a smart album: a search that keeps itself up to date ("receipts this year", "Anna at the beach"). Share an album with the other accounts on this NAS.</p>
    <div id="albumform"></div>
    ${mine.length ? `<div class="albumgrid">${mine.map(albumCard).join("")}</div>` : `<div class="empty">No albums yet.</div>`}
    ${shared.length ? `<h3>Shared with you</h3><div class="albumgrid">${shared.map(albumCard).join("")}</div>` : ""}`;
}

function tileFor(a: AlbumPage["album"], it: Item) {
  const src = a.mine ? `/api/thumb/${it.id}` : `/api/albums/${a.id}/thumb/${it.id}`;
  // A sensitive picture is blurred until tapped, for an account that blurs them, as in Photos. While choosing
  // files a tap ticks it, so there it's blurred and nothing more.
  const blur = !!it.sensitive && pref("photos.sensitive") === "blur";
  // A Live Photo says so and plays its few seconds, as in Photos. Not while files are chosen: the tick box sits where LIVE does
  const live = it.live_id && pref("photos.live") && !S.selecting ? it.live_id : null;
  return `<a href="javascript:void 0" data-act="albumOpen" data-id="${it.id}" class="${it.kind === "video" ? "isvid" : ""}${live ? " islive" : ""}${blur && !S.selecting ? " sens" : ""}" ${live ? `data-live-src="/api/file/${live}"` : ""} aria-label="${esc(it.name)}">
    ${S.selecting ? `<input type="checkbox" class="ck" data-act="albumPick" data-id="${it.id}" ${S.sel.has(it.id) ? "checked" : ""}>` : ""}
    <img loading="lazy" decoding="async" src="${src}" alt=""${blur && S.selecting ? ' class="blurred"' : ""} onerror="this.parentNode.classList.add('nothumb');this.remove()">${it.kind === "video" ? `<span class="vid">${icon("play")}</span>` : ""}${live ? `<span class="livebadge">LIVE</span>` : ""}</a>`;
}

/** The page of a smart album that can't be opened: one kept with a day or a size the NAS can't read, from before it
 *  refused those, answers every opening with the reason. Its name, the reason and the two buttons that are nowhere but
 *  on an album's page: it could neither be put right nor be got rid of. */
function unread(a: AlbumCard, why: string) {
  // what Rename offers is this album's name, not the one of the album that was open before
  A.page = { album: { id: a.id, name: a.name, smart: {}, mine: a.mine, others_add: a.others_add, cover: a.cover, shared_by: a.shared_by }, items: [], total: 0, shared_with: [] };
  A.shown = 0;
  view().innerHTML = `<div class="toolbar"><a href="#/albums"><button class="sm ghost">${icon("back")} Albums</button></a><h2 style="margin:0">${esc(a.name)}</h2>
      <span class="muted small">Smart album${a.shared_by ? ` · shared by ${esc(a.shared_by)}` : ""}</span>
      ${a.mine ? `<span class="right row"><button class="sm" data-act="albumRename" data-id="${a.id}">Rename</button><button class="sm ghost" data-act="albumDelete" data-id="${a.id}">Delete album</button></span>` : ""}</div>
    <div class="empty">This smart album can't be opened: ${esc(why)}.<br>
      ${a.mine ? "Delete it and make it again: search for what the album should hold, then choose Save as smart album." : `Only ${esc(a.shared_by ?? "whoever made it")} can delete it and make it again.`}</div>`;
}

const UNREAD: Record<string, string> = { date_from: "its first day", date_to: "its last day", size_min: "its smallest size", size_max: "its largest size" };
/** What the NAS can't read of the search an album was kept with ("date_from isn't a date (YYYY-MM-DD)", routes/common.py), with the filter in
 *  words. "" for anything else that went wrong: no answer, or a mistake of the NAS's, is over the next time the album is opened. */
const cantRead = (e: unknown) => { const m = /^(\w+) (isn't .+)$/.exec(errText(e)); return m && UNREAD[m[1]] ? `${UNREAD[m[1]]} ${m[2]}` : ""; };

async function viewAlbum(id: number, more = false) {
  const here = onPage("albums"), off = more ? A.shown : 0;
  let d: AlbumPage;
  try { d = await api<AlbumPage>(`/api/albums/${id}?offset=${off}&limit=200`); }
  catch (e) {
    // The list of albums doesn't run their searches: a smart album whose search can't be read is on it, and gets a page from there. One that
    // couldn't be opened just now doesn't: that page says to delete it.
    const why = more ? "" : cantRead(e), a = why ? (await api<AlbumCard[]>("/api/albums").catch(() => [])).find(x => x.id === id && x.smart) : undefined;
    if (!a) throw e;
    if (here()) unread(a, why);
    return;
  }
  if (!here()) return;
  if (!more) { A.page = d; A.shown = 0; } else if (A.page) A.page.items.push(...d.items);
  A.shown += d.items.length;
  const a = d.album, p = A.page ?? d;
  const smart = a.smart ? Object.entries(a.smart).filter(([k]) => k !== "sort").map(([k, v]) => `<span class="chip">${esc(SMART_LABEL[k] ?? k)}: ${esc(k === "person" ? "someone" : k === "size_min" || k === "size_max" ? `${v} MB` : v)}</span>`).join(" ") : "";
  view().innerHTML = `<div class="toolbar"><a href="#/albums"><button class="sm ghost">${icon("back")} Albums</button></a><h2 style="margin:0">${esc(a.name)}</h2>
      <span class="muted small">${d.total.toLocaleString()} file${d.total === 1 ? "" : "s"}${a.shared_by ? ` · shared by ${esc(a.shared_by)}` : ""}</span>
      <span class="right row">${a.mine ? `<button class="sm" data-act="albumShare" data-id="${id}">${icon("users")} Share${d.shared_with.length ? ` (${d.shared_with.length})` : ""}</button><button class="sm" data-act="albumRename" data-id="${id}">Rename</button>` : ""}
      ${!a.smart && (a.mine || a.others_add) ? `<button class="sm ${S.selecting ? "primary" : ""}" data-act="albumSelect" data-id="${id}">Select</button>` : ""}
      ${a.mine ? `<button class="sm ghost" data-act="albumDelete" data-id="${id}">Delete album</button>` : ""}</span></div>
    ${smart ? `<p class="small">Smart album: ${smart} <a href="#/search?${new URLSearchParams(a.smart ?? {}).toString()}">Open as a search</a></p>` : ""}
    ${d.shared_with.length && a.mine ? `<p class="muted small">Shared with ${esc(d.shared_with.map(u => u.name).join(", "))}.</p>` : ""}
    ${S.selecting && !a.smart ? `<div class="row" style="margin-bottom:10px"><span class="small" id="alsel">${S.sel.size} selected</span><button class="sm" data-act="albumRemove" data-id="${id}">Take out of the album</button></div>` : ""}
    <div id="albumform"></div>
    ${p.items.length ? `<div class="pgrid">${p.items.map(it => tileFor(a, it)).join("")}</div>` : `<div class="empty">${a.smart ? "Nothing matches this search yet." : "Nothing in this album yet. Select photos or files elsewhere and choose Add to album."}</div>`}
    ${A.shown < d.total ? `<div style="text-align:center;margin:14px"><button class="sm" data-act="albumMore" data-id="${id}">Show more</button></div>` : ""}`;
}

/** An album drawn again after a change to it, if it's still the one that's open: not over the list, or over another album */
const again = (id: number) => { if (parseHash().rest === String(id)) viewAlbum(id); };

function lightbox(a: AlbumPage["album"], it: Item) {
  const big = a.mine ? `/api/thumb/${it.id}?size=large` : `/api/albums/${a.id}/thumb/${it.id}?size=large`;
  const file = a.mine ? `/api/file/${it.id}` : `/api/albums/${a.id}/file/${it.id}`;
  const still = `<img src="${big}" alt="" style="width:100%;max-height:75vh;object-fit:contain">`, live = it.live_id && pref("photos.live") ? it.live_id : null;
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal" style="max-width:min(92vw,1100px)">
      ${it.kind === "video" ? `<video controls src="${file}" style="width:100%;max-height:75vh"></video>`
        : live ? `<div class="lbmedia islive" data-live-src="/api/file/${live}" style="display:block">${still}<span class="livebadge">LIVE</span></div><div class="muted small">Live Photo: press and hold to play.</div>` : still}
      <div class="row" style="margin-top:10px"><b class="grow">${esc(it.name)}</b><span class="muted small">${it.mtime ? fmtDate(it.mtime) : ""}</span>
      <a href="${file}" target="_blank" rel="noopener"><button class="sm">Open</button></a><a href="${file}?download=true"><button class="sm">Download</button></a><button class="sm" data-act="closeModal">Close</button></div></div>`;
  bg.onclick = e => { if (e.target === bg) bg.remove(); };
  document.body.appendChild(bg);
}

async function users() {
  if (!A.users) A.users = (await api<SharedPage>("/api/shared")).users;
  return A.users;
}

function pickUsers(title: string, chosen: number[], note: string): Promise<number[] | null> {
  const here = sameAddress("over");
  return users().then(us => !here() ? null : new Promise(done => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal"><h2>${esc(title)}</h2><p class="muted small">${note}</p>
      ${us.length ? us.map(u => `<label class="row"><input type="checkbox" value="${u.id}" ${chosen.includes(u.id) ? "checked" : ""}> ${esc(u.name)}</label>`).join("") : `<p>There are no other accounts on this NAS yet. ${runsIt() ? 'Add them in <a href="#/settings/accounts">Settings → Accounts</a>.' : "The owner adds them."}</p>`}
      <div class="actions" style="justify-content:flex-end"><button data-m="cancel">Cancel</button>${us.length ? `<button class="primary" data-m="ok">Save</button>` : ""}</div></div>`;
    bg.onclick = e => {
      const m = tgtEl(e).dataset.m;
      if (e.target === bg || m === "cancel") { bg.remove(); done(null); }
      if (m === "ok") { const ids = [...bg.querySelectorAll<HTMLInputElement>("input:checked")].map(i => Number(i.value)); bg.remove(); done(ids); }
    };
    document.body.appendChild(bg);
  }));
}

/** Choose an album (or a new one) for these files */
export async function addToAlbum(ids: number[]) {
  const here = sameAddress("over"), list = (await api<AlbumCard[]>("/api/albums")).filter(a => !a.smart && (a.mine || a.others_add));
  if (!here()) return;
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal"><h2>Add ${ids.length} to an album</h2>
    <select id="albPick" style="width:100%">${list.map(a => `<option value="${a.id}">${esc(a.name)}</option>`).join("")}<option value="">A new album…</option></select>
    <input id="albNew" placeholder="New album's name" style="width:100%;margin-top:8px;${list.length ? "display:none" : ""}">
    <div class="actions" style="justify-content:flex-end"><button data-m="cancel">Cancel</button><button class="primary" data-m="ok">Add</button></div></div>`;
  const sel = bg.querySelector<HTMLSelectElement>("#albPick"), nw = bg.querySelector<HTMLInputElement>("#albNew");
  sel?.addEventListener("change", () => { if (nw) nw.style.display = sel.value ? "none" : ""; });
  bg.onclick = e => guard(async () => {
    const m = tgtEl(e).dataset.m;
    if (e.target === bg || m === "cancel") { bg.remove(); return; }
    if (m !== "ok") return;
    let aid = Number(sel?.value || 0);
    if (!aid) {
      const name = (nw?.value ?? "").trim(); if (!name) { toast("Give the new album a name"); return; }
      aid = (await api<{ id: number }>("/api/albums", { method: "POST", body: { name, items: ids } })).id;
      bg.remove(); toast(`Made the album ${name}`); return;
    }
    const r = await api<{ added: number }>(`/api/albums/${aid}`, { method: "PUT", body: { add: ids } });
    bg.remove(); toast(`Added ${r.added} to ${list.find(a => a.id === aid)?.name ?? "the album"}`);
  });
  document.body.appendChild(bg);
}

/** Turn the search on screen into a smart album */
export async function saveSmart(params: Record<string, string>) {
  const keep = Object.fromEntries(Object.entries(params).filter(([k, v]) => v && k in SMART_LABEL));
  // An order alone is nothing to look for: the album would hold every file, and the NAS says no to that
  if (!Object.keys(keep).some(k => k !== "sort")) { toast("Search for something first, then save it as a smart album"); return; }
  const name = prompt("Name this smart album:", keep.q || ""); if (!name?.trim()) return;
  const here = sameAddress(), r = await api<{ id: number }>("/api/albums", { method: "POST", body: { name: name.trim(), smart: keep } });
  toast(`Made the smart album ${name.trim()}`); if (here()) location.hash = `#/albums/${r.id}`;
}

export async function viewShared() {
  const here = onPage("shared"), d = await api<SharedPage>("/api/shared");
  if (!here()) return;
  A.users = d.users;
  const byPath = new Map<string, string[]>();
  for (const m of d.mine) byPath.set(m.path, [...(byPath.get(m.path) ?? []), m.user_name ?? ""]);
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Shared</h2></div>
    <p class="muted small">Folders and albums the accounts on this NAS share with each other. A shared folder shows in Browse and search as if it were yours; a shared album shows here and in Albums. (To send a link to someone without an account, use Share in a file's details.)</p>
    <h3>Shared with you</h3>
    ${d.folders.length || d.albums.length ? `<div class="list">${d.folders.map(f => `<div class="it row"><span>${icon("folder")}</span><a class="grow" href="${browseLink(f.path)}">${esc(f.path)}</a><span class="muted small">from ${esc(f.shared_by ?? "")}</span></div>`).join("")}
      ${d.albums.map(a => `<div class="it row"><span>${icon("album")}</span><a class="grow" href="#/albums/${a.id}">${esc(a.name)}</a><span class="muted small">from ${esc(a.shared_by ?? "")}</span></div>`).join("")}</div>` : `<div class="empty">Nothing shared with you yet.</div>`}
    <h3>You've shared</h3>
    ${d.mine.length ? `<div class="list">${[...byPath].map(([path, who]) => `<div class="it row"><span>${icon("folder")}</span><a class="grow" href="${browseLink(path)}">${esc(path)}</a><span class="muted small">with ${esc(who.join(", "))}</span>
        ${d.mine.filter(m => m.path === path).map(m => `<button class="sm ghost" data-act="unshareFolder" data-id="${m.id}" title="Stop sharing with ${esc(m.user_name ?? "")}">Stop (${esc(m.user_name ?? "")})</button>`).join("")}</div>`).join("")}</div>` : `<div class="empty">You haven't shared a folder. Open one in Browse and choose Share folder.</div>`}`;
}

export async function shareFolder(path: string) {
  const ids = await pickUsers(`Share “${path || "the top folder"}”`, [], "They'll see this folder (and what's inside it) in Browse and search. What they can change depends on their account.");
  if (!ids) return;
  if (!ids.length) { toast("Nobody picked"); return; }
  await api("/api/shared/folders", { method: "POST", body: { path, users: ids } }); toast("Shared");
}

/** A file in the album ticked, or its tick taken away: the count above them goes along */
const tick = (id: number, on: boolean) => {
  if (on) S.sel.add(id); else S.sel.delete(id);
  const n = $maybe("#alsel"); if (n) n.textContent = `${S.sel.size} selected`;
};

export const actions = {
  albumNew: () => guard(async () => { const name = prompt("Album name:"); if (!name?.trim()) return; const here = sameAddress(), r = await api<{ id: number }>("/api/albums", { method: "POST", body: { name: name.trim() } }); if (here()) location.hash = `#/albums/${r.id}`; }),
  albumNewSmart: () => { toast("Search for what the album should hold, then choose Save as smart album"); location.hash = "#/search"; },
  albumOpen: el => {
    const a = A.page?.album, it = A.page?.items.find(x => x.id === Number(el.dataset.id)); if (!a || !it) return;
    if (S.selecting) { const ck = el.querySelector<HTMLInputElement>(".ck"); if (ck) { ck.checked = !ck.checked; tick(it.id, ck.checked); } return; }
    lightbox(a, it);
  },
  albumPick: (el, e) => { e.stopPropagation(); tick(Number(el.dataset.id), el.checked); },
  albumSelect: el => { S.selecting = !S.selecting; S.sel.clear(); viewAlbum(Number(el.dataset.id)); },
  albumRemove: el => guard(async () => { if (!S.sel.size) return; await api(`/api/albums/${el.dataset.id}`, { method: "PUT", body: { remove: [...S.sel] } }); toast(`Took out ${S.sel.size}`); S.sel.clear(); S.selecting = false; again(Number(el.dataset.id)); }),
  albumMore: el => guard(() => viewAlbum(Number(el.dataset.id), true)),
  albumRename: el => guard(async () => { const name = prompt("New name:", A.page?.album.name ?? ""); if (!name?.trim()) return; await api(`/api/albums/${el.dataset.id}`, { method: "PUT", body: { name: name.trim() } }); again(Number(el.dataset.id)); }),
  albumDelete: el => guard(async () => { if (!confirm("Delete this album? The files in it stay where they are.")) return; const here = sameAddress(); await api(`/api/albums/${el.dataset.id}`, { method: "DELETE" });
    if (here()) location.hash = "#/albums"; else $maybe(`a.albumcard[href="#/albums/${el.dataset.id}"]`)?.remove(); }),        // back at the list by then: its card goes
  albumShare: el => guard(async () => {
    const ids = await pickUsers("Share this album", (A.page?.shared_with ?? []).map(u => u.id), "They'll see it under Shared and Albums, with its photos, even ones outside their own folders."); if (!ids) return;
    await api(`/api/albums/${el.dataset.id}/share`, { method: "PUT", body: { users: ids } }); toast(ids.length ? "Shared" : "Not shared with anyone now"); again(Number(el.dataset.id));
  }),
  albumAddOne: el => guard(() => addToAlbum([Number(el.dataset.id)])),
  albumAddSel: () => guard(() => addToAlbum([...S.sel])),
  saveSmart: () => guard(() => saveSmart(S.params as unknown as Record<string, string>)),
  shareFolderHere: el => guard(() => shareFolder(el.dataset.path ?? "")),
  unshareFolder: el => guard(async () => { await api(`/api/shared/folders/${el.dataset.id}`, { method: "DELETE" }); toast("Stopped sharing"); viewShared(); }),
} satisfies Actions;
