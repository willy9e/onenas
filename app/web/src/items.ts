import type { Actions, Item } from "./types";
import { $, UI, api, dirOf, esc, fmtBytes, fmtDate, guard, icon, snip, tgtEl, toast, typeName } from "./dom";
import { rerenderItems } from "./events";
import { pref } from "./prefs";
import { can, render } from "./router";
import { S } from "./state";

export function extBadge(it: ThumbOf) { return `<span class="badge-ext">${esc((it.ext || "").replace(".", "") || it.kind || "file").slice(0, 5)}</span>`; }

/** A file's thumbnail, or a badge with its extension when it has none */
export type ThumbOf = Pick<Item, "id" | "kind" | "ext"> & { sensitive?: boolean | null };
export function thumbHTML(it: ThumbOf) {
  // A sensitive picture is blurred until tapped, for an account that blurs them. One that hides them gets the badge: the
  // NAS sends it no picture, but the browser may have kept one from before that was chosen.
  const sens = it.sensitive ? S.cfg.ui?.["photos.sensitive"] : "";
  const tryThumb = sens !== "hide" && (it.kind === "image" || it.kind === "pdf" || (S.cfg.thumb_exts || []).includes((it.ext || "").toLowerCase()));
  const img = tryThumb ? `<img loading="lazy" decoding="async" src="/api/thumb/${it.id}" alt="" data-fallback="${esc((it.ext || "").replace(".", "") || it.kind)}">` : extBadge(it);
  return sens === "blur" ? `<span class="sens">${img}</span>` : img;
}

document.addEventListener("error", e => {
  const img = e.target;
  if (!(img instanceof HTMLElement)) return;
  if (img.tagName === "IMG" && img.dataset.fallback !== undefined && !img.dataset.failed) {
    img.dataset.failed = "1"; img.outerHTML = `<span class="badge-ext">${esc((img.dataset.fallback ?? "").slice(0, 5))}</span>`;
  }
}, true);

export const money = (a: number | string | null | undefined) => {
  if (a == null || a === "") return "";
  try { return Number(a).toLocaleString(undefined, { style: "currency", currency: UI.currency || "USD" }); }
  catch { return (Number(a) < 0 ? "-$" : "$") + Math.abs(Number(a)).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
};

export function dueChip(exp: string | null | undefined) {
  if (!exp) return "";
  const d = Math.round((new Date(exp + "T00:00:00").getTime() - new Date(new Date().toDateString()).getTime()) / 864e5);
  const cls = d < 0 ? "chip due over" : d <= 30 ? "chip due soon" : "chip due";
  const label = d < 0 ? `ended ${fmtDate(exp + "T00:00:00")}` : d === 0 ? "due today" : d <= 60 ? `due in ${d}d` : `ends ${fmtDate(exp + "T00:00:00")}`;
  return `<span class="${cls}">${esc(label)}</span>`;
}

export function chipsHTML(it: Item) {
  const dt = (it.doc_type ? `<span class="chip kind">${esc(typeName(it.doc_type))}</span>` : "") + (it.amount != null ? `<span class="chip kind">${money(it.amount)}</span>` : "") + dueChip(it.expires);
  const c = dt + (it.category ? `<span class="chip cat">${esc(it.category)}</span>` : "");
  const t = (it.tags || []).slice(0, 6).map((x: string) => `<span class="chip">${esc(x)}</span>`).join("");
  const l = it.locked ? `<span class="chip lock" title="Edited by you; the AI won't change it">${icon("lock")}edited</span>` : "";
  return c || t || l ? `<div class="chips">${c}${t}${l}</div>` : "";
}

export function where(it: Item) { return esc(dirOf(it.path) || "/"); }

// A NAS photo with a same-named short video next to it (iPhone export) plays like a Live Photo, and a video plays a preview
// under the mouse: where the options for photos and videos say so, as on the Photos page (nasTile, photoTile in photos.ts).
// As they come, a video doesn't
export const tnHTML = (it: Item) => it.live_id && pref("photos.live")
  ? `<div class="tn islive" data-live-src="/api/file/${it.live_id}">${thumbHTML(it)}<span class="livebadge">LIVE</span></div>`
  : it.kind === "video" && pref("photos.autoplay") ? `<div class="tn hoverplay" data-live-src="/api/file/${it.id}">${thumbHTML(it)}</div>`
  : `<div class="tn">${thumbHTML(it)}</div>`;

export function itemHTML(it: Item) {
  S.byId.set(it.id, it);
  const ck = S.selecting ? `<input type="checkbox" class="ck" data-act="pick" data-id="${it.id}" ${S.sel.has(it.id) ? "checked" : ""}>` : "";
  if (S.layout === "grid")
    return `<div class="it ${S.sel.has(it.id) ? "sel" : ""}" data-act="open" data-id="${it.id}">${ck}${tnHTML(it)}<div class="cap" title="${esc(it.name)}">${esc(it.title || it.name)}</div></div>`;
  return `<div class="it ${S.sel.has(it.id) ? "sel" : ""}" data-act="open" data-id="${it.id}">${ck}
    ${tnHTML(it)}
    <div class="grow"><div class="name">${esc(it.title || it.name)}</div>
      <div class="path">${it.title ? esc(it.name) + " · " : ""}${it.correspondent ? esc(it.correspondent) + " · " : ""}${where(it)} · ${fmtBytes(it.size)} · ${fmtDate(it.doc_date ? it.doc_date + "T00:00:00" : it.mtime)}</div>
      ${it.summary ? `<div class="sum">${esc(it.summary)}</div>` : ""}
      ${it.snippet ? `<div class="snip">…${snip(it.snippet)}…</div>` : ""}
      ${chipsHTML(it)}</div></div>`;
}

// Long lists are drawn a screenful at a time: the first CHUNK now, the next when the reader
// scrolls near the end (a marker at the bottom is watched). A folder of 3,000 files opens as fast
// as one of 150. Selecting "All on page" still works from S.results, not from what's drawn.
const CHUNK = 150;
const LATER = new Map<string, Item[]>();
let laterN = 0;
const growMore = new IntersectionObserver(entries => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    const mark = e.target as HTMLElement, key = mark.dataset.k ?? "", rest = LATER.get(key);
    growMore.unobserve(mark);
    if (!rest) { mark.remove(); continue; }
    const now = rest.splice(0, CHUNK);
    mark.insertAdjacentHTML("beforebegin", now.map(itemHTML).join(""));
    if (rest.length) growMore.observe(mark); else { LATER.delete(key); mark.remove(); }
  }
}, { rootMargin: "1200px 0px" });
new MutationObserver(() => document.querySelectorAll<HTMLElement>(".growmark:not([data-w])").forEach(m => { m.dataset.w = "1"; growMore.observe(m); }))
  .observe(document.documentElement, { childList: true, subtree: true });

export function itemsHTML(items: Item[]) {
  if (items.length <= CHUNK * 1.5) return `<div class="${S.layout}">${items.map(itemHTML).join("")}</div>`;
  if (LATER.size > 20) LATER.clear();                   // lists already replaced
  const key = String(++laterN);
  LATER.set(key, items.slice(CHUNK));
  return `<div class="${S.layout}">${items.slice(0, CHUNK).map(itemHTML).join("")}<div class="growmark" data-k="${key}" aria-hidden="true"></div></div>`;
}

export function layoutButtons() {
  return `<button class="sm ${S.layout === "list" ? "primary" : ""}" data-act="layout" data-v="list" aria-label="List">${icon("list")}</button>
          <button class="sm ${S.layout === "grid" ? "primary" : ""}" data-act="layout" data-v="grid" aria-label="Grid">${icon("grid")}</button>
          <button class="sm ${S.selecting ? "primary" : ""}" data-act="selecting">Select</button>`;
}

/** Everything selected is a PDF or a picture */
const canCombine = () => { const k = S.results.filter(r => S.sel.has(r.id)); return k.length === S.sel.size && k.every(r => r.kind === "pdf" || r.kind === "image"); };

export function updateBulk() {
  let bar = $(".bulkbar");
  if (!S.sel.size) { bar?.remove(); return; }
  if (!bar) { bar = document.createElement("div"); bar.className = "bulkbar"; document.body.appendChild(bar); }
  // what may be done to the ones selected, as far as they're on this page (the NAS asks again for each)
  const paths = S.results.filter(r => S.sel.has(r.id)).map(r => r.path), edit = can("organize", ...paths);
  bar.innerHTML = `<strong>${S.sel.size} selected</strong>${edit ? `<button class="sm" data-act="bulkAddTag">Add tag</button><button class="sm" data-act="bulkRmTag">Remove tag</button><button class="sm" data-act="bulkCat">Set category</button><button class="sm" data-act="bulkRename">Rename…</button>` : ""}<button class="sm" data-act="albumAddSel">Add to album</button><button class="sm" data-act="keepOfflineSel">Keep offline</button>${canCombine() && can("add", ...paths) ? `<button class="sm" data-act="pdSel">${S.sel.size > 1 ? "Combine into a PDF" : "Edit pages"}</button>` : ""}${edit ? `<button class="sm" data-act="fsMoveSel">Move to…</button>` : ""}${can("delete", ...paths) ? `<button class="sm" data-act="fsTrashSel">Delete</button>` : ""}<button class="sm" data-act="selAll">All on page</button><button class="sm" data-act="selClear">Clear</button>`;
}

export async function bulkEdit(body: { add_tags?: string[]; remove_tags?: string[]; category?: string }) {
  await guard(async () => {
    await api("/api/items/bulk", { method: "POST", body: { ids: [...S.sel], ...body } });
    toast(`Updated ${S.sel.size} files`); S.sel.clear(); updateBulk(); render();
  });
}

export function chooseCategory() {
  return new Promise<{ v: string } | null>(res => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal"><h2>Set category</h2><select id="bcat" style="width:100%"><option value="">(none)</option>${S.cfg.categories.map(c => `<option>${esc(c)}</option>`).join("")}</select><div class="actions" style="justify-content:flex-end"><button data-m="cancel">Cancel</button><button class="primary" data-m="ok">Apply</button></div></div>`;
    bg.onclick = e => { const m = tgtEl(e).dataset.m; if (e.target === bg || m === "cancel") { bg.remove(); res(null); } if (m === "ok") { const v = $<HTMLInputElement>("#bcat").value; bg.remove(); res({ v }); } };
    document.body.appendChild(bg);
  });
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  pick: (el, e) => { e.stopPropagation(); const id = Number(el.dataset.id); el.checked ? S.sel.add(id) : S.sel.delete(id); el.closest(".it")?.classList.toggle("sel", el.checked); updateBulk(); },
  selecting: () => { S.selecting = !S.selecting; if (!S.selecting) { S.sel.clear(); updateBulk(); } rerenderItems(); },
  selAll: () => { S.results.forEach(r => S.sel.add(r.id)); S.selecting = true; rerenderItems(); updateBulk(); },
  selClear: () => { S.sel.clear(); updateBulk(); rerenderItems(); },
  bulkAddTag: () => { const t = prompt("Tag to add to the selected files:"); if (t && t.trim()) bulkEdit({ add_tags: [t.trim()] }); },
  bulkRmTag: () => { const t = prompt("Tag to remove from the selected files:"); if (t && t.trim()) bulkEdit({ remove_tags: [t.trim()] }); },
  bulkCat: async () => { const r = await chooseCategory(); if (r) bulkEdit({ category: r.v }); },
} satisfies Actions;
