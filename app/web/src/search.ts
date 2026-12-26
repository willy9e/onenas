import type { Actions, FacetRow, Facets, Params, PersonPage, PhotoSearch, PictureHits, SearchResult, Suggestions } from "./types";
import { $, $maybe, KIND_LABEL, SORT_LABEL, api, errText, esc, guard, icon, ls, qs, typeName } from "./dom";
import { pref } from "./prefs";
import { itemsHTML, layoutButtons, thumbHTML } from "./items";
import { nasTile, photoTile } from "./photos";
import { canManage } from "./browse";
import { go, setParams } from "./router";
import { S, onPage, view } from "./state";

export const FILTER_KEYS = ["person", "kind", "doc_type", "correspondent", "category", "tag", "folder", "ext", "date_from", "date_to", "size_min", "size_max"];
/** A size as it goes to the NAS, which reads megabytes with a point: a phone's number keys have a comma where its language
 *  writes one, so "0,5" is a half. Not where the comma could as well part the thousands ("1,024") or stands beside a point
 *  ("1.024,5"): what's meant there is a guess, so it goes as it was typed and the NAS says that it can't read it */
export const megabytes = (typed: string) => /^[+-]?\d*,\d+$/.test(typed) && !/^[+-]?[1-9]\d{0,2},\d{3}$/.test(typed) ? typed.replace(",", ".") : typed;

export const CSV_KEYS = ["person", "kind", "category", "tag", "doc_type", "correspondent"];
/** The values of one of those, which go with commas between them. A sender or tag can have a comma of its own
 *  ("Acme, Inc."): one with a space after it, or nothing, is part of the name, and only a bare comma parts two, as the NAS reads them */
const csvValues = (v: string | undefined) => (v || "").split(/,(?![ ,]|$)/).filter(x => /[^\s,]/.test(x));

/** The search's own parameters plus this account's defaults (Search's options) */
function withDefaults(p: Params): Params {
  const out: Params = { ...p };
  if (!out.sort) { const d = pref("search.sort"); if (d !== "relevance" || p.q) out.sort = d === "relevance" ? "" : d; }
  if (pref("search.mode") === "exact" && p.q && !p.mode) { out.mode = "keyword"; out.exact = "1"; }
  // an ending says the kind as well: whoever asks for .dmg files wants to see them, archives left out or not
  if (!p.kind && !p.ext && pref("search.exclude_kinds").length) out.not_kind = pref("search.exclude_kinds").join(",");
  if (!p.category && pref("search.exclude_categories").length) out.not_category = pref("search.exclude_categories").join(",");
  for (const k of Object.keys(out)) if (out[k] === "") delete out[k];
  return out;
}

/** The sort and the mode a search gets when its address names none: this account's Search options, else the
 *  usual ones. A choice on the results page is written into the address only when it differs from these, so it
 *  holds against the account's option, and an address (or a saved search) says nothing it doesn't need to. */
export const usualSort = (p: Params) => withDefaults({ ...p, sort: "" }).sort || (p.q ? "relevance" : "newest");
export const usualMode = (p: Params) => withDefaults({ ...p, mode: "" }).mode || "hybrid";

export async function viewSearch(params: Params) {
  S.params = params; S.results = []; S.offset = 0;
  S.layout = pref("search.layout");
  if (params.q) rememberSearch(params.q);
  $<HTMLInputElement>("#q").value = params.q || "";
  view().innerHTML = `<div class="split">
    <div class="facets" id="facets"><div class="muted small">Loading filters…</div></div>
    <div class="grow">
      <div class="toolbar"><strong id="total" class="muted"></strong>
        ${params.q ? `<select data-act="mode" aria-label="Search mode">
          ${[["hybrid", "Smart + keyword"], ["keyword", "Keyword"], ["semantic", "Smart only"]].map(([v, l]) => `<option value="${v}" ${(params.mode || usualMode(params)) === v ? "selected" : ""}>${l}</option>`).join("")}</select>` : ""}
        <select data-act="sort" aria-label="Sort">${Object.entries(SORT_LABEL).filter(([k]) => params.q || k !== "relevance").map(([k, l]) => `<option value="${k}" ${(params.sort || usualSort(params)) === k ? "selected" : ""}>${l}</option>`).join("")}</select>
        <span class="right row">${layoutButtons()}${canManage() ? `<button class="sm" data-act="saveSearch">${icon("star")}<span class="hide-sm">Save</span></button>` : ""}<button class="sm" data-act="saveSmart" title="Save as a smart album: an album that keeps itself up to date">${icon("album")}<span class="hide-sm">Smart album</span></button></span>
      </div>
      <div class="chips active-filters" id="activef" style="margin-bottom:10px"></div>
      <div id="note"></div><div id="photostrip"></div><div id="picstrip"></div>
      ${!params.q ? recentHTML() : ""}
      <div id="results" class="${pref("search.snippets") ? "" : "nosnip"}"><div class="empty">Searching…</div></div>
      <div class="more" id="more"></div>
    </div></div>`;
  renderActiveFilters();
  if (params.person) nameThem(csvValues(params.person));
  loadFacets();
  if (params.q && S.cfg.immich) loadPhotoStrip(params.q);
  if (params.q && S.cfg.pictures && !params.kind) loadPictureStrip(params.q);
  // Refused (a size or a date the NAS can't read): it says why where the results would be, until it's put right
  const box = $("#results");
  await loadResults(true).catch((e: unknown) => { box.innerHTML = `<div class="empty">${esc(errText(e))}</div>`; });
}

// ---------------------------------------------------------------- recent searches (this browser)
const RECENT = "recentSearches";
export function recentSearches(): string[] { if (!pref("search.history")) return []; try { return JSON.parse(ls(RECENT) || "[]") as string[]; } catch { return []; } }
function rememberSearch(q: string) {
  if (!pref("search.history")) return;
  ls(RECENT, JSON.stringify([q, ...recentSearches().filter(x => x.toLowerCase() !== q.toLowerCase())].slice(0, 10)));
}
const recentHTML = () => { const r = recentSearches(); return r.length ? `<div class="chips recent" style="margin-bottom:10px"><span class="small muted">Recent:</span>${r.map(q => `<a class="chip" href="#/search?q=${encodeURIComponent(q)}">${esc(q)}</a>`).join("")}<button class="sm ghost" data-act="clearRecent">Clear</button></div>` : ""; };

// ---------------------------------------------------------------- suggestions while typing
let sugT: ReturnType<typeof setTimeout> | undefined, sugSeq = 0, sugIdx = -1;
/** It can have the focus itself (not by Tab): Safari takes the focus out of the box when a link in the list is pressed, and Home's
 *  search box on a phone is a round button without it. The list went from under the finger, and the press came to nothing */
function sugBox() { let b = document.getElementById("sugbox"); if (!b) { b = document.createElement("div"); b.id = "sugbox"; b.className = "sugbox"; b.tabIndex = -1; b.setAttribute("role", "listbox"); $("#qform").appendChild(b); } return b; }
export function closeSuggest() { document.getElementById("sugbox")?.remove(); sugIdx = -1; }
async function suggest(q: string) {
  const seq = ++sugSeq;
  if (q.length < 2) {
    const r = recentSearches();
    if (!r.length || q) { closeSuggest(); return; }
    sugBox().innerHTML = `<div class="sughead">Recent searches</div>${r.slice(0, 6).map(x => `<a class="sug" href="#/search?q=${encodeURIComponent(x)}">${icon("history")}<span>${esc(x)}</span></a>`).join("")}`;
    return;
  }
  const d = await api<Suggestions>(`/api/suggest?q=${encodeURIComponent(q)}&limit=${pref("search.suggest_count")}`).catch(() => null);
  if (!d || seq !== sugSeq || $<HTMLInputElement>("#q").value.trim() !== q) return;
  const files = d.files.map(f => { S.byId.set(f.id, f); return `<a class="sug" href="javascript:void 0" data-act="open" data-id="${f.id}"><span class="sugtn">${thumbHTML(f)}</span><span class="grow"><b>${esc(f.title || f.name)}</b><span class="small muted ellip">${esc(f.path)}</span></span></a>`; }).join("");
  const more = [
    ...d.folders.map(f => `<a class="sug" href="#/browse/${f.path.split("/").map(encodeURIComponent).join("/")}">${icon("folder")}<span class="grow">${esc(f.path)}</span><span class="small muted">${f.n}</span></a>`),
    ...d.categories.map(c => `<a class="sug" href="#/search?category=${encodeURIComponent(c)}">${icon("rules")}<span class="grow">Category: ${esc(c)}</span></a>`),
    ...d.senders.map(c => `<a class="sug" href="#/search?correspondent=${encodeURIComponent(c)}">${icon("users")}<span class="grow">From ${esc(c)}</span></a>`),
    ...(d.people ?? []).map(p => `<a class="sug" href="#/people/${p.id}">${icon("users")}<span class="grow">${esc(p.name)}'s photos</span></a>`)].join("");
  if (!files && !more) { sugBox().innerHTML = `<div class="sughead">Nothing matches yet. Press Enter to search everything.</div>`; return; }
  sugBox().innerHTML = `${files ? `<div class="sughead">Files</div>${files}` : ""}${more ? `<div class="sughead">Folders and more</div>${more}` : ""}
    <a class="sug all" href="#/search?q=${encodeURIComponent(q)}">${icon("search")}<span>All results for “${esc(q)}”</span><kbd>Enter</kbd></a>`;
  sugIdx = -1;
}
const qEl = () => $<HTMLInputElement>("#q");
qEl().addEventListener("input", () => {
  if (!pref("search.suggest")) return;
  clearTimeout(sugT); const q = qEl().value.trim();
  sugT = setTimeout(() => guard(() => suggest(q)), q.length < 2 ? 0 : 160);
});
qEl().addEventListener("focus", () => { if (pref("search.suggest") && !qEl().value.trim()) guard(() => suggest("")); });
qEl().addEventListener("keydown", e => {
  const box = document.getElementById("sugbox"); if (!box) return;
  const items = [...box.querySelectorAll<HTMLElement>("a.sug")];
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); sugIdx = (sugIdx + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
    items.forEach((a, i) => a.classList.toggle("on", i === sugIdx)); items[sugIdx]?.scrollIntoView({ block: "nearest" });
  } else if (e.key === "Enter" && sugIdx >= 0 && items[sugIdx]) { e.preventDefault(); items[sugIdx].click(); closeSuggest(); qEl().blur(); }
  else if (e.key === "Escape") closeSuggest();
});
document.addEventListener("click", e => { const t = e.target as HTMLElement; if (!t.closest("#qform")) closeSuggest(); else if (t.closest("a.sug")) setTimeout(closeSuggest, 0); });

/** Whose photos a search keeps to ("Search within", on a person's page), by the numbers the address has. Asked for with
 *  each search: somebody may have been given a name, or another one, since */
const whose = new Map<string, string>();
async function nameThem(ids: string[]) {
  await Promise.all(ids.map(async id => { const d = await api<PersonPage>(`/api/people/${encodeURIComponent(id)}?limit=1`).catch(() => null); if (d) whose.set(id, d.person.name ?? ""); }));
  if ($maybe("#activef")) renderActiveFilters();
}

export function renderActiveFilters() {
  const p = S.params, out = [];
  for (const k of FILTER_KEYS) {
    if (!p[k]) continue;
    const vals = CSV_KEYS.includes(k) ? csvValues(p[k]) : [p[k]];
    for (const v of vals) {
      let label = v;
      if (k === "person") label = `Photos of ${whose.get(v) || "one person"}`;
      if (k === "kind") label = KIND_LABEL[v] || v;
      if (k === "doc_type") label = typeName(v);
      if (k === "category" && v === "__none__") label = "Uncategorized";
      if (k === "date_from") label = "From " + v; if (k === "date_to") label = "To " + v;
      if (k === "size_min") label = "≥ " + v + " MB"; if (k === "size_max") label = "≤ " + v + " MB";
      if (k === "folder") label = "In " + v; if (k === "tag") label = "#" + v; if (k === "correspondent") label = "From " + v;
      out.push(`<span class="chip">${esc(label)}<button data-act="rmFilter" data-k="${k}" data-v="${esc(v)}" aria-label="Remove">${icon("x")}</button></span>`);
    }
  }
  if (out.length > 1) out.push(`<button class="sm ghost" data-act="clearFilters">Clear all</button>`);
  $("#activef").innerHTML = out.join("");
}

export async function loadResults(reset: boolean) {
  const here = onPage("search");
  const p = { ...withDefaults(S.params), limit: pref("search.limit"), offset: reset ? 0 : S.results.length };
  const data = await api<SearchResult>("/api/search?" + qs(p));
  if (!here()) return;
  S.results = reset ? data.results : S.results.concat(data.results);
  S.total = data.total;
  $("#total").textContent = `${S.total.toLocaleString()} ${S.total === 1 ? "file" : "files"}`;
  const fixNote = data.corrected ? `<div class="note">Nothing matched <b>${esc(data.original)}</b>, so these are results for <b>${esc(data.corrected)}</b>. <a href="#" data-act="exactSearch">Search for ${esc(data.original)} exactly</a></div>` : "";
  $("#note").innerHTML = fixNote + (data.note ? `<div class="note">${esc(data.note)}</div>` : "");
  $("#results").innerHTML = S.results.length ? itemsHTML(S.results) : `<div class="empty">No matches. Try fewer filters or different words.</div>`;
  $("#more").innerHTML = S.results.length < S.total && data.results.length ? `<button data-act="more">Load more</button>` : "";
}

export async function loadFacets() {
  const here = onPage("search");
  // Counted for the search as it's run: with this account's defaults, and within one person's photos
  const p = Object.fromEntries(Object.entries(withDefaults(S.params)).filter(([k]) => ["q", "exact", "not_kind", "not_category", "person", "sensitive"].includes(k) || FILTER_KEYS.includes(k)));
  // No lists when the search is refused, but the boxes are there, with what was typed in them to put right
  const f = await api<Facets>("/api/facets?" + qs(p)).catch((): Facets => ({ kind: [], category: [], doc_type: [], correspondent: [], tag: [], year: [] }));
  if (!here()) return;
  const P = S.params, has = (k: string, v: string) => csvValues(P[k]).includes(v);
  const values = (key: string, rows: FacetRow[]) => rows.map(r =>
    `<div class="fv ${has(key, String(r.v)) ? "on" : ""}" data-act="facet" data-k="${key}" data-v="${esc(r.v)}">${esc(key === "kind" ? (KIND_LABEL[r.v] || r.v) : key === "category" && r.v === "__none__" ? "Uncategorized" : key === "doc_type" ? typeName(r.v) : r.v)}<span class="n">${r.n.toLocaleString()}</span></div>`).join("");
  const list = (key: string, rows: FacetRow[], label: string) => rows.length ? `<div class="facet"><h5>${label}</h5>${values(key, rows)}</div>` : "";
  // Document types stand under their headings, and only the ones some file has
  const types = (rows: FacetRow[]) => {
    const groups = S.cfg.doc_type_groups ?? [], had = new Set(groups.flatMap(g => g.types)), rest = rows.filter(r => !had.has(r.v));
    const parts = groups.map(g => ({ label: g.label, rows: rows.filter(r => g.types.includes(r.v)) })).filter(g => g.rows.length);
    return rows.length ? `<div class="facet"><h5>Document type</h5>${parts.map(g => `<h6>${esc(g.label)}</h6>${values("doc_type", g.rows)}`).join("")}${parts.length && rest.length ? "<h6>Not sorted</h6>" : ""}${values("doc_type", rest)}</div>` : "";
  };
  const years = f.year.length ? `<div class="facet"><h5>Year</h5>${f.year.slice(0, 12).map(r => {
    const on = P.date_from === `${r.v}-01-01` && P.date_to === `${r.v}-12-31`;
    return `<div class="fv ${on ? "on" : ""}" data-act="year" data-v="${r.v}">${r.v}<span class="n">${r.n.toLocaleString()}</span></div>`;
  }).join("")}</div>` : "";
  $("#facets").innerHTML = `
    <div class="row mobile-only" style="margin-bottom:10px"><strong class="grow">Filters</strong><button class="ghost" data-act="toggleFacets">${icon("x")}</button></div>
    ${list("kind", f.kind, "File type")}${types(f.doc_type || [])}${list("correspondent", f.correspondent || [], "From")}${list("category", f.category, "Category")}
    ${f.tag.length ? `<div class="facet"><h5>Tags</h5><div class="chips">${f.tag.map(r => `<span class="chip" style="cursor:pointer;${has("tag", r.v) ? "background:var(--fill);color:var(--accent-ink)" : ""}" data-act="facet" data-k="tag" data-v="${esc(r.v)}">${esc(r.v)} <span${has("tag", r.v) ? "" : ' class="muted"'}>${r.n}</span></span>`).join("")}</div></div>` : ""}
    ${years}
    <div class="facet"><h5>Date</h5><div class="two"><input type="date" data-act="fin" data-k="date_from" value="${esc(P.date_from || "")}" aria-label="From"><input type="date" data-act="fin" data-k="date_to" value="${esc(P.date_to || "")}" aria-label="To"></div></div>
    <div class="facet"><h5>Size (MB)</h5><div class="two"><input inputmode="decimal" placeholder="min" data-act="fin" data-k="size_min" value="${esc(P.size_min || "")}"><input inputmode="decimal" placeholder="max" data-act="fin" data-k="size_max" value="${esc(P.size_max || "")}"></div></div>
    <div class="facet"><h5>Folder</h5><input list="folderlist" placeholder="e.g. Documents/Taxes" data-act="fin" data-k="folder" value="${esc(P.folder || "")}" style="width:100%"></div>`;
  ensureFolderList();
}

export async function loadPhotoStrip(q: string) {
  const here = onPage("search"), r = await api<PhotoSearch>("/api/photos?q=" + encodeURIComponent(q)).catch(() => null);
  if (!here()) return;
  if (!r || !r.results || !r.results.length) return;
  $("#photostrip").innerHTML = `<h3>Photos in Immich</h3><div class="pgrid" style="margin-bottom:14px">${r.results.slice(0, 12).map(photoTile).join("")}</div><h3>Files</h3>`;
  S.photoList = r.results;
}

/** Photos on the NAS that look like the words (pictures.py), above the files */
export async function loadPictureStrip(q: string) {
  const here = onPage("search"), r = await api<PictureHits>(`/api/pictures/search?limit=12&q=${encodeURIComponent(q)}`).catch(() => null), box = $("#picstrip");
  if (!here()) return;
  if (!r?.items.length || !box) return;
  box.innerHTML = `<a class="hhead" href="#/photos?q=${encodeURIComponent(q)}"><h3>Photos that look like this</h3>${icon("arrow")}</a><div class="pgrid" style="margin-bottom:14px">${r.items.map(nasTile).join("")}</div>`;
}

export async function ensureFolderList() {
  if (!S.folders) S.folders = await api<string[]>("/api/folders").catch((): string[] => []);
  if (!$("#folderlist")) {
    const dl = document.createElement("datalist"); dl.id = "folderlist";
    dl.innerHTML = (S.folders ?? []).map(f => `<option value="${esc(f)}">`).join(""); document.body.appendChild(dl);
  }
}

export function toggleCsv(key: string, v: string) {
  const set = new Set(csvValues(S.params[key]));
  set.has(v) ? set.delete(v) : set.add(v);
  setParams({ [key]: [...set].join(",") });
}

export function closeFacets() { $("#facets")?.classList.remove("open"); $(".drawer-bg")?.remove(); }

// What this page's buttons and links do (see events.ts)
export const actions = {
  clearRecent: el => { ls(RECENT, "[]"); el.closest(".recent")?.remove(); },
  detect: el => guard(async () => {
    const msg = $("#detectMsg"); msg.textContent = "Looking…";
    const f = await api<Record<string, { url: string; port: number }>>("/api/setup/detect", { method: "POST" }).catch((e: unknown) => { msg.textContent = ""; throw e; }); const hit = f[el.dataset.svc ?? ""];
    if (!msg.isConnected) return;               // it takes a few seconds: another page is open by now
    if (!hit) { msg.textContent = "Not found on the usual ports. Enter the address yourself."; return; }
    const pre = "immich";
    $<HTMLInputElement>(`[data-k="${pre}_url"]`).value = hit.url;
    const pub = $<HTMLInputElement>(`[data-k="${pre}_public_url"]`); if (!pub.value) pub.value = `${location.protocol}//${location.hostname}:${hit.port}`;
    msg.textContent = `Found on port ${hit.port}.`;
  }),
  more: () => guard(() => loadResults(false)),
  exactSearch: (el, e) => { e?.preventDefault?.(); setParams({ exact: "1" }); },
  facet: el => toggleCsv(el.dataset.k ?? "", el.dataset.v ?? ""),
  year: el => { const y = el.dataset.v; const on = S.params.date_from === `${y}-01-01` && S.params.date_to === `${y}-12-31`; setParams(on ? { date_from: "", date_to: "" } : { date_from: `${y}-01-01`, date_to: `${y}-12-31` }); },
  rmFilter: el => { const k = el.dataset.k ?? ""; if (CSV_KEYS.includes(k)) toggleCsv(k, el.dataset.v ?? ""); else setParams({ [k]: "" }); },
  clearFilters: () => go("search", S.params.q ? { q: S.params.q } : {}),
  toggleFacets: () => {
    const f = $("#facets"); if (!f) return;
    if (f.classList.contains("open")) return closeFacets();
    f.classList.add("open"); const bg = document.createElement("div"); bg.className = "drawer-bg"; bg.onclick = closeFacets; document.body.appendChild(bg);
  },
  runSaved: el => { const s = S.saved.find(x => x.id === Number(el.dataset.id)); if (s) go("search", s.params); $(".modal-bg")?.remove(); },
} satisfies Actions;
