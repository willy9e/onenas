// The video player (player.py). A file this browser plays as it is, plays as it is; otherwise the NAS
// makes HLS from where you are, and skipping outside what's ready starts again from there.
import type { PlayInfo, PlaySession } from "./types";
import { $, $maybe, api, errText, esc, guard, icon, ls, toast } from "./dom";
import { pref } from "./prefs";
import { sameAddress } from "./state";
import { clock, dropStrip, loadStrip, paintStrip, type Strip } from "./player-strip";

interface HlsLib { new(o?: Record<string, unknown>): HlsPlayer; isSupported(): boolean }
interface HlsPlayer { loadSource(u: string): void; attachMedia(v: HTMLVideoElement): void; destroy(): void; on(e: string, f: (e: string, d: { fatal: boolean }) => void): void }
declare global { interface Window { Hls?: HlsLib } }
type IVideo = HTMLVideoElement & { webkitEnterFullscreen?: () => void };

export interface PlayWhat { id: number; title: string; at: number; queue: { id: number; title: string }[]; onClose?: () => void }

let P: { what: PlayWhat; info: PlayInfo; off: number; ses: PlaySession | null; hls: HlsPlayer | null; height: number; audio: number | null; subs: string; saved: number; direct: boolean; beat: number; drag: boolean; busy: boolean; nextT: number; strip: Strip | null } | null = null;

const V = { h264: "avc1.640028", hevc: "hvc1.1.6.L120.90", vp9: "vp09.00.10.08", av1: "av01.0.08M.08", vp8: "vp8" } as Record<string, string>;
const A = { aac: "mp4a.40.2", mp3: "mp3", opus: "opus", vorbis: "vorbis", flac: "flac", ac3: "ac-3", eac3: "ec-3" } as Record<string, string>;

/** Whether this browser plays the file as it is */
export function playsHere(i: PlayInfo): boolean {
  const box = [".mp4", ".m4v", ".mov"].includes(i.ext ?? "") ? "video/mp4" : i.ext === ".webm" ? "video/webm" : "";
  if (!box || !i.video) return false;
  const v = i.video.codec === "h264" && i.video.deep ? "" : i.video.codec === "hevc" && i.video.deep ? "hvc1.2.4.L120.90" : V[i.video.codec ?? ""], a = i.audio[0] ? A[i.audio[0].codec ?? ""] : "none";
  return !!v && !!a && document.createElement("video").canPlayType(`${box}; codecs="${v}${a === "none" ? "" : ", " + a}"`) !== "";
}

const apple = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Safari/.test(navigator.userAgent) && !/Chrome|Chromium|Android/.test(navigator.userAgent));
const loadHls = () => window.Hls ? Promise.resolve() : new Promise<void>((ok, bad) => { const s = document.createElement("script"); s.src = "/static/vendor/hls/hls.light.min.js"; s.onload = () => ok(); s.onerror = () => bad(new Error("Couldn't load the player")); document.head.appendChild(s); });

const vid = () => $<IVideo>("#vpv");
/** What a track is called in a menu, as the apps say it: the NAS gives its own name, or failing that its language as the file has it, a code.
 *  "eng" is said as English; "und" is how a file says it doesn't know. */
function trackName(label: string, lang: string, n: number): string {
  if (!label) return `Track ${n}`;
  if (label !== lang) return label;
  const code = lang.toLowerCase();
  if (["und", "mis", "mul", "zxx"].includes(code)) return `Track ${n}`;
  try {
    const name = new Intl.DisplayNames([navigator.language || "en"], { type: "language" }).of(code);
    if (name && name.toLowerCase() !== code) return name.charAt(0).toUpperCase() + name.slice(1);
  } catch { /* a code this browser doesn't know stays as it is */ }
  return label;
}
const now = () => P ? P.off + (vid()?.currentTime || 0) : 0;
const total = () => P?.info.duration || (P ? P.off + (vid()?.duration || 0) : 0);

// ---------------------------------------------------------------- a video that plays where it stands (the photo viewer, a file's details)
/** idle: ready to be played as it is. convert: this browser can't, the NAS will convert it when it's asked to play. */
export type PlayState = "idle" | "convert" | "wait" | "playing" | "failed";
export interface InPlace { play: () => void; stop: () => void }
const BOXES: Record<string, string> = { ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm" };

/** The file itself first. When the browser can't play it (an iPhone's HEVC: it gives up, or plays the sound and shows nothing), the NAS converts it
 *  as for the Library's player, from where it was. `id` is null for what only plays as it is (Immich's own playable copy, a shared album's).
 *  Nothing waits for ever: what hasn't started in time says so, and play() tries again. */
export function inPlace(v: HTMLVideoElement, o: { id: number | null; src: string; ext?: string; say: (s: PlayState, why?: string) => void }): InPlace {
  let direct = true, broken = false, wanted = false, over = false, started = false, ses: PlaySession | null = null, hls: HlsPlayer | null = null, beat = 0, wait = 0, tries = 0, run = 0;
  const fail = (why: string) => { clearTimeout(wait); if (!over) { wanted = false; o.say("failed", why); } };
  const limit = (ms: number) => { clearTimeout(wait); wait = window.setTimeout(() => fail(navigator.onLine ? "The video hasn't started. The NAS may be busy." : "You're offline."), ms); };
  const drop = () => { run++; hls?.destroy(); hls = null; clearInterval(beat); if (ses) { stopSession(ses.session); ses = null; } };
  const cant = () => {
    if (over || broken) return;
    broken = true; v.removeAttribute("src"); v.load();
    if (o.id === null) fail("This browser can't play this video.");
    else if (wanted) void convert(); else o.say("convert");
  };
  async function convert() {
    drop(); direct = false; o.say("wait"); limit(70000);
    const me = run, at = started ? (v.currentTime || 0) : 0, late = () => over || me !== run;
    try {
      const info = await api<PlayInfo>(`/api/play/${o.id}`);
      if (late()) return;
      // A short one is converted from its start and then skipped to where it was, so that one can still go back
      const s = await api<PlaySession>(`/api/play/${o.id}/start`, { method: "POST", body: { at: at < 30 ? 0 : at, height: 0, audio: info.audio[0]?.id ?? null } });
      if (late()) { stopSession(s.session); return; }
      ses = s;
      const from = Math.max(0, at - s.at);
      if (apple()) { v.src = s.url; if (from) v.addEventListener("loadedmetadata", () => { v.currentTime = from; }, { once: true }); }
      else {
        await loadHls();
        if (late()) return;
        const H = window.Hls; if (!H?.isSupported()) throw new Error("This browser can't play that video. Try another, or download it.");
        const h = hls = new H({ startPosition: from, maxBufferLength: 40, manifestLoadingMaxRetry: 3 });
        h.on("hlsError", (_e, d) => { if (d.fatal && !late()) again(); });
        h.loadSource(s.url); h.attachMedia(v);
      }
      beat = window.setInterval(() => { if (ses) api(`/api/play/s/${ses.session}`, { method: "POST", body: { paused: v.paused } }).catch(() => {}); }, 30000);
      // The browser may want a tap first: the video is shown with its own buttons then
      v.play().catch(() => { if (!late()) { clearTimeout(wait); o.say("playing"); } });
    } catch (e) { if (!late()) fail(errText(e)); }
  }
  const again = () => { if (++tries > 2) { drop(); fail("The video stopped, and couldn't be started again."); } else void convert(); };
  v.onloadedmetadata = () => { if (direct && !v.videoWidth) cant(); };
  v.onerror = () => { if (!v.getAttribute("src")) return; if (direct) cant(); else again(); };
  v.onplaying = () => { started = true; clearTimeout(wait); o.say("playing"); };
  const play = () => {
    if (over) return;
    wanted = true; tries = 0;
    if (broken) { if (o.id === null) { broken = false; direct = true; v.src = o.src; } else { void convert(); return; } }
    o.say("wait"); limit(20000);
    v.play().catch((e: unknown) => { if (!over && !broken && e instanceof Error && e.name === "NotAllowedError") { clearTimeout(wait); o.say("playing"); } });
  };
  const box = BOXES[(o.ext ?? "").toLowerCase()];
  if (o.ext !== undefined && o.id !== null && (!box || !v.canPlayType(box))) { broken = true; o.say("convert"); }
  else { v.preload = "metadata"; v.src = o.src; o.say("idle"); }
  const leaving = () => drop();
  addEventListener("pagehide", leaving);
  return { play, stop: () => { if (over) return; over = true; clearTimeout(wait); drop(); removeEventListener("pagehide", leaving); v.pause(); v.removeAttribute("src"); v.load(); } };
}

/** `stay`: the next episode, in the player that's there and at the size it has */
export async function openPlayer(what: PlayWhat, stay?: boolean) {
  const hush = () => $maybe<HTMLAudioElement>("#player audio")?.pause();
  hush();
  const was = P, here = sameAddress("over"), info = await api<PlayInfo>(`/api/play/${what.id}`);
  // a disk that was asleep can take ten seconds. A new video isn't started on a page that was opened meanwhile; the next
  // episode goes on wherever the page has got to, unless its player was closed or given another video
  if (stay) { if (P !== was) return; } else if (!here()) return;
  if (!info.video) throw new Error("There's no video in that file, or it couldn't be read");
  hush();                      // music may have been started while the NAS was asked
  if (!$("#vp")) draw(); else if (!stay) growPlayer();
  if (P) leave(P);
  P = { what, info, off: 0, ses: null, hls: null, height: Number(ls("vheight")) || 0, audio: null, subs: "", saved: Date.now(), direct: false, beat: 0, drag: false, busy: false, nextT: 0, strip: null };
  const p = P;
  if (info.strip) loadStrip(info.id, () => P === p).then(x => { if (P === p) p.strip = x; else dropStrip(x); });
  $("#vpt").textContent = $("#vpbt").textContent = what.title || info.name;
  $("#vpnext").hidden = !nextOf(); $("#vpup").hidden = true;
  const s = $<HTMLSelectElement>("#vps"), lang = (navigator.language || "en").slice(0, 2);
  // With none, it says so: a missing menu looks like one that won't open
  s.innerHTML = info.subs.length ? `<option value="">Subtitles off</option>${info.subs.map((x, i) => `<option value="${x.id}">${esc(trackName(x.label, x.lang, i + 1))}</option>`).join("")}` : `<option value="">No subtitles</option>`;
  s.disabled = !info.subs.length; s.title = info.subs.length ? "" : "This video has no subtitles, in its file or in a file beside it";
  if (pref("library.subs") && info.subs.length) P.subs = s.value = (info.subs.find(x => x.lang.startsWith(lang)) ?? info.subs[0]).id;
  const a = $<HTMLSelectElement>("#vpa"); a.hidden = info.audio.length < 2;
  a.innerHTML = info.audio.map((x, i) => `<option value="${x.id}">${esc(trackName(x.label, x.lang, i + 1))}</option>`).join("");
  // converted, it can't be sharper than the NAS manages (info.most: 4K only with a graphics chip)
  const tall = info.video.height ?? 0, asIs = info.copyable || playsHere(info), top = asIs ? tall : Math.min(tall, info.most);
  const q = $<HTMLSelectElement>("#vpq"), hs = [2160, 1080, 720, 480].filter(h => h < top && h <= info.most);
  if (P.height && !hs.includes(P.height)) P.height = 0;
  q.innerHTML = `<option value="0">${asIs ? "Original" : "Best"}${top ? ` (${top}p)` : ""}</option>${hs.map(h => `<option value="${h}">${h}p, less data</option>`).join("")}`; q.value = String(P.height);
  await from(what.at > 10 ? what.at - 3 : 0);
}

/** Start (again) at a time in the movie */
async function from(at: number) {
  const p = P; if (!p) return;
  const v = vid(); p.busy = true; spin(true);
  p.hls?.destroy(); p.hls = null; clearInterval(p.beat);
  p.direct = !p.height && p.audio == null && playsHere(p.info);
  try {
    if (p.direct) {
      if (p.ses) { stopSession(p.ses.session); p.ses = null; }
      p.off = 0;
      if (!v.src.endsWith(`/api/file/${p.info.id}`)) { v.src = `/api/file/${p.info.id}`; v.addEventListener("loadedmetadata", () => { v.currentTime = at; }, { once: true }); } else v.currentTime = at;
    } else {
      const old = p.ses?.session;
      const s = await api<PlaySession>(`/api/play/${p.info.id}/start`, { method: "POST", body: { at, height: p.height, audio: p.audio, replaces: old } });
      if (P !== p) { stopSession(s.session); return; }
      p.ses = s; p.off = s.at;
      if (apple()) v.src = s.url;
      else {
        await loadHls();
        if (P !== p) return;
        const H = window.Hls; if (!H?.isSupported()) throw new Error("This browser can't play that video. Try another, or download it.");
        const h = p.hls = new H({ startPosition: 0, maxBufferLength: 40, manifestLoadingMaxRetry: 3 });
        h.on("hlsError", (_e, d) => { if (d.fatal && P === p && !p.busy) from(now()); });
        h.loadSource(s.url); h.attachMedia(v);
      }
      p.beat = window.setInterval(() => { if (P === p && p.ses) api(`/api/play/s/${p.ses.session}`, { method: "POST", body: { paused: v.paused } }).catch(() => {}); }, 30000);
    }
    subs(); v.playbackRate = Number($<HTMLSelectElement>("#vpr").value) || 1;
    await v.play().catch(() => {});                 // the browser may want a tap first
  } catch (e) { toast(errText(e), 6000); spin(false); }
  p.busy = false; tick();
}

const stopSession = (sid: string) => { fetch(`/api/play/s/${sid}`, { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" }, body: '{"stop":true}' }).catch(() => {}); };

let subsWait = 0;
function subs() {
  const p = P, v = vid(); if (!p) return;
  v.querySelectorAll("track").forEach(t => t.remove()); clearTimeout(subsWait);
  if (!p.subs) return;
  const t = document.createElement("track"); t.kind = "subtitles"; t.label = "Subtitles"; t.default = true;
  t.src = `/api/play/${p.info.id}/subs/${p.subs}${p.off ? `?by=${p.off.toFixed(3)}` : ""}`;
  // The NAS reads a track out of the file the first time it's asked for. Until then nothing shows, so it says why
  subsWait = window.setTimeout(() => { if (t.isConnected) toast("Reading the subtitles out of the video. A long one takes a few minutes the first time.", 8000); }, 2500);
  t.onerror = () => { clearTimeout(subsWait); if (t.isConnected) toast("Those subtitles couldn't be read"); };
  t.onload = () => { clearTimeout(subsWait); if (t.isConnected && !t.track.cues?.length) toast(p.off ? "These subtitles have no more lines from here on" : "These subtitles have no lines in them"); };
  v.appendChild(t); t.track.mode = "showing";
}

export function seekTo(at: number) {
  const p = P, v = vid(); if (!p) return;
  at = Math.max(0, Math.min(total() - 1, at));
  if (p.direct) { v.currentTime = at; return; }
  const t = at - p.off, ok = v.seekable.length && t >= v.seekable.start(0) - .5 && t <= v.seekable.end(v.seekable.length - 1);
  if (ok) v.currentTime = Math.max(0, t); else guard(() => from(at));
}

const nextOf = () => { const p = P; if (!p) return undefined; const i = p.what.queue.findIndex(x => x.id === p.what.id); return i < 0 ? undefined : p.what.queue[i + 1]; };
const spin = (on: boolean) => $("#vp")?.classList.toggle("wait", on);

function save(done = false) {
  const p = P; if (!p) return;
  const pos = now(); p.saved = Date.now();
  if (!done && pos < 5) return;
  fetch(`/api/library/progress/${p.info.id}`, { method: "PUT", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify(done ? { done: true } : { position: pos, duration: total() }) }).catch(() => {});
}

function tick() {
  const p = P; if (!p || !$("#vp")) return;
  const t = now(), d = total();
  if (!p.drag) $<HTMLInputElement>("#vpk").value = String(d ? t / d * 1000 : 0);
  $("#vpk").style.setProperty("--at", `${d ? t / d * 100 : 0}%`);
  $("#vpc").textContent = `${clock(t)} / ${clock(d)}`;
  if (!p.drag) $<HTMLInputElement>("#vpbk").value = String(d ? t / d * 1000 : 0);
  $("#vpbk").style.setProperty("--at", `${d ? t / d * 100 : 0}%`);
  $("#vpbc").textContent = `${clock(t)} / ${clock(d)}`;
  $("#vpp").innerHTML = $("#vpbp").innerHTML = icon(vid().paused ? "play" : "pause");
  if (!vid().paused && Date.now() - p.saved > 10000) save();
}

function ended() {
  const p = P; if (!p) return;
  if (total() && now() < total() - 30 && !p.direct) { from(now()); return; }        // the pieces ran out early
  save(true);
  const n = nextOf(); if (!n) { closePlayer(); return; }
  if (!pref("library.next")) { closePlayer(); return; }
  let left = 8; const up = $("#vpup"); up.hidden = false;
  const say = () => { up.innerHTML = `<div class="small">Next in ${left}</div><b>${esc(n.title)}</b><div class="row"><button class="primary sm" id="vpgo">Play now</button><button class="sm" id="vpno">Stop here</button></div>`; $("#vpgo").onclick = go; $("#vpno").onclick = () => closePlayer(); };
  const go = () => { clearInterval(p.nextT); guard(() => openPlayer({ ...p.what, id: n.id, title: n.title, at: 0 }, true)); };
  say(); p.nextT = window.setInterval(() => { if (P !== p) { clearInterval(p.nextT); return; } if (--left <= 0) go(); else say(); }, 1000);
}

/** Done with the video that's in the player: its place is saved and the NAS is told to stop */
function leave(p: NonNullable<typeof P>) {
  const v = vid();
  if (!v.ended) save();
  clearInterval(p.beat); clearInterval(p.nextT); p.hls?.destroy(); if (p.ses) stopSession(p.ses.session);
  dropStrip(p.strip); noStrip();
  P = null; v.pause(); v.removeAttribute("src"); v.load();
}

export const playingVideo = (): boolean => !!P;

export function closePlayer() {
  const p = P; if (!p) return;
  const small = mini();
  leave(p);
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  document.removeEventListener("keydown", keys, true); document.removeEventListener("play", musicStarted, true); $("#vp").remove();
  document.body.classList.remove(small ? "vmini" : "playing");
  setTimeout(() => p.what.onClose?.(), 250);          // after the place it stopped at is saved
}

// ---------------------------------------------------------------- the video bar: the same player and the same <video>, made small
const mini = () => !!$maybe("#vp.mini");

export function shrinkPlayer(): void {
  const b = $maybe("#vp"); if (!P || !b || mini()) return;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  clearTimeout(hide); held = false; noStrip();
  b.classList.remove("quiet"); b.classList.add("mini"); b.setAttribute("role", "region");
  document.body.classList.remove("playing"); document.body.classList.add("vmini");
}

export function growPlayer(): void {
  const b = $maybe("#vp"); if (!b || !mini()) return;
  b.classList.remove("mini"); b.setAttribute("role", "dialog");
  document.body.classList.remove("vmini"); document.body.classList.add("playing");
  show();
}

// however music is started while the video is up (a song, a book that's gone on with, the keyboard's play key): two sounds never play
const musicStarted = (e: Event) => { if ((e.target as Element).closest("#player")) closePlayer(); };

// ---------------------------------------------------------------- the film strip over the time bar
let held = false;          // a finger or the mouse button is on the time bar: only then is its input a search for a place, not a key's
function stripAt(at: number) {
  const p = P, d = total(); if (!p || !d) return;
  const el = $("#vpstrip"), t = at * d;
  el.hidden = false;
  paintStrip(el, p.strip, t, d, [...p.info.chapters].reverse().find(c => c.at <= t)?.label ?? "", at);
}
function noStrip() { const el = $maybe("#vpstrip"); if (el) el.hidden = true; }

function full() {
  const b = $("#vp"), v = vid();
  if (document.fullscreenElement) document.exitFullscreen(); else if (b.requestFullscreen) b.requestFullscreen().catch(() => {}); else v.webkitEnterFullscreen?.();
}
const toggle = () => { const v = vid(); v.paused ? v.play().catch(() => {}) : v.pause(); };

function keys(e: KeyboardEvent) {
  if (!P || mini() || (e.target as HTMLElement).tagName === "SELECT") return;    // in the bar, the keys are the page's
  const k = e.key.toLowerCase();
  const f: Record<string, () => void> = { " ": toggle, k: toggle, arrowleft: () => seekTo(now() - 10), arrowright: () => seekTo(now() + 10), j: () => seekTo(now() - 10), l: () => seekTo(now() + 30), f: full, m: () => { vid().muted = !vid().muted; },
    escape: () => { if (!document.fullscreenElement) closePlayer(); }, arrowup: () => { vid().volume = Math.min(1, vid().volume + .1); }, arrowdown: () => { vid().volume = Math.max(0, vid().volume - .1); } };
  if (f[k] && !e.metaKey && !e.ctrlKey) { e.preventDefault(); e.stopPropagation(); f[k](); show(); }
}

let hide: ReturnType<typeof setTimeout> | undefined;
function show() { const b = $("#vp"); if (!b) return; b.classList.remove("quiet"); clearTimeout(hide); if (mini()) return; hide = setTimeout(() => { if ($("#vp") && !mini() && !vid().paused) $("#vp").classList.add("quiet"); }, 3000); }

function draw() {
  const b = document.createElement("div"); b.id = "vp"; b.className = "vp"; b.setAttribute("role", "dialog"); b.setAttribute("aria-label", "Video player");
  b.innerHTML = `<video id="vpv" playsinline></video><div class="vpspin" role="status"><nas-squid class="onfilm"></nas-squid><span class="vh">Loading</span></div>
    <div class="vptop"><button class="iconbtn" id="vpm" aria-label="Keep playing in a bar" title="Keep playing in a bar">${icon("chevd")}</button><b id="vpt" class="grow ellip"></b><button class="iconbtn" id="vpx" aria-label="Close" title="Close">${icon("x")}</button></div><div class="vpup" id="vpup" hidden></div>
    <div class="vpbot"><div class="vpstrip" id="vpstrip" hidden></div><input type="range" id="vpk" min="0" max="1000" step="1" value="0" aria-label="Where you are">
      <div class="row"><button class="iconbtn" id="vpb" aria-label="Back 10 seconds">${icon("back10")}</button><button class="iconbtn" id="vpp" aria-label="Play or pause">${icon("play")}</button><button class="iconbtn" id="vpf" aria-label="Ahead 30 seconds">${icon("fwd30")}</button>
        <button class="iconbtn" id="vpnext" aria-label="Next" title="Next">${icon("next")}</button><span id="vpc" class="small"></span><span class="grow"></span>
        <select id="vps" aria-label="Subtitles"></select><select id="vpa" aria-label="Language"></select><select id="vpq" aria-label="Quality"></select>
        <select id="vpr" aria-label="Speed">${[.75, 1, 1.25, 1.5, 2].map(r => `<option value="${r}" ${r === 1 ? "selected" : ""}>${r}×</option>`).join("")}</select>
        <button class="iconbtn" id="vpfs" aria-label="Full screen">${icon("full")}</button></div></div>
    <div class="vpbar"><button class="vpwhat" id="vpbw" title="Full size"><b id="vpbt" class="ellip"></b><span id="vpbc" class="muted small"></span></button>
      <input type="range" id="vpbk" class="vpwide" min="0" max="1000" step="1" value="0" aria-label="Where you are">
      <button class="iconbtn vpwide" id="vpbb" aria-label="Back 10 seconds">${icon("back10")}</button><button class="iconbtn" id="vpbp" aria-label="Play or pause">${icon("play")}</button><button class="iconbtn vpwide" id="vpbf" aria-label="Ahead 30 seconds">${icon("fwd30")}</button>
      <button class="iconbtn vpwide" id="vpbg" aria-label="Full size" title="Full size">${icon("full")}</button><button class="iconbtn" id="vpbx" aria-label="Close" title="Close">${icon("x")}</button></div>`;
  document.body.appendChild(b); document.body.classList.add("playing");
  const v = vid(), k = $<HTMLInputElement>("#vpk");
  v.ontimeupdate = tick; v.onplay = () => { tick(); show(); }; v.onpause = () => { tick(); save(); show(); }; v.onended = ended;
  v.onwaiting = () => spin(true); v.onplaying = v.oncanplay = () => spin(false); v.onclick = () => mini() ? growPlayer() : toggle(); v.ondblclick = () => { if (!mini()) full(); };
  v.onerror = () => { const p = P; if (!p || p.busy || !v.getAttribute("src")) return;
    // it said it could play this and couldn't: have the NAS convert it
    if (p.direct) { p.audio = p.info.audio[0]?.id ?? null; const at = now() || p.what.at; from(at); } else if (apple()) from(now()); };
  k.oninput = () => { if (!P) return; P.drag = true; $("#vpc").textContent = `${clock(Number(k.value) / 1000 * total())} / ${clock(total())}`; k.style.setProperty("--at", `${Number(k.value) / 10}%`); if (held) { stripAt(Number(k.value) / 1000); show(); } };
  k.onchange = () => { held = false; noStrip(); if (!P) return; P.drag = false; seekTo(Number(k.value) / 1000 * total()); };
  const letGo = () => { held = false; noStrip(); };
  k.onpointerdown = () => { held = true; };
  k.onpointerup = k.ontouchend = k.ontouchcancel = letGo;
  // the thumb's middle never reaches the bar's ends: half its width is left out on each side, as a click does
  k.onpointermove = e => { if (held || e.pointerType !== "mouse") return; const r = k.getBoundingClientRect(); stripAt(Math.max(0, Math.min(1, (e.clientX - r.left - 7.5) / (r.width - 15)))); };
  k.onpointerleave = () => { if (!held) noStrip(); };
  $("#vpx").onclick = $("#vpbx").onclick = () => closePlayer(); $("#vpp").onclick = $("#vpbp").onclick = toggle;
  $("#vpb").onclick = $("#vpbb").onclick = () => seekTo(now() - 10); $("#vpf").onclick = $("#vpbf").onclick = () => seekTo(now() + 30); $("#vpfs").onclick = full;
  $("#vpm").onclick = shrinkPlayer; $("#vpbg").onclick = $("#vpbw").onclick = growPlayer;
  const bk = $<HTMLInputElement>("#vpbk");
  bk.oninput = () => { if (!P) return; P.drag = true; $("#vpbc").textContent = `${clock(Number(bk.value) / 1000 * total())} / ${clock(total())}`; bk.style.setProperty("--at", `${Number(bk.value) / 10}%`); };
  bk.onchange = () => { if (!P) return; P.drag = false; seekTo(Number(bk.value) / 1000 * total()); };
  $("#vpnext").onclick = () => { const n = nextOf(), p = P; if (n && p) { save(); guard(() => openPlayer({ ...p.what, id: n.id, title: n.title, at: 0 }, true)); } };
  $("#vps").onchange = e => { if (P) { P.subs = (e.target as HTMLSelectElement).value; subs(); } };
  $("#vpa").onchange = e => { if (P) { P.audio = Number((e.target as HTMLSelectElement).value); from(now()); } };
  $("#vpq").onchange = e => { if (P) { P.height = Number((e.target as HTMLSelectElement).value); ls("vheight", String(P.height)); from(now()); } };
  $("#vpr").onchange = e => { v.playbackRate = Number((e.target as HTMLSelectElement).value); };
  b.onmousemove = b.ontouchstart = show; document.addEventListener("keydown", keys, true); document.addEventListener("play", musicStarted, true); show();
}
addEventListener("pagehide", () => { if (P) { save(); if (P.ses) stopSession(P.ses.session); } });
addEventListener("hashchange", shrinkPlayer);          // another page: the video goes on in the bar
