import type { Actions, MapFile, MapPoints, NasPhotos, Params, Photo, PhotoPage, PhotoSearch, PictureHits, PictureState } from "./types";
import { $, $maybe, api, errText, esc, fmtBytes, fmtDateTime, guard, icon, isPhone, ls } from "./dom";
import { go, meRole, render, renderNav } from "./router";
import { S, onPage, view } from "./state";
import { pref } from "./prefs";

export async function viewPhotos(params: Params) {
  const here = onPage("photos", "videos"), kind = params.kind || "";             // "photos" | "videos" | "" (both)
  const together = S.cfg.media_tabs === "together";
  const what = kind === "videos" ? "videos" : kind === "photos" ? "photos" : "photos and videos";
  const base = kind === "videos" && !together ? "videos" : "photos";
  renderNav(base);
  const src = pref("photos.source"), nas = src === "nas" || (src === "both" && !S.cfg.immich);
  if (!nas && !S.cfg.immich) { view().innerHTML = `<div class="empty">Immich isn't connected. ${meRole() === "owner" ? "Add it in Settings → Photos & media, or choose" : "Choose"} “The NAS's own folders” in this page's options.</div>`; return; }
  const q = params.q || "";
  const seg = together ? `<div class="segl">${[["", "All"], ["photos", "Photos"], ["videos", "Videos"]].map(([k, l]) =>
    `<a href="#/photos${k || q ? "?" + new URLSearchParams({ ...(k ? { kind: k } : {}), ...(q ? { q } : {}) }) : ""}" class="${kind === k ? "on" : ""}">${l}</a>`).join("")}</div>` : "";
  view().innerHTML = `<div class="row wrap toolbar" style="margin-bottom:12px;gap:10px">${nas && !S.cfg.pictures ? `<span class="muted small">Photos and videos in the NAS's folders</span>` : `<form class="row grow" id="pform" style="max-width:560px"><input class="grow" name="q" placeholder="${nas ? `Describe ${what}: dog on the beach, red car at night…` : `Search ${what}: beach, birthday, a person's name…`}" value="${esc(q)}" ${nas ? `maxlength="300"` : ""}><button class="primary">Search</button></form>`}${seg}
    ${q ? `<a href="#/${base}${together && kind ? "?kind=" + kind : ""}" class="small">Back to timeline</a>` : ""}
    <label class="psize small muted" title="Thumbnail size">${icon("grid")}<input type="range" min="70" max="340" step="10" value="${tileSize()}" data-act="ptile" aria-label="Thumbnail size"></label></div><div id="pbody"></div><div id="psent" style="height:40px"></div>`;
  applyTileSize();
  const pf = $maybe("#pform");
  if (nas && meRole() === "owner") pictureNote();
  if (nas && !q && !pf) return nasTimeline(kind, what);
  if (pf) pf.onsubmit = e => { e.preventDefault(); const v = String(new FormData(e.target as HTMLFormElement).get("q") ?? "").trim(); go(base, { ...(together && kind ? { kind } : {}), ...(v ? { q: v } : {}) }); };
  if (nas) {
    if (!q) return nasTimeline(kind, what);
    const r = await api<PictureHits>(`/api/pictures/search?limit=200&kind=${kind}&q=${encodeURIComponent(q)}`);
    if (!here()) return;
    $("#pbody").innerHTML = r.items.length ? `<div class="pgrid">${r.items.map(nasTile).join("")}</div>` : `<div class="empty">No ${what} look like that. Try simpler words, like the main thing in the picture.</div>`;
    return;
  }
  S.photoList = [];
  const k = kind ? "&kind=" + kind : "";
  if (q) {
    const r = await api<PhotoSearch>("/api/photos?q=" + encodeURIComponent(q) + k);
    if (!here()) return;
    const seenQ = new Set<string>();
    S.photoList = (r.results || []).filter(a => { const key = a.checksum || a.id; if (seenQ.has(key) || !showIt(a)) return false; seenQ.add(key); return true; });
    $("#pbody").innerHTML = S.photoList.length ? `<div class="pgrid">${S.photoList.map(photoTile).join("")}</div>` : `<div class="empty">${esc(r.error || `No ${what} matched.`)}</div>`;
    return;
  }
  let page = 1, lastMonth = "", grid: HTMLElement | null = null;
  const body = $("#pbody"), seen = new Set();
  await byPages(what, async () => {
    const r = await api<PhotoPage>(`/api/photos/timeline?page=${page}${k}`);
    if (!here()) return false;                           // another page was opened meanwhile: nothing more is drawn or asked for
    if (r.error) throw new Error(r.error);
    for (const a of r.items) {
      // The same photo twice (a repeat across pages, or an exact copy in Immich) shows once
      const key = a.checksum || a.id;
      if (seen.has(a.id) || seen.has(key) || !showIt(a)) continue;
      seen.add(a.id); seen.add(key);
      const m = groupLabel(a.taken);
      // Each month gets one grid, and a page that continues the month adds to that same grid
      if (m !== lastMonth || !grid) {
        body.insertAdjacentHTML("beforeend", `<div class="month">${esc(m)}</div><div class="pgrid"></div>`);
        grid = body.lastElementChild as HTMLElement; lastMonth = m;
      }
      grid.insertAdjacentHTML("beforeend", photoTile(a));
      S.photoList.push(a);
    }
    if (r.next) page = r.next;
    else if (!grid) body.innerHTML = `<div class="empty">No ${what} yet. Has Immich finished scanning your library?</div>`;
    return !!r.next;
  });
}

/** A timeline gets a page at a time: the next one when the marker at its end comes near the screen. `load` draws one, and
 *  says whether there are more. A page can be short (screenshots, repeats and the videos of Live Photos are left out), or
 *  the screen large, and the marker still be near after it. So it's watched anew after each: that says where it is, and
 *  not only when that changes. A page that couldn't be fetched isn't the end: it says so, and tries again when asked to. */
async function byPages(what: string, load: () => Promise<boolean>) {
  const end = $("#psent");
  const more = async () => {
    io.unobserve(end);
    const r = await load().catch((e: unknown) => ({ why: errText(e) }));
    if (!end.isConnected) return;                // another page was opened meanwhile
    $maybe("#pfail")?.remove();
    if (r === true) io.observe(end);
    else if (r !== false) {
      end.insertAdjacentHTML("beforebegin", `<div class="empty" id="pfail">${$("#pbody").childElementCount ? "More" : "The"} ${what} couldn't be loaded: ${esc(r.why)}<br><button class="sm" style="margin-top:12px">Try again</button></div>`);
      const again = $<HTMLButtonElement>("#pfail button");
      again.onclick = () => { again.disabled = true; again.textContent = "Loading…"; more(); };
    }
  };
  const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) more(); }, { rootMargin: "800px" });
  await more();
  if (end.isConnected) S.cleanup = () => io.disconnect();
}

// ---------------------------------------------------------------- Photos' options
const SHOT = /^(screenshot|screen shot|scr_)|_screenshot/i;
/** Whether a photo shows, by this account's options (screenshots) */
const showIt = (a: Photo) => pref("photos.screenshots") || !SHOT.test(a.name || "");
/** The heading a photo goes under: its day, month or year */
export function groupLabel(taken: string | null | undefined) {
  if (!taken) return "Undated";
  const d = new Date(taken.replace(/Z$|[+-]\d\d:\d\d$/, ""));
  if (isNaN(d.getTime())) return "Undated";
  const g = pref("photos.group");
  return g === "year" ? String(d.getFullYear()) : g === "day" ? d.toLocaleDateString(undefined, { weekday: "short", year: "numeric", month: "long", day: "numeric" })
    : d.toLocaleDateString(undefined, { year: "numeric", month: "long" });
}
const blurred = (sens: boolean | null | undefined) => !!sens && pref("photos.sensitive") === "blur";

/** Photos without Immich: the NAS's own photo and video files, newest first */
/** A photo or video on the NAS, in a grid */
export const nasTile = (a: { id: number; name: string; kind: string | null; sensitive?: boolean | null; live_id?: number }) => { const live = a.live_id && pref("photos.live") ? a.live_id : null;
  return `<a href="javascript:void 0" data-act="open" data-id="${a.id}" class="${a.kind === "video" ? "isvid" : ""}${live ? " islive" : ""}${blurred(a.sensitive) ? " sens" : ""}" ${live ? `data-live-src="/api/file/${live}"` : ""} aria-label="${esc(a.name)}">
        <img loading="lazy" decoding="async" src="/api/thumb/${a.id}" alt="" onerror="this.parentNode.classList.add('nothumb');this.remove()">${a.kind === "video" ? `<span class="vid">${icon("play")}</span>` : ""}${live ? `<span class="livebadge">LIVE</span>` : ""}</a>`; };

/** Turning on search by what's in the picture, and how far it's got */
async function pictureNote() {
  const d = await api<PictureState>("/api/pictures").catch(() => null), b = $maybe("#pbody"); if (!d || !b) return;
  $maybe("#picnote")?.remove();
  const html = d.downloading ? `${icon("spin")} Downloading the part that recognizes pictures… ${d.percent ?? 0}%` : !d.on || !d.ready ? `<span class="grow">${d.error ? `<span class="err">${esc(d.error)}</span> ` : ""}Search your photos by what's in them, like “dog on the beach”. It runs on the NAS; no photo leaves it.</span><button class="sm primary" data-act="picOn">Turn on (${fmtBytes(d.bytes)} download)</button><button class="x" data-act="picNo" aria-label="Not now">${icon("x")}</button>`
    : d.left ? `${icon("spin")} Learning what's in your photos: ${d.left.toLocaleString()} to go. Search finds the ones done so far.` : "";
  if (!html || ((!d.on || !d.ready) && !d.downloading && ls("picno") === "1")) return;
  b.insertAdjacentHTML("beforebegin", `<div class="note small row" id="picnote">${html}</div>`);
  if (d.downloading) setTimeout(async () => { if ($maybe("#picnote")) { await pictureNote(); const n = await api<PictureState>("/api/pictures").catch(() => null); if (n?.on && n.ready) { S.cfg.pictures = true; render(); } } }, 2500);
}

async function nasTimeline(kind: string, what: string) {
  let page = 1, last = "", grid: HTMLElement | null = null;
  const body = $("#pbody");
  const qp = `&kind=${kind}&screenshots=${pref("photos.screenshots") ? 1 : 0}&exclude=${encodeURIComponent(pref("photos.exclude").join(","))}`;
  await byPages(what, async () => {
    const r = await api<NasPhotos>(`/api/photos/nas?page=${page}${qp}`);
    for (const a of r.items) {
      const m = groupLabel(a.taken);
      if (m !== last || !grid) { body.insertAdjacentHTML("beforeend", `<div class="month">${esc(m)}</div><div class="pgrid"></div>`); grid = body.lastElementChild as HTMLElement; last = m; }
      grid.insertAdjacentHTML("beforeend", nasTile(a));
    }
    if (r.next) page = r.next;
    else if (!grid) body.innerHTML = `<div class="empty">No ${what} found in the NAS's folders.</div>`;
    return !!r.next;
  });
}

// Blurred (sensitive) photos: the first tap shows it, the next opens it
document.addEventListener("click", e => {
  const el = (e.target as Element).closest<HTMLElement>(".sens");
  if (el) { e.preventDefault(); e.stopPropagation(); el.classList.remove("sens"); el.classList.add("unsens"); el.dispatchEvent(new Event("unsens", { bubbles: true })); }
}, true);

/** A map pin that remembers its thumbnail, so a group of pins can show one, and whether it's shown blurred */
type ThumbMarkerOptions = import("leaflet").MarkerOptions & { thumb: string; veil?: boolean };

export function loadMapLib() {
  if (window.L && "markerClusterGroup" in window.L) return Promise.resolve();
  const V = "/static/vendor/leaflet/";
  for (const f of ["leaflet.css", "MarkerCluster.css", "MarkerCluster.Default.css"])
    if (!document.querySelector(`link[href="${V + f}"]`)) document.head.insertAdjacentHTML("beforeend", `<link rel="stylesheet" href="${V + f}">`);
  const js = (src: string) => new Promise<void>((ok, bad) => { const s = document.createElement("script"); s.src = src; s.onload = () => ok(); s.onerror = () => bad(new Error("Couldn't load the map")); document.head.appendChild(s); });
  return (window.L ? Promise.resolve() : js(V + "leaflet.js")).then(() => js(V + "leaflet.markercluster.js"));
}

export async function viewMap(params: Params) {
  const here = onPage("map");
  renderNav("map");
  const show = params.show || pref("map.show");
  view().innerHTML = `<div class="toolbar wrap"><h2 style="margin:0">Map</h2>
      <div class="segl" id="mapseg">${[["all", "Everything"], ["media", "Photos & videos"], ["files", "Other files"]].map(([k, l]) => `<a href="#/map?show=${k}" class="${show === k ? "on" : ""}">${l}</a>`).join("")}</div>
      <span id="mapinfo" class="small muted"></span></div>
    <div id="map" class="mapbox"><div class="empty">Loading map…</div></div>`;
  let pts: MapPoints;
  try { [, pts] = await Promise.all([loadMapLib(), api<MapPoints>("/api/map/points")]); }
  catch (e) { if (here()) $("#map").innerHTML = `<div class="empty">${esc(errText(e))}</div>`; return; }
  if (!here()) return;
  $("#map").innerHTML = "";
  const map = L.map("map", { worldCopyJump: true, zoomControl: !isPhone() });
  const layer = pref("map.layer");
  if (layer === "satellite") L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", { maxZoom: 19, attribution: "Imagery &copy; Esri, Maxar, Earthstar Geographics" }).addTo(map);
  else if (layer === "dark") L.tileLayer("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> &copy; CARTO' }).addTo(map);
  else L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>' }).addTo(map);
  // Pins are little photo thumbnails; a group shows one of its photos with a count badge.
  const thumbHTML = (src: string | undefined, cls: string, veil: boolean, n?: number) => `<div class="mthumb ${cls}${veil ? " veil" : ""}${n ? " stack" : ""}">${src ? `<img src="${src}" alt="" loading="lazy" onerror="this.remove()">` : ""}${n ? `<span class="mbadge">${n > 999 ? Math.round(n / 100) / 10 + "k" : n}</span>` : ""}</div>`;
  const pin = (src: string, cls: string, veil: boolean) => L.divIcon({ html: thumbHTML(src, cls, veil), className: "mpin", iconSize: [44, 44], iconAnchor: [22, 22], popupAnchor: [0, -20] });
  // The zoom level grouping ends at is left out when there's none: given as undefined it isn't "none" to the library, and no pin is ever grouped.
  const cluster = (cls: string) => L.markerClusterGroup({ showCoverageOnHover: false, maxClusterRadius: pref("map.cluster") ? 60 : 1, ...(pref("map.cluster") ? {} : { disableClusteringAtZoom: 1 }), chunkedLoading: true, spiderfyDistanceMultiplier: 1.8,
    iconCreateFunction: c => {
      // A group shows a photo that isn't blurred, when it has one. The pin of a trail has no picture, and a group of those hasn't either
      const all: Partial<ThumbMarkerOptions>[] = c.getAllChildMarkers().map((m: { options: unknown }) => m.options as Partial<ThumbMarkerOptions>);
      const first = all.find(o => o.thumb && !o.veil) ?? all.find(o => o.thumb);
      return L.divIcon({ html: thumbHTML(first?.thumb, cls, !!first?.veil, c.getChildCount()), className: "mpin", iconSize: [56, 56], iconAnchor: [28, 28] });
    } });
  // A sensitive photo is blurred where the account blurs them: the lists say which ones are. Its pin isn't a
  // .sens, because a click on it has to reach the map and open the pin's card. The picture there is one:
  // blurred until tapped, as in Photos.
  const veiled = (p: MapPoints["immich"][number] | MapPoints["files"][number]) => blurred(p.sensitive);
  const card = (img: string, veil: boolean) => veil ? `<span class="sens">${img}</span>` : img;
  const bounds: [number, number][] = [];
  // The NAS's own photos and videos are photos and videos here too, not files: without Immich they're all there are
  const isMedia = (f: MapFile) => f.kind === "image" || f.kind === "video";
  const own = pts.files.filter(isMedia), other = pts.files.filter(f => !isMedia(f));
  const media = show !== "files" ? pts.immich : [], mine = show !== "files" ? own : [], files = show !== "media" ? other : [];
  // A file of the NAS's own: its thumbnail for a pin, and a card that opens it
  const filePin = (p: MapFile, cls: string) => {
    const thumb = `/api/thumb/${p.id}`, veil = veiled(p);
    const m = L.marker([p.lat, p.lon], { icon: pin(thumb, cls, veil), thumb, veil } as ThumbMarkerOptions);
    m.bindPopup(() => `<div class="mpop">${card(`<img src="/api/thumb/${p.id}" alt="" onerror="this.remove()">`, veil)}<b class="small">${esc(p.name)}</b><div class="small muted">${esc(p.folder || "/")}</div>
        <div class="row" style="gap:6px;margin-top:6px"><button class="sm primary" data-act="open" data-id="${p.id}">Open</button></div></div>`, { minWidth: 180 });
    bounds.push([p.lat, p.lon]);
    return m;
  };
  // Pins go on the map in one go (addLayers), in slices that leave the page responsive: one at a time, tens of
  // thousands of them freeze it for seconds
  if (media.length || mine.length) {
    const g = cluster("media"), ms: ReturnType<typeof L.marker>[] = [];
    for (const p of media) {
      const thumb = `/api/immich/thumb/${encodeURIComponent(p.id)}`, veil = veiled(p);
      const m = L.marker([p.lat, p.lon], { icon: pin(thumb, "media", veil), thumb, veil } as ThumbMarkerOptions);
      m.bindPopup(() => `<div class="mpop">${card(`<img src="/api/immich/thumb/${esc(p.id)}" alt="" onerror="this.remove()">`, veil)}<div class="small">${esc(p.place || "")}</div>
        <div class="row" style="gap:6px;margin-top:6px"><button class="sm primary" data-act="mapPhoto" data-id="${esc(p.id)}">View</button>${S.cfg.immich_url ? `<a href="${esc(S.cfg.immich_url)}/photos/${esc(p.id)}" target="_blank" rel="noopener"><button class="sm">Open in Immich</button></a>` : ""}</div></div>`, { minWidth: 180 });
      ms.push(m); bounds.push([p.lat, p.lon]);
    }
    for (const p of mine) ms.push(filePin(p, "media"));
    g.addLayers(ms);
    map.addLayer(g);
  }
  if (files.length) {
    const g = cluster("files"), ms: ReturnType<typeof L.marker>[] = [];
    for (const p of files) {
      if (p.track) {
        const line = L.polyline(p.track, { color: "#e0892b", weight: 3, opacity: .9 }).addTo(map);
        line.bindPopup(`<div class="mpop"><b class="small">${esc(p.name)}</b><div class="small muted">${esc(p.folder || "/")}</div>
          <div class="row" style="gap:6px;margin-top:6px"><button class="sm primary" data-act="open" data-id="${p.id}">Open</button></div></div>`);
        p.track.forEach(pt => bounds.push(pt));
        const m = L.marker([p.lat, p.lon], { icon: L.divIcon({ className: "mtrack", iconSize: [14, 14] }) });
        m.on("click", () => line.openPopup());
        ms.push(m); bounds.push([p.lat, p.lon]);
        continue;
      }
      ms.push(filePin(p, "files"));
    }
    g.addLayers(ms);
    map.addLayer(g);
  }
  if (bounds.length) map.fitBounds(bounds, { padding: [30, 30], maxZoom: 15 }); else map.setView([30, -40], 2);
  const nMedia = pts.immich.length + own.length;
  $("#mapinfo").innerHTML = [
    nMedia ? `<span class="mkey media"></span>${nMedia === 1 ? "1 photo or video" : `${nMedia.toLocaleString()} photos & videos`}` : "",
    other.length ? `<span class="mkey files"></span>${other.length.toLocaleString()} other file${other.length === 1 ? "" : "s"}` : "",
    pts.immich_error ? `<span class="err">${esc(pts.immich_error)}</span>` : "",
    // an empty map: is it this tab only, or does nothing have a place yet?
    bounds.length || pts.immich_error ? "" : show === "files" && nMedia ? "No other files have a location."
      : `${show === "media" && other.length ? "No photos or videos have a location yet" : "Nothing with a location yet"}. Photos from a phone usually have one; ${S.cfg.immich ? "Immich needs to finish reading them first" : "they show here once OneNAS has read them"}.`,
  ].filter(Boolean).join(" · ");
  S.cleanup = () => map.remove();
}

// A thumbnail Immich hasn't made yet shows a clean placeholder instead of a broken image.
// Photo and video thumbnail size, from the slider (kept in this browser)
export const tileSize = () => { const n = Number(ls("ptile") || pref("photos.tile")); return n >= 70 && n <= 340 ? n : pref("photos.tile"); };

export const applyTileSize = () => document.documentElement.style.setProperty("--ptile", tileSize() + "px");

// What a photo's hover card shows: when, where, with what, and what's in it
export function photoInfo(a: Photo) {
  const d = a.taken ? new Date(a.taken.replace(/Z$|[+-]\d\d:\d\d$/, "")) : null;   // Immich's local time
  const when = d && !isNaN(d.getTime()) ? d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "";
  const lines = [
    `<b>${esc(when || a.name || "")}</b>${a.type === "VIDEO" && a.duration ? ` · ${esc(a.duration)}` : ""}${a.live ? " · Live" : ""}`,
    a.place && `${icon("map")}${esc(a.place)}`,
    a.people && `${esc(a.people.join(", "))}`,
    (a.camera || a.settings) && `${esc([a.camera, a.settings].filter(Boolean).join(" · "))}`,
    a.caption && `<span class="pcap">${esc(a.caption)}</span>`,
    `<span class="pdim">${esc([a.name, a.dims, a.bytes ? fmtBytes(a.bytes) : ""].filter(Boolean).join(" · "))}</span>`,
  ].filter(Boolean);
  return `<span class="pinfo">${lines.map(l => `<span>${l}</span>`).join("")}</span>`;
}

export const photoTile = (a: Photo) => { const live = a.live && pref("photos.live") ? a.live : null, hov = a.type === "VIDEO" && pref("photos.autoplay");
  return `<a href="javascript:void 0" data-act="lightbox" data-id="${esc(a.id)}" data-url="${esc(a.url)}" class="${a.type === "VIDEO" ? `isvid${hov ? " hoverplay" : ""}` : ""}${live ? " islive" : ""}${blurred(a.sensitive) ? " sens" : ""}" ${live ? `data-live="${esc(live)}"` : hov ? `data-live-src="/api/immich/video/${esc(a.id)}"` : ""} aria-label="${esc([a.caption || a.name, a.place].filter(Boolean).join(", "))}">
  <img loading="lazy" decoding="async" src="/api/immich/thumb/${esc(a.id)}${a.type === "VIDEO" ? "?kind=video" : ""}" alt="" onerror="this.parentNode.classList.add('nothumb');this.remove()">
  ${a.type === "VIDEO" ? `<span class="vid">${icon("play")}${a.duration ? esc(a.duration) : ""}</span>` : ""}${live ? `<span class="livebadge">LIVE</span>` : ""}${photoInfo(a)}</a>`; };

// Live Photos, like on an iPhone: hover a tile (or press and hold on a phone) to play its motion.
// The clip loads only then, so a grid of Live Photos costs nothing until you look at one.
export function livePlay(el: HTMLElement | null, sound: boolean) {
  // `preview`: for the NAS's activity log, which has a file that's asked for as one somebody opened
  const src = el && ((el.dataset.liveSrc && `${el.dataset.liveSrc}?preview=1`) || (el.dataset.live && `/api/immich/video/${el.dataset.live}`));
  if (!src || el.querySelector("video.livevid")) return;
  const v = Object.assign(document.createElement("video"), { className: "livevid", muted: !sound, playsInline: true, src });
  v.setAttribute("playsinline", ""); v.onerror = () => liveStop(el);
  if (el.classList.contains("hoverplay")) v.loop = true; else v.onended = () => liveStop(el);
  // In a file list the picture is blurred, not its whole tile: the motion goes in with it
  (el.querySelector(".sens") ?? el).appendChild(v); el.classList.add("liveon");
  v.play().catch(() => { v.muted = true; v.play().catch(() => liveStop(el)); });
}

export function liveStop(el: HTMLElement | null) {
  const v = el && el.querySelector<HTMLVideoElement>("video.livevid");
  if (v) { v.pause(); v.removeAttribute("src"); v.load(); v.remove(); }
  if (el) el.classList.remove("liveon");
}

(function liveEvents() {
  const hover = matchMedia("(hover: hover)").matches;
  if (hover) {
    // A short pause before playing, so sweeping the mouse across the grid doesn't load every video
    let hoverT: ReturnType<typeof setTimeout> | undefined;
    document.addEventListener("mouseover", e => { const el = (e.target as Element).closest<HTMLElement>(".islive:not(.lbmedia), .hoverplay"); if (el && !el.contains(e.relatedTarget as Node | null)) { clearTimeout(hoverT); hoverT = setTimeout(() => livePlay(el, false), 220); } });
    document.addEventListener("mouseout", e => { const el = (e.target as Element).closest<HTMLElement>(".islive:not(.lbmedia), .hoverplay"); if (el && !el.contains(e.relatedTarget as Node | null)) { clearTimeout(hoverT); liveStop(el); } });
  }
  // Press and hold (touch, or a mouse held down in the lightbox): plays with sound until released.
  let timer: ReturnType<typeof setTimeout> | undefined, held: HTMLElement | null = null;
  document.addEventListener("pointerdown", e => {
    const el = (e.target as Element).closest<HTMLElement>(".islive, .hoverplay");
    if (!el || (hover && !el.matches(".lbmedia") && e.pointerType === "mouse")) return;
    timer = setTimeout(() => { held = el; liveStop(el); livePlay(el, true); }, 280);
  });
  const up = () => { clearTimeout(timer); if (held) { const el = held; setTimeout(() => { liveStop(el); if (held === el) held = null; }, 0); } };
  document.addEventListener("pointerup", up); document.addEventListener("pointercancel", up);
  // A long press shouldn't also open the photo or the phone's image menu.
  document.addEventListener("click", e => { if (held && held.contains(e.target as Node)) { e.preventDefault(); e.stopPropagation(); held = null; } }, true);
  document.addEventListener("contextmenu", e => { if ((e.target as Element).closest(".islive, .hoverplay")) e.preventDefault(); });
})();

// Details read from special formats (3D prints, video, music, calendars, tracks, bank exports, …)
export const DETAIL_KEYS = ["Format", "Title", "Designer", "Printer", "Plates", "Objects", "Filament types", "Filament", "Print time",
  "Layer height", "Nozzle", "Slicer", "Triangles", "Size", "Name", "Author", "Organization", "Made with", "Parts", "Description",
  "Length", "Resolution", "Frame rate", "Video codec", "Audio codec", "Artist", "Album", "Album artist", "Year", "Genre", "Track",
  "Bitrate", "Events", "First event", "Last event", "Contacts", "Distance", "Points", "Start", "End", "Institution", "Account",
  "Period", "Ending balance", "Transactions", "Messages", "Publisher", "Published", "Language", "Rating", "Label", "Keywords", "Caption"];

export function detailRows(m: Record<string, unknown> | null | undefined) {
  if (!m) return "";
  return DETAIL_KEYS.filter(k => m[k] !== undefined && m[k] !== "" && !(k === "Format" && m["RAW format"])).map(k => {
    let v = m[k];
    if (k === "Rating") v = typeof v === "number" ? "★".repeat(v) + "☆".repeat(5 - v) : v;
    if (k === "Description" || k === "Parts") v = String(v).slice(0, 200);
    return `<div>${k === "Size" ? "Size (model units)" : k}</div><div>${esc(String(v))}${k === "Distance" ? ' · <a href="#/map?show=files">show on map</a>' : ""}</div>`;
  }).join("");
}

// Camera details for photos (RAW files and JPEGs that carry EXIF)
export function cameraRows(m: Record<string, unknown> | null | undefined) {
  if (!m) return "";
  const g = (...ks: string[]) => { for (const k of ks) if (m[k]) return String(m[k]); return ""; };
  const make = g("Make", "tiff:Make", "exif:Make"), model = g("Model", "tiff:Model", "exif:Model");
  const camera = model && make && !model.toLowerCase().startsWith(make.toLowerCase().split(" ")[0]) ? `${make} ${model}` : model || make;
  const exp = g("ExposureTime", "exif:ExposureTime");
  const settings = [g("FNumber"), exp && (exp.includes("/") || Number(exp) >= 1 ? exp + "s" : "1/" + Math.round(1 / Number(exp)) + "s"), g("ISO", "exif:IsoSpeedRatings") && "ISO " + g("ISO", "exif:IsoSpeedRatings"), g("FocalLength")].filter(Boolean).join(" · ");
  const taken = g("DateTimeOriginal", "exif:DateTimeOriginal");
  const rows = [["Format", g("RAW format")], ["Camera", camera], ["Lens", g("Lens")], ["Settings", settings],
    ["Taken", taken && !isNaN(new Date(taken).getTime()) ? fmtDateTime(taken) : taken],
    ["GPS", m["geo:lat"] ? `<a href="#/map">${Number(m["geo:lat"]).toFixed(4)}, ${Number(m["geo:long"]).toFixed(4)}</a>` : ""]];
  return rows.filter(r => r[1]).map(([k, v]) => `<div>${k}</div><div>${k === "GPS" ? v : esc(v)}</div>`).join("");
}

export function lightbox(id: string) {
  const list = S.photoList || [];
  let i = Math.max(0, list.findIndex(a => a.id === id));
  // The photo that was opened is shown, sensitive or not: the tap on it asked for that. One that Next or Prev comes to is
  // blurred until it's tapped, as in the grid, and nothing of it plays before.
  const asked = new Set([id]);
  const lb = document.createElement("div"); lb.className = "lightbox";
  const show = () => {
    const a: Photo = list[i] || { id, url: "#" };
    // Opened from the map, a photo arrives without its details: fetch them once (Live or not)
    if (a.live === undefined && a.type === undefined && a.id) {
      a.live = null;
      api<Partial<Photo>>(`/api/immich/asset/${encodeURIComponent(a.id)}`).then(d => { Object.assign(a, d); if (list[i] === a && document.body.contains(lb)) show(); }).catch(() => {});
    }
    const veil = blurred(a.sensitive) && !asked.has(a.id), live = veil ? null : a.live;
    // What a picture without a preview says is script in its own onerror: the apostrophe is written \\' so that it gets there as \'
    const media = a.type === "VIDEO"
      ? `<video controls${veil ? "" : " autoplay"} playsinline preload="metadata" poster="/api/immich/thumb/${esc(a.id)}?size=preview" src="/api/immich/video/${esc(a.id)}"></video>`
      : `<div class="lbmedia${live ? " islive" : ""}" ${live ? `data-live="${esc(live)}"` : ""}><img src="/api/immich/thumb/${esc(a.id)}?size=preview" alt="" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'lb-missing',textContent:'Immich hasn\\'t made a preview for this yet.'}))">${live ? `<span class="livebadge">LIVE</span>` : ""}</div>`;
    lb.innerHTML = `${veil ? `<div class="lbmedia sens">${media}</div>` : media}${a.caption ? `<div class="lb-cap">${esc(a.caption)}</div>` : ""}<div class="bar">
      <button data-lb="prev" ${i <= 0 ? "disabled" : ""}>‹ Prev</button><a class="primary" href="${esc(a.url)}" target="_blank" rel="noopener"><button class="primary">Open in Immich</button></a>
      <button data-lb="next" ${i >= list.length - 1 ? "disabled" : ""}>Next ›</button>${live ? `<button data-lb="live" title="Or press and hold the photo">Play Live</button>` : ""}<button data-lb="close">Close</button></div>`;
    // Like the iPhone: a Live Photo moves once, quietly, when you land on it. With the option for stills it waits for its button.
    if (live && pref("photos.live")) livePlay(lb.querySelector<HTMLElement>(".lbmedia"), false);
  };
  lb.addEventListener("unsens", () => { asked.add((list[i] ?? { id }).id); show(); });
  lb.onclick = e => {
    const b = (e.target as Element).closest<HTMLElement>("[data-lb]");
    if (e.target === lb || (b && b.dataset.lb === "close")) return close();
    if (b && b.dataset.lb === "prev" && i > 0) { i--; show(); }
    if (b && b.dataset.lb === "next" && i < list.length - 1) { i++; show(); }
    if (b && b.dataset.lb === "live") { const m = lb.querySelector<HTMLElement>(".lbmedia"); liveStop(m); livePlay(m, true); }
  };
  const key = (e: KeyboardEvent) => { if (e.key === "Escape") close(); if (e.key === "ArrowLeft" && i > 0) { i--; show(); } if (e.key === "ArrowRight" && i < list.length - 1) { i++; show(); } };
  const close = () => { lb.remove(); document.removeEventListener("keydown", key); };
  document.addEventListener("keydown", key);
  show(); document.body.appendChild(lb);
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  picOn: () => guard(async () => { await api("/api/pictures/setup", { method: "POST" }); await pictureNote(); }),
  picNo: () => { ls("picno", "1"); $maybe("#picnote")?.remove(); },
  lightbox: el => lightbox(el.dataset.id ?? ""),
  mapPhoto: el => { const id = el.dataset.id ?? ""; S.photoList = [{ id, url: `${S.cfg.immich_url}/photos/${id}` }]; lightbox(id); },
} satisfies Actions;
