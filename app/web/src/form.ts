// Filling in a PDF form (#/form/12): the form's own boxes (pdf_forms.py), on its pages or as a list.
// Answers stay in this tab until they're saved into the PDF.
import type { Actions, FormBox, FormField, Params, PdfForm } from "./types";
import type { PrefKey } from "./prefs";
import { $, $$, $maybe, api, dirOf, errText, esc, guard, icon, toast } from "./dom";
import { signature } from "./pdf";
import { optsButton, pref } from "./prefs";
import { openPreview } from "./preview";
import { onPage, sameAddress, view } from "./state";

interface Stamp { page: number; image: string; x: number; y: number; w: number; h: number }
interface Draft { form: PdfForm; values: Map<string, string>; stamps: Stamp[] }
const drafts = new Map<number, Draft>();
let D: Draft | null = null, list = false, last: string | null = null, placing: { url: string; ratio: number } | null = null, watch: ResizeObserver | null = null;

export async function viewForm(_: Params, rest?: string) {
  const id = Number(rest);
  if (!id) { view().innerHTML = `<div class="empty">Open a PDF form's details and press <b>Fill in form</b>.</div>`; return; }
  const here = onPage("form"), kept = drafts.get(id), form = kept?.form ?? await api<PdfForm>(`/api/pdf/${id}/form`);
  if (!here()) return;
  D = kept ?? { form, values: new Map(), stamps: [] }; drafts.set(id, D);
  list = matchMedia("(max-width:700px)").matches; last = null; placing = null;
  draw();
}

const val = (f: FormField) => D?.values.get(f.name) ?? f.value;
const open = () => (D?.form.fields ?? []).filter(f => !f.readonly && f.kind !== "sign");

// ---------------------------------------------------------------- your details
const ME: [k: PrefKey, label: string][] = [["me.name", "Name"], ["me.street", "Street"], ["me.city", "City"], ["me.state", "State"], ["me.zip", "ZIP"], ["me.phone", "Phone"], ["me.email", "Email"]];
const me = (k: PrefKey) => String(pref(k) ?? "").trim();
const cityLine = () => [me("me.city"), [me("me.state"), me("me.zip")].filter(Boolean).join(" ")].filter(Boolean).join(", ");
const today = () => new Date().toLocaleDateString();
/** Your saved details as chips to tap (each has data-chip with its text) */
export function chipsHTML() {
  const have = ME.filter(([k]) => me(k)).map(([k, l]) => [l, me(k)]);
  if (me("me.street") && cityLine()) have.push(["Full address", `${me("me.street")}, ${cityLine()}`]);
  have.push(["Today", today()]);
  return `<div class="chips fmchips">${have.map(([l, v]) => `<button type="button" class="chip" data-chip="${esc(v)}" title="${esc(v)}">${esc(l)}</button>`).join("")}</div>`;
}

const OTHERS = /\b(land ?lord|employer|company|business|bank|school|spouse|husband|wife|partner|co ?applicant|co ?signer|emergency|contact person|reference|witness|doctor|physician|dentist|parent|mother|father|guardian|child|dependent|pet|vet|property|previous|former|supervisor|manager|agent|insurance|insurer|beneficiary|attorney|seller|buyer|contractor|user|file|nick|maiden|middle)s?\b/;
/** What of yours goes in this box, judged by its name */
export function guess(f: FormField, hasCity: boolean): string {
  const t = `${f.label} ${f.name.split(".").pop() ?? ""}`.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[^A-Za-z0-9]+/g, " ").toLowerCase();
  if (OTHERS.test(t) || f.kind === "check" || f.kind === "radio") return "";
  const name = me("me.name").split(/\s+/).filter(Boolean);
  if (/\be ?mail\b/.test(t)) return me("me.email");
  if (/\b(phone|telephone|tel|mobile|cell)\b/.test(t)) return me("me.phone");
  if (/\bcity\b/.test(t) && /\b(state|zip)\b/.test(t)) return cityLine();
  if (/\b(zip|zipcode|postal|postcode)\b/.test(t)) return me("me.zip");
  if (/\b(city|town)\b/.test(t)) return me("me.city");
  if (/\bstate\b/.test(t)) return me("me.state");
  if (/\b(street|address|addr)\b/.test(t) && !/\b(2|line 2|ip|web)\b/.test(t)) return hasCity || !cityLine() || !me("me.street") ? me("me.street") : `${me("me.street")}, ${cityLine()}`;
  if (/\b(first|given)( name)?\b/.test(t) && /\bname\b/.test(t)) return name[0] ?? "";
  if (/\b(last|family|sur ?)( ?name)\b|\bsurname\b/.test(t)) return name.length > 1 ? name[name.length - 1] : "";
  if (/\b(name|print(ed)? name|applicant|tenant)\b/.test(t) && !/\b(date|sign|signature|initials|number|id|income|age|birth|since)\b/.test(t)) return me("me.name");
  return "";
}
/** The answer as the box takes it: one of its choices, or cut to the letters it has room for */
function fit(f: FormField, v: string): string | null {
  if (!v) return null;
  if (f.kind === "choice" && f.options.length) return f.options.find(o => o.some(x => x.toLowerCase() === v.toLowerCase()))?.[0] ?? (f.edit ? v : null);
  return f.max && v.length > f.max ? (/^[\d\s()+.-]+$/.test(v) && v.replace(/\D/g, "").length <= f.max ? v.replace(/\D/g, "") : null) : v;
}

// ---------------------------------------------------------------- the page
function draw() {
  if (!D) return;
  const d = D.form, n = open().length, sign = d.fields.filter(f => f.kind === "sign");
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0" class="ellip">${esc(d.name)}</h2><span class="muted small">${n} box${n === 1 ? "" : "es"}</span><span class="right">${optsButton("form")}</span></div>
    ${!d.fields.length ? `<div class="empty">This PDF has no boxes to fill in. <a href="#/pdf/${d.id}">Type on its pages</a> instead.</div>` : `
    <div class="toolbar pdbar fmbar"><div class="seg"><button data-act="fmView" data-v="" class="${list ? "" : "on"}">On the page</button><button data-act="fmView" data-v="1" class="${list ? "on" : ""}">As a list</button></div>
      <button class="sm" data-act="fmMine">${icon("users")} Use my details</button><button class="sm" data-act="fmSign">${icon("pen")} Sign</button>
      <span class="right row"><span class="small muted" id="fmN"></span><button class="primary" data-act="formSave">Save…</button></span></div>
    <div class="fmtray">${chipsHTML()}<span class="small muted">Tap a box, then one of these.</span></div>
    ${d.sums ? `<div class="note small">This form adds things up by itself in Adobe Reader. Here it doesn't, so check the totals and type them in.</div>` : ""}
    ${d.more ? `<div class="note small">This form has more boxes than can be shown here: only the first ${d.fields.length.toLocaleString()} are. Fill in the others in Adobe Reader.</div>` : ""}
    <div id="fmPlace" class="note small" hidden></div>
    <div id="fmB">${list ? listHTML() : pagesHTML()}</div>${list && (sign.length || D.stamps.length) ? `<p class="small muted">Signatures go on the page: switch to “On the page” to see them.</p>` : ""}`}`;
  wire();
}

const listHTML = () => `<div class="card fmlist">${open().map(f => `<div class="field" data-f="${esc(f.name)}"><label for="fl-${esc(f.name)}">${esc(f.label)}${f.required ? ` <span class="err">*</span>` : ""}</label>${controlHTML(f)}</div>`).join("")}</div>`;

function controlHTML(f: FormField) {
  const v = val(f), id = `id="fl-${esc(f.name)}"`, n = `data-n="${esc(f.name)}"`;
  if (f.kind === "check") return `<label class="row"><input type="checkbox" ${id} ${n} data-on="${esc(f.boxes[0].on)}" ${v ? "checked" : ""}> Yes</label>`;
  if (f.kind === "radio") return `<div class="row wrap">${f.boxes.map((b, i) => `<label class="row"><input type="radio" name="fl-${esc(f.name)}" ${n} data-on="${esc(b.on)}" ${v === b.on ? "checked" : ""}> ${esc(b.on.length > 1 ? b.on.replace(/_/g, " ") : `Choice ${i + 1}`)}</label>`).join("")}</div>`;
  if (f.kind === "choice" && !f.edit) return `<select ${id} ${n}><option value=""></option>${f.options.map(o => `<option value="${esc(o[0])}" ${v === o[0] ? "selected" : ""}>${esc(o[1])}</option>`).join("")}</select>`;
  if (f.multiline) return `<textarea ${id} ${n} rows="3" ${f.max ? `maxlength="${f.max}"` : ""}>${esc(v)}</textarea>`;
  return `<input ${id} ${n} value="${esc(v)}" ${f.max ? `maxlength="${f.max}"` : ""} autocomplete="off" ${f.kind === "choice" ? `list="dl-${esc(f.name)}"` : ""}>${f.kind === "choice" ? `<datalist id="dl-${esc(f.name)}">${f.options.map(o => `<option value="${esc(o[1])}">`).join("")}</datalist>` : ""}`;
}

function pagesHTML() {
  if (!D) return "";
  const d = D;
  return `<div class="fmpages">${d.form.pages.map(([w, h], p) => `<div class="pdface fmpage" data-p="${p}" data-w="${w}" style="aspect-ratio:${w}/${h}"><img loading="lazy" alt="Page ${p + 1}" src="/api/pdf/${d.form.id}/page/${p}?w=1400&state=${d.form.state}" style="width:100%;transform:translate(-50%,-50%)">
    ${d.form.fields.flatMap(f => f.boxes.filter(b => b.page === p).map(b => boxHTML(f, b, h))).join("")}
    ${d.stamps.map((s, i) => s.page === p ? `<span class="pdmark live stamp" data-s="${i}" style="${at(s.x, s.y, s.w, s.h)}"><img src="${s.image}" alt="Signature" draggable="false"><button data-sx="${i}" aria-label="Take it off">×</button><i data-sr="${i}"></i></span>` : "").join("")}</div>`).join("")}</div>`;
}
const at = (x: number, y: number, w: number, h: number) => `left:${x * 100}%;top:${y * 100}%;width:${w * 100}%;height:${h * 100}%`;

function boxHTML(f: FormField, b: FormBox, pageH: number) {
  const [x, y, w, h] = b.rect, pos = at(x, y, w, h), v = val(f), n = `data-n="${esc(f.name)}" aria-label="${esc(f.label)}" title="${esc(f.label)}${f.required ? " (needed)" : ""}"`;
  if (f.kind === "sign") return D?.stamps.some(s => s.page === b.page && Math.abs(s.x + s.w / 2 - x - w / 2) < w / 2 && Math.abs(s.y + s.h / 2 - y - h / 2) < h) ? "" : `<button class="fmsign" style="${pos}" data-act="fmSignAt" data-p="${b.page}" data-r="${b.rect.join(",")}">${icon("pen")} Sign here</button>`;
  if (f.readonly) return "";                              // it's in the page's picture already
  const cls = `fmin ${f.required ? "need" : ""}`;
  if (f.kind === "check" || f.kind === "radio") return `<input type="${f.kind === "check" ? "checkbox" : "radio"}" class="${cls} tick" style="${pos}" ${n} name="pg-${esc(f.name)}" data-on="${esc(b.on)}" ${v === b.on ? "checked" : ""}>`;
  // letters as big as they'll be printed: 3/4 of a line, 12 points at most
  const pt = f.multiline ? Math.min(11, h * pageH * .75) : Math.min(12, h * pageH * .68), st = `style="${pos};--pt:${pt.toFixed(2)}"`;
  if (f.kind === "choice" && !f.edit) return `<select class="${cls}" ${st} ${n}><option value=""></option>${f.options.map(o => `<option value="${esc(o[0])}" ${v === o[0] ? "selected" : ""}>${esc(o[1])}</option>`).join("")}</select>`;
  if (f.multiline) return `<textarea class="${cls}" ${st} ${n} ${f.max ? `maxlength="${f.max}"` : ""}>${esc(v)}</textarea>`;
  return `<input class="${cls}" ${st} ${n} value="${esc(v)}" ${f.max ? `maxlength="${f.max}"` : ""} autocomplete="off">`;
}

function count() {
  const el = $maybe("#fmN"); if (!el) return;
  const need = open().filter(f => f.required && !val(f)).length;
  el.textContent = need ? `${need} needed box${need === 1 ? " is" : "es are"} empty` : D?.values.size || D?.stamps.length ? "Not saved yet" : "";
}

function wire() {
  watch?.disconnect(); count();
  const b = $maybe("#fmB"); if (!b || !D) return;
  watch = new ResizeObserver(es => es.forEach(e => { const p = e.target as HTMLElement; p.style.setProperty("--k", String(p.clientWidth / Number(p.dataset.w))); }));
  $$(".fmpage", b).forEach(p => watch?.observe(p));
  b.oninput = b.onchange = e => {
    const t = e.target as HTMLInputElement, n = t.dataset.n; if (!n || !D) return;
    D.values.set(n, t.dataset.on !== undefined ? (t.checked ? t.dataset.on : "") : t.value);
    if (t.dataset.on !== undefined || t.tagName === "SELECT") same(n, t);
    count();
  };
  b.addEventListener("focusin", e => { const n = (e.target as HTMLElement).dataset.n; if (n) last = n; });
  b.addEventListener("focusout", e => { const t = e.target as HTMLInputElement; if (t.dataset.n) same(t.dataset.n, t); });
  // details: tap a chip to put it in the box you were in (mousedown would take the focus away)
  const tray = $(".fmtray"); tray.onpointerdown = e => { if ((e.target as HTMLElement).closest("[data-chip]")) e.preventDefault(); };
  tray.onclick = e => { const c = (e.target as HTMLElement).closest<HTMLElement>("[data-chip]"); if (!c) return;
    const f = open().find(x => x.name === last && ["text", "choice"].includes(x.kind)); if (!f) { toast("Tap the box it should go in first"); return; }
    const v = fit(f, c.dataset.chip ?? ""); if (v === null) { toast("That doesn't fit in this box"); return; } put(f.name, v); };
  $$(".fmpage", b).forEach(pg => { pg.onpointerdown = e => press(e, pg); });
}

/** Show an answer in every box it has (a form can ask the same thing twice) */
function same(n: string, but?: HTMLElement) {
  const f = D?.form.fields.find(x => x.name === n); if (!f) return; const v = val(f);
  $$<HTMLInputElement>("#fmB [data-n]").forEach(el => { if (el === but || el.dataset.n !== n) return; if (el.dataset.on !== undefined) el.checked = !!v && el.dataset.on === v; else el.value = v; });
}
function put(n: string, v: string) { D?.values.set(n, v); same(n); count(); }

// ---------------------------------------------------------------- signing
function press(e: PointerEvent, pg: HTMLElement) {
  const d = D; if (!d) return;
  const t = e.target as HTMLElement, r = pg.getBoundingClientRect(), pos = (v: PointerEvent) => [(v.clientX - r.left) / r.width, (v.clientY - r.top) / r.height], [x0, y0] = pos(e), page = Number(pg.dataset.p);
  if (placing) {
    e.preventDefault(); const w = .28, h = w * r.width / r.height / placing.ratio;
    d.stamps.push({ page, image: placing.url, w, h, x: Math.max(0, Math.min(1 - w, x0 - w / 2)), y: Math.max(0, Math.min(1 - h, y0 - h * .7)) }); placing = null; again(); return;
  }
  if (t.dataset.sx) { e.preventDefault(); d.stamps.splice(Number(t.dataset.sx), 1); again(); return; }
  const el = t.closest<HTMLElement>("[data-s]"); if (!el) return;
  e.preventDefault(); const s = d.stamps[Number(el.dataset.s)], o = { ...s }, size = t.dataset.sr !== undefined;
  const move = (v: PointerEvent) => { const [x, y] = pos(v);
    if (size) { s.w = Math.max(.03, Math.min(1 - o.x, o.w + x - x0)); s.h = s.w * o.h / o.w; } else { s.x = Math.max(0, Math.min(1 - o.w, o.x + x - x0)); s.y = Math.max(0, Math.min(1 - o.h, o.y + y - y0)); }
    el.style.cssText = at(s.x, s.y, s.w, s.h); };
  const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); };
  addEventListener("pointermove", move); addEventListener("pointerup", up);
}
const again = () => { const y = scrollY; draw(); scrollTo(0, y); };

// ---------------------------------------------------------------- saving
function askSave(): Promise<{ name: string; replace: boolean; lock: boolean } | null> {
  return new Promise(res => {
    const d = D!.form, need = open().filter(f => f.required && !val(f)), signed = D!.stamps.length > 0, bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<form class="modal" style="max-width:480px"><h3 style="margin-top:0">Save the form</h3>
      ${need.length ? `<p class="small err">Still empty, and the form asks for ${need.length === 1 ? "it" : "them"}: ${need.slice(0, 5).map(f => esc(f.label)).join(", ")}${need.length > 5 ? ` and ${need.length - 5} more` : ""}.</p>` : ""}
      <label class="row"><input type="radio" name="how" value="new" checked> Save a filled-in copy, and keep the empty form</label>
      <div class="field" style="margin:8px 0 8px 26px"><label for="fsN">Name</label><input id="fsN" name="name" maxlength="180" value="${esc(d.name.replace(/\.pdf$/i, ""))} (filled in)"><div class="small muted" style="margin-top:4px">In <code>${esc(dirOf(d.path) || "/")}</code></div></div>
      <label class="row"><input type="radio" name="how" value="replace"> Fill in this PDF itself (the empty one stays under Earlier versions)</label>
      ${d.more ? `<p class="small muted" style="margin-top:14px">The answers can't be locked here: this form has more boxes than are shown, and locking would close those too.</p>`
        : `<label class="row" style="margin-top:14px"><input type="checkbox" name="lock" ${signed ? "checked" : ""}> Lock the answers, so nobody can change them in the form</label>`}
      <div class="row" style="justify-content:flex-end;margin-top:16px"><button type="button" data-m="x">Cancel</button><button class="primary">Save</button></div></form>`;
    document.body.appendChild(bg);
    bg.onclick = e => { if (e.target === bg || (e.target as HTMLElement).dataset.m) { bg.remove(); res(null); } };
    const f = $<HTMLFormElement>("form", bg); f.onsubmit = e => { e.preventDefault(); const x = new FormData(f); bg.remove(); res({ name: String(x.get("name") ?? "").trim(), replace: x.get("how") === "replace", lock: x.get("lock") === "on" }); };
  });
}

export const actions = {
  fmView: el => { list = !!el.dataset.v; draw(); },
  fmMine: () => {
    if (!ME.some(([k]) => me(k))) { toast("Fill in your details first, in the box that just opened. They're kept for next time.", 6000); setTimeout(() => $maybe(".optbtn")?.click(), 0); return; }
    const fs = open(), city = fs.some(f => /\bcity\b|\btown\b/i.test(f.label + " " + f.name)); let n = 0;
    for (const f of fs) { if (val(f)) continue; const v = fit(f, guess(f, city)); if (v) { put(f.name, v); n++; } }
    toast(n ? `Filled in ${n} box${n === 1 ? "" : "es"}. Check they're right.` : "None of the empty boxes match your details. Tap a box, then one of your details above.", 5000);
  },
  fmSign: () => guard(async () => {
    const g = await signature(); if (!g) return;
    if (list) { list = false; draw(); }
    placing = g; const p = $("#fmPlace"); p.hidden = false; p.textContent = "Tap the page where your signature should go. You can move it afterwards."; }),
  fmSignAt: el => guard(async () => {
    const g = await signature(); if (!g || !D) return;
    const [x, y, w, h] = (el.dataset.r ?? "").split(",").map(Number), page = Number(el.dataset.p), [pw, ph] = D.form.pages[page];
    const ww = Math.min(w, h * 1.4 * ph / pw * g.ratio), hh = ww * pw / ph / g.ratio;
    D.stamps.push({ page, image: g.url, x: x + (w - ww) / 2, y: y + (h - hh) / 2, w: ww, h: hh }); again(); }),
  formSave: () => guard(async () => {
    const d = D, here = sameAddress(); if (!d) return;
    if (!d.values.size && !d.stamps.length) { toast("Nothing filled in yet"); return; }
    const o = await askSave(); if (!o) return;
    let r: { id: number; path: string };
    try { r = await api<{ id: number; path: string }>("/api/pdf/fill", { method: "POST", body: { item: d.form.id, state: d.form.state, values: Object.fromEntries(d.values), marks: d.stamps.map(s => ({ kind: "stamp", ...s })), lock: o.lock, ...(o.replace ? { replace: true } : { name: o.name }) } }); }
    catch (e) {
      // Refused because the PDF is no longer the one these boxes were read from (pdf_tools.Changed, by its words)? A draft is kept for
      // as long as the tab is open, so without this it could never be saved. Read the form as it is now and keep what was filled in, to
      // check and save again. Any other failure is told as it is: when only the NAS's answer got lost, the PDF has been saved.
      const now = errText(e).includes("has changed on the NAS") ? await api<PdfForm>(`/api/pdf/${d.form.id}/form`).catch(() => null) : null;
      if (!now) throw e;
      d.form = now; d.stamps = d.stamps.filter(s => s.page < now.pages.length); if (D === d && here()) draw();
      toast(`${now.name} changed on the NAS since you opened it, so nothing was saved. This is the form as it is now, with what you filled in: check it, then save again.`, 9000); return;
    }
    drafts.delete(d.form.id); toast(`Saved ${r.path}`, 5000);
    if (!here()) return;                                         // another page, or another form, was opened while it was being saved
    if (o.replace) await viewForm({}, String(r.id)); else { D = { ...d, values: new Map(), stamps: [] }; drafts.set(d.form.id, D); draw(); }
    if (here()) openPreview(r.id); }),
} satisfies Actions;
