// The video player (player.py). A file this browser plays as it is, plays as it is; otherwise the NAS
// makes HLS from where you are, and skipping outside what's ready starts again from there.
import type { PlayInfo, PlaySession } from "./types";
import { $, api, errText, esc, guard, icon, ls, toast } from "./dom";
import { pref } from "./prefs";
import { sameAddress } from "./state";

interface HlsLib { new(o?: Record<string, unknown>): HlsPlayer; isSupported(): boolean }
interface HlsPlayer { loadSource(u: string): void; attachMedia(v: HTMLVideoElement): void; destroy(): void; on(e: string, f: (e: string, d: { fatal: boolean }) => void): void }
declare global { interface Window { Hls?: HlsLib } }
type IVideo = HTMLVideoElement & { webkitEnterFullscreen?: () => void };

export interface PlayWhat { id: number; title: string; at: number; queue: { id: number; title: string }[]; onClose?: () => void }

let P: { what: PlayWhat; info: PlayInfo; off: number; ses: PlaySession | null; hls: HlsPlayer | null; height: number; audio: number | null; subs: string; saved: number; direct: boolean; beat: number; drag: boolean; busy: boolean; nextT: number } | null = null;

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

const clock = (s: number) => { s = Math.max(0, Math.floor(s || 0)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return `${h ? h + ":" + String(m).padStart(2, "0") : m}:${String(s % 60).padStart(2, "0")}`; };
const vid = () => $<IVideo>("#vpv");
const now = () => P ? P.off + (vid()?.currentTime || 0) : 0;
const total = () => P?.info.duration || (P ? P.off + (vid()?.duration || 0) : 0);

export async function openPlayer(what: PlayWhat) {
  $("#player audio") && $<HTMLAudioElement>("#player audio").pause();
  const here = sameAddress("over"), info = await api<PlayInfo>(`/api/play/${what.id}`);
  if (!here()) return;         // a disk that was asleep can take ten seconds, and the page was left meanwhile
  if (!info.video) throw new Error("There's no video in that file, or it couldn't be read");
  if (!$("#vp")) draw();
  P = { what, info, off: 0, ses: null, hls: null, height: Number(ls("vheight")) || 0, audio: null, subs: "", saved: Date.now(), direct: false, beat: 0, drag: false, busy: false, nextT: 0 };
  $("#vpt").textContent = what.title || info.name;
  $("#vpnext").hidden = !nextOf(); $("#vpup").hidden = true;
  const s = $<HTMLSelectElement>("#vps"), lang = (navigator.language || "en").slice(0, 2);
  s.innerHTML = `<option value="">Subtitles off</option>${info.subs.map(x => `<option value="${x.id}">${esc(x.label)}</option>`).join("")}`; s.hidden = !info.subs.length;
  if (pref("library.subs") && info.subs.length) P.subs = s.value = (info.subs.find(x => x.lang.startsWith(lang)) ?? info.subs[0]).id;
  const a = $<HTMLSelectElement>("#vpa"); a.hidden = info.audio.length < 2;
  a.innerHTML = info.audio.map(x => `<option value="${x.id}">${esc(x.label)}</option>`).join("");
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

function subs() {
  const p = P, v = vid(); if (!p) return;
  v.querySelectorAll("track").forEach(t => t.remove());
  if (!p.subs) return;
  const t = document.createElement("track"); t.kind = "subtitles"; t.label = "Subtitles"; t.default = true;
  t.src = `/api/play/${p.info.id}/subs/${p.subs}${p.off ? `?by=${p.off.toFixed(3)}` : ""}`;
  t.onerror = () => toast("Those subtitles couldn't be read");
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
  $("#vpp").innerHTML = icon(vid().paused ? "play" : "pause");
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
  const go = () => { clearInterval(p.nextT); guard(() => openPlayer({ ...p.what, id: n.id, title: n.title, at: 0 })); };
  say(); p.nextT = window.setInterval(() => { if (P !== p) { clearInterval(p.nextT); return; } if (--left <= 0) go(); else say(); }, 1000);
}

export function closePlayer() {
  const p = P; if (!p) return;
  if (vid() && !vid().ended) save();
  clearInterval(p.beat); clearInterval(p.nextT); p.hls?.destroy(); if (p.ses) stopSession(p.ses.session);
  P = null; const v = vid(); v.pause(); v.removeAttribute("src"); v.load();
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  document.removeEventListener("keydown", keys, true); $("#vp").remove(); document.body.classList.remove("playing");
  setTimeout(() => p.what.onClose?.(), 250);          // after the place it stopped at is saved
}

function full() {
  const b = $("#vp"), v = vid();
  if (document.fullscreenElement) document.exitFullscreen(); else if (b.requestFullscreen) b.requestFullscreen().catch(() => {}); else v.webkitEnterFullscreen?.();
}
const toggle = () => { const v = vid(); v.paused ? v.play().catch(() => {}) : v.pause(); };

function keys(e: KeyboardEvent) {
  if (!P || (e.target as HTMLElement).tagName === "SELECT") return;
  const k = e.key.toLowerCase();
  const f: Record<string, () => void> = { " ": toggle, k: toggle, arrowleft: () => seekTo(now() - 10), arrowright: () => seekTo(now() + 10), j: () => seekTo(now() - 10), l: () => seekTo(now() + 30), f: full, m: () => { vid().muted = !vid().muted; },
    escape: () => { if (!document.fullscreenElement) closePlayer(); }, arrowup: () => { vid().volume = Math.min(1, vid().volume + .1); }, arrowdown: () => { vid().volume = Math.max(0, vid().volume - .1); } };
  if (f[k] && !e.metaKey && !e.ctrlKey) { e.preventDefault(); e.stopPropagation(); f[k](); show(); }
}

let hide: ReturnType<typeof setTimeout> | undefined;
function show() { const b = $("#vp"); if (!b) return; b.classList.remove("quiet"); clearTimeout(hide); hide = setTimeout(() => { if ($("#vp") && !vid().paused) $("#vp").classList.add("quiet"); }, 3000); }

function draw() {
  const b = document.createElement("div"); b.id = "vp"; b.className = "vp"; b.setAttribute("role", "dialog"); b.setAttribute("aria-label", "Video player");
  b.innerHTML = `<video id="vpv" playsinline></video><div class="vpspin">${icon("spin")}</div>
    <div class="vptop"><button class="iconbtn" id="vpx" aria-label="Close">${icon("back")}</button><b id="vpt" class="ellip"></b></div><div class="vpup" id="vpup" hidden></div>
    <div class="vpbot"><input type="range" id="vpk" min="0" max="1000" step="1" value="0" aria-label="Where you are">
      <div class="row"><button class="iconbtn" id="vpb" aria-label="Back 10 seconds">${icon("back10")}</button><button class="iconbtn" id="vpp" aria-label="Play or pause">${icon("play")}</button><button class="iconbtn" id="vpf" aria-label="Ahead 30 seconds">${icon("fwd30")}</button>
        <button class="iconbtn" id="vpnext" aria-label="Next" title="Next">${icon("next")}</button><span id="vpc" class="small"></span><span class="grow"></span>
        <select id="vps" aria-label="Subtitles"></select><select id="vpa" aria-label="Language"></select><select id="vpq" aria-label="Quality"></select>
        <select id="vpr" aria-label="Speed">${[.75, 1, 1.25, 1.5, 2].map(r => `<option value="${r}" ${r === 1 ? "selected" : ""}>${r}×</option>`).join("")}</select>
        <button class="iconbtn" id="vpfs" aria-label="Full screen">${icon("full")}</button></div></div>`;
  document.body.appendChild(b); document.body.classList.add("playing");
  const v = vid(), k = $<HTMLInputElement>("#vpk");
  v.ontimeupdate = tick; v.onplay = () => { tick(); show(); }; v.onpause = () => { tick(); save(); show(); }; v.onended = ended;
  v.onwaiting = () => spin(true); v.onplaying = v.oncanplay = () => spin(false); v.onclick = toggle; v.ondblclick = full;
  v.onerror = () => { const p = P; if (!p || p.busy || !v.getAttribute("src")) return;
    // it said it could play this and couldn't: have the NAS convert it
    if (p.direct) { p.audio = p.info.audio[0]?.id ?? null; const at = now() || p.what.at; from(at); } else if (apple()) from(now()); };
  k.oninput = () => { if (!P) return; P.drag = true; $("#vpc").textContent = `${clock(Number(k.value) / 1000 * total())} / ${clock(total())}`; k.style.setProperty("--at", `${Number(k.value) / 10}%`); };
  k.onchange = () => { if (!P) return; P.drag = false; seekTo(Number(k.value) / 1000 * total()); };
  $("#vpx").onclick = () => closePlayer(); $("#vpp").onclick = toggle; $("#vpb").onclick = () => seekTo(now() - 10); $("#vpf").onclick = () => seekTo(now() + 30); $("#vpfs").onclick = full;
  $("#vpnext").onclick = () => { const n = nextOf(), p = P; if (n && p) { save(); guard(() => openPlayer({ ...p.what, id: n.id, title: n.title, at: 0 })); } };
  $("#vps").onchange = e => { if (P) { P.subs = (e.target as HTMLSelectElement).value; subs(); } };
  $("#vpa").onchange = e => { if (P) { P.audio = Number((e.target as HTMLSelectElement).value); from(now()); } };
  $("#vpq").onchange = e => { if (P) { P.height = Number((e.target as HTMLSelectElement).value); ls("vheight", String(P.height)); from(now()); } };
  $("#vpr").onchange = e => { v.playbackRate = Number((e.target as HTMLSelectElement).value); };
  b.onmousemove = b.ontouchstart = show; document.addEventListener("keydown", keys, true); show();
}
addEventListener("pagehide", () => { if (P) { save(); if (P.ses) stopSession(P.ses.session); } });
addEventListener("hashchange", () => { if (P) closePlayer(); });
