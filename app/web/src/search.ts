import type { Actions, FacetRow, Facets, Params, PhotoSearch, SearchResult } from "./types";
import { $, KIND_LABEL, SORT_LABEL, api, esc, guard, icon, qs } from "./dom";
import { itemsHTML, layoutButtons } from "./items";
import { photoTile } from "./photos";
import { go, setParams } from "./router";
import { S, view } from "./state";

export const FILTER_KEYS = ["kind", "doc_type", "correspondent", "category", "tag", "folder", "ext", "date_from", "date_to", "size_min", "size_max"];

export const CSV_KEYS = ["kind", "category", "tag", "doc_type", "correspondent"];

export async function viewSearch(params: Params) {
  S.params = params; S.results = []; S.offset = 0;
  $<HTMLInputElement>("#q").value = params.q || "";
  view().innerHTML = `<div class="split">
    <div class="facets" id="facets"><div class="muted small">Loading filters…</div></div>
    <div class="grow">
      <div class="toolbar"><strong id="total" class="muted"></strong>
        ${params.q ? `<select data-act="mode" aria-label="Search mode">
          ${[["hybrid", "Smart + keyword"], ["keyword", "Keyword"], ["semantic", "Smart only"]].map(([v, l]) => `<option value="${v}" ${(params.mode || "hybrid") === v ? "selected" : ""}>${l}</option>`).join("")}</select>` : ""}
        <select data-act="sort" aria-label="Sort">${Object.entries(SORT_LABEL).filter(([k]) => params.q || k !== "relevance").map(([k, l]) => `<option value="${k}" ${(params.sort || (params.q ? "relevance" : "newest")) === k ? "selected" : ""}>${l}</option>`).join("")}</select>
        <span class="right row">${layoutButtons()}<button class="sm" data-act="saveSearch">${icon("star")}<span class="hide-sm">Save</span></button></span>
      </div>
      <div class="chips active-filters" id="activef" style="margin-bottom:10px"></div>
      <div id="note"></div><div id="photostrip"></div>
      <div id="results"><div class="empty">Searching…</div></div>
      <div class="more" id="more"></div>
    </div></div>`;
  renderActiveFilters();
  loadFacets();
  if (params.q && S.cfg.immich) loadPhotoStrip(params.q);
  await loadResults(true);
}

export function renderActiveFilters() {
  const p = S.params, out = [];
  for (const k of FILTER_KEYS) {
    if (!p[k]) continue;
    const vals = CSV_KEYS.includes(k) ? p[k].split(",") : [p[k]];
    for (const v of vals) {
      let label = v;
      if (k === "kind") label = KIND_LABEL[v] || v;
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
  const p = { ...S.params, limit: 60, offset: reset ? 0 : S.results.length };
  const data = await api<SearchResult>("/api/search?" + qs(p));
  S.results = reset ? data.results : S.results.concat(data.results);
  S.total = data.total;
  $("#total").textContent = `${S.total.toLocaleString()} ${S.total === 1 ? "file" : "files"}`;
  const fixNote = data.corrected ? `<div class="note">Nothing matched <b>${esc(data.original)}</b>, so these are results for <b>${esc(data.corrected)}</b>. <a href="#" data-act="exactSearch">Search for ${esc(data.original)} exactly</a></div>` : "";
  $("#note").innerHTML = fixNote + (data.note ? `<div class="note">${esc(data.note)}</div>` : "");
  $("#results").innerHTML = S.results.length ? itemsHTML(S.results) : `<div class="empty">No matches. Try fewer filters or different words.</div>`;
  $("#more").innerHTML = S.results.length < S.total && data.results.length ? `<button data-act="more">Load more</button>` : "";
}

export async function loadFacets() {
  const p = Object.fromEntries(Object.entries(S.params).filter(([k]) => k === "q" || k === "exact" || FILTER_KEYS.includes(k)));
  const f = await api<Facets>("/api/facets?" + qs(p));
  const P = S.params, has = (k: string, v: string) => (P[k] || "").split(",").includes(v);
  const list = (key: string, rows: FacetRow[], label: string) => rows.length ? `<div class="facet"><h5>${label}</h5>${rows.map(r =>
    `<div class="fv ${has(key, String(r.v)) ? "on" : ""}" data-act="facet" data-k="${key}" data-v="${esc(r.v)}">${esc(key === "kind" ? (KIND_LABEL[r.v] || r.v) : key === "category" && r.v === "__none__" ? "Uncategorized" : r.v)}<span class="n">${r.n.toLocaleString()}</span></div>`).join("")}</div>` : "";
  const years = f.year.length ? `<div class="facet"><h5>Year</h5>${f.year.slice(0, 12).map(r => {
    const on = P.date_from === `${r.v}-01-01` && P.date_to === `${r.v}-12-31`;
    return `<div class="fv ${on ? "on" : ""}" data-act="year" data-v="${r.v}">${r.v}<span class="n">${r.n.toLocaleString()}</span></div>`;
  }).join("")}</div>` : "";
  $("#facets").innerHTML = `
    <div class="row mobile-only" style="margin-bottom:10px"><strong class="grow">Filters</strong><button class="ghost" data-act="toggleFacets">${icon("x")}</button></div>
    ${list("kind", f.kind, "File type")}${list("doc_type", f.doc_type || [], "Document type")}${list("correspondent", f.correspondent || [], "From")}${list("category", f.category, "Category")}
    ${f.tag.length ? `<div class="facet"><h5>Tags</h5><div class="chips">${f.tag.map(r => `<span class="chip" style="cursor:pointer;${has("tag", r.v) ? "background:var(--accent);color:var(--accent-ink)" : ""}" data-act="facet" data-k="tag" data-v="${esc(r.v)}">${esc(r.v)} <span class="muted">${r.n}</span></span>`).join("")}</div></div>` : ""}
    ${years}
    <div class="facet"><h5>Date</h5><div class="two"><input type="date" data-act="fin" data-k="date_from" value="${esc(P.date_from || "")}" aria-label="From"><input type="date" data-act="fin" data-k="date_to" value="${esc(P.date_to || "")}" aria-label="To"></div></div>
    <div class="facet"><h5>Size (MB)</h5><div class="two"><input inputmode="decimal" placeholder="min" data-act="fin" data-k="size_min" value="${esc(P.size_min || "")}"><input inputmode="decimal" placeholder="max" data-act="fin" data-k="size_max" value="${esc(P.size_max || "")}"></div></div>
    <div class="facet"><h5>Folder</h5><input list="folderlist" placeholder="e.g. Documents/Taxes" data-act="fin" data-k="folder" value="${esc(P.folder || "")}" style="width:100%"></div>`;
  ensureFolderList();
}

export async function loadPhotoStrip(q: string) {
  const r = await api<PhotoSearch>("/api/photos?q=" + encodeURIComponent(q)).catch(() => null);
  if (!r || !r.results || !r.results.length) return;
  $("#photostrip").innerHTML = `<h3>Photos in Immich</h3><div class="pgrid" style="margin-bottom:14px">${r.results.slice(0, 12).map(photoTile).join("")}</div><h3>Files</h3>`;
  S.photoList = r.results;
}

export async function ensureFolderList() {
  if (!S.folders) S.folders = await api<string[]>("/api/folders").catch((): string[] => []);
  if (!$("#folderlist")) {
    const dl = document.createElement("datalist"); dl.id = "folderlist";
    dl.innerHTML = (S.folders ?? []).map(f => `<option value="${esc(f)}">`).join(""); document.body.appendChild(dl);
  }
}

export function toggleCsv(key: string, v: string) {
  const set = new Set((S.params[key] || "").split(",").filter(Boolean));
  set.has(v) ? set.delete(v) : set.add(v);
  setParams({ [key]: [...set].join(",") });
}

export function closeFacets() { $("#facets")?.classList.remove("open"); $(".drawer-bg")?.remove(); }

// What this page's buttons and links do (see events.ts)
export const actions = {
  detect: el => guard(async () => {
    $("#detectMsg").textContent = "Looking…";
    const f = await api<Record<string, { url: string; port: number }>>("/api/setup/detect", { method: "POST" }); const hit = f[el.dataset.svc ?? ""];
    if (!hit) { $("#detectMsg").textContent = "Not found on the usual ports. Enter the address yourself."; return; }
    const pre = "immich";
    $<HTMLInputElement>(`[data-k="${pre}_url"]`).value = hit.url;
    const pub = $<HTMLInputElement>(`[data-k="${pre}_public_url"]`); if (!pub.value) pub.value = `${location.protocol}//${location.hostname}:${hit.port}`;
    $("#detectMsg").textContent = `Found on port ${hit.port}.`;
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
