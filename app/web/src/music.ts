import type { PlayerState } from "./state";
import type { Actions, Album, Artist, Item, Params, Playlist, PlaylistDetail } from "./types";
import { $, $$, $maybe, api, esc, emptyHTML, guard, icon, ls, need, toast, pageRow, pageSearch } from "./dom";
import { A } from "./events";
import { refreshPending } from "./main";
import { closePlayer, playingVideo } from "./player";
import { canAll, render, runsIt, go } from "./router";
import { optsButton, pref } from "./prefs";
import { S, onPage, sameAddress, view } from "./state";

export const MU_TABS: [tab: string, label: string][] = [["albums", "Albums"], ["recent", "Recently added"], ["artists", "Artists"], ["songs", "Songs"], ["playlists", "Playlists"]];

export const shuffled = <T>(a: T[]): T[] => { const b = a.slice(); for (let i = b.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [b[i], b[j]] = [b[j], b[i]]; } return b; };

export const playBtns = (n: number, i = 0) => n ? `<button class="primary" data-act="muPlay" data-i="${i}">${icon("play")} Play</button><button data-act="muShuffle">${icon("shuffle")} Shuffle</button>` : "";

export const albumCards = (list: Album[]) => `<div class="mugrid">${list.map(a => `<a href="#/music?artist=${encodeURIComponent(a.artist)}&album=${encodeURIComponent(a.album)}" class="mucard">${coverHTML(a.cover)}
      <b>${esc(a.album)}</b><span class="muted small">${esc(a.artist)}${a.year ? ` · ${esc(a.year)}` : ""}</span></a>`).join("")}</div>`;

export const hms = (secs: number | null | undefined) => { const s = Math.round(secs || 0); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return h ? `${h} h ${m} min` : `${m} min`; };

export function continueHTML(c: Item[]) {
  if (!c.length) return "";
  S.muCont = c;
  return `<h3 style="margin:6px 0 10px">Continue listening</h3><div class="mucont">${c.map((x, i) => `<a href="javascript:void 0" class="card mucontc" data-act="muResume" data-i="${i}">${coverHTML(x.id)}
    <div class="grow"><b>${esc(x.title || x.name.replace(/\.[^.]+$/, ""))}</b><div class="muted small">${esc(x.track_artist || x.artist || x.album || "")}</div>
    <div class="mubar"><i style="width:${x.duration ? Math.min(100, (x.position ?? 0) / x.duration * 100).toFixed(1) : 0}%"></i></div>
    <div class="muted small">${x.duration ? `${hms(x.duration - (x.position ?? 0))} left` : `at ${hms(x.position)}`}</div></div></a>`).join("")}</div>`;
}

export const coverHTML = (id: number | null | undefined, cls = "") => id ? `<span class="mucover ${cls}"><img loading="lazy" src="/api/thumb/${id}" alt="" data-fallback="♪"></span>` : `<span class="mucover ${cls}">${icon("music")}</span>`;

export async function viewMusic(params: Params) {
  const here = onPage("music");
  const tab = params.tab || ({ tracks: "songs" } as Record<string, string>)[pref("music.tab")] || pref("music.tab"), q = params.q || "", artist = params.artist, album = params.album;
  const head = (n: string) => `<div class="toolbar phead music"><h2>Music</h2>${n ? `<span class="muted count">${n}</span>` : ""}
      <span class="right row">${optsButton("music", runsIt() ? pageRow("muOrganize", "wand", "Find where music belongs", ' title="Suggest where audio files outside your music folder belong"') : "")}</span></div>`;
  // Recently added and Playlists have nothing to search: what's typed there is looked for among the albums
  pageSearch("Music", q, 100, v => go("music", { tab: ["albums", "artists", "songs"].includes(params.tab ?? "") ? params.tab! : "albums", q: v }));
  if (params.playlist) {
    const pl = await api<PlaylistDetail>(`/api/music/playlists/${Number(params.playlist)}`), t = pl.tracks;
    if (!here()) return;
    S.muList = t; S.muPl = pl;
    view().innerHTML = `${head("")}<a class="small" href="#/music?tab=playlists">‹ Playlists</a>
      <div class="mualbum">${coverHTML(t[0] && t[0].id, "big")}<div><div class="muted small">Playlist</div><h2 style="margin:4px 0">${esc(pl.name)}</h2>
        <div class="muted">${t.length} song${t.length === 1 ? "" : "s"}</div>
        <div class="row wrap" style="margin-top:14px">${playBtns(t.length)}${canAll("organize") ? `<button class="sm" data-act="plRename">Rename…</button><button class="sm" data-act="plDelete">Delete playlist</button>` : ""}</div></div></div>
      ${t.length ? tracksHTML(t, true, true) : emptyHTML("music", "This playlist is empty", canAll("organize") ? "Add songs with the + next to any song." : "")}`;
    return;
  }
  if (tab === "playlists") {
    const pls = await api<Playlist[]>("/api/music/playlists");
    if (!here()) return;
    view().innerHTML = `${head("")}${muTabs(tab, q)}${canAll("organize") ? `<div class="row" style="margin-bottom:12px"><button class="sm primary" data-act="plNew">New playlist</button></div>` : ""}
      ${pls.length ? `<div class="mugrid">${pls.map(p => `<a href="#/music?playlist=${p.id}" class="mucard">${coverHTML(p.cover)}<b>${esc(p.name)}</b><span class="muted small">${p.n} song${p.n === 1 ? "" : "s"}</span></a>`).join("")}</div>`
        : emptyHTML("music", "No playlists yet", canAll("organize") ? "Make one here, or press + next to any song." : "")}`;
    return;
  }
  if (tab === "recent") {
    const [rec, cont] = await Promise.all([api<Album[]>("/api/music/recent?limit=48"), api<Item[]>("/api/music/continue")]);
    if (!here()) return;
    view().innerHTML = `${head("")}${muTabs(tab, q)}${continueHTML(cont)}${rec.length ? `<h3 style="margin:18px 0 10px">Newest albums</h3>${albumCards(rec)}` : muEmpty("")}`;
    return;
  }
  if (album !== undefined) {
    const t = await api<Item[]>(`/api/music/tracks?artist=${encodeURIComponent(artist || "")}&album=${encodeURIComponent(album)}`);
    if (!here()) return;
    S.muList = t;
    const year = t.find(x => x.year)?.year;
    view().innerHTML = `${head("")}<a class="small" href="#/music${artist ? `?tab=albums&artist=${encodeURIComponent(artist)}` : ""}">‹ ${artist ? esc(artist) : "Albums"}</a>
      <div class="mualbum">${coverHTML(t[0] && t[0].id, "big")}<div><div class="muted small">Album</div><h2 style="margin:4px 0">${esc(album)}</h2>
        <div><a href="#/music?artist=${encodeURIComponent(artist || "")}">${esc(artist || "")}</a>${year ? ` · ${esc(year)}` : ""} · ${t.length} song${t.length === 1 ? "" : "s"}</div>
        <div class="row" style="margin-top:14px">${playBtns(t.length)}</div></div></div>
      ${tracksHTML(t, false, false)}`;
    return;
  }
  if (tab === "songs") {
    const t = await api<Item[]>(`/api/music/tracks?q=${encodeURIComponent(q)}&limit=1000`);
    if (!here()) return;
    S.muList = t;
    view().innerHTML = `${head(`${t.length.toLocaleString()} song${t.length === 1 ? "" : "s"}${t.length === 1000 ? " (first 1,000)" : ""}`)}${muTabs(tab, q)}${t.length ? `<div class="row" style="margin-bottom:12px">${playBtns(t.length)}</div>${tracksHTML(t, true, false)}` : muEmpty(q)}`;
    return;
  }
  if (tab === "artists" && !artist) {
    const a = await api<Artist[]>(`/api/music/artists?q=${encodeURIComponent(q)}`);
    if (!here()) return;
    view().innerHTML = `${head(`${a.length.toLocaleString()} artist${a.length === 1 ? "" : "s"}`)}${muTabs(tab, q)}
      ${a.length ? `<div class="list">${a.map(x => `<a class="it" href="#/music?tab=albums&artist=${encodeURIComponent(x.artist)}"><div class="tn">${coverHTML(x.cover)}</div><div class="grow"><div class="name">${esc(x.artist)}</div>
        <div class="path">${x.albums} album${x.albums === 1 ? "" : "s"} · ${x.n} song${x.n === 1 ? "" : "s"}</div></div></a>`).join("")}</div>` : muEmpty(q)}`;
    return;
  }
  const [d, cont] = await Promise.all([api<{ albums: Album[]; tracks: number; artists: number }>(`/api/music/albums?q=${encodeURIComponent(q)}${artist ? `&artist=${encodeURIComponent(artist)}` : ""}`),
    artist || q ? [] : api<Item[]>("/api/music/continue")]);
  if (!here()) return;
  view().innerHTML = `${head(`${d.tracks.toLocaleString()} song${d.tracks === 1 ? "" : "s"} · ${d.artists.toLocaleString()} artist${d.artists === 1 ? "" : "s"}`)}${artist ? `<a class="small" href="#/music?tab=artists">‹ Artists</a><h3>${esc(artist)}</h3>` : muTabs("albums", q)}
    ${continueHTML(cont)}${d.albums.length ? albumCards(d.albums) : muEmpty(q)}`;
}

export const muTabs = (tab: string, q: string) => `<div class="rvtabs" role="tablist">${MU_TABS.map(([k, l]) => `<a href="#/music?tab=${k}${q ? `&q=${encodeURIComponent(q)}` : ""}" class="${k === tab ? "on" : ""}">${l}</a>`).join("")}</div>`;

export const muEmpty = (q: string) => q ? `<div class="empty">Nothing matches.</div>`
  : emptyHTML("music", "No music yet", "Nasby shows audio files here as it finds them (MP3, M4A, FLAC, WAV and more), sorted by the artist and album in their tags.");

export function tracksHTML(t: Item[], showAlbum: boolean, inPl: boolean) {
  return `<div class="card mutracks"><table>${t.map((x, i) => `<tr data-act="muPlay" data-i="${i}" class="${S.player?.cur?.id === x.id ? "on" : ""}">
    <td class="num muted">${(x.track || "").replace(/\/.*/, "") || "·"}</td><td><b>${esc(x.title || x.name.replace(/\.[^.]+$/, ""))}</b>${showAlbum || (x.track_artist && x.track_artist !== x.artist) ? `<div class="muted small">${esc([x.track_artist || x.artist, showAlbum && x.album].filter(Boolean).join(" · "))}</div>` : ""}</td>
    <td class="num muted">${esc(x.length || "")}</td><td class="rvact nowrap">${!canAll("organize") ? "" : inPl ? `<a href="javascript:void 0" data-act="plMove" data-i="${i}" data-d="-1" class="small" title="Move up">↑</a> <a href="javascript:void 0" data-act="plMove" data-i="${i}" data-d="1" class="small" title="Move down">↓</a> <a href="javascript:void 0" data-act="plRemove" data-i="${i}" class="small" title="Remove from playlist">✕</a>`
      : `<a href="javascript:void 0" data-act="plAdd" data-id="${x.id}" class="small" title="Add to a playlist">+</a>`} <a href="javascript:void 0" data-act="open" data-id="${x.id}" class="small" title="Details">⋯</a></td></tr>`).join("")}</table></div>`;
}

// The player stays at the bottom while you move around Nasby
export function playQueue(list: Item[], i: number, how?: { book?: boolean; at?: number }) {
  const x = list[i]; if (!x) return;
  if (playingVideo()) closePlayer();          // the video ends and its place is saved: two sounds never play
  leaveOff();
  // Next, Previous and the end of a track hand back the list that's playing; anything else starts another one
  const was = S.player, same = was?.queue === list;
  const player: PlayerState = S.player = { ...(was || {}), queue: list, i, cur: x };
  // another list is a song again after an audiobook, and plays in its own order: Shuffle belonged to the old list
  if (how || !same) player.book = !!how?.book;
  if (!same) { player.shuffle = false; player.orig = undefined; }
  // Where to start and whether its place is kept are for each file anew: one that hadn't loaded yet (its disk was
  // waking up) would hand its place to this one, or have 0:00 saved over the place this one is at
  player.long = false; player.resumeAt = how?.at ?? null; player.kept = undefined;
  let bar = $maybe("#player");
  if (!bar) {
    bar = document.createElement("div"); bar.id = "player"; bar.className = "player";
    bar.innerHTML = `<span class="pcov"></span><div class="pmeta"><b></b><span class="muted small"></span></div>
      <div class="pbtns"><button class="iconbtn" data-act="muShufToggle" aria-label="Shuffle" aria-pressed="false" title="Shuffle">${icon("shuffle")}</button><button class="iconbtn" data-act="muPrev" aria-label="Previous">${icon("prev")}</button><button class="iconbtn" data-act="muNext" aria-label="Next">${icon("next")}</button></div>
      <audio controls preload="metadata"></audio><button class="iconbtn" data-act="muClose" aria-label="Close player">${icon("x")}</button>`;
    bar.insertAdjacentHTML("beforeend", `<div class="pbook"><button class="iconbtn" data-act="muSkip" data-s="-15" title="Back 15 seconds" aria-label="Back 15 seconds">−15</button><button class="iconbtn" data-act="muSkip" data-s="30" title="Ahead 30 seconds" aria-label="Ahead 30 seconds">+30</button>
      <select id="muRate" aria-label="Speed">${[.8, 1, 1.2, 1.5, 1.75, 2].map(v => `<option value="${v}" ${String(v) === (ls("bookrate") || "1") ? "selected" : ""}>${v}×</option>`).join("")}</select>
      <select id="muSleep" aria-label="Sleep timer"><option value="">Sleep timer</option>${[10, 20, 30, 45, 60].map(v => `<option value="${v}">Stop in ${v} min</option>`).join("")}</select></div>`);
    document.body.appendChild(bar); document.body.classList.add("hasplayer");
    $<HTMLSelectElement>("#muRate").onchange = e => { const v = (e.target as HTMLSelectElement).value; ls("bookrate", v); const a = $maybe<HTMLAudioElement>("#player audio"); if (a) a.playbackRate = Number(v); };
    $<HTMLSelectElement>("#muSleep").onchange = e => { const p = S.player, m = Number((e.target as HTMLSelectElement).value); if (!p) return; clearTimeout(p.sleep); if (m) { p.sleep = setTimeout(() => { $maybe<HTMLAudioElement>("#player audio")?.pause(); const s = $maybe<HTMLSelectElement>("#muSleep"); if (s) s.value = ""; }, m * 60000); toast(`Stops in ${m} minutes`); } };
    const a0 = need(bar.querySelector("audio"), "The player");
    a0.addEventListener("ended", () => { savePos(true); A.muNext(); });
    a0.addEventListener("pause", () => savePos(false));
    a0.addEventListener("timeupdate", () => { if (Date.now() - (S.player?.saved || 0) > 15000) savePos(false); });
    a0.addEventListener("loadedmetadata", () => {
      const p = S.player; if (!p || !p.cur) return;
      p.long = p.book || isLong(p.cur, a0.duration);
      if (p.book) { if (p.resumeAt) a0.currentTime = p.resumeAt; p.resumeAt = null; a0.playbackRate = Number(ls("bookrate")) || 1; return; }
      if (p.long && p.resumeAt == null && pref("music.resume")) {
        p.long = false;            // no place to keep until the NAS has said where it was left: 0:00 would go over that, also when it couldn't say
        api<{ position: number }>(`/api/music/position/${p.cur.id}`).then(r => { p.long = true; if (r.position > 5 && S.player?.cur === p.cur) a0.currentTime = r.position; }).catch(() => {});
      } else if (p.resumeAt) a0.currentTime = p.resumeAt;
      p.resumeAt = null;
    });
  }
  const part = <E extends Element = HTMLElement>(sel: string) => need(need(bar).querySelector<E>(sel), "The player");
  part('[data-act="muShufToggle"]').setAttribute("aria-pressed", player.shuffle ? "true" : "false");
  const au = part<HTMLAudioElement>("audio");
  bar.classList.toggle("book", !!player.book); if (!player.book) au.playbackRate = 1;
  // A book's cover that's marked sensitive is blurred until tapped for an account that blurs them, as a file's picture is in a list.
  // One that hides them gets the sign for none: the NAS sends it no cover, but the browser may have kept one from before
  const sens = x.sensitive ? pref("photos.sensitive") : "show", veiled = sens === "blur";
  const cover = sens === "hide" ? `<span class="badge-ext">♪</span>` : `<img src="/api/library/cover/${x.id}" alt="" data-fallback="♪">`;
  part(".pcov").innerHTML = player.book ? `<span class="mucover tn">${veiled ? `<span class="sens" style="width:100%;height:100%">${cover}</span>` : cover}</span>` : coverHTML(x.id);
  part(".pmeta b").textContent = x.title || x.name.replace(/\.[^.]+$/, "");
  part(".pmeta span").textContent = [x.track_artist || x.artist, x.album].filter(Boolean).join(" · ");
  player.saved = Date.now();
  // a new file starts at the audio's default speed, so that has to be 1 again for a song after a book
  au.defaultPlaybackRate = player.book ? Number(ls("bookrate")) || 1 : 1;
  au.src = `/api/file/${x.id}`; au.play().catch(() => {});
  if ("mediaSession" in navigator) {
    // The phone's lock screen shows the picture to whoever picks the phone up: it gets none of a marked one, unless the account shows them
    navigator.mediaSession.metadata = new MediaMetadata({ title: x.title || x.name, artist: x.track_artist || x.artist || "", album: x.album || "", artwork: x.sensitive && pref("photos.sensitive") !== "show" ? [] : [{ src: `/api/thumb/${x.id}`, sizes: "400x400", type: "image/jpeg" }] });
    navigator.mediaSession.setActionHandler("nexttrack", () => A.muNext());
    navigator.mediaSession.setActionHandler("previoustrack", () => A.muPrev());
  }
  $$(".mutracks tr").forEach(tr => tr.classList.toggle("on", S.muList[Number(tr.dataset.i)]?.id === x.id));
}

// Audiobooks, podcasts and other long audio pick up where you stopped
export const LONG_GENRES = /audiobook|podcast|spoken|lecture|speech/i;

export const isLong = (x: Item, dur: number) => /\.m4b$/i.test(x.name || "") || LONG_GENRES.test(x.genre || "") || dur >= 20 * 60;

/** Another file is about to play, or the player closed: the place in the one playing until now is kept, as Pause keeps it. The
 *  audio itself says nothing when it's handed another file. One that has just ended is kept as finished already, and one
 *  that's paused was kept then: once more would take back a "Mark as finished" that was pressed since */
function leaveOff() {
  const au = $maybe<HTMLAudioElement>("#player audio");
  if (au && !au.ended && !(au.paused && isKept(au.currentTime))) savePos(false);
}

/** Whether this is the place the NAS was last told of for what's in the player */
const isKept = (at: number) => S.player?.kept != null && Math.abs(at - S.player.kept) < 1;

/** Parts of a book were marked as finished, or as not finished. The place in the one that's in the player isn't kept any more
 *  then: the next time, seconds later or when the player is closed, would take the mark back. It is again from the next part
 *  on, once the mark is taken away, or when that part is gone on with */
export function marked(ids: number[], done: boolean) {
  const p = S.player, au = $maybe<HTMLAudioElement>("#player audio");
  if (!p?.book || !p.cur || !au || !ids.includes(p.cur.id)) return;
  if (done && au.paused) p.kept = au.currentTime;
  else if (au.readyState > 0) p.long = !done;
}

/** Go on with a file that's in the player already. It knows the place there to the second; the NAS is told of it now and
 *  then. False when it isn't what's in the player, or has come to its end there. Or when it was paused here and the NAS has
 *  it somewhere else by now (`at`): played on on the phone, say, or marked as finished */
export function playOn(id: number, at: number, book = true) {
  const au = $maybe<HTMLAudioElement>("#player audio");
  const here = !!S.player?.book === book && S.player?.cur?.id === id && !!au && au.readyState > 0 && !au.ended && (!au.paused || isKept(at));
  if (here) { if (S.player?.book) S.player.long = true; au.play().catch(() => {}); }
  return here;
}

export function savePos(done: boolean) {
  const p = S.player, au = $maybe<HTMLAudioElement>("#player audio"); if (!p || !p.cur || !au || !p.long) return;
  p.saved = Date.now();
  const at = au.currentTime, told = () => { p.kept = at; };
  if (p.book) { api(`/api/library/progress/${p.cur.id}`, { method: "PUT", body: done ? { done: true } : { position: at, duration: au.duration || null } }).then(told).catch(() => {}); return; }
  api(`/api/music/position/${p.cur.id}`, { method: "PUT", body: { position: done ? au.duration : at, duration: au.duration || null } }).then(told).catch(() => {});
}

export function pickPlaylist(ids: number[]) {
  const here = sameAddress("over");
  return api<Playlist[]>("/api/music/playlists").then(pls => {
    if (!here()) return;
    if ($maybe("#plname")) return;            // pressed twice before the playlists had come: its box is open already, not a second one over it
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
  muShuffle: () => { if (S.muList.length) { const q = shuffled(S.muList); playQueue(q, 0); if (S.player) { S.player.shuffle = true; S.player.orig = S.muList; } $maybe('#player [data-act="muShufToggle"]')?.setAttribute("aria-pressed", "true"); } },
  muShufToggle: el => { const p = S.player; if (!p) return;
    p.shuffle = !p.shuffle; el.setAttribute("aria-pressed", p.shuffle ? "true" : "false");
    const cur = p.cur; if (!cur) return;
    if (p.shuffle) { p.orig = p.queue; p.queue = [cur, ...shuffled(p.queue.filter(x => x !== cur))]; p.i = 0; }
    else if (p.orig) { p.queue = p.orig; p.i = Math.max(0, p.queue.findIndex(x => x.id === cur.id)); }
    toast(p.shuffle ? "Shuffle on" : "Shuffle off", 1400); },
  // Where it's to go on is asked for now: since the page was drawn it may have played on, in the player below it or on the phone
  muResume: el => guard(async () => { const was = S.muCont[Number(el.dataset.i)]; if (!was) return;
    const { position } = await api<{ position: number }>(`/api/music/position/${was.id}`), x = { ...was, position };
    if (playOn(x.id, position, false)) return;
    playQueue([x], 0); if (S.player) S.player.resumeAt = x.position; }),
  plAdd: el => guard(() => pickPlaylist([Number(el.dataset.id)])),
  plPick: el => guard(async () => {
    const id = el.dataset.id, box = el.closest(".modal-bg"); let name: string;      // the box it was asked for in: by the time the NAS answers another song's may be open
    // What was pressed waits until the NAS has answered: pressed again, "Make" made a second playlist by the same name. A row of the
    // box is no button and can't look it, but waits all the same
    if (el.disabled) return;
    el.disabled = true;
    try {
      if (id === "new") { name = ($<HTMLInputElement>("#plname").value || "").trim(); if (!name) { $("#plname").focus(); return; }
        await api("/api/music/playlists", { method: "POST", body: { name, ids: S.plPending } }); }
      else { const r = await api<{ added: number }>(`/api/music/playlists/${id}/add`, { method: "POST", body: { ids: S.plPending } }); name = el.querySelector(".name")?.textContent ?? "the playlist";
        if (!r.added) { box?.remove(); toast(`Already in ${name}`); return; } }
      box?.remove(); toast(`Added to ${name}`);
    } finally { el.disabled = false; }
  }),
  plNew: el => guard(async () => { if (el.disabled) return; const n = prompt("Name the playlist"); if (!n || !n.trim()) return; el.disabled = true;         // as above: it made a second playlist
    try { const here = sameAddress(), p = await api<Playlist>("/api/music/playlists", { method: "POST", body: { name: n.trim() } }); if (here()) location.hash = `#/music?playlist=${p.id}`; } finally { el.disabled = false; } }),
  plRename: () => guard(async () => { const n = prompt("Rename the playlist", need(S.muPl, "The playlist").name); if (!n || !n.trim()) return;
    const here = sameAddress(); await api(`/api/music/playlists/${need(S.muPl, "The playlist").id}`, { method: "PUT", body: { name: n.trim() } }); if (here()) render(); }),
  plDelete: () => guard(async () => { const { id, name } = need(S.muPl, "The playlist"); if (!confirm(`Delete the playlist "${name}"? The songs stay where they are.`)) return;
    const here = sameAddress(); await api(`/api/music/playlists/${id}`, { method: "DELETE" });
    if (here()) location.hash = "#/music?tab=playlists"; else $maybe(`a.mucard[href="#/music?playlist=${id}"]`)?.remove(); }),        // back at the list by then: its card goes
  // The NAS takes off the songs that aren't sent. With the songs as they're listed here (shown) it knows which ones this page never
  // had: what somebody else has put on the playlist since it was opened stays on it
  plMove: el => guard(async () => { const shown = S.muList.map(x => x.id), ids = [...shown], i = Number(el.dataset.i), j = i + Number(el.dataset.d);
    if (j < 0 || j >= ids.length) return; [ids[i], ids[j]] = [ids[j], ids[i]];
    const here = sameAddress(); await api(`/api/music/playlists/${need(S.muPl, "The playlist").id}`, { method: "PUT", body: { ids, shown } }); if (here()) render(); }),
  plRemove: el => guard(async () => { const shown = S.muList.map(x => x.id), ids = shown.filter((_, k) => k !== Number(el.dataset.i));
    const here = sameAddress(); await api(`/api/music/playlists/${need(S.muPl, "The playlist").id}`, { method: "PUT", body: { ids, shown } }); if (here()) render(); }),
  muPrev: () => { const p = S.player; if (!p) return; const au = $maybe<HTMLAudioElement>("#player audio"); if (au && au.currentTime > 3) au.currentTime = 0; else if (p.i > 0) playQueue(p.queue, p.i - 1); },
  muSkip: el => { const a = $maybe<HTMLAudioElement>("#player audio"); if (a) a.currentTime = Math.max(0, a.currentTime + Number(el.dataset.s)); },
  muClose: () => { leaveOff(); clearTimeout(S.player?.sleep); const b = $maybe("#player"); if (b) { b.querySelector("audio")?.pause(); b.remove(); } document.body.classList.remove("hasplayer"); S.player = null; },
  muOrganize: () => guard(async () => {
    const r = await api<{ suggested: number }>("/api/music/organize", { method: "POST" });
    toast(r.suggested ? `${r.suggested.toLocaleString()} suggestion${r.suggested === 1 ? "" : "s"} waiting in Review. Nothing moves until you approve.` : "Your audio files are already where they belong.", 5000);
    if (r.suggested) refreshPending();
  }),
} satisfies Actions;
