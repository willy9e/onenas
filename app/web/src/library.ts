// The Library: movies, TV shows, books and audiobooks (library.py). The player is in player.ts, the
// book and comic reader in reader.ts.
import type { Actions, Item, LibCard, LibFile, LibGoing, LibList, LibOne, Library, Params, PlayInfo } from "./types";
import { $, $maybe, api, esc, guard, icon, toast } from "./dom";
import { hms, marked, playOn, playQueue } from "./music";
import { openPlayer } from "./player";
import { openReader, readable } from "./reader";
import { pref } from "./prefs";
import { parseHash, render, runsIt } from "./router";
import { onPage, sameAddress, view } from "./state";

type Tab = "movies" | "shows" | "books" | "audiobooks";
const TABS: [Tab, string, string][] = [["movies", "Movies", "film"], ["shows", "TV shows", "tv"], ["books", "Books", "book"], ["audiobooks", "Audiobooks", "headphones"]];
const TAB_OF: Record<string, Tab> = { movie: "movies", episode: "shows", show: "shows", book: "books", audiobook: "audiobooks" };
let one: LibOne | null = null, going: LibGoing[] = [];

// A sensitive picture is blurred for an account that blurs them. Not with Photos' "tap to show": a tap on one here opens
// the movie or plays it. (An account that hides them is sent none, but the browser may have kept one from before.)
const veil = (sens: boolean) => sens && pref("photos.sensitive") !== "show" ? ' class="blurred"' : "";
const coverImg = (id: number, sens: boolean, alt = "") => `<img loading="lazy" decoding="async"${veil(sens)} src="/api/library/cover/${id}" alt="${esc(alt)}" onerror="this.parentNode.classList.add('nocover');this.remove()">`;
const sub = (c: LibCard) => c.kind === "show" ? `${c.n} episode${c.n === 1 ? "" : "s"}` : c.kind === "movie" ? [c.year, c.duration ? hms(c.duration) : ""].filter(Boolean).join(" · ") : c.author || (c.year ? String(c.year) : "");

/** One poster in a row or grid */
const cardHTML = (c: LibCard) => `<a class="libcard ${c.kind === "audiobook" ? "square" : ""}" href="#/library/${TAB_OF[c.kind]}/${c.id}">
    <span class="libcover">${coverImg(c.cover, c.sensitive)}<span class="libalt">${esc(c.title)}</span>${c.seen >= c.n ? `<span class="libseen" title="Finished">${icon("check")}</span>` : c.kind === "show" && c.seen ? `<span class="libleft">${c.n - c.seen}</span>` : ""}</span>
    <b>${esc(c.title)}</b><span class="muted small">${esc(sub(c))}</span></a>`;

const code = (g: { season: number | null; episode: number | null }) => g.episode == null ? "" : g.season ? `S${g.season} E${g.episode}` : `Special ${g.episode}`;
function goingHTML(list: LibGoing[]) {
  if (!list.length) return "";
  return `<h3>Carry on</h3><div class="libgoing">${list.map((g, i) => {
    const pct = g.kind === "book" ? g.position * 100 : g.duration ? g.position / g.duration * 100 : 0;
    const left = g.kind === "book" ? `${Math.round(pct)}% read` : !g.position ? "Next up" : g.duration ? `${hms(g.duration - g.position)} left` : "";
    return `<div class="libgo ${g.kind === "movie" || g.kind === "episode" ? "wide" : g.kind === "audiobook" ? "square" : ""}"><a href="javascript:void 0" data-act="libGo" data-i="${i}" title="Carry on"><span class="libcover">${g.kind === "episode" || g.kind === "movie" ? `<img loading="lazy"${veil(g.sensitive)} src="/api/thumb/${g.id}" alt="" onerror="this.remove()">` : coverImg(g.id, g.sensitive)}
      <span class="libplay">${icon(g.kind === "book" ? "book" : "play")}</span><span class="libbar"><i style="width:${Math.min(100, pct).toFixed(1)}%"></i></span></span></a>
      <a href="#/library/${TAB_OF[g.kind]}/${g.id}"><b>${esc(g.series || g.title)}</b><span class="muted small">${esc([g.kind === "episode" ? `${code(g)} ${g.title}` : g.author, left].filter(Boolean).join(" · "))}</span></a></div>`; }).join("")}</div>`;
}

const tabsHTML = (on: string, counts?: Library["counts"]) => `<div class="rvtabs" role="tablist"><a href="#/library/all" class="${on === "all" ? "on" : ""}">All</a>${TABS.map(([k, l]) =>
  `<a href="#/library/${k}" class="${on === k ? "on" : ""}">${l}${counts?.[k] ? ` <span class="muted small">${counts[k].toLocaleString()}</span>` : ""}</a>`).join("")}</div>`;

export async function viewLibrary(params: Params, rest?: string) {
  const [t0, id] = (rest || "").split("/"), t = t0 || (pref("library.tab") === "home" ? "all" : pref("library.tab"));
  const tab = TABS.find(x => x[0] === t)?.[0];
  if (tab && Number(id)) return viewOne(tab, Number(id));
  const here = onPage("library");
  const head = (right = "") => `<div class="toolbar"><h2 style="margin:0">Movies &amp; books</h2><span class="right row">${right}</span></div>`;
  if (!tab) {
    const d = await api<Library>("/api/library");
    if (!here()) return;
    going = d.going;
    const any = Object.values(d.counts).some(Boolean);
    view().innerHTML = `${head()}${any ? tabsHTML("all", d.counts) : ""}${foundHTML(d.found)}${goingHTML(d.going)}
      ${TABS.filter(([k]) => d.recent[k]?.length).map(([k, l]) => `<a class="hhead librow" href="#/library/${k}?sort=added"><h3>New in ${l === "TV shows" ? "TV" : l}</h3>${icon("arrow")}</a><div class="libline">${(d.recent[k] ?? []).map(cardHTML).join("")}</div>`).join("")}
      ${any ? "" : emptyHTML()}
      ${d.waiting ? `<p class="muted small">${d.waiting.toLocaleString()} more file${d.waiting === 1 ? " is" : "s are"} being sorted. They show up here as they're done.</p>` : ""}
      ${d.tmdb_said ? `<p class="muted small">${esc(d.tmdb_said)}</p>` : ""}
      ${d.tmdb ? `<p class="muted small">Some posters and descriptions come from TMDB. This product uses the TMDB API but is not endorsed or certified by TMDB.</p>` : ""}`;
    return;
  }
  const q = params.q || "", sort = params.sort || pref("library.sort"), genre = params.genre || "";
  const d = await api<LibList>(`/api/library/${tab}/list?q=${encodeURIComponent(q)}&sort=${sort}&genre=${encodeURIComponent(genre)}`);
  if (!here()) return;
  const sorts: [string, string][] = [["title", "Title"], ["added", "Newest here"], ["year", "Year"], ...(tab === "books" || tab === "audiobooks" ? [["author", "Author"] as [string, string]] : [["rating", "Rating"] as [string, string]])];
  view().innerHTML = `${head(`<input type="search" id="libq" placeholder="Search ${TABS.find(x => x[0] === tab)?.[1].toLowerCase()}…" value="${esc(q)}" maxlength="100" aria-label="Search" style="max-width:220px">
      ${d.genres.length ? `<select id="libg" aria-label="Genre"><option value="">Every genre</option>${d.genres.map(g => `<option ${g === genre ? "selected" : ""}>${esc(g)}</option>`).join("")}</select>` : ""}
      <select id="libs" aria-label="Sort">${sorts.map(([k, l]) => `<option value="${k}" ${k === sort ? "selected" : ""}>${l}</option>`).join("")}</select>
      ${tab === "movies" || tab === "shows" ? `<button class="sm" data-act="libRandom" title="Pick one for me">${icon("shuffle")}<span class="hide-sm">Surprise me</span></button>` : ""}`)}
    ${tabsHTML(tab)}${d.items.length ? `<div class="libgrid ${tab === "audiobooks" ? "square" : ""}">${d.items.map(cardHTML).join("")}</div>` : q || genre ? `<div class="empty">Nothing matches.</div>` : emptyHTML(tab)}`;
  random = d.items.filter(x => x.seen < x.n).map(x => x.id);
  const jump = (p: Record<string, string>) => { const n = new URLSearchParams(Object.entries({ q, sort: params.sort || "", genre, ...p }).filter(([, v]) => v)).toString(); location.hash = `#/library/${tab}${n ? "?" + n : ""}`; };
  $("#libq").onchange = e => jump({ q: (e.target as HTMLInputElement).value.trim() });
  $("#libs").onchange = e => jump({ sort: (e.target as HTMLSelectElement).value });
  const g = $maybe("#libg"); if (g) g.onchange = e => jump({ genre: (e.target as HTMLSelectElement).value });
}
let random: number[] = [];

/** Movies and shows that lie elsewhere wait in Review: said here too, where they're missed */
const foundHTML = (n: number) => n ? `<div class="card row wrap"><span class="grow">Found ${n.toLocaleString()} folder${n === 1 ? "" : "s"} with movies or TV shows elsewhere on your NAS. Once ${n === 1 ? "it's" : "they're"} moved, ${n === 1 ? "it shows" : "they show"} up here.</span><a class="btn sm primary" href="#/review">See ${n === 1 ? "it" : "them"} in Review</a></div>` : "";

const emptyHTML = (tab?: Tab) => {
  const where: Record<Tab, string> = { movies: "<code>Movies</code>", shows: "<code>TV Shows</code>", books: "<code>Books</code>", audiobooks: "<code>Audiobooks</code>" };
  return `<div class="empty">${tab ? `Nothing here yet. Files in a folder named ${where[tab]} show up here by themselves.` : `Nothing here yet. Files in folders named <code>Movies</code>, <code>TV Shows</code>, <code>Books</code> or <code>Audiobooks</code> show up here by themselves.`}
    ${runsIt() ? `<br><a href="#/settings/library">Use other folders</a>` : ""}</div>`;
};

// ---------------------------------------------------------------- one movie, show or book
async function viewOne(tab: Tab, id: number) {
  const here = onPage("library"), d = await api<LibOne>(`/api/library/${tab}/one?id=${id}`);
  if (!here()) return;
  one = d;
  const nxt = d.files.find(f => f.id === d.next) ?? d.files[0], started = nxt && nxt.position > 0;
  const facts = [d.year, tab === "shows" ? `${d.n} episode${d.n === 1 ? "" : "s"}` : tab === "audiobooks" && d.n > 1 ? `${d.n} parts` : "", d.duration && tab !== "shows" ? hms(d.duration) : "",
    d.rating ? `★ ${d.rating.toFixed(1)}` : "", d.genres.join(", "), tab === "movies" ? nxt?.resolution : ""].filter(Boolean).join(" · ");
  const btns: string[] = [];
  if (nxt) {
    if (tab === "movies") btns.push(...d.files.map((f, i) => `<button class="${i ? "" : "primary"}" data-act="libPlay" data-id="${f.id}">${icon("play")} ${f.position ? `Resume · ${hms((f.duration ?? 0) - f.position)} left` : "Play"}${d.files.length > 1 ? ` <span class="small">${esc(f.resolution || f.name)}</span>` : ""}</button>`),
      started ? `<button data-act="libPlay" data-id="${nxt.id}" data-at="0">From the start</button>` : "");
    if (tab === "shows") btns.push(`<button class="primary" data-act="libPlay" data-id="${nxt.id}" data-next="1">${icon("play")} ${started ? "Resume" : "Play"} ${esc(code(nxt))}</button>`);
    if (tab === "audiobooks") btns.push(`<button class="primary" data-act="libListen" data-id="${nxt.id}" data-next="1">${icon("play")} ${started || d.seen ? "Carry on" : "Listen"}</button>`, started || d.seen ? `<button data-act="libListen" data-id="${d.files[0].id}" data-at="0">From the start</button>` : "");
    if (tab === "books") btns.push(...d.files.map(f => readable(f.ext) ? `<button class="primary" data-act="libRead" data-id="${f.id}">${icon("book")} ${f.position && !f.done ? `Carry on · ${Math.round(f.position * 100)}%` : "Read"}</button>` : ""));
    if (tab !== "shows" && !/^vts_\d\d_1\.vob$/i.test(nxt.name)) btns.push(`<a class="btn" href="/api/file/${nxt.id}?download=true">${icon("download")} Download</a>`);
    btns.push(`<button data-act="libSeen" data-done="${d.seen >= d.n ? "" : "1"}">${d.seen >= d.n ? "Mark as not finished" : tab === "movies" || tab === "shows" ? "Mark as watched" : "Mark as finished"}</button>`);
    if (tab !== "shows") btns.push(`<button data-act="open" data-id="${nxt.id}">Details</button>`);
  }
  const unread = tab === "books" && !d.files.some(f => readable(f.ext));
  const tap = d.sensitive && pref("photos.sensitive") === "blur";        // on its own page a tap on the cover does show it, as in Photos
  view().innerHTML = `<a class="small" href="#/library/${tab}">‹ ${TABS.find(x => x[0] === tab)?.[1]}</a>
    <div class="libone"><span class="libcover ${tab === "audiobooks" ? "square" : ""}${tap ? " sens" : ""}">${coverImg(d.cover, d.sensitive && !tap)}<span class="libalt">${esc(d.title)}</span></span>
      <div class="grow"><h2>${esc(d.title)}</h2>${d.author ? `<div>${esc(d.author)}</div>` : ""}<div class="muted small">${esc(facts)}</div>
        <div class="row wrap" style="margin:16px 0">${btns.filter(Boolean).join("")}</div>
        ${unread ? `<p class="small muted">This kind of book (${esc(d.files.map(f => (f.ext || "").slice(1).toUpperCase()).join(", "))}) can't be read here. Download it and open it in its own app.</p>` : ""}
        ${d.overview ? `<p class="libtext">${esc(d.overview)}</p>` : ""}</div></div>
    ${tab === "shows" ? seasonsHTML(d.files) : tab === "audiobooks" ? partsHTML(d.files) : ""}<div id="libch"></div>`;
  if (tab === "audiobooks" && d.files.length === 1) guard(async () => {
    const box = $("#libch"), p = await api<PlayInfo>(`/api/play/${d.files[0].id}`);         // this page's: another book's or a film's may be open once they come
    if (p.chapters.length > 1) box.innerHTML = `<h3>Chapters</h3><div class="card libeps">${p.chapters.map(c => `<a href="javascript:void 0" class="libep" data-act="libListen" data-id="${d.files[0].id}" data-at="${c.at}"><span class="grow">${esc(c.label)}</span><span class="muted small">${hms(c.at)}</span></a>`).join("")}</div>`;
  });
}

function seasonsHTML(fs: LibFile[]) {
  const by = new Map<number, LibFile[]>();
  for (const f of fs) by.set(f.season ?? 1, [...(by.get(f.season ?? 1) ?? []), f]);
  const cur = fs.find(f => f.id === one?.next)?.season ?? 1;
  return [...by].map(([s, list]) => { const left = list.filter(f => !f.done).length;
    return `<details class="card libseason" ${s === cur || by.size === 1 ? "open" : ""}><summary><b>${s ? `Season ${s}` : "Specials"}</b> <span class="muted small">${list.length} episode${list.length === 1 ? "" : "s"}${left ? left < list.length ? ` · ${left} left` : "" : " · watched"}</span>
        <button class="sm ghost right" data-act="libSeenSeason" data-s="${s}" data-done="${left ? "1" : ""}">${left ? "Mark as watched" : "Mark as not watched"}</button></summary>
      <div class="libeps">${list.map(f => `<div class="libep ${f.done ? "seen" : ""}"><a href="javascript:void 0" data-act="libPlay" data-id="${f.id}" class="libstill"><img loading="lazy"${veil(f.sensitive)} src="/api/thumb/${f.id}" alt="" onerror="this.remove()"><span class="libplay">${icon("play")}</span>${f.position && f.duration ? `<span class="libbar"><i style="width:${(f.position / f.duration * 100).toFixed(1)}%"></i></span>` : ""}</a>
        <a href="javascript:void 0" data-act="libPlay" data-id="${f.id}" class="grow"><b>${f.episode != null ? `${f.episode}. ` : ""}${esc(f.title)}</b>${f.overview ? `<span class="small muted libshort">${esc(f.overview)}</span>` : ""}</a>
        <span class="muted small nowrap">${f.duration ? hms(f.duration) : ""}</span><button class="iconbtn" data-act="libSeenOne" data-id="${f.id}" data-done="${f.done ? "" : "1"}" title="${f.done ? "Watched. Tap to undo" : "Mark as watched"}" aria-label="${f.done ? "Mark as not watched" : "Mark as watched"}">${icon(f.done ? "check" : "circle")}</button>
        <button class="iconbtn" data-act="open" data-id="${f.id}" aria-label="Details">${icon("more")}</button></div>`).join("")}</div></details>`; }).join("");
}

const partsHTML = (fs: LibFile[]) => fs.length < 2 ? "" : `<h3>Parts</h3><div class="card libeps">${fs.map((f, i) => `<a href="javascript:void 0" class="libep ${f.done ? "seen" : ""}" data-act="libListen" data-id="${f.id}"><span class="muted">${i + 1}</span><span class="grow"><b>${esc(f.title)}</b></span>
    <span class="muted small">${f.position && f.duration ? `${hms(f.duration - f.position)} left` : f.duration ? hms(f.duration) : ""}</span>${f.done ? icon("check") : ""}</a>`).join("")}</div>`;

// ---------------------------------------------------------------- starting something
/** Play a movie or an episode, from `at` or else where it was left; with `next`, the episode that's to go on with by now. The
 *  rest of its show comes after it. The place is asked for as it's pressed: somebody may have watched on on the phone since the
 *  page was drawn, and playing from the old place would have the NAS keep that one again */
export async function playVideo(id: number, at?: number, next = false) {
  const shown = one?.files.some(f => f.id === id) ? one : null, ask = (tab: Tab) => api<LibOne>(`/api/library/${tab}/one?id=${id}`);
  const here = sameAddress("over");
  const d = at != null && shown ? shown : (shown?.kind === "show" ? null : await ask("movies").catch(() => null)) ?? await ask("shows");
  if (!here()) return;                // another page was opened while the NAS was asked where the film was left: it doesn't start over that one
  if (next) id = d.next ?? id;
  const f = d.files.find(x => x.id === id), show = d.kind === "show";
  await openPlayer({ id, title: show && f ? `${d.title} · ${code(f)} ${f.title}` : d.title ?? "", at: at ?? (f && !f.done ? f.position : 0),
    queue: show ? d.files.filter(x => x.episode != null || x.id === id).map(x => ({ id: x.id, title: `${d.title} · ${code(x)} ${x.title}` })) : [], onClose: () => { if (parseHash().route === "library") { one = null; render(); } } });
}

/** Listen to one part of a book, from `at` or else where it was left; with `next`, to the part that's to go on with by now.
 *  Both are asked for as it's pressed: the book plays on below its page, which may have been open for hours */
async function listen(id: number, at?: number, next = false) {
  const d = at != null && one?.files.some(f => f.id === id) ? one : await api<LibOne>(`/api/library/audiobooks/one?id=${id}`);
  if (next) id = d.next ?? id;
  // each part takes along whether the book's cover is marked sensitive: the player's bar shows the cover on every page
  const q = d.files.map((f): Item => ({ id: f.id, name: f.name, path: f.path, title: d.files.length > 1 ? f.title : d.title ?? f.title, artist: d.author ?? "", album: d.title ?? "", sensitive: d.sensitive || f.sensitive }));
  const i = Math.max(0, q.findIndex(x => x.id === id)), f = d.files[i], left = f.done ? 0 : f.position;
  if (at == null && playOn(id, left)) return;
  playQueue(q, i, { book: true, at: at ?? left });
}

/** Read a book where it was left, by now too */
async function read(id: number) {
  const here = sameAddress("over"), d = await api<LibOne>(`/api/library/books/one?id=${id}`), f = d.files.find(x => x.id === id);
  if (!here()) return;                // as with a film: not over a page that was opened meanwhile
  return openReader(id, f?.ext ?? "", d.title ?? f?.title ?? "", f?.done ? "" : f?.place ?? "", () => { if (parseHash().route === "library") { one = null; render(); } });
}

const seen = (ids: number[], done: boolean) => guard(async () => { await api("/api/library/seen", { method: "POST", body: { ids, done } }); marked(ids, done); one = null; render(); });

export const actions = {
  libPlay: el => guard(() => playVideo(Number(el.dataset.id), el.dataset.at == null ? undefined : Number(el.dataset.at), !!el.dataset.next)),
  libListen: el => guard(() => listen(Number(el.dataset.id), el.dataset.at == null ? undefined : Number(el.dataset.at), !!el.dataset.next)),
  libRead: el => guard(() => read(Number(el.dataset.id))),
  libGo: el => guard(async () => { const g = going[Number(el.dataset.i)]; if (!g) return; one = null;
    if (g.kind === "book") await read(g.id); else if (g.kind === "audiobook") await listen(g.id, undefined, true); else await playVideo(g.id, undefined, g.kind === "episode"); }),
  libSeen: el => { if (one) seen(one.files.map(f => f.id), !!el.dataset.done); },
  libSeenOne: el => seen([Number(el.dataset.id)], !!el.dataset.done),
  libSeenSeason: (el, e) => { e.preventDefault(); if (one) seen(one.files.filter(f => (f.season ?? 1) === Number(el.dataset.s)).map(f => f.id), !!el.dataset.done); },
  libRandom: () => { if (!random.length) { toast("Everything here is watched"); return; } location.hash = `#/library/${parseHash().rest.split("/")[0]}/${random[Math.floor(Math.random() * random.length)]}`; },
  libForget: el => guard(async () => { await api(`/api/library/progress/${el.dataset.id}`, { method: "PUT", body: { forget: true } }); render(); }),
} satisfies Actions;

