// Reading books here: EPUB (one chapter at a time, in a frame that can't run anything), comics and PDFs
// (a page at a time). Where you are is saved to your account (library.py).
import type { ComicBook, EpubBook, PdfInfo } from "./types";
import { $, api, esc, icon, ls } from "./dom";
import { sameAddress } from "./state";

export const readable = (ext: string | null | undefined) => [".epub", ".cbz", ".pdf"].includes(ext ?? "");

const LOOKS: Record<string, [bg: string, fg: string]> = { light: ["#ffffff", "#1c1c1e"], sepia: ["#f6efdf", "#3b3226"], dark: ["#141416", "#d6d6da"] };
let R: { id: number; close: () => void; poll: number } | null = null;

const save = (id: number, position: number, place: string) => fetch(`/api/library/progress/${id}`, { method: "PUT", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ position, place }) }).catch(() => {});

function shell(title: string, tools: string, body: string) {
  closeReader();          // Read pressed twice: both waited for the book, and a second one over the first had no page and dead buttons
  const b = document.createElement("div"); b.id = "rd"; b.className = "rd"; b.setAttribute("role", "dialog"); b.setAttribute("aria-label", title);
  b.innerHTML = `<header><button class="iconbtn" id="rdx" aria-label="Close">${icon("back")}</button><b class="grow ellip">${esc(title)}</b>${tools}</header>${body}
    <footer><button class="iconbtn" id="rdp" aria-label="Back">${icon("prev")}</button><span id="rdw" class="small muted grow"></span><button class="iconbtn" id="rdn" aria-label="Next">${icon("next")}</button></footer>`;
  document.body.appendChild(b); document.body.classList.add("playing");
}
function closeReader() { const r = R; if (!r) return; R = null; clearInterval(r.poll); r.close(); document.removeEventListener("keydown", keys, true); $("#rd").remove(); document.body.classList.remove("playing"); }
function keys(e: KeyboardEvent) {
  if (!R) return;
  if (e.key === "Escape") { e.stopPropagation(); closeReader(); } else if (e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); $("#rdn").click(); } else if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); $("#rdp").click(); }
}

export async function openReader(id: number, ext: string, title: string, place: string, done: () => void) {
  if (R) closeReader();
  if (ext === ".epub") await epub(id, title, place, done); else await pages(id, ext, title, place, done);
  if (!R) return;                                                 // the page was left while the book was being read in
  $("#rdx").onclick = closeReader; document.addEventListener("keydown", keys, true);
}

async function epub(id: number, title: string, place: string, done: () => void) {
  const here = sameAddress("over"), b = await api<EpubBook>(`/api/library/epub/${id}`);
  if (!here()) return;
  if (!b.chapters.length) throw new Error("There's nothing to read in that book");
  const all = b.sizes.reduce((a, x) => a + x, 0) || 1;
  let ch = Math.min(b.chapters.length - 1, Number(place.split(":")[0]) || 0), at = Number(place.split(":")[1]) || 0, last = "";
  let size = Number(ls("rdsize")) || 18, look = ls("rdlook") || "light", loaded = false;
  shell(title, `${b.toc.length ? `<select id="rdt" aria-label="Contents" style="max-width:38vw"><option value="">Contents</option>${b.toc.map(t => `<option value="${t.chapter}">${esc(t.label)}</option>`).join("")}</select>` : ""}
      <button class="iconbtn" id="rdm" aria-label="Smaller text">A−</button><button class="iconbtn" id="rdb" aria-label="Bigger text">A+</button><button class="iconbtn" id="rdl" aria-label="Page color">${icon("palette")}</button>`,
    `<iframe id="rdf" title="${esc(title)}" sandbox="allow-same-origin"></iframe>`);
  const f = $<HTMLIFrameElement>("#rdf"), doc = () => f.contentDocument, box = () => doc()?.scrollingElement ?? doc()?.documentElement;
  const style = () => { const r = doc()?.documentElement; if (!r) return; const [bg, fg] = LOOKS[look] ?? LOOKS.light; r.style.setProperty("--bg", bg); r.style.setProperty("--fg", fg); r.style.setProperty("--fs", size + "px"); r.style.background = bg; f.style.background = bg; };
  const load = (n: number, where: number) => { ch = n; at = where; loaded = false; f.src = b.chapters[n]; };
  f.onload = () => {
    style(); loaded = true;
    const p = decodeURI(f.contentWindow?.location.pathname ?? ""), k = b.chapters.findIndex(c => decodeURI(c) === p);
    if (k >= 0 && k !== ch) { ch = k; at = -1; }                                  // a link inside the book
    const e = box(); if (e && at >= 0 && !f.contentWindow?.location.hash) e.scrollTop = at * e.scrollHeight;
    mark();
  };
  const frac = () => { const e = box(); return e && e.scrollHeight > e.clientHeight ? e.scrollTop / e.scrollHeight : 0; };
  const end = () => { const e = box(); return !e || e.scrollTop + e.clientHeight >= e.scrollHeight - 4; };
  const mark = () => {
    if (!loaded || R?.id !== id) return;
    const fr = frac(), pos = ch === b.chapters.length - 1 && end() ? 1 : (b.sizes.slice(0, ch).reduce((a, x) => a + x, 0) + b.sizes[ch] * fr) / all, pl = `${ch}:${fr.toFixed(4)}`;
    $("#rdw").textContent = `${Math.round(pos * 100)}%`;
    if (pl !== last) { last = pl; save(id, pos, pl); }
  };
  const page = (d: 1 | -1) => { const e = box(); if (!e) return; const step = e.clientHeight - 60;
    if (d > 0) { if (end()) { if (ch < b.chapters.length - 1) load(ch + 1, 0); else mark(); } else e.scrollTop += step; } else if (e.scrollTop < 4) { if (ch) load(ch - 1, .9999); } else e.scrollTop -= step; };
  $("#rdn").onclick = () => page(1); $("#rdp").onclick = () => page(-1);
  const t = $<HTMLSelectElement>("#rdt"); if (t) t.onchange = () => { if (t.value !== "") load(Number(t.value), 0); t.value = ""; };
  $("#rdm").onclick = () => { size = Math.max(12, size - 2); ls("rdsize", String(size)); style(); }; $("#rdb").onclick = () => { size = Math.min(34, size + 2); ls("rdsize", String(size)); style(); };
  $("#rdl").onclick = () => { const ks = Object.keys(LOOKS); look = ks[(ks.indexOf(look) + 1) % ks.length]; ls("rdlook", look); style(); };
  R = { id, close: () => { mark(); setTimeout(done, 250); }, poll: window.setInterval(mark, 3000) };     // looked at now and then: events don't reach out of the frame everywhere
  load(ch, at);
}

async function pages(id: number, ext: string, title: string, place: string, done: () => void) {
  // a PDF's `total`, not its `pages`: those are the first 3,000 only, and every page can be read
  const here = sameAddress("over"), pdf = ext === ".pdf", n = pdf ? (await api<PdfInfo>(`/api/pdf/${id}`)).total : (await api<ComicBook>(`/api/library/comic/${id}`)).pages;
  if (!here()) return;
  if (!n) throw new Error("There are no pages in that book");
  let i = Math.min(n - 1, Number(place) || 0), rtl = !pdf && ls("rdrtl") === "1", wide = ls("rdwide") === "1";
  const src = (k: number) => pdf ? `/api/pdf/${id}/page/${k}?w=${Math.min(2000, Math.round(Math.min(innerWidth, 1200) * Math.max(1, devicePixelRatio)))}` : `/api/library/comic/${id}/${k}`;
  shell(title, `${pdf ? `<a class="btn sm" href="/api/file/${id}" target="_blank" rel="noopener">Open the PDF</a>` : `<button class="sm" id="rdr"></button>`}<button class="iconbtn" id="rdz" aria-label="Fit the width or the page" title="Fit the width or the page">${icon("full")}</button>`, `<div class="rdpages" id="rdg"><img id="rdi" alt=""></div>`);
  const im = $<HTMLImageElement>("#rdi"), g = $("#rdg");
  const show = (k: number) => { i = Math.max(0, Math.min(n - 1, k)); im.src = src(i); im.alt = `Page ${i + 1}`; g.scrollTop = 0; g.classList.toggle("wide", wide); $("#rdw").textContent = `Page ${i + 1} of ${n}`;
    if (i + 1 < n) new Image().src = src(i + 1); save(id, n > 1 ? (i + 1 === n ? 1 : i / n) : 1, String(i)); };
  const go = (d: number) => show(i + (rtl ? -d : d));
  $("#rdn").onclick = () => go(1); $("#rdp").onclick = () => go(-1);
  im.onclick = e => { const r = g.getBoundingClientRect(); go(e.clientX > r.left + r.width / 3 ? 1 : -1); };
  $("#rdz").onclick = () => { wide = !wide; ls("rdwide", wide ? "1" : ""); g.classList.toggle("wide", wide); };
  const rb = $("#rdr"); if (rb) { const say = () => { rb.textContent = rtl ? "Right to left" : "Left to right"; }; say(); rb.onclick = () => { rtl = !rtl; ls("rdrtl", rtl ? "1" : ""); say(); }; }
  R = { id, close: () => setTimeout(done, 250), poll: 0 };
  show(i);
}
addEventListener("hashchange", () => { if (R) closeReader(); });
