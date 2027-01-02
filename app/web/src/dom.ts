// Element lookups. $ is for elements the page always has once it's drawn (a missing one is a bug, as
import { XICONS } from "./addons";
import { toSignIn } from "./signed-out";
// before); $maybe is for ones that may not be there, and makes the caller check.
export const $ = <E extends Element = HTMLElement>(s: string, r: ParentNode = document): E => r.querySelector(s) as E;
export const $maybe = <E extends Element = HTMLElement>(s: string, r: ParentNode = document): E | null => r.querySelector<E>(s);
export const $$ = <E extends Element = HTMLElement>(s: string, r: ParentNode = document): E[] => [...r.querySelectorAll<E>(s)];
// Form fields by selector, for the many places that read .value / .checked
export const field = (s: string, r: ParentNode = document) => $<HTMLInputElement>(s, r);

const ESC: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (s: unknown): string => (s ?? "").toString().replace(/[&<>"']/g, c => ESC[c] ?? c);

export const snip = (s: unknown) => esc(s).replace(/&lt;mark&gt;/g, "<mark>").replace(/&lt;\/mark&gt;/g, "</mark>");

export const fmtBytes = (v: unknown): string => { let b = Number(v) || 0; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return b.toFixed(i ? 1 : 0) + " " + u[i]; };

/** How dates, times, money and messages look (Appearance → Everywhere; prefs.ts sets it) */
export const UI = { date: "auto", clock: "auto", currency: "USD", toast: 2600, week: "sun" };
export const setUiFormat = (v: Partial<typeof UI>) => { Object.assign(UI, v); };
const pad = (n: number) => String(n).padStart(2, "0");
/** A day the way the NAS and a date box take it ("2027-01-15"), today unless told otherwise: the day it is here. toISOString() gives
 *  the one in London, which is tomorrow in the Americas in the evening. */
export const localDay = (d = new Date()) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const numDate = (x: Date) => UI.date === "iso" ? localDay(x)
  : UI.date === "us" ? `${pad(x.getMonth() + 1)}/${pad(x.getDate())}/${x.getFullYear()}` : `${pad(x.getDate())}/${pad(x.getMonth() + 1)}/${x.getFullYear()}`;
export const fmtDate = (d: string | number | Date | null | undefined): string => {
  if (!d) return "";
  // a plain day ("2027-01-15") is that day here, not midnight in London (the evening before, in the US)
  const x = new Date(typeof d === "string" && /^\d{4}-\d{2}-\d{2}$/.test(d) ? d + "T00:00:00" : d);
  return UI.date === "auto" ? x.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : numDate(x);
};
export const fmtTime = (d: string | number | Date): string => {
  const x = new Date(d);
  return UI.clock === "auto" ? x.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : x.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", hour12: UI.clock === "12" });
};
/** A date and time, the way Appearance says */
export const fmtDateTime = (d: string | number | Date | null | undefined): string => d ? `${fmtDate(d)} ${fmtTime(d)}` : "";

export const isPhone = () => matchMedia("(max-width:820px)").matches;

// Saved in the browser.
export function ls(k: string): string | null;
export function ls(k: string, v: string): void;
export function ls(k: string, v?: string): string | null | void { try { if (v === undefined) return localStorage.getItem("nasby." + k); localStorage.setItem("nasby." + k, v); } catch { return null; } }

export const debounce = <A extends unknown[]>(fn: (...a: A) => unknown, ms: number) => {
  let t: ReturnType<typeof setTimeout> | undefined;
  return (...a: A) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
};

export const dirOf = (p: string) => p.includes("/") ? p.slice(0, p.lastIndexOf("/")) : "";

export interface ApiOpts { method?: "GET" | "POST" | "PUT" | "DELETE" | "PATCH"; body?: unknown; headers?: Record<string, string> }

/** Told apart from a refusal by its kind: a page that got no answer is opened again by itself (pageload.ts) */
export class NoAnswer extends Error {}

/** This account may not have that: what a page kept of it goes (status.ts) */
export class Refused extends Error {}

/** For fetch(…).catch(noAnswer), here and in a page that asks the NAS by itself. A request that gets no answer at all (the NAS is restarting,
 *  the Wi-Fi dropped) fails in Nasby's words: the browser's own were shown, "Failed to fetch" in Chrome and "Load failed" in Safari. */
export const noAnswer = (): never => { throw new NoAnswer("The NAS didn't answer. Check the connection and try again."); };

/** Why an answer was a no, when it doesn't say so in Nasby's words: it came from what's between the browser and the NAS (a tunnel,
 *  a proxy), or Nasby broke. Over HTTPS the browser has no words for the number either: the line ended in ": ". */
export function wordless(r: Response): string {
  if (r.status === 413) return `That's too big for what's between this browser and the NAS: a tunnel or proxy that limits what can be sent (Cloudflare's stops at 100 MB). At home, on the NAS's own address, there's no such limit (error ${r.status})`;
  if ([502, 503, 504, 520, 521, 522, 523, 524].includes(r.status)) return `Nasby didn't answer the tunnel or proxy between this browser and the NAS. It may be restarting, or the connection broke: try again in a minute (error ${r.status})`;
  return `${r.statusText || "Something went wrong"} (error ${r.status})`;
}

/** Calls Nasby's API. T is what the server sends back (see types.ts); it isn't checked at run time. */
export async function api<T>(path: string, opts: ApiOpts = {}): Promise<T> {
  const body = opts.body === undefined ? undefined : typeof opts.body === "string" ? opts.body : JSON.stringify(opts.body);
  const r = await fetch(path, { method: opts.method ?? "GET", headers: { "Content-Type": "application/json", ...opts.headers }, ...(body === undefined ? {} : { body }) }).catch(noAnswer);
  if (r.status === 401) { await toSignIn(r); throw new Error("Please sign in"); }
  if (!r.ok) { let m = wordless(r); try { m = refusal(((await r.json()) as { detail?: unknown }).detail, m); } catch { /* not JSON */ } throw new (r.status === 403 ? Refused : Error)(m); }
  return (await r.json()) as T;
}

/** Why the NAS refused, in words: `or` when it didn't say. Nearly always it says so in a sentence. A value it won't look at at all
 *  (a search that's too long, a number that isn't one) is refused with a list instead, an entry for each thing wrong with what
 *  was sent: the first is said, as a sentence too. Shown as it comes, a list reads "[object Object]". */
export function refusal(detail: unknown, or: string): string {
  if (typeof detail === "string") return detail || or;
  if (!Array.isArray(detail)) return or;
  const d = detail[0] as { type?: string; msg?: string; ctx?: { max_length?: number } } | null | undefined;
  if (d?.type === "string_too_long" && d.ctx?.max_length) return `That's too long. Use ${d.ctx.max_length} characters at most.`;
  return typeof d?.msg === "string" && d.msg ? d.msg : or;
}

export const errText = (e: unknown): string => e instanceof Error ? e.message : String(e);

/** A line at the bottom of the page, for as long as the option says. One that's given a time of its own has more to say, often why
 *  something didn't work: it stays at least as long as that takes to read. */
export function toast(msg: string, ms?: number) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), ms === undefined ? UI.toast : Math.max(ms, msg.length * 60));
}

/** A line with a way back */
export function undoToast(msg: string, undo: () => Promise<unknown>, failed = (e: unknown) => `Couldn't undo: ${errText(e)}`) {
  for (const old of document.querySelectorAll(".vwsay, .toast.undo")) old.remove();
  const t = document.createElement("div"); t.className = document.documentElement.classList.contains("viewing") ? "vwsay" : "toast undo"; t.setAttribute("role", "status");
  t.innerHTML = `<span>${esc(msg)}</span><button type="button">Undo</button>`;
  const b = t.querySelector("button")!;
  b.onclick = () => { b.disabled = true; undo().then(() => t.remove(), e => { t.remove(); toast(failed(e), 6000); }); };
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 10_000);
}

const PATIENCE = 30_000;
/** Nothing just hangs: a NAS that hasn't answered in half a minute is said to be that */
export function within<T>(asked: Promise<T>): Promise<T> {
  let t: ReturnType<typeof setTimeout>;
  return Promise.race([asked, new Promise<never>((_, no) => { t = setTimeout(() => no(new Error("The NAS didn't answer in time")), PATIENCE); })]).finally(() => clearTimeout(t));
}

/** Put text on the clipboard. Browsers only offer their clipboard on https (or localhost); over plain http, as
 *  on most home networks, the older way through a hidden text box works, and failing that the text is shown to copy by hand. */
export async function copyText(text: string, said = "Copied"): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); toast(said); return true; }
  } catch { /* not allowed just now: the older way */ }
  const t = document.createElement("textarea");
  t.value = text; t.setAttribute("readonly", ""); t.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0";
  (document.querySelector("dialog[open], .modal-bg") ?? document.body).appendChild(t);       // inside an open dialog, or it can't take focus
  t.select(); t.setSelectionRange(0, text.length);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch { ok = false; }
  t.remove();
  if (ok) toast(said); else prompt("Copy this:", text);
  return ok;
}

/** Runs what a button does, and says what went wrong when it does */
export async function guard<T>(fn: () => T | Promise<T>): Promise<T | undefined> {
  try { return await fn(); } catch (e) { toast(errText(e) || String(e), Math.max(4000, UI.toast)); return undefined; }
}

export const ICONS: Record<string, string> = {
  heart: '<path d="M12 20.5S3.5 15.6 3.5 9.4A4.6 4.6 0 0 1 12 6.9a4.6 4.6 0 0 1 8.5 2.5c0 6.2-8.5 11.1-8.5 11.1z"/>',
  archive: '<path d="M4 8v11a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V8M3 4h18v4H3zM10 12h4"/>',
  unarchive: '<path d="M4 8v11a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V8M3 4h18v4H3zM12 17v-6M9.5 13.2 12 10.7l2.5 2.5"/>',
  bank: '<path d="M3 9.5 12 4l9 5.5M5 10v8M9.5 10v8M14.5 10v8M19 10v8M3 20.5h18"/>',
  shield: '<path d="M12 3 4.5 6v5.5c0 4.6 3.2 8.4 7.5 9.5 4.3-1.1 7.5-4.9 7.5-9.5V6z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  file: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  photo: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/>',
  video: '<rect x="2" y="5" width="14" height="14" rx="2"/><path d="m16 10 6-3v10l-6-3z"/>',
  map: '<path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2z"/><path d="M9 4v14M15 6v14"/>',
  cloud: '<path d="M17.5 19H8a6 6 0 1 1 5.7-7.9A4.5 4.5 0 1 1 17.5 19z"/><path d="m9.5 14 2 2 3.5-3.5"/>',
  cloudoff: '<path d="M17.5 19H8a6 6 0 0 1-3.9-10.6M9.3 5.2A6 6 0 0 1 13.7 11a4.5 4.5 0 0 1 6.6 5.4"/><path d="m3 3 18 18"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  play: '<path d="M7 4.5v15l13-7.5z" fill="currentColor" stroke="none"/>',
  review: '<path d="m9 11 3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
  dupes: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  rules: '<path d="M4 6h16M4 12h10M4 18h6"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 3"/>',
  status: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  filter: '<path d="M3 5h18l-7 9v6l-4-2v-4z"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  grid: '<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  car: '<path d="M5 17h14M3 13l2-5.5A2 2 0 0 1 6.9 6h10.2a2 2 0 0 1 1.9 1.5L21 13v4a1 1 0 0 1-1 1h-1.5M3 13v4a1 1 0 0 0 1 1h1.5M3 13h18"/><circle cx="7" cy="17" r="1.8"/><circle cx="17" cy="17" r="1.8"/>',
  repeat: '<path d="M17 2l4 4-4 4"/><path d="M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4"/><path d="M21 13v2a3 3 0 0 1-3 3H3"/>',
  briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18"/>',
  people: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><circle cx="17" cy="9" r="2.4"/><path d="M16 14.2c2.8.3 5 2.7 5 5.8"/>',
  chef: '<path d="M7 14a4 4 0 1 1 1.7-7.6A4 4 0 0 1 16 5a4 4 0 0 1 1 7.9V14z"/><path d="M7 14v5a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-5M10 17h4"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  plane: '<path d="M10.5 3.5c0-.8.7-1.5 1.5-1.5s1.5.7 1.5 1.5V9l7.5 4.5V16l-7.5-2.3V18l2 1.5V21L12 20l-3.5 1v-1.5l2-1.5v-4.3L3 16v-2.5L10.5 9z"/>',
  puzzle: '<path d="M10 3.5a2 2 0 0 1 4 0V5h4a1 1 0 0 1 1 1v4h-1.5a2 2 0 0 0 0 4H19v4a1 1 0 0 1-1 1h-4v-1.5a2 2 0 0 0-4 0V19H6a1 1 0 0 1-1-1v-4h1.5a2 2 0 0 0 0-4H5V6a1 1 0 0 1 1-1h4z"/>',
  upload: '<path d="M12 16V4M7 9l5-5 5 5M5 20h14"/>',
  box: '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  taxes: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
  similar: '<rect x="3" y="7" width="12" height="12" rx="2"/><path d="M9 3h10a2 2 0 0 1 2 2v10"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  ask: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12z"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.4V14"/><path d="M12 17h.01"/>',
  cal: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1"/>',
  logout: '<path d="M9 21H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3M16 17l5-5-5-5M21 12H9"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  palette: '<path d="M12 21a9 9 0 1 1 9-9c0 2.5-2 3.5-3.5 3.5H15a2 2 0 0 0-1.4 3.4c.4.4.4 1.1 0 1.5-.4.4-1 .6-1.6.6z"/><circle cx="7.5" cy="10.5" r="1.2"/><circle cx="12" cy="7.5" r="1.2"/><circle cx="16.5" cy="10.5" r="1.2"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  camera: '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3z"/><circle cx="12" cy="13" r="3"/>',
  chevl: '<path d="m15 5-7 7 7 7"/>', chevd: '<path d="m5 9 7 7 7-7"/>', chevr: '<path d="m9 5 7 7-7 7"/>', info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.6v.1"/>',
  live: '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="6.5"/><circle cx="12" cy="12" r="10" stroke-dasharray="1.5 2.6"/>', back: '<path d="M19 12H5M11 6l-6 6 6 6"/>',
  bulb: '<path d="M9 18h6M10 21h4M8.5 15c-1.6-1.2-2.5-3-2.5-5a6 6 0 0 1 12 0c0 2-.9 3.8-2.5 5z"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  spin: '<path d="M12 3a9 9 0 1 0 9 9"/>',
  tasks: '<path d="M21 12a9 9 0 1 1-6.2-8.6"/><path d="M12 7v5l3 2"/>',
  check: '<circle cx="12" cy="12" r="9"/><path d="m8.5 12.2 2.4 2.4 4.6-5"/>',
  album: '<rect x="3" y="5" width="15" height="15" rx="2"/><path d="M7 2h12a2 2 0 0 1 2 2v12"/><path d="m3 16 4-4 3 3 3-2 5 5"/>',
  offline: '<path d="M12 3v12m0 0-4-4m4 4 4-4"/><path d="M5 19h14"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  star: '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  prev: '<path d="M19 20 9 12l10-8z" fill="currentColor" stroke="none"/><path d="M5 19V5"/>',
  download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  shuffle: '<path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/>',
  next: '<path d="m5 4 10 8-10 8z" fill="currentColor" stroke="none"/><path d="M19 5v14"/>',
  home: '<path d="M3 11 12 4l9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-5h4v5"/>',
  house: '<path d="M3 21h18"/><path d="M5 21V8l7-5 7 5v13"/><path d="M9 21v-6h6v6"/><path d="M10 10h4"/>',
  bolt: '<path d="M13 3 4 14h7l-1 7 9-11h-7z"/>',
  drive: '<rect x="3" y="13" width="18" height="7" rx="2"/><path d="M5 13 7.5 5h9L19 13"/><path d="M16 16.5h.01"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  film: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7.5 4v16M16.5 4v16M3 9h4.5M3 15h4.5M16.5 9H21M16.5 15H21"/>',
  tv: '<rect x="3" y="6" width="18" height="13" rx="2"/><path d="m8 2 4 4 4-4M8 22h8"/>',
  book: '<path d="M12 6.5C10 5 7 4.5 3 5v13.5c4-.5 7 0 9 1.5 2-1.5 5-2 9-1.5V5c-4-.5-7 0-9 1.5z"/><path d="M12 6.5V20"/>',
  headphones: '<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="4.5" height="7" rx="1.5"/><rect x="16.5" y="14" width="4.5" height="7" rx="1.5"/>',
  shelf: '<path d="M4 4v16M8 4v16M12 4v16M4 20h17M4 4h8"/><path d="m15.5 5.5 4.5 14"/>',
  bot: '<rect x="4.5" y="8.5" width="15" height="11" rx="3"/><path d="M12 8.5V5M9.5 13v1.5M14.5 13v1.5M2 13v2.5M22 13v2.5"/><circle cx="12" cy="3.8" r="1.2"/>',
  wand: '<path d="m4 20 11-11"/><path d="M15 4v3M19 8h-3M18.5 4.5 17 6M20 12v2M9 3v2"/>',
  funnel: '<path d="M4 5h16l-6.2 7.4V19l-3.6-2v-4.6z"/>',
  pencil: '<path d="M4 20h4L19 9a2.1 2.1 0 0 0-3-3L5 17zM14 8l3 3"/>',
  pen: '<path d="M4 20c2-5 4-9 6-9s0 5 2 5 3-3 4-3 1 2 4 2"/><path d="M4 20h16"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
  pause: '<path d="M8 5v14M16 5v14" stroke-width="3.2"/>',
  full: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  circle: '<circle cx="12" cy="12" r="9"/>',
  back10: '<path d="M4 12a8 8 0 1 0 2.6-5.9L4 8.5"/><path d="M4 4v4.5h4.5"/><path d="M9.5 10v5M12.5 11.5a1.3 1.5 0 0 1 2.6 0v2a1.3 1.5 0 0 1-2.6 0z"/>',
  fwd30: '<path d="M20 12a8 8 0 1 1-2.6-5.9L20 8.5"/><path d="M20 4v4.5h-4.5"/><path d="m10 9.5 4 2.7-4 2.7z"/>',
};

export const icon = (n: string) => `<svg class="i" viewBox="0 0 24 24">${ICONS[n] || XICONS[n] || ""}</svg>`;

/** A part's state: the words say it, the colour only helps */
export const stateChip = (look: "good" | "warn" | "off", text: string) => `<span class="state ${look}">${esc(text)}</span>`;
/** The technical part of what's wrong (commands, service names), for who needs it. `how` is trusted HTML. */
export const howFix = (how: string, id = "") => `<details class="howfix"${id ? ` id="${id}"` : ""}><summary>How to fix</summary><div>${how}</div></details>`;

/** The one empty state of a whole page (or of its only list): an icon in a round tile, a short heading, a sentence and at most one
 *  button. ic is a name in ICONS. title is plain words written here; text and action are trusted HTML, so a caller esc()s any data
 *  in them. Give an action only where it helps, the account has the right to it, and the page's header doesn't show that button already.
 *  A list a filter left empty, an error or "Loading" stays a plain .empty line. */
export const emptyHTML = (ic: string, title: string, text = "", action = "") =>
  `<div class="empty es"><span class="es-ic">${icon(ic)}</span><h3>${esc(title)}</h3>${text ? `<p>${text}</p>` : ""}${action}</div>`;

export const KIND_LABEL: Record<string, string> = { image: "Images", video: "Videos", audio: "Audio", pdf: "PDFs", document: "Documents", spreadsheet: "Spreadsheets", presentation: "Presentations", archive: "Archives", code: "Code & config", email: "Email", model3d: "3D & CAD", design: "Design files", ebook: "E-books", calendar: "Calendars", contact: "Contacts", track: "GPS tracks", finance: "Bank exports", sidecar: "Photo sidecars", other: "Other" };

/** A document type as it's shown: "other" isn't a file format, so it says what it means. */
export const typeName = (t: string) => t === "other" ? "Uncategorized" : t;

export const SORT_LABEL: Record<string, string> = { relevance: "Best match", newest: "Newest", oldest: "Oldest", largest: "Largest", smallest: "Smallest", name: "Name" };

/** The element an event happened on (clicks and changes in Nasby always land on elements). */
export const tgt = (e: Event) => e.target as HTMLInputElement;

/** A value the page needs at this point: a clear error (shown by guard) instead of a crash if it's missing. */
export function need<T>(v: T | null | undefined, what = "That"): T {
  if (v === null || v === undefined) throw new Error(`${what} isn't loaded yet. Reload the page and try again.`);
  return v;
}
/** The element an event came from */
export const tgtEl = (e: Event) => e.target as HTMLElement;
/** A query string from an object; empty values (null or undefined) are left out */
export const qs = (p: Record<string, string | number | boolean | null | undefined>) =>
  new URLSearchParams(Object.entries(p).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)])).toString();

// ---------------------------------------------------------------- a page's top line
/** A page's three dots, at the right of its top line. Their rows open in the one pop-up menu (filemenu.ts). No rows, no dots */
export const pageDots = (rows: string) => rows.trim() ? `<button type="button" class="pdots" data-act="pageMenu" aria-haspopup="menu" title="More" aria-label="More">⋯</button><template>${rows}</template>` : "";
export const pageRow = (act: string, ic: string, label: string, attrs = "") => `<button type="button" role="menuitem" data-act="${act}"${attrs}>${icon(ic)}<span>${label}</span></button>`;
export const pageLink = (href: string, ic: string, label: string, attrs = "") => `<a role="menuitem" href="${href}"${attrs}>${icon(ic)}<span>${label}</span></a>`;

// The box at the top searches the page that's open, where that page asks for it: on Enter, and when it's emptied
let searched: ((q: string) => void) | null = null;

export function pageSearch(name: string, q: string, most: number, run: (q: string) => void) {
  const el = $<HTMLInputElement>("#q");
  searched = run; el.dataset.page = "1"; el.maxLength = most;
  el.placeholder = `Search ${name}…`; el.setAttribute("aria-label", `Search ${name}`);
  if (document.activeElement !== el) el.value = q;
  el.oninput = () => { if (q && !el.value) run(""); };
}

/** Another page is opening: the box searches everything again */
export function pageSearchOff() {
  const el = $<HTMLInputElement>("#q");
  searched = null; delete el.dataset.page; el.oninput = null; el.maxLength = -1 >>> 1;
  el.placeholder = "Search everything…"; el.setAttribute("aria-label", "Search everything");
}

/** Enter in the box. False: the page has no search of its own */
export function pageSubmit() {
  if (!searched) return false;
  searched($<HTMLInputElement>("#q").value.trim());
  return true;
}
