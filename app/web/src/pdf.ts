// PDF tools: combine, reorder, turn, remove and split pages, sign, type on a page, black things out
// (pdf_tools.py does it on the NAS). #/pdf/12 or #/pdf/12,15,18 (those files, one after another).
import type { Actions, Item, Params, PdfInfo, SearchResult } from "./types";
import { $, $$, $maybe, api, dirOf, esc, guard, icon, ls, need, toast } from "./dom";
import { go } from "./router";
import { chipsHTML } from "./form";
import { closePreview } from "./preview";
import { S, onPage, sameAddress, view } from "./state";
import { askAnyway } from "./prefs";

interface Mark { kind: "black" | "stamp"; x: number; y: number; w: number; h: number; image?: string; label?: string }
interface Page { item: number; page: number; turn: number; marks: Mark[]; w: number; h: number; key: number }
/** The files as they were read. `total` is how many pages one really has (only the first 3,000 are listed), and `state` a word for the file as it was */
let files: PdfInfo[] = [], pages: Page[] = [], sel = new Set<number>(), nextKey = 1, changed = false, opened = "";

export async function viewPdf(_: Params, rest?: string) {
  const ids = (rest || "").split(",").map(Number).filter(Boolean);
  if (!ids.length) { view().innerHTML = `<div class="empty">Open a PDF's details and press <b>Edit pages</b>, or select several PDFs and pictures and press <b>Combine into a PDF</b>.</div>`; return; }
  // Drawn again because something else is done now, like a folder's move that took its time, or an option was changed: what was
  // done to the pages here and isn't saved yet stays
  if (changed && opened === rest && $maybe(".pdgrid")) { redraw(); return; }
  opened = ""; files = []; pages = []; sel = new Set(); changed = ids.length > 1;
  for (const id of ids) if (!await addFile(id)) return;
  opened = rest ?? ""; draw();
}

/** A file's pages, after those that are here. False when the page was left while they were read: the list is another PDF's by then. */
async function addFile(id: number) {
  const here = onPage("pdf"), f = await api<PdfInfo>(`/api/pdf/${id}`);
  if (!here()) return false;
  if (!files.some(x => x.id === f.id)) files.push(f);
  pages.push(...f.pages.map(([w, h], page): Page => ({ item: f.id, page, turn: 0, marks: [], w, h, key: nextKey++ })));
  return true;
}

const shown = (p: Page) => p.turn % 180 ? { w: p.h, h: p.w } : { w: p.w, h: p.h };
const marksHTML = (p: Page) => p.marks.map(m => `<span class="pdmark ${m.kind}" style="left:${m.x * 100}%;top:${m.y * 100}%;width:${m.w * 100}%;height:${m.h * 100}%">${m.image ? `<img src="${m.image}" alt="">` : ""}</span>`).join("");
/** Where a page's picture is. The browser keeps one for ten minutes, so its address says what the file was when it was read: after a save, or a change
 *  on the NAS, page 3 is another page, and with the old picture on it the wrong page would be taken out. */
const picture = (p: Page, width: number) => `/api/pdf/${p.item}/page/${p.page}?w=${width}&state=${files.find(f => f.id === p.item)?.state ?? ""}`;
/** A page's picture, turned the way it will be */
function faceHTML(p: Page, width: number) {
  const s = shown(p), side = p.turn % 180;
  return `<span class="pdface" style="aspect-ratio:${s.w}/${s.h}"><img loading="lazy" draggable="false" alt="" src="${picture(p, width)}" style="${p.turn ? `transform:translate(-50%,-50%) rotate(${p.turn}deg);` : "transform:translate(-50%,-50%);"}width:${side ? s.h / s.w * 100 : 100}%">${marksHTML(p)}</span>`;
}

function draw() {
  const first = files[0], multi = files.length > 1, pdf0 = first.pdf && !multi, n = sel.size, cut = files.filter(f => f.total > f.pages.length);
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0" class="ellip">${multi ? "Combine into a PDF" : esc(first.name)}</h2><span class="muted small">${pages.length} page${pages.length === 1 ? "" : "s"}</span></div>
    ${files.some(f => f.signed) ? `<div class="note small">This PDF has a digital signature. Any change makes that signature invalid, so keep the original.</div>` : ""}
    ${cut.map(f => `<div class="note small">Only the first ${f.pages.length.toLocaleString()} of ${multi ? `${esc(f.name)}'s` : "its"} ${f.total.toLocaleString()} pages are shown here. The rest won't be in what you save${pdf0 ? ", so it can't replace the original" : ""}.</div>`).join("")}
    ${pdf0 && first.form ? `<div class="note small row wrap"><span class="grow">This is a form with ${first.form} box${first.form === 1 ? "" : "es"} to fill in.</span><a class="btn sm" href="#/form/${first.id}">${icon("pen")} Fill it in</a></div>` : ""}
    <div class="toolbar pdbar"><button class="sm" data-act="pdAdd">${icon("plus")} Add pages…</button><span class="pdsep"></span>
      <button class="sm" data-act="pdAll">${n === pages.length ? "Select none" : "Select all"}</button><button class="sm" data-act="pdTurn" ${n ? "" : "disabled"}>${icon("repeat")} Turn</button>
      <button class="sm" data-act="pdDrop" ${n && n < pages.length ? "" : "disabled"}>${icon("trash")} Remove</button><button class="sm" data-act="pdTake" ${n && n < pages.length ? "" : "disabled"} title="Save just these pages as a file of their own">${n === 1 ? "Save this page apart" : `Save these ${n || ""} apart`}</button>
      ${pdf0 && pages.length > 1 && !changed ? `<button class="sm" data-act="pdSplit">Split into files…</button>` : ""}
      <span class="right row"><button class="primary" data-act="pdSave" ${changed ? "" : "disabled"}>Save as a new file</button>${pdf0 && !cut.length ? `<button data-act="pdReplace" ${changed ? "" : "disabled"}>Replace the original</button>` : ""}</span></div>
    <p class="muted small">Tap a page to sign it, type on it or black something out. Drag pages to reorder them.</p>
    <div class="pdgrid">${pages.map((p, i) => `<div class="pdpage ${sel.has(p.key) ? "sel" : ""}" draggable="true" data-i="${i}"><a href="javascript:void 0" data-act="pdMark" data-i="${i}" aria-label="Page ${i + 1}: sign, type or black out">${faceHTML(p, 320)}</a>
      <div class="row small"><label class="row"><input type="checkbox" data-pick="${p.key}" ${sel.has(p.key) ? "checked" : ""} aria-label="Select page ${i + 1}"> ${i + 1}</label><span class="grow"></span>
        <button class="iconbtn" data-act="pdMove" data-i="${i}" data-d="-1" ${i ? "" : "disabled"} aria-label="Earlier">${icon("prev")}</button><button class="iconbtn" data-act="pdMove" data-i="${i}" data-d="1" ${i < pages.length - 1 ? "" : "disabled"} aria-label="Later">${icon("next")}</button></div></div>`).join("")}</div>`;
  $$<HTMLInputElement>("[data-pick]").forEach(c => { c.onchange = () => { const k = Number(c.dataset.pick); c.checked ? sel.add(k) : sel.delete(k); redraw(); }; });
  let from = -1;
  $$(".pdpage").forEach(el => {
    el.ondragstart = e => { from = Number(el.dataset.i); e.dataTransfer?.setData("text/plain", ""); el.classList.add("drag"); };
    el.ondragover = e => { if (from >= 0) { e.preventDefault(); el.classList.add("over"); } }; el.ondragleave = () => el.classList.remove("over");
    el.ondragend = () => { from = -1; el.classList.remove("drag"); };
    el.ondrop = e => { e.preventDefault(); const to = Number(el.dataset.i); if (from >= 0 && from !== to) { const [p] = pages.splice(from, 1); pages.splice(to, 0, p); changed = true; redraw(); } };
  });
}
const redraw = () => { const y = scrollY; draw(); scrollTo(0, y); };
const body = (list: Page[]) => list.map(p => ({ item: p.item, page: p.page, turn: p.turn, marks: p.marks.map(({ label: _l, ...m }) => m) }));
/** What each file these pages come from was when it was opened here. The NAS saves nothing when one has changed since: the page numbers would be other pages' */
const seen = (list: Page[]) => Object.fromEntries(files.filter(f => list.some(p => p.item === f.id)).map(f => [f.id, f.state]));
const picked = () => pages.filter(p => sel.has(p.key));

async function saved(req: Record<string, unknown>, say: string, after = "") {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = "Saving…"; document.body.appendChild(t);
  try { const r = await api<{ id: number; path: string }>("/api/pdf/save", { method: "POST", body: req }); toast(`${say} ${r.path}${after}`, 5000); return r; } finally { t.remove(); }
}

function askName(title: string, start: string): Promise<string | null> {
  return new Promise(res => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<form class="modal" style="max-width:440px"><h3 style="margin-top:0">${title}</h3><div class="field"><label>Name</label><input name="n" value="${esc(start)}" maxlength="180" required></div>
      <p class="small muted">Saved in <code>${esc(dirOf(files[0].path) || "/")}</code></p>${pages.some(p => p.marks.some(m => m.kind === "black")) ? `<p class="small">What you blacked out is really gone from the new file. The original still has it, so share only the new one.</p>` : ""}
      <div class="row" style="justify-content:flex-end"><button type="button" data-m="x">Cancel</button><button class="primary">Save</button></div></form>`;
    document.body.appendChild(bg);
    const f = $<HTMLFormElement>("form", bg); f.onsubmit = e => { e.preventDefault(); const v = String(new FormData(f).get("n") ?? "").trim(); bg.remove(); res(v || null); };
    bg.onclick = e => { if (e.target === bg || (e.target as HTMLElement).dataset.m) { bg.remove(); res(null); } };
    const i = $<HTMLInputElement>("input", bg); i.focus(); i.select();
  });
}

// ---------------------------------------------------------------- one page, up close
function markPage(i: number) {
  const p = pages[i]; let tool: "" | "black" = "", sty = 14;
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal pdedit"><div class="row wrap"><b class="grow">Page ${i + 1}</b><button class="sm" id="pmT">${icon("file")} Type</button><button class="sm" id="pmD">Today's date</button><button class="sm" id="pmS">${icon("pen")} Sign</button>
      <button class="sm" id="pmB">Black out</button><button class="sm" id="pmR">${icon("repeat")} Turn</button><button class="primary sm" id="pmOk">Done</button></div>
    <p class="small muted" id="pmH">Drag what you add to move it, or its corner to resize it. Tap × to take it off.</p>
    <div class="pdbig" id="pmP"></div></div>`;
  document.body.appendChild(bg);
  const box = $("#pmP", bg);
  const paint = () => {
    const z = shown(p);
    box.innerHTML = `<span class="pdface" style="aspect-ratio:${z.w}/${z.h};width:min(100%,calc((90vh - 150px) * ${z.w / z.h}))"><img draggable="false" alt="" src="${picture(p, 1400)}" style="transform:translate(-50%,-50%) rotate(${p.turn}deg);width:${p.turn % 180 ? z.h / z.w * 100 : 100}%">
      ${p.marks.map((m, k) => `<span class="pdmark live ${m.kind}" data-k="${k}" style="left:${m.x * 100}%;top:${m.y * 100}%;width:${m.w * 100}%;height:${m.h * 100}%">${m.image ? `<img src="${m.image}" alt="${esc(m.label ?? "")}" draggable="false">` : ""}<button data-x="${k}" aria-label="Take it off">×</button><i data-r="${k}"></i></span>`).join("")}</span>`;
    const face = $(".pdface", box);
    face.classList.toggle("draw", tool === "black");
    face.onpointerdown = e => {
      const t = e.target as HTMLElement; e.preventDefault();
      if (t.dataset.x) { p.marks.splice(Number(t.dataset.x), 1); paint(); return; }
      const r = face.getBoundingClientRect(), at = (v: PointerEvent) => [Math.max(0, Math.min(1, (v.clientX - r.left) / r.width)), Math.max(0, Math.min(1, (v.clientY - r.top) / r.height))];
      const [x0, y0] = at(e), size = t.dataset.r != null, k = size ? Number(t.dataset.r) : t.closest<HTMLElement>("[data-k]")?.dataset.k;
      let m: Mark | undefined = k != null ? p.marks[Number(k)] : undefined; const o = m ? { ...m } : null;
      if (!m) { if (tool !== "black") return; m = { kind: "black", x: x0, y: y0, w: 0, h: 0 }; p.marks.push(m); }
      const mk = m, el = o ? $(`[data-k="${k}"]`, face) : null;
      const move = (v: PointerEvent) => { const [x, y] = at(v);
        if (!o) { mk.x = Math.min(x0, x); mk.y = Math.min(y0, y); mk.w = Math.abs(x - x0); mk.h = Math.abs(y - y0); }
        else if (size) { mk.w = Math.max(.01, Math.min(1 - o.x, o.w + x - x0)); mk.h = o.image ? Math.min(1 - o.y, mk.w * o.h / o.w) : Math.max(.005, Math.min(1 - o.y, o.h + y - y0)); }
        else { mk.x = Math.max(0, Math.min(1 - o.w, o.x + x - x0)); mk.y = Math.max(0, Math.min(1 - o.h, o.y + y - y0)); }
        const q: HTMLElement = el ?? $maybe("#pmN", face) ?? (() => { const n = document.createElement("span"); n.id = "pmN"; n.className = "pdmark black"; face.appendChild(n); return n; })();
        Object.assign(q.style, { left: mk.x * 100 + "%", top: mk.y * 100 + "%", width: mk.w * 100 + "%", height: mk.h * 100 + "%" }); };
      const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); if (!o && (mk.w < .004 || mk.h < .002)) p.marks.pop(); paint(); };
      addEventListener("pointermove", move); addEventListener("pointerup", up);
    };
  };
  const stamp = (image: string, ratio: number, w: number, label: string) => { const z = shown(p); w = Math.min(.9, w); p.marks.push({ kind: "stamp", image, label, w, h: Math.min(.9, w * z.w / z.h / ratio), x: .5 - w / 2, y: .45 }); tool = ""; paint(); };
  const text = (t: string) => { const c = textPic(t, sty); stamp(c.url, c.w / c.h, c.w / shown(p).w, t); };
  $("#pmT", bg).onclick = async () => { const t = await askText(sty); if (t) { sty = t.size; text(t.text); } };
  $("#pmD", bg).onclick = () => text(new Date().toLocaleDateString());
  $("#pmS", bg).onclick = async () => { const g = await signature(); if (g) stamp(g.url, g.ratio, .28, "Signature"); };
  $("#pmB", bg).onclick = () => { tool = tool ? "" : "black"; $("#pmB", bg).classList.toggle("primary", !!tool); $("#pmH", bg).textContent = tool ? "Drag over what should go. When you save, this page becomes a picture, so what's underneath is really gone (and its text can't be searched)." : "Drag what you add to move it, or its corner to resize it. Tap × to take it off."; paint(); };
  $("#pmR", bg).onclick = () => { if (p.marks.length && !confirm("Turn the page? What you added to it is removed.")) return; p.marks = []; p.turn = (p.turn + 90) % 360; paint(); };
  const before = JSON.stringify([p.turn, p.marks]);
  $("#pmOk", bg).onclick = () => { bg.remove(); if (JSON.stringify([p.turn, p.marks]) !== before) changed = true; redraw(); };
  paint();
}

/** What to type on the page, with your own details a tap away */
function askText(size: number): Promise<{ text: string; size: number } | null> {
  return new Promise(res => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<form class="modal" style="max-width:460px"><h3 style="margin-top:0">Type on the page</h3><div class="field"><label for="atT">Text</label><input id="atT" maxlength="300" autocomplete="off" required></div>
      ${chipsHTML()}<div class="field" style="max-width:140px;margin-top:12px"><label for="atS">Size (points)</label><input id="atS" type="number" min="6" max="72" value="${size}"></div>
      <div class="row" style="justify-content:flex-end"><button type="button" data-m="x">Cancel</button><button class="primary">Add it</button></div></form>`;
    document.body.appendChild(bg);
    const t = $<HTMLInputElement>("#atT", bg), end = (v: { text: string; size: number } | null) => { bg.remove(); res(v); };
    bg.onclick = e => { const el = e.target as HTMLElement, c = el.closest<HTMLElement>("[data-chip]"); if (c) { t.value = `${t.value} ${c.dataset.chip}`.trim(); t.focus(); } else if (el === bg || el.dataset.m) end(null); };
    $<HTMLFormElement>("form", bg).onsubmit = e => { e.preventDefault(); if (t.value.trim()) end({ text: t.value.trim(), size: Math.max(6, Math.min(72, Number($<HTMLInputElement>("#atS", bg).value) || size)) }); };
    t.focus();
  });
}

/** Words as a picture with a clear background; its size is in points */
export function textPic(t: string, pt: number) {
  const k = 4, c = document.createElement("canvas"), g = need(c.getContext("2d"), "Drawing"), font = `${pt * k}px Helvetica, Arial, sans-serif`;
  g.font = font; const w = Math.ceil(g.measureText(t).width) + 4 * k, h = Math.ceil(pt * 1.3 * k);
  c.width = w; c.height = h; g.font = font; g.fillStyle = "#101010"; g.textBaseline = "middle"; g.fillText(t, 2 * k, h / 2);
  return { url: c.toDataURL("image/png"), w: w / k, h: h / k };
}

export function signature(): Promise<{ url: string; ratio: number } | null> {
  return new Promise(res => {
    const old = ls("sign") || "", bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:560px"><h3 style="margin-top:0">Your signature</h3><canvas id="sgc" width="1040" height="360" class="sgpad" aria-label="Draw your signature here"></canvas>
      <label class="row small" style="margin:8px 0"><input type="checkbox" id="sgk" ${old ? "checked" : ""}> Remember it in this browser (never sent anywhere except onto pages you sign)</label>
      <div class="row wrap" style="justify-content:flex-end">${old ? `<button id="sgo" style="margin-right:auto">Use my saved one</button>` : ""}<button id="sgr">Clear</button><button id="sgx">Cancel</button><button class="primary" id="sgy">Use it</button></div></div>`;
    document.body.appendChild(bg);
    const c = $<HTMLCanvasElement>("#sgc", bg), g = need(c.getContext("2d"), "Drawing"); g.lineWidth = 7; g.lineCap = g.lineJoin = "round"; g.strokeStyle = "#14213d";
    let ink = false;
    const at = (e: PointerEvent): [number, number] => { const r = c.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * c.width, (e.clientY - r.top) / r.height * c.height]; };
    c.onpointerdown = e => { e.preventDefault(); c.setPointerCapture(e.pointerId); ink = true; g.beginPath(); g.moveTo(...at(e)); c.onpointermove = v => { g.lineTo(...at(v)); g.stroke(); }; };
    c.onpointerup = () => { c.onpointermove = null; };
    const end = (v: { url: string; ratio: number } | null) => { bg.remove(); res(v); };
    $("#sgr", bg).onclick = () => { g.clearRect(0, 0, c.width, c.height); ink = false; }; $("#sgx", bg).onclick = () => end(null);
    // The saved one goes by the tick as well: with it taken off, it's used this once more and then forgotten
    const so = $maybe("#sgo", bg); if (so) so.onclick = () => { const keep = $<HTMLInputElement>("#sgk", bg).checked, im = new Image();
      im.onload = () => { if (!keep) ls("sign", ""); end({ url: old, ratio: im.width / im.height }); };
      // one that can't be shown any more would be a button that does nothing: forget it, and say what to do
      im.onerror = () => { ls("sign", ""); so.remove(); toast("The saved signature can't be read any more. Draw it again."); };
      im.src = old; };
    $("#sgy", bg).onclick = () => {
      if (!ink) { toast("Draw your signature first"); return; }
      const d = g.getImageData(0, 0, c.width, c.height).data; let x0 = c.width, y0 = c.height, x1 = 0, y1 = 0;       // trim the empty edges
      for (let y = 0; y < c.height; y += 2) for (let x = 0; x < c.width; x += 2) if (d[(y * c.width + x) * 4 + 3]) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
      x0 = Math.max(0, x0 - 8); y0 = Math.max(0, y0 - 8); const w = Math.min(c.width, x1 + 8) - x0, h = Math.min(c.height, y1 + 8) - y0, o = document.createElement("canvas"); o.width = w; o.height = h;
      need(o.getContext("2d"), "Drawing").drawImage(c, x0, y0, w, h, 0, 0, w, h); const url = o.toDataURL("image/png");
      ls("sign", $<HTMLInputElement>("#sgk", bg).checked ? url : ""); end({ url, ratio: w / h });
    };
  });
}

/** Pick another PDF or picture by name */
function pickFile(): Promise<number | null> {
  return new Promise(res => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:520px"><h3 style="margin-top:0">Add a PDF or a picture</h3><input id="pkq" type="search" placeholder="Type part of its name" autocomplete="off"><div class="list pflist" id="pkl"></div><div class="row" style="justify-content:flex-end;margin-top:10px"><button id="pkx">Cancel</button></div></div>`;
    document.body.appendChild(bg); const q = $<HTMLInputElement>("#pkq", bg); let n = 0;
    const find = async () => { const k = ++n, r = await api<SearchResult>(`/api/search?q=${encodeURIComponent(q.value.trim())}&kind=pdf,image&limit=20${q.value.trim() ? "&exact=1" : "&sort=newest"}`).catch(() => ({ results: [] as Item[] })); if (k !== n) return;
      $("#pkl", bg).innerHTML = r.results.map(x => `<a class="it" href="javascript:void 0" data-p="${x.id}">${icon(x.kind === "image" ? "photo" : "file")}<div class="grow"><div class="name">${esc(x.name)}</div><div class="path">${esc(dirOf(x.path))}</div></div></a>`).join("") || `<div class="muted small" style="padding:10px">Nothing by that name.</div>`; };
    let t: ReturnType<typeof setTimeout>; q.oninput = () => { clearTimeout(t); t = setTimeout(find, 250); }; q.focus(); find();
    bg.onclick = e => { const a = (e.target as HTMLElement).closest<HTMLElement>("[data-p]"); if (a) { bg.remove(); res(Number(a.dataset.p)); } else if (e.target === bg || (e.target as HTMLElement).id === "pkx") { bg.remove(); res(null); } };
  });
}

export const actions = {
  // Read anew also when its pages are here already: "Open it again", says the NAS when the file has changed and can't be saved
  pdOpen: el => { closePreview(); opened = ""; go("pdf", {}, el.dataset.id ?? ""); },
  pdSel: () => { const ids = [...S.sel]; go("pdf", {}, ids.join(",")); },
  pdAdd: () => guard(async () => { const id = await pickFile(); if (id && await addFile(id)) { changed = true; redraw(); } }),
  pdAll: () => { sel = sel.size === pages.length ? new Set() : new Set(pages.map(p => p.key)); redraw(); },
  pdTurn: () => { const l = picked(); if (l.some(p => p.marks.length) && !confirm("Turn these pages? What you added to them is removed.")) return; l.forEach(p => { p.turn = (p.turn + 90) % 360; p.marks = []; }); changed = true; redraw(); },
  pdDrop: () => { pages = pages.filter(p => !sel.has(p.key)); sel.clear(); changed = true; redraw(); },
  pdMove: el => { const i = Number(el.dataset.i), j = i + Number(el.dataset.d); [pages[i], pages[j]] = [pages[j], pages[i]]; changed = true; redraw(); },
  pdMark: el => markPage(Number(el.dataset.i)),
  pdTake: () => guard(async () => { const n = await askName("Save these pages", files[0].name.replace(/\.[^.]+$/, "") + " (pages)"); if (n) await saved({ pages: body(picked()), name: n, seen: seen(picked()) }, "Saved"); }),
  pdSave: () => guard(async () => { const here = onPage("pdf"), n = await askName("Save as a new file", files[0].name.replace(/\.[^.]+$/, "") + (files.length > 1 ? " (combined)" : " (edited)")); if (!n) return; await saved({ pages: body(pages), name: n, seen: seen(pages) }, "Saved"); if (here()) { changed = false; redraw(); } }),
  pdReplace: () => guard(async () => {
    const id = files[0].id, here = sameAddress(), black = pages.some(p => p.marks.some(m => m.kind === "black"));
    // Whoever may see the file may open its earlier versions too. So with something blacked out it's asked also where only deleting is
    if (!(black ? askAnyway(`Replace ${files[0].name}? The one before is kept under its Earlier versions. That earlier version still has what you blacked out.`)
      : confirm(`Replace ${files[0].name}? The one before is kept under its Earlier versions.`))) return;
    await saved({ pages: body(pages), replace: id, seen: seen(pages) }, "Replaced", black ? ". The one before, under its Earlier versions, still has what you blacked out." : ""); if (here()) { changed = false; await viewPdf({}, String(id)); } }),
  pdSplit: () => guard(async () => { const v = prompt("How many pages in each file?", "1"); if (!v) return;
    const r = await api<{ made: { path: string }[] }>("/api/pdf/split", { method: "POST", body: { item: files[0].id, every: Number(v) || 1 } }); toast(`Made ${r.made.length} files next to it`, 4000); }),
} satisfies Actions;
