import type { Actions, Params } from "./types";
import { $, $$, api, esc, guard, icon, toast } from "./dom";
import { A } from "./events";
import { refreshPending } from "./main";
import { render } from "./router";
import { S, view } from "./state";

export const MU_TABS = [["albums", "Albums"], ["recent", "Recently added"], ["artists", "Artists"], ["songs", "Songs"], ["playlists", "Playlists"]];

export const shuffled = a => { const b = a.slice(); for (let i = b.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [b[i], b[j]] = [b[j], b[i]]; } return b; };

export const playBtns = (n, i = 0) => n ? `<button class="primary" data-act="muPlay" data-i="${i}">${icon("play")} Play</button><button data-act="muShuffle">${icon("shuffle")} Shuffle</button>` : "";

export const albumCards = list => `<div class="mugrid">${list.map(a => `<a href="#/music?artist=${encodeURIComponent(a.artist)}&album=${encodeURIComponent(a.album)}" class="mucard">${coverHTML(a.cover)}
      <b>${esc(a.album)}</b><span class="muted small">${esc(a.artist)}${a.year ? ` · ${esc(a.year)}` : ""}</span></a>`).join("")}</div>`;

export const hms = s => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return h ? `${h} h ${m} min` : `${m} min`; };

export function continueHTML(c) {
  if (!c.length) return "";
  S.muCont = c;
  return `<h3 style="margin:6px 0 10px">Continue listening</h3><div class="mucont">${c.map((x, i) => `<a href="javascript:void 0" class="card mucontc" data-act="muResume" data-i="${i}">${coverHTML(x.id)}
    <div class="grow"><b>${esc(x.title || x.name.replace(/\.[^.]+$/, ""))}</b><div class="muted small">${esc(x.track_artist || x.artist || x.album || "")}</div>
    <div class="mubar"><i style="width:${x.duration ? Math.min(100, x.position / x.duration * 100).toFixed(1) : 0}%"></i></div>
    <div class="muted small">${x.duration ? `${hms(x.duration - x.position)} left` : `at ${hms(x.position)}`}</div></div></a>`).join("")}</div>`;
}

export const coverHTML = (id, cls = "") => id ? `<span class="mucover ${cls}"><img loading="lazy" src="/api/thumb/${id}" alt="" data-fallback="♪"></span>` : `<span class="mucover ${cls}">${icon("music")}</span>`;

export async function viewMusic(params: Params) {
  const tab = params.tab || "albums", q = params.q || "", artist = params.artist, album = params.album;
  const head = n => `<div class="toolbar"><h2 style="margin:0">Music</h2>${n}
      <input type="search" class="right" data-act="muQ" placeholder="Search music…" value="${esc(q)}" aria-label="Search music" style="max-width:260px">
      <button class="sm" data-act="muOrganize" title="Suggest where audio files outside your music folder belong">Find where music belongs</button></div>`;
  if (params.playlist) {
    const pl = await api(`/api/music/playlists/${Number(params.playlist)}`), t = pl.tracks;
    S.muList = t; S.muPl = pl;
    view().innerHTML = `${head("")}<a class="small" href="#/music?tab=playlists">‹ Playlists</a>
      <div class="mualbum">${coverHTML(t[0] && t[0].id, "big")}<div><div class="muted small">Playlist</div><h2 style="margin:4px 0">${esc(pl.name)}</h2>
        <div class="muted">${t.length} song${t.length === 1 ? "" : "s"}</div>
        <div class="row wrap" style="margin-top:14px">${playBtns(t.length)}<button class="sm" data-act="plRename">Rename</button><button class="sm" data-act="plDelete">Delete playlist</button></div></div></div>
      ${t.length ? tracksHTML(t, true, true) : `<div class="empty">Empty. Add songs with the + next to any song.</div>`}`;
    return;
  }
  if (tab === "playlists") {
    const pls = await api("/api/music/playlists");
    view().innerHTML = `${head("")}${muTabs(tab, q)}<div class="row" style="margin-bottom:12px"><button class="sm primary" data-act="plNew">New playlist</button></div>
      ${pls.length ? `<div class="mugrid">${pls.map(p => `<a href="#/music?playlist=${p.id}" class="mucard">${coverHTML(p.cover)}<b>${esc(p.name)}</b><span class="muted small">${p.n} song${p.n === 1 ? "" : "s"}</span></a>`).join("")}</div>`
        : `<div class="empty">No playlists yet. Make one here, or press + next to any song.</div>`}`;
    return;
  }
  if (tab === "recent") {
    const [rec, cont] = await Promise.all([api("/api/music/recent?limit=48"), api("/api/music/continue")]);
    view().innerHTML = `${head("")}${muTabs(tab, q)}${continueHTML(cont)}${rec.length ? `<h3 style="margin:18px 0 10px">Newest albums</h3>${albumCards(rec)}` : muEmpty("")}`;
    return;
  }
  if (album !== undefined) {
    const t = await api(`/api/music/tracks?artist=${encodeURIComponent(artist || "")}&album=${encodeURIComponent(album)}`);
    S.muList = t;
    const year = t.find(x => x.year)?.year;
    view().innerHTML = `${head("")}<a class="small" href="#/music${artist ? `?tab=albums&artist=${encodeURIComponent(artist)}` : ""}">‹ ${artist ? esc(artist) : "Albums"}</a>
      <div class="mualbum">${coverHTML(t[0] && t[0].id, "big")}<div><div class="muted small">Album</div><h2 style="margin:4px 0">${esc(album)}</h2>
        <div><a href="#/music?artist=${encodeURIComponent(artist || "")}">${esc(artist || "")}</a>${year ? ` · ${esc(year)}` : ""} · ${t.length} song${t.length === 1 ? "" : "s"}</div>
        <div class="row" style="margin-top:14px">${playBtns(t.length)}</div></div></div>
      ${tracksHTML(t, false)}`;
    return;
  }
  if (tab === "songs") {
    const t = await api(`/api/music/tracks?q=${encodeURIComponent(q)}&limit=1000`);
    S.muList = t;
    view().innerHTML = `${head(`<span class="muted small">${t.length.toLocaleString()} song${t.length === 1 ? "" : "s"}${t.length === 1000 ? " (first 1,000)" : ""}</span>`)}${muTabs(tab, q)}${t.length ? `<div class="row" style="margin-bottom:12px">${playBtns(t.length)}</div>${tracksHTML(t, true)}` : muEmpty(q)}`;
    return;
  }
  if (tab === "artists" && !artist) {
    const a = await api(`/api/music/artists?q=${encodeURIComponent(q)}`);
    view().innerHTML = `${head(`<span class="muted small">${a.length.toLocaleString()} artist${a.length === 1 ? "" : "s"}</span>`)}${muTabs(tab, q)}
      ${a.length ? `<div class="list">${a.map(x => `<a class="it" href="#/music?tab=albums&artist=${encodeURIComponent(x.artist)}"><div class="tn">${coverHTML(x.cover)}</div><div class="grow"><div class="name">${esc(x.artist)}</div>
        <div class="path">${x.albums} album${x.albums === 1 ? "" : "s"} · ${x.n} song${x.n === 1 ? "" : "s"}</div></div></a>`).join("")}</div>` : muEmpty(q)}`;
    return;
  }
  const [d, cont] = await Promise.all([api(`/api/music/albums?q=${encodeURIComponent(q)}${artist ? `&artist=${encodeURIComponent(artist)}` : ""}`), artist || q ? [] : api("/api/music/continue")]);
  view().innerHTML = `${head(`<span class="muted small">${d.tracks.toLocaleString()} songs · ${d.artists.toLocaleString()} artists</span>`)}${artist ? `<a class="small" href="#/music?tab=artists">‹ Artists</a><h3>${esc(artist)}</h3>` : muTabs("albums", q)}
    ${continueHTML(cont)}${d.albums.length ? albumCards(d.albums) : muEmpty(q)}`;
}

export const muTabs = (tab, q) => `<div class="rvtabs" role="tablist">${MU_TABS.map(([k, l]) => `<a href="#/music?tab=${k}${q ? `&q=${encodeURIComponent(q)}` : ""}" class="${k === tab ? "on" : ""}">${l}</a>`).join("")}</div>`;

export const muEmpty = q => `<div class="empty">${q ? "Nothing matches." : "No music yet. OneNAS shows audio files here as it finds them (MP3, M4A, FLAC, WAV and more), sorted by the artist and album in their tags."}</div>`;

export function tracksHTML(t, showAlbum, inPl) {
  return `<div class="card mutracks"><table>${t.map((x, i) => `<tr data-act="muPlay" data-i="${i}" class="${S.player && S.player.cur && S.player.cur.id === x.id ? "on" : ""}">
    <td class="num muted">${(x.track || "").replace(/\/.*/, "") || "·"}</td><td><b>${esc(x.title || x.name.replace(/\.[^.]+$/, ""))}</b>${showAlbum || (x.track_artist && x.track_artist !== x.artist) ? `<div class="muted small">${esc([x.track_artist || x.artist, showAlbum && x.album].filter(Boolean).join(" · "))}</div>` : ""}</td>
    <td class="num muted">${esc(x.length || "")}</td><td class="rvact nowrap">${inPl ? `<a href="javascript:void 0" data-act="plMove" data-i="${i}" data-d="-1" class="small" title="Move up">↑</a> <a href="javascript:void 0" data-act="plMove" data-i="${i}" data-d="1" class="small" title="Move down">↓</a> <a href="javascript:void 0" data-act="plRemove" data-i="${i}" class="small" title="Remove from playlist">✕</a>`
      : `<a href="javascript:void 0" data-act="plAdd" data-id="${x.id}" class="small" title="Add to a playlist">+</a>`} <a href="javascript:void 0" data-act="open" data-id="${x.id}" class="small" title="Details">⋯</a></td></tr>`).join("")}</table></div>`;
}

// The player stays at the bottom while you move around OneNAS
export function playQueue(list, i) {
  S.player = S.player || {};
  S.player.queue = list; S.player.i = i; S.player.cur = list[i];
  let bar = $("#player");
  if (!bar) {
    bar = document.createElement("div"); bar.id = "player"; bar.className = "player";
    bar.innerHTML = `<span class="pcov"></span><div class="pmeta"><b></b><span class="muted small"></span></div>
      <div class="pbtns"><button class="iconbtn" data-act="muShufToggle" aria-label="Shuffle" aria-pressed="false" title="Shuffle">${icon("shuffle")}</button><button class="iconbtn" data-act="muPrev" aria-label="Previous">${icon("prev")}</button><button class="iconbtn" data-act="muNext" aria-label="Next">${icon("next")}</button></div>
      <audio controls preload="metadata"></audio><button class="iconbtn" data-act="muClose" aria-label="Close player">${icon("x")}</button>`;
    document.body.appendChild(bar); document.body.classList.add("hasplayer");
    const a0 = bar.querySelector("audio");
    a0.addEventListener("ended", () => { savePos(true); A.muNext(); });
    a0.addEventListener("pause", () => savePos());
    a0.addEventListener("timeupdate", () => { if (Date.now() - (S.player?.saved || 0) > 15000) savePos(); });
    a0.addEventListener("loadedmetadata", () => {
      const p = S.player; if (!p || !p.cur) return;
      p.long = isLong(p.cur, a0.duration);
      if (p.long && p.resumeAt == null) api(`/api/music/position/${p.cur.id}`).then(r => { if (r.position > 5 && S.player?.cur === p.cur) a0.currentTime = r.position; }).catch(() => {});
      else if (p.resumeAt) a0.currentTime = p.resumeAt;
      p.resumeAt = null;
    });
  }
  bar.querySelector('[data-act="muShufToggle"]').setAttribute("aria-pressed", S.player.shuffle ? "true" : "false");
  const x = S.player.cur, au = bar.querySelector("audio");
  bar.querySelector(".pcov").innerHTML = coverHTML(x.id);
  bar.querySelector(".pmeta b").textContent = x.title || x.name.replace(/\.[^.]+$/, "");
  bar.querySelector(".pmeta span").textContent = [x.track_artist || x.artist, x.album].filter(Boolean).join(" · ");
  S.player.saved = Date.now();
  au.src = `/api/file/${x.id}`; au.play().catch(() => {});
  if ("mediaSession" in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({ title: x.title || x.name, artist: x.track_artist || x.artist || "", album: x.album || "", artwork: [{ src: `/api/thumb/${x.id}`, sizes: "400x400", type: "image/jpeg" }] });
    navigator.mediaSession.setActionHandler("nexttrack", () => A.muNext());
    navigator.mediaSession.setActionHandler("previoustrack", () => A.muPrev());
  }
  $$(".mutracks tr").forEach(tr => tr.classList.toggle("on", S.muList && S.muList[+tr.dataset.i] && S.muList[+tr.dataset.i].id === x.id));
}

// Audiobooks, podcasts and other long audio pick up where you stopped
export const LONG_GENRES = /audiobook|podcast|spoken|lecture|speech/i;

export const isLong = (x, dur) => /\.m4b$/i.test(x.name || "") || LONG_GENRES.test(x.genre || "") || dur >= 20 * 60;

export function savePos(done) {
  const p = S.player, au = $("#player audio"); if (!p || !p.cur || !au || !p.long) return;
  p.saved = Date.now();
  api(`/api/music/position/${p.cur.id}`, { method: "PUT", body: { position: done ? au.duration : au.currentTime, duration: au.duration || null } }).catch(() => {});
}

export function pickPlaylist(ids) {
  return api("/api/music/playlists").then(pls => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:380px"><h3 style="margin-top:0">Add to a playlist</h3>
      <div class="list">${pls.map(p => `<a class="it" href="javascript:void 0" data-act="plPick" data-id="${p.id}"><div class="grow"><div class="name">${esc(p.name)}</div><div class="path">${p.n} song${p.n === 1 ? "" : "s"}</div></div></a>`).join("")}</div>
      <div class="field" style="margin-top:12px"><label>Or a new playlist</label><div class="row"><input id="plname" placeholder="Name" maxlength="80"><button class="primary" data-act="plPick" data-id="new">Make</button></div></div>
      <div class="row" style="justify-content:flex-end"><button data-act="closeModal">Cancel</button></div></div>`;
    S.plPending = ids; document.body.appendChild(bg);
  });
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  muPlay: el => { if (S.muList && S.muList.length) playQueue(S.muList, Number(el.dataset.i) || 0); },
  muNext: () => { const p = S.player; if (p && p.i + 1 < p.queue.length) playQueue(p.queue, p.i + 1); },
  muShuffle: () => { if (S.muList && S.muList.length) { const q = shuffled(S.muList); playQueue(q, 0); S.player.shuffle = true; S.player.orig = S.muList; $('#player [data-act="muShufToggle"]').setAttribute("aria-pressed", "true"); } },
  muShufToggle: el => { const p = S.player; if (!p) return;
    p.shuffle = !p.shuffle; el.setAttribute("aria-pressed", p.shuffle ? "true" : "false");
    if (p.shuffle) { p.orig = p.queue; p.queue = [p.cur, ...shuffled(p.queue.filter(x => x !== p.cur))]; p.i = 0; }
    else if (p.orig) { p.queue = p.orig; p.i = Math.max(0, p.queue.findIndex(x => x.id === p.cur.id)); }
    toast(p.shuffle ? "Shuffle on" : "Shuffle off", 1400); },
  muResume: el => { const x = S.muCont[Number(el.dataset.i)]; playQueue([x], 0); S.player.resumeAt = x.position; },
  plAdd: el => guard(() => pickPlaylist([Number(el.dataset.id)])),
  plPick: el => guard(async () => {
    let id = el.dataset.id, name;
    if (id === "new") { name = ($<HTMLInputElement>("#plname").value || "").trim(); if (!name) { $("#plname").focus(); return; }
      await api("/api/music/playlists", { method: "POST", body: { name, ids: S.plPending } }); }
    else { const r = await api(`/api/music/playlists/${id}/add`, { method: "POST", body: { ids: S.plPending } }); name = el.querySelector(".name").textContent;
      if (!r.added) { $(".modal-bg")?.remove(); toast(`Already in ${name}`); return; } }
    $(".modal-bg")?.remove(); toast(`Added to ${name}`);
  }),
  plNew: () => guard(async () => { const n = prompt("Name the playlist"); if (!n || !n.trim()) return;
    const p = await api("/api/music/playlists", { method: "POST", body: { name: n.trim() } }); location.hash = `#/music?playlist=${p.id}`; }),
  plRename: () => guard(async () => { const n = prompt("Rename the playlist", S.muPl.name); if (!n || !n.trim()) return;
    await api(`/api/music/playlists/${S.muPl.id}`, { method: "PUT", body: { name: n.trim() } }); render(); }),
  plDelete: () => guard(async () => { if (!confirm(`Delete the playlist "${S.muPl.name}"? The songs stay where they are.`)) return;
    await api(`/api/music/playlists/${S.muPl.id}`, { method: "DELETE" }); location.hash = "#/music?tab=playlists"; }),
  plMove: el => guard(async () => { const ids = S.muList.map(x => x.id), i = Number(el.dataset.i), j = i + Number(el.dataset.d);
    if (j < 0 || j >= ids.length) return; [ids[i], ids[j]] = [ids[j], ids[i]];
    await api(`/api/music/playlists/${S.muPl.id}`, { method: "PUT", body: { ids } }); render(); }),
  plRemove: el => guard(async () => { const ids = S.muList.map(x => x.id).filter((_, k) => k !== Number(el.dataset.i));
    await api(`/api/music/playlists/${S.muPl.id}`, { method: "PUT", body: { ids } }); render(); }),
  muPrev: () => { const p = S.player; if (!p) return; const au = $("#player audio"); if (au && au.currentTime > 3) au.currentTime = 0; else if (p.i > 0) playQueue(p.queue, p.i - 1); },
  muClose: () => { const b = $("#player"); if (b) { b.querySelector("audio").pause(); b.remove(); } document.body.classList.remove("hasplayer"); S.player = null; },
  muOrganize: () => guard(async () => {
    const r = await api("/api/music/organize", { method: "POST" });
    toast(r.suggested ? `${r.suggested.toLocaleString()} suggestion${r.suggested === 1 ? "" : "s"} waiting in Review. Nothing moves until you approve.` : "Your audio files are already where they belong.", 5000);
    if (r.suggested) refreshPending();
  }),
} satisfies Actions;
