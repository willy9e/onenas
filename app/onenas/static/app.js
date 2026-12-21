/* OneNAS UI: plain JS, no build step, no external requests. */
"use strict";

// ---------------------------------------------------------------- helpers
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => (s ?? "").toString().replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const snip = s => esc(s).replace(/&lt;mark&gt;/g, "<mark>").replace(/&lt;\/mark&gt;/g, "</mark>");
const fmtBytes = b => { b = Number(b) || 0; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return b.toFixed(i ? 1 : 0) + " " + u[i]; };
const fmtDate = d => d ? new Date(d).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "";
const isPhone = () => matchMedia("(max-width:820px)").matches;
// Saved in the browser. Before 0.1.0 the keys started with "hub.", so those are still read.
const ls = (k, v) => { try { if (v === undefined) return localStorage.getItem("onenas." + k) ?? localStorage.getItem("hub." + k); localStorage.setItem("onenas." + k, v); } catch { return null; } };
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const dirOf = p => p.includes("/") ? p.slice(0, p.lastIndexOf("/")) : "";

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts, body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body });
  if (r.status === 401) { location.href = "/login"; throw new Error("Please sign in"); }
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch { } throw new Error(m); }
  return r.json();
}
function toast(msg, ms = 2600) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), ms);
}
async function guard(fn) { try { return await fn(); } catch (e) { toast(e.message || String(e), 4000); } }

const ICONS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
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
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  ask: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12z"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.4V14"/><path d="M12 17h.01"/>',
  cal: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  palette: '<path d="M12 21a9 9 0 1 1 9-9c0 2.5-2 3.5-3.5 3.5H15a2 2 0 0 0-1.4 3.4c.4.4.4 1.1 0 1.5-.4.4-1 .6-1.6.6z"/><circle cx="7.5" cy="10.5" r="1.2"/><circle cx="12" cy="7.5" r="1.2"/><circle cx="16.5" cy="10.5" r="1.2"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  star: '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
};
const icon = n => `<svg class="i" viewBox="0 0 24 24">${ICONS[n] || ""}</svg>`;

const KIND_LABEL = { image: "Images", video: "Videos", audio: "Audio", pdf: "PDFs", document: "Documents", spreadsheet: "Spreadsheets", presentation: "Presentations", archive: "Archives", code: "Code & config", email: "Email", model3d: "3D & CAD", design: "Design files", ebook: "E-books", calendar: "Calendars", contact: "Contacts", track: "GPS tracks", finance: "Bank exports", sidecar: "Photo sidecars", other: "Other" };
const SORT_LABEL = { relevance: "Best match", newest: "Newest", oldest: "Oldest", largest: "Largest", smallest: "Smallest", name: "Name" };

// ---------------------------------------------------------------- state
const S = { cfg: { categories: [] }, params: {}, results: [], total: 0, sel: new Set(), selecting: false, layout: ls("layout") || "list", saved: [], pending: 0, folders: null, byId: new Map() };
const view = () => $("#view");

// ---------------------------------------------------------------- routing
const NAV = [
  ["search", "Search", "search"], ["ask", "Ask", "ask"], ["browse", "Browse", "folder"], ["photos", "Photos", "photo"],
  ["deadlines", "Coming up", "cal"], ["review", "Review", "review"], ["dupes", "Duplicates", "dupes"], ["rules", "Rules", "rules"],
  ["history", "History", "history"], ["analytics", "Analytics", "chart"], ["status", "Status", "status"],
];
const MORE = ["photos", "videos", "map", "deadlines", "dupes", "rules", "history", "analytics", "status"];
// Photos/Videos/Map depend on settings, so the menu is built from these.
function navItems() {
  const out = [];
  for (const n of NAV) {
    out.push(n);
    if (n[0] === "photos") {
      if (S.cfg.media_tabs !== "together") out.push(["videos", "Videos", "video"]);
      out.push(["map", "Map", "map"]);
    }
  }
  return out;
}
function parseHash() {
  const h = location.hash.replace(/^#\/?/, "");
  const [path, qs] = h.split("?");
  const parts = (path || "search").split("/");
  return { route: parts[0] || "search", rest: decodeURIComponent(parts.slice(1).join("/")), params: Object.fromEntries(new URLSearchParams(qs || "")) };
}
function go(route, params = {}, rest = "") {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null)).toString();
  const h = `#/${route}${rest ? "/" + rest.split("/").map(encodeURIComponent).join("/") : ""}${qs ? "?" + qs : ""}`;
  if (location.hash === h) render(); else location.hash = h;
}
function setParams(patch) { go("search", { ...S.params, ...patch, }); }

// Bottom of the sidebar: space used on the NAS, OneNAS's backups, and whether everything's up
async function renderSideFoot() {
  const el = $("#sidefoot"); if (!el) return;
  const d = await api("/api/sidebar").catch(() => null);
  if (!d) { el.innerHTML = `<div class="sfstat"><span class="dot off"></span>Can't reach OneNAS</div>`; return; }
  const b = d.backup, bad = b.state === "off" || b.state === "failed";
  const ago = b.day ? (() => { const h = (Date.now() - new Date(`${b.day}T${b.time}`).getTime()) / 36e5;
    return h < 1 ? "just now" : h < 24 ? `${Math.round(h)}h ago` : `${Math.round(h / 24)}d ago`; })() : "";
  const stale = b.day && (Date.now() - new Date(`${b.day}T${b.time}`).getTime()) / 864e5 > 2;
  const pct = d.disk ? Math.min(100, d.disk.used / d.disk.total * 100) : 0;
  el.innerHTML = `${d.disk || b ? `<div class="sfcard">
      ${d.disk ? `<a class="sfdisk" href="#/analytics"><b>Storage space</b><span>${fmtBytes(d.disk.used)} of ${fmtBytes(d.disk.total)} used</span>
        <span class="sfbar ${pct > 90 ? "full" : ""}"><i style="width:${pct.toFixed(1)}%"></i></span></a>` : ""}
      <a class="sfbk ${bad || stale ? "warn" : ""}" href="#/status">${icon(bad || stale ? "cloudoff" : "cloud")}<span>${esc(b.label)}${ago ? ` <span class="muted">${ago}</span>` : ""}</span>${bad ? '<span class="sfgo">Set up ›</span>' : ""}</a>
    </div>` : ""}
    <div class="sfstat"><span class="dot ${d.ai_ok ? "" : "warn"}"></span>${d.ai_ok ? "Online" : "Online · AI offline"}<span class="right muted">v${esc(d.version)}</span></div>`;
}
function renderNav(route) {
  $("#nav").innerHTML = navItems().map(([r, label, ic]) =>
    `<a href="#/${r}" class="${r === route || (r === "settings" && route === "setup") ? "on" : ""}">${icon(ic)}${label}${r === "review" && S.pending ? `<span class="badge">${S.pending}</span>` : ""}${r === "deadlines" && S.due ? `<span class="badge">${S.due}</span>` : ""}</a>`).join("");
  const tabs = [["search", "Search", "search"], ["ask", "Ask", "ask"], ["browse", "Browse", "folder"], ["review", "Review", "review"], ["more", "More", "more"]];
  $("#tabbar").innerHTML = tabs.map(([r, label, ic]) => {
    const on = r === route || (r === "more" && MORE.includes(route));
    return `<a href="${r === "more" ? "javascript:void 0" : "#/" + r}" ${r === "more" ? 'data-act="moreMenu"' : ""} class="${on ? "on" : ""}">${icon(ic)}${label}${r === "review" && S.pending ? `<span class="badge">${S.pending}</span>` : ""}</a>`;
  }).join("");
  $("#filterBtn").innerHTML = icon("filter");
  $("#themeBtn").innerHTML = icon("palette");
  $("#setBtn").innerHTML = icon("gear");
  $("#setBtn").classList.toggle("on", route === "settings" || route === "setup");
  refreshUpdatePill();
  $("#filterBtn").classList.toggle("hidden", route !== "search");
}
function renderSaved() {
  $("#saved").innerHTML = S.saved.length ? S.saved.map(s =>
    `<a href="javascript:void 0" data-act="runSaved" data-id="${s.id}">${icon("star")}<span class="grow">${esc(s.name)}</span><button class="x" data-act="delSaved" data-id="${s.id}" aria-label="Delete">${icon("x")}</button></a>`).join("")
    : `<div class="muted small" style="padding:0 10px">Save a search to pin it here.</div>`;
}

async function render() {
  const { route, rest, params } = parseHash();
  closeFacets();
  if (route !== "search") $("#q").value = "";
  renderNav(route);
  S.sel.clear(); S.selecting = false; updateBulk();
  window.scrollTo(0, 0);
  const fn = { search: viewSearch, ask: viewAsk, browse: viewBrowse, photos: p => viewPhotos({ ...p, kind: S.cfg.media_tabs === "together" ? (p.kind || "") : "photos" }), videos: p => viewPhotos({ ...p, kind: "videos" }), map: viewMap, analytics: viewAnalytics, deadlines: viewDeadlines, review: viewReview, dupes: viewDupes, rules: viewRules, history: viewHistory, status: viewStatus, settings: viewSettings, setup: viewSettings }[route] || viewSearch;
  await guard(() => fn(params, rest));
}

// ---------------------------------------------------------------- items
function extBadge(it) { return `<span class="badge-ext">${esc((it.ext || "").replace(".", "") || it.kind || "file").slice(0, 5)}</span>`; }
function thumbHTML(it) {
  const tryThumb = it.kind === "image" || it.kind === "pdf" || (S.cfg.thumb_exts || []).includes((it.ext || "").toLowerCase());
  return tryThumb ? `<img loading="lazy" src="/api/thumb/${it.id}" alt="" data-fallback="${esc((it.ext || "").replace(".", "") || it.kind)}">` : extBadge(it);
}
document.addEventListener("error", e => {
  const img = e.target;
  if (img.tagName === "IMG" && img.dataset.fallback !== undefined && !img.dataset.failed) {
    img.dataset.failed = "1"; img.outerHTML = `<span class="badge-ext">${esc(img.dataset.fallback.slice(0, 5))}</span>`;
  }
}, true);

const money = a => a == null ? "" : "$" + Number(a).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function dueChip(exp) {
  if (!exp) return "";
  const d = Math.round((new Date(exp + "T00:00:00") - new Date(new Date().toDateString())) / 864e5);
  const cls = d < 0 ? "chip due over" : d <= 30 ? "chip due soon" : "chip due";
  const label = d < 0 ? `ended ${fmtDate(exp + "T00:00:00")}` : d === 0 ? "due today" : d <= 60 ? `due in ${d}d` : `ends ${fmtDate(exp + "T00:00:00")}`;
  return `<span class="${cls}">${esc(label)}</span>`;
}
function chipsHTML(it) {
  const dt = (it.doc_type ? `<span class="chip kind">${esc(it.doc_type)}</span>` : "") + (it.amount != null ? `<span class="chip kind">${money(it.amount)}</span>` : "") + dueChip(it.expires);
  const c = dt + (it.category ? `<span class="chip cat">${esc(it.category)}</span>` : "");
  const t = (it.tags || []).slice(0, 6).map(x => `<span class="chip">${esc(x)}</span>`).join("");
  const l = it.locked ? `<span class="chip lock" title="Edited by you; the AI won't change it">${icon("lock")}edited</span>` : "";
  return c || t || l ? `<div class="chips">${c}${t}${l}</div>` : "";
}
function where(it) { return esc(dirOf(it.path) || "/"); }
// A NAS photo with a same-named short video next to it (iPhone export) plays like a Live Photo
const tnHTML = it => it.live_id
  ? `<div class="tn islive" data-live-src="/api/file/${it.live_id}">${thumbHTML(it)}<span class="livebadge">LIVE</span></div>`
  : it.kind === "video" ? `<div class="tn hoverplay" data-live-src="/api/file/${it.id}">${thumbHTML(it)}</div>`
  : `<div class="tn">${thumbHTML(it)}</div>`;
function itemHTML(it) {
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
function itemsHTML(items) { return `<div class="${S.layout}">${items.map(itemHTML).join("")}</div>`; }
function layoutButtons() {
  return `<button class="sm ${S.layout === "list" ? "primary" : ""}" data-act="layout" data-v="list" aria-label="List">${icon("list")}</button>
          <button class="sm ${S.layout === "grid" ? "primary" : ""}" data-act="layout" data-v="grid" aria-label="Grid">${icon("grid")}</button>
          <button class="sm ${S.selecting ? "primary" : ""}" data-act="selecting">Select</button>`;
}

// ---------------------------------------------------------------- search view
const FILTER_KEYS = ["kind", "doc_type", "correspondent", "category", "tag", "folder", "ext", "date_from", "date_to", "size_min", "size_max"];
const CSV_KEYS = ["kind", "category", "tag", "doc_type", "correspondent"];
async function viewSearch(params) {
  S.params = params; S.results = []; S.offset = 0;
  $("#q").value = params.q || "";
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
function renderActiveFilters() {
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
async function loadResults(reset) {
  const p = { ...S.params, limit: 60, offset: reset ? 0 : S.results.length };
  const data = await api("/api/search?" + new URLSearchParams(p));
  S.results = reset ? data.results : S.results.concat(data.results);
  S.total = data.total;
  $("#total").textContent = `${S.total.toLocaleString()} ${S.total === 1 ? "file" : "files"}`;
  const fixNote = data.corrected ? `<div class="note">Nothing matched <b>${esc(data.original)}</b>, so these are results for <b>${esc(data.corrected)}</b>. <a href="#" data-act="exactSearch">Search for ${esc(data.original)} exactly</a></div>` : "";
  $("#note").innerHTML = fixNote + (data.note ? `<div class="note">${esc(data.note)}</div>` : "");
  $("#results").innerHTML = S.results.length ? itemsHTML(S.results) : `<div class="empty">No matches. Try fewer filters or different words.</div>`;
  $("#more").innerHTML = S.results.length < S.total && data.results.length ? `<button data-act="more">Load more</button>` : "";
}
async function loadFacets() {
  const p = Object.fromEntries(Object.entries(S.params).filter(([k]) => k === "q" || k === "exact" || FILTER_KEYS.includes(k)));
  const f = await api("/api/facets?" + new URLSearchParams(p));
  const P = S.params, has = (k, v) => (P[k] || "").split(",").includes(v);
  const list = (key, rows, label) => rows.length ? `<div class="facet"><h5>${label}</h5>${rows.map(r =>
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
async function loadPhotoStrip(q) {
  const r = await api("/api/photos?q=" + encodeURIComponent(q)).catch(() => null);
  if (!r || !r.results || !r.results.length) return;
  $("#photostrip").innerHTML = `<h3>Photos in Immich</h3><div class="pgrid" style="margin-bottom:14px">${r.results.slice(0, 12).map(photoTile).join("")}</div><h3>Files</h3>`;
  S.photoList = r.results;
}
async function ensureFolderList() {
  if (!S.folders) S.folders = await api("/api/folders").catch(() => []);
  if (!$("#folderlist")) {
    const dl = document.createElement("datalist"); dl.id = "folderlist";
    dl.innerHTML = S.folders.map(f => `<option value="${esc(f)}">`).join(""); document.body.appendChild(dl);
  }
}
function toggleCsv(key, v) {
  const set = new Set((S.params[key] || "").split(",").filter(Boolean));
  set.has(v) ? set.delete(v) : set.add(v);
  setParams({ [key]: [...set].join(",") });
}
function closeFacets() { $("#facets")?.classList.remove("open"); $(".drawer-bg")?.remove(); }

// ---------------------------------------------------------------- browse view
async function viewBrowse(params, rest) {
  const path = rest || "";
  const sort = params.sort || "name";
  const d = await api(`/api/browse?path=${encodeURIComponent(path)}&sort=${sort}`);
  S.results = d.files;
  const parts = path ? path.split("/") : [];
  const crumbs = [`<a href="#/browse">Home</a>`].concat(parts.map((p, i) =>
    `<span class="muted">/</span><a href="#/browse/${parts.slice(0, i + 1).map(encodeURIComponent).join("/")}">${esc(p)}</a>`)).join("");
  view().innerHTML = `
    <div class="crumbs">${icon("folder")}${crumbs}</div>
    <div class="toolbar"><span class="muted">${d.folders.length} folders · ${d.files.length} files</span>
      <select data-act="bsort" aria-label="Sort">${["name", "newest", "oldest", "largest"].map(k => `<option value="${k}" ${sort === k ? "selected" : ""}>${SORT_LABEL[k]}</option>`).join("")}</select>
      <span class="right row">${layoutButtons()}${path ? `<button class="sm" data-act="searchHere" data-path="${esc(path)}">${icon("search")}<span class="hide-sm">Search here</span></button>` : ""}</span></div>
    ${d.folders.length ? `<div class="folders">${d.folders.map(f => {
      const fp = (path ? path + "/" : "") + f.name;
      return `<div class="folder" data-act="cd" data-path="${esc(fp)}">${icon("folder")}<div class="grow"><div>${esc(f.name)}</div><div class="meta">${f.files.toLocaleString()} files · ${fmtBytes(f.bytes)}</div></div></div>`;
    }).join("")}</div>` : ""}
    <div id="results">${d.files.length ? itemsHTML(d.files) : d.folders.length ? "" : `<div class="empty">Nothing indexed here yet.</div>`}</div>`;
}

// ---------------------------------------------------------------- photos view
async function viewPhotos(params) {
  const kind = params.kind || "";             // "photos" | "videos" | "" (both)
  const together = S.cfg.media_tabs === "together";
  const what = kind === "videos" ? "videos" : kind === "photos" ? "photos" : "photos and videos";
  const base = kind === "videos" && !together ? "videos" : "photos";
  renderNav(base);
  if (!S.cfg.immich) { view().innerHTML = `<div class="empty">Immich isn't connected. Add it in Settings → Immich.</div>`; return; }
  const q = params.q || "";
  const seg = together ? `<div class="segl">${[["", "All"], ["photos", "Photos"], ["videos", "Videos"]].map(([k, l]) =>
    `<a href="#/photos${k || q ? "?" + new URLSearchParams({ ...(k ? { kind: k } : {}), ...(q ? { q } : {}) }) : ""}" class="${kind === k ? "on" : ""}">${l}</a>`).join("")}</div>` : "";
  view().innerHTML = `<div class="row wrap" style="margin-bottom:12px;gap:10px"><form class="row grow" id="pform" style="max-width:560px"><input class="grow" name="q" placeholder="Search ${what}: beach, birthday, a person's name…" value="${esc(q)}"><button class="primary">Search</button></form>${seg}
    ${q ? `<a href="#/${base}${together && kind ? "?kind=" + kind : ""}" class="small">Back to timeline</a>` : ""}
    <label class="psize small muted" title="Thumbnail size">${icon("grid")}<input type="range" min="70" max="340" step="10" value="${tileSize()}" data-act="ptile" aria-label="Thumbnail size"></label></div><div id="pbody"></div><div id="psent" style="height:40px"></div>`;
  applyTileSize();
  $("#pform").onsubmit = e => { e.preventDefault(); const v = new FormData(e.target).get("q").trim(); go(base, { ...(together && kind ? { kind } : {}), ...(v ? { q: v } : {}) }); };
  S.photoList = [];
  const k = kind ? "&kind=" + kind : "";
  if (q) {
    const r = await api("/api/photos?q=" + encodeURIComponent(q) + k);
    const seenQ = new Set();
    S.photoList = (r.results || []).filter(a => { const key = a.checksum || a.id; if (seenQ.has(key)) return false; seenQ.add(key); return true; });
    $("#pbody").innerHTML = S.photoList.length ? `<div class="pgrid">${S.photoList.map(photoTile).join("")}</div>` : `<div class="empty">${esc(r.error || `No ${what} matched.`)}</div>`;
    return;
  }
  let page = 1, lastMonth = "", loading = false, done = false, grid = null;
  const body = $("#pbody"), seen = new Set();
  const load = async () => {
    if (loading || done) return; loading = true;
    const r = await api(`/api/photos/timeline?page=${page}${k}`).catch(e => ({ items: [], error: e.message }));
    if (r.error && page === 1) body.innerHTML = `<div class="empty">${esc(r.error)}</div>`;
    for (const a of r.items) {
      // The same photo twice (a repeat across pages, or an exact copy in Immich) shows once
      const key = a.checksum || a.id;
      if (seen.has(a.id) || seen.has(key)) continue;
      seen.add(a.id); seen.add(key);
      const m = a.taken ? new Date(a.taken).toLocaleDateString(undefined, { year: "numeric", month: "long" }) : "Undated";
      // Each month gets one grid, and a page that continues the month adds to that same grid
      if (m !== lastMonth || !grid) {
        body.insertAdjacentHTML("beforeend", `<div class="month">${esc(m)}</div><div class="pgrid"></div>`);
        grid = body.lastElementChild; lastMonth = m;
      }
      grid.insertAdjacentHTML("beforeend", photoTile(a));
      S.photoList.push(a);
    }
    if (page === 1 && !r.items.length && !r.error) body.innerHTML = `<div class="empty">No ${what} yet. Has Immich finished scanning your library?</div>`;
    if (r.next) page = r.next; else done = true;
    loading = false;
  };
  await load();
  const io = new IntersectionObserver(es => es.some(e => e.isIntersecting) && load(), { rootMargin: "800px" });
  io.observe($("#psent"));
  S.cleanup = () => io.disconnect();
}
// ---------------------------------------------------------------- map (geotagged photos, videos and files)
function loadMapLib() {
  if (window.L && L.markerClusterGroup) return Promise.resolve();
  const V = "/static/vendor/leaflet/";
  for (const f of ["leaflet.css", "MarkerCluster.css", "MarkerCluster.Default.css"])
    if (!document.querySelector(`link[href="${V + f}"]`)) document.head.insertAdjacentHTML("beforeend", `<link rel="stylesheet" href="${V + f}">`);
  const js = src => new Promise((ok, bad) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => bad(new Error("Couldn't load the map")); document.head.appendChild(s); });
  return (window.L ? Promise.resolve() : js(V + "leaflet.js")).then(() => js(V + "leaflet.markercluster.js"));
}
async function viewMap(params) {
  renderNav("map");
  const show = params.show || "all";
  view().innerHTML = `<div class="toolbar wrap"><h2 style="margin:0">Map</h2>
      <div class="segl" id="mapseg">${[["all", "Everything"], ["media", "Photos & videos"], ["files", "Files"]].map(([k, l]) => `<a href="#/map${k === "all" ? "" : "?show=" + k}" class="${show === k ? "on" : ""}">${l}</a>`).join("")}</div>
      <span id="mapinfo" class="small muted"></span></div>
    <div id="map" class="mapbox"><div class="empty">Loading map…</div></div>`;
  let pts;
  try { [, pts] = await Promise.all([loadMapLib(), api("/api/map/points")]); }
  catch (e) { $("#map").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (!$("#map")) return;
  $("#map").innerHTML = "";
  const map = L.map("map", { worldCopyJump: true, zoomControl: !isPhone() });
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>' }).addTo(map);
  // Pins are little photo thumbnails; a group shows one of its photos with a count badge.
  const thumbHTML = (src, cls, n) => `<div class="mthumb ${cls}${n ? " stack" : ""}"><img src="${src}" alt="" loading="lazy" onerror="this.remove()">${n ? `<span class="mbadge">${n > 999 ? Math.round(n / 100) / 10 + "k" : n}</span>` : ""}</div>`;
  const pin = (src, cls) => L.divIcon({ html: thumbHTML(src, cls), className: "mpin", iconSize: [44, 44], iconAnchor: [22, 22], popupAnchor: [0, -20] });
  const cluster = cls => L.markerClusterGroup({ showCoverageOnHover: false, maxClusterRadius: 60, chunkedLoading: true, spiderfyDistanceMultiplier: 1.8,
    iconCreateFunction: c => {
      const first = c.getAllChildMarkers()[0];
      return L.divIcon({ html: thumbHTML(first.options.thumb, cls, c.getChildCount()), className: "mpin", iconSize: [56, 56], iconAnchor: [28, 28] });
    } });
  const bounds = [];
  const media = (show !== "files" ? pts.immich : []), files = (show !== "media" ? pts.files : []);
  if (media.length) {
    const g = cluster("media");
    for (const p of media) {
      const thumb = `/api/immich/thumb/${encodeURIComponent(p.id)}`;
      const m = L.marker([p.lat, p.lon], { icon: pin(thumb, "media"), thumb });
      m.bindPopup(() => `<div class="mpop"><img src="/api/immich/thumb/${esc(p.id)}" alt="" onerror="this.remove()"><div class="small">${esc(p.place || "")}</div>
        <div class="row" style="gap:6px;margin-top:6px"><button class="sm primary" data-act="mapPhoto" data-id="${esc(p.id)}">View</button>${S.cfg.immich_url ? `<a href="${esc(S.cfg.immich_url)}/photos/${esc(p.id)}" target="_blank" rel="noopener"><button class="sm">Open in Immich</button></a>` : ""}</div></div>`, { minWidth: 180 });
      g.addLayer(m); bounds.push([p.lat, p.lon]);
    }
    map.addLayer(g);
  }
  if (files.length) {
    const g = cluster("files");
    for (const p of files) {
      if (p.track) {
        const line = L.polyline(p.track, { color: "#e0892b", weight: 3, opacity: .9 }).addTo(map);
        line.bindPopup(`<div class="mpop"><b class="small">${esc(p.name)}</b><div class="small muted">${esc(p.folder || "/")}</div>
          <div class="row" style="gap:6px;margin-top:6px"><button class="sm primary" data-act="open" data-id="${p.id}">Open</button></div></div>`);
        p.track.forEach(pt => bounds.push(pt));
        const m = L.marker([p.lat, p.lon], { icon: L.divIcon({ className: "mtrack", iconSize: [14, 14] }) });
        m.on("click", () => line.openPopup());
        g.addLayer(m); bounds.push([p.lat, p.lon]);
        continue;
      }
      const thumb = `/api/thumb/${p.id}`;
      const m = L.marker([p.lat, p.lon], { icon: pin(thumb, "files"), thumb });
      m.bindPopup(() => `<div class="mpop"><img src="/api/thumb/${p.id}" alt="" onerror="this.remove()"><b class="small">${esc(p.name)}</b><div class="small muted">${esc(p.folder || "/")}</div>
        <div class="row" style="gap:6px;margin-top:6px"><button class="sm primary" data-act="open" data-id="${p.id}">Open</button></div></div>`, { minWidth: 180 });
      g.addLayer(m); bounds.push([p.lat, p.lon]);
    }
    map.addLayer(g);
  }
  if (bounds.length) map.fitBounds(bounds, { padding: [30, 30], maxZoom: 15 }); else map.setView([30, -40], 2);
  $("#mapinfo").innerHTML = [
    pts.immich.length ? `<span class="mkey media"></span>${pts.immich.length.toLocaleString()} photos & videos` : "",
    pts.files.length ? `<span class="mkey files"></span>${pts.files.length.toLocaleString()} files` : "",
    pts.immich_error ? `<span class="err">${esc(pts.immich_error)}</span>` : "",
    !bounds.length && !pts.immich_error ? "Nothing with a location yet. Photos from a phone usually have one; Immich needs to finish reading them first." : "",
  ].filter(Boolean).join(" · ");
  S.cleanup = () => map.remove();
}

// A thumbnail Immich hasn't made yet shows a clean placeholder instead of a broken image.
// Photo and video thumbnail size, from the slider (kept in this browser)
const tileSize = () => { const n = Number(ls("ptile")); return n >= 70 && n <= 340 ? n : 130; };
const applyTileSize = () => document.documentElement.style.setProperty("--ptile", tileSize() + "px");
// What a photo's hover card shows: when, where, with what, and what's in it
function photoInfo(a) {
  const d = a.taken ? new Date(a.taken.replace(/Z$|[+-]\d\d:\d\d$/, "")) : null;   // Immich's local time
  const when = d && !isNaN(d) ? d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "";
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
const photoTile = a => `<a href="javascript:void 0" data-act="lightbox" data-id="${esc(a.id)}" data-url="${esc(a.url)}" class="${a.type === "VIDEO" ? "isvid hoverplay" : ""}${a.live ? " islive" : ""}" ${a.live ? `data-live="${esc(a.live)}"` : a.type === "VIDEO" ? `data-live-src="/api/immich/video/${esc(a.id)}"` : ""} aria-label="${esc([a.caption || a.name, a.place].filter(Boolean).join(", "))}">
  <img loading="lazy" src="/api/immich/thumb/${esc(a.id)}${a.type === "VIDEO" ? "?kind=video" : ""}" alt="" onerror="this.parentNode.classList.add('nothumb');this.remove()">
  ${a.type === "VIDEO" ? `<span class="vid">${icon("play")}${a.duration ? esc(a.duration) : ""}</span>` : ""}${a.live ? `<span class="livebadge">LIVE</span>` : ""}${photoInfo(a)}</a>`;

// Live Photos, like on an iPhone: hover a tile (or press and hold on a phone) to play its motion.
// The clip loads only then, so a grid of Live Photos costs nothing until you look at one.
function livePlay(el, sound) {
  const src = el && (el.dataset.liveSrc || (el.dataset.live && `/api/immich/video/${el.dataset.live}`));
  if (!src || el.querySelector("video.livevid")) return;
  const v = Object.assign(document.createElement("video"), { className: "livevid", muted: !sound, playsInline: true, src });
  v.setAttribute("playsinline", ""); v.onerror = () => liveStop(el);
  if (el.classList.contains("hoverplay")) v.loop = true; else v.onended = () => liveStop(el);
  el.appendChild(v); el.classList.add("liveon");
  v.play().catch(() => { v.muted = true; v.play().catch(() => liveStop(el)); });
}
function liveStop(el) {
  const v = el && el.querySelector("video.livevid");
  if (v) { v.pause(); v.removeAttribute("src"); v.load(); v.remove(); }
  if (el) el.classList.remove("liveon");
}
(function liveEvents() {
  const hover = matchMedia("(hover: hover)").matches;
  if (hover) {
    // A short pause before playing, so sweeping the mouse across the grid doesn't load every video
    let hoverT = null;
    document.addEventListener("mouseover", e => { const el = e.target.closest(".islive:not(.lbmedia), .hoverplay"); if (el && !el.contains(e.relatedTarget)) { clearTimeout(hoverT); hoverT = setTimeout(() => livePlay(el, false), 220); } });
    document.addEventListener("mouseout", e => { const el = e.target.closest(".islive:not(.lbmedia), .hoverplay"); if (el && !el.contains(e.relatedTarget)) { clearTimeout(hoverT); liveStop(el); } });
  }
  // Press and hold (touch, or a mouse held down in the lightbox): plays with sound until released.
  let timer = null, held = null;
  document.addEventListener("pointerdown", e => {
    const el = e.target.closest(".islive, .hoverplay");
    if (!el || (hover && !el.matches(".lbmedia") && e.pointerType === "mouse")) return;
    timer = setTimeout(() => { held = el; liveStop(el); livePlay(el, true); }, 280);
  });
  const up = () => { clearTimeout(timer); if (held) { const el = held; setTimeout(() => { liveStop(el); if (held === el) held = null; }, 0); } };
  document.addEventListener("pointerup", up); document.addEventListener("pointercancel", up);
  // A long press shouldn't also open the photo or the phone's image menu.
  document.addEventListener("click", e => { if (held && held.contains(e.target)) { e.preventDefault(); e.stopPropagation(); held = null; } }, true);
  document.addEventListener("contextmenu", e => { if (e.target.closest(".islive, .hoverplay")) e.preventDefault(); });
})();
// Details read from special formats (3D prints, video, music, calendars, tracks, bank exports, …)
const DETAIL_KEYS = ["Format", "Title", "Designer", "Printer", "Plates", "Objects", "Filament types", "Filament", "Print time",
  "Layer height", "Nozzle", "Slicer", "Triangles", "Size", "Name", "Author", "Organization", "Made with", "Parts", "Description",
  "Length", "Resolution", "Frame rate", "Video codec", "Audio codec", "Artist", "Album", "Album artist", "Year", "Genre", "Track",
  "Bitrate", "Events", "First event", "Last event", "Contacts", "Distance", "Points", "Start", "End", "Institution", "Account",
  "Period", "Ending balance", "Transactions", "Messages", "Publisher", "Published", "Language", "Rating", "Label", "Keywords", "Caption"];
function detailRows(m) {
  if (!m) return "";
  return DETAIL_KEYS.filter(k => m[k] !== undefined && m[k] !== "" && !(k === "Format" && m["RAW format"])).map(k => {
    let v = m[k];
    if (k === "Rating") v = typeof v === "number" ? "★".repeat(v) + "☆".repeat(5 - v) : v;
    if (k === "Description" || k === "Parts") v = String(v).slice(0, 200);
    return `<div>${k === "Size" ? "Size (model units)" : k}</div><div>${esc(String(v))}${k === "Distance" ? ' · <a href="#/map?show=files">show on map</a>' : ""}</div>`;
  }).join("");
}
// Camera details for photos (RAW files and JPEGs that carry EXIF)
function cameraRows(m) {
  if (!m) return "";
  const g = (...ks) => { for (const k of ks) if (m[k]) return String(m[k]); return ""; };
  const make = g("Make", "tiff:Make", "exif:Make"), model = g("Model", "tiff:Model", "exif:Model");
  const camera = model && make && !model.toLowerCase().startsWith(make.toLowerCase().split(" ")[0]) ? `${make} ${model}` : model || make;
  const exp = g("ExposureTime", "exif:ExposureTime");
  const settings = [g("FNumber"), exp && (exp.includes("/") || Number(exp) >= 1 ? exp + "s" : "1/" + Math.round(1 / Number(exp)) + "s"), g("ISO", "exif:IsoSpeedRatings") && "ISO " + g("ISO", "exif:IsoSpeedRatings"), g("FocalLength")].filter(Boolean).join(" · ");
  const taken = g("DateTimeOriginal", "exif:DateTimeOriginal");
  const rows = [["Format", g("RAW format")], ["Camera", camera], ["Lens", g("Lens")], ["Settings", settings],
    ["Taken", taken && !isNaN(new Date(taken)) ? new Date(taken).toLocaleString() : taken],
    ["GPS", m["geo:lat"] ? `<a href="#/map">${Number(m["geo:lat"]).toFixed(4)}, ${Number(m["geo:long"]).toFixed(4)}</a>` : ""]];
  return rows.filter(r => r[1]).map(([k, v]) => `<div>${k}</div><div>${k === "GPS" ? v : esc(v)}</div>`).join("");
}
function lightbox(id) {
  const list = S.photoList || [];
  let i = Math.max(0, list.findIndex(a => a.id === id));
  const lb = document.createElement("div"); lb.className = "lightbox";
  const show = () => {
    const a = list[i] || { id, url: "#" };
    // Opened from the map, a photo arrives without its details: fetch them once (Live or not)
    if (a.live === undefined && a.type === undefined && a.id) {
      a.live = null;
      api(`/api/immich/asset/${encodeURIComponent(a.id)}`).then(d => { Object.assign(a, d); if (list[i] === a && document.body.contains(lb)) show(); }).catch(() => {});
    }
    const media = a.type === "VIDEO"
      ? `<video controls autoplay playsinline preload="metadata" poster="/api/immich/thumb/${esc(a.id)}?size=preview" src="/api/immich/video/${esc(a.id)}"></video>`
      : `<div class="lbmedia${a.live ? " islive" : ""}" ${a.live ? `data-live="${esc(a.live)}"` : ""}><img src="/api/immich/thumb/${esc(a.id)}?size=preview" alt="" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'lb-missing',textContent:'Immich hasn\'t made a preview for this yet.'}))">${a.live ? `<span class="livebadge">LIVE</span>` : ""}</div>`;
    lb.innerHTML = `${media}${a.caption ? `<div class="lb-cap">${esc(a.caption)}</div>` : ""}<div class="bar">
      <button data-lb="prev" ${i <= 0 ? "disabled" : ""}>‹ Prev</button><a class="primary" href="${esc(a.url)}" target="_blank" rel="noopener"><button class="primary">Open in Immich</button></a>
      <button data-lb="next" ${i >= list.length - 1 ? "disabled" : ""}>Next ›</button>${a.live ? `<button data-lb="live" title="Or press and hold the photo">Play Live</button>` : ""}<button data-lb="close">Close</button></div>`;
    // Like the iPhone: a Live Photo moves once, quietly, when you land on it.
    if (a.live) livePlay(lb.querySelector(".lbmedia"), false);
  };
  lb.onclick = e => {
    const b = e.target.closest("[data-lb]");
    if (e.target === lb || (b && b.dataset.lb === "close")) return close();
    if (b && b.dataset.lb === "prev" && i > 0) { i--; show(); }
    if (b && b.dataset.lb === "next" && i < list.length - 1) { i++; show(); }
    if (b && b.dataset.lb === "live") { const m = lb.querySelector(".lbmedia"); liveStop(m); livePlay(m, true); }
  };
  const key = e => { if (e.key === "Escape") close(); if (e.key === "ArrowLeft" && i > 0) { i--; show(); } if (e.key === "ArrowRight" && i < list.length - 1) { i++; show(); } };
  const close = () => { lb.remove(); document.removeEventListener("keydown", key); };
  document.addEventListener("keydown", key);
  show(); document.body.appendChild(lb);
}

// ---------------------------------------------------------------- preview panel
async function openPreview(id) {
  const it = await api("/api/items/" + id);
  S.current = it;
  const pv = $("#pv");
  const file = `/api/file/${it.id}`, phone = isPhone();
  const ext = (it.ext || "").toLowerCase();
  let media = "";
  if (it.kind === "image") media = [".jpg", ".jpeg", ".png", ".gif", ".webp"].includes(ext) ? `<img src="${file}" alt="">` : `<img src="/api/thumb/${it.id}?size=large" alt="" data-fallback="${esc(ext.slice(1))}">`;
  if (it.kind === "image" && it.live_id) media = `<div class="lbmedia islive" data-live-src="/api/file/${it.live_id}">${media}<span class="livebadge">LIVE</span></div><div class="muted small">Live Photo: press and hold to play.</div>`;
  else if (it.kind === "pdf") media = phone ? `<img src="/api/thumb/${it.id}" alt="" data-fallback="pdf">` : `<iframe src="${file}" title="Preview"></iframe>`;
  else if (it.kind === "video" && [".mp4", ".mov", ".m4v", ".webm"].includes(ext)) media = `<video controls preload="metadata" poster="/api/thumb/${it.id}?size=large" src="${file}"></video>`;
  else if (it.kind === "audio") media = `<div class="audiopv"><img src="/api/thumb/${it.id}?size=large" alt="" onerror="this.remove()"><audio controls preload="none" src="${file}"></audio></div>`;
  else if (it.kind === "video") media = `<img src="/api/thumb/${it.id}?size=large" alt="" data-fallback="${esc(ext.slice(1))}">`;
  else if ((S.cfg.thumb_exts || []).includes(ext)) media = `<img src="/api/thumb/${it.id}?size=large" alt="" data-fallback="${esc(ext.slice(1))}">`;
  const text = !media && it.text_preview ? `<pre>${esc(it.text_preview)}${it.text_len > 8000 ? "\n…" : ""}</pre>` : "";
  pv.innerHTML = `<header><div class="t">${esc(it.name)}</div><button class="ghost" data-act="closePv" aria-label="Close">${icon("x")}</button></header>
    <div class="body">
      ${media ? `<div class="media">${media}</div>` : text || `<div class="media">${extBadge(it)}</div>`}
      <div class="actions">
        <a href="${file}" target="_blank" rel="noopener"><button class="primary">Open</button></a><a href="${file}?download=true"><button>Download</button></a><button data-act="cd" data-path="${esc(dirOf(it.path))}">Show in folder</button>
        ${(it.kind === "pdf" || it.kind === "image") ? `<button data-act="vision" title="Read the text with the AI vision model">${icon("eye")}${it.ocr_source === "vision" ? "Re-read with AI" : "Read with AI vision"}</button>` : ""}
        ${(it.ext || "").toLowerCase() === ".pdf" && !it.conversion && !["done", "skipped", "queued"].includes(it.ocr_state) ? `<button data-act="searchable" title="Add a text layer so this scan can be searched and copied from anywhere">Make searchable</button>` : ""}
      </div>
      ${it.ocr_state === "queued" ? `<div class="note small">Making this a searchable PDF… (a minute or two)</div>` : ""}
      ${it.ocr_state === "failed" ? `<div class="note small err">Couldn't make it searchable: ${esc(it.ocr_error || "")}</div>` : ""}
      ${it.conversion ? `<div class="note small">Searchable PDF made by OneNAS. The original is kept in <code>${esc(it.conversion.original)}</code>. <button class="sm" data-act="restoreOrig" data-id="${it.conversion.id}">Restore original</button></div>` : ""}
      <div class="details">
        <div class="field span2"><label>Title</label><input data-d="title" value="${esc(it.title || "")}" placeholder="${esc(it.name)}"></div>
        <div class="field"><label>Document type</label><select data-d="doc_type"><option value="">(none)</option>${(S.cfg.doc_types || []).map(t => `<option ${it.doc_type === t ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></div>
        <div class="field"><label>From</label><input data-d="correspondent" value="${esc(it.correspondent || "")}" placeholder="Company or person"></div>
        <div class="field"><label>Amount</label><input data-d="amount" inputmode="decimal" value="${it.amount != null ? esc(it.amount) : ""}" placeholder="0.00"></div>
        <div class="field"><label>Document date</label><input data-d="doc_date" type="date" value="${esc(it.doc_date || "")}"></div>
        <div class="field span2"><label>Ends / due ${dueChip(it.expires)}</label><input data-d="expires" type="date" value="${esc(it.expires || "")}"></div>
      </div>
      ${it.summary !== undefined ? `<div class="field"><label>Summary ${it.locked ? "· edited" : ""}</label><textarea id="pvsum" rows="3" placeholder="No summary yet">${esc(it.summary || "")}</textarea></div>` : ""}
      <div class="field"><label>Category</label><select id="pvcat"><option value="">(none)</option>${S.cfg.categories.map(c => `<option ${it.category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></div>
      <div class="field"><label>Tags</label><div class="tagbox" id="pvtags">${(it.tags || []).map(t => `<span class="chip">${esc(t)}<button data-act="rmTag" data-v="${esc(t)}" aria-label="Remove tag">${icon("x")}</button></span>`).join("")}<input id="pvtag" placeholder="add tag, Enter" enterkeyhint="done"></div></div>
      ${it.locked ? `<div class="small muted">${icon("lock")} You've edited this file, so the AI won't overwrite its tags or category.</div>` : ""}
      ${it.suggestion ? `<div class="note small">Suggested move to <b>${esc(it.suggestion.to_path)}</b>, waiting in <a href="#/review">Review</a>.</div>` : ""}
      <div class="kv">
        <div>Location</div><div>${esc(it.path)}</div>
        <div>Type</div><div>${esc(KIND_LABEL[it.kind] || it.kind || "")} ${esc(ext)}</div>
        <div>Size</div><div>${fmtBytes(it.size)}</div>
        <div>Modified</div><div>${it.mtime ? new Date(it.mtime).toLocaleString() : ""}</div>
        ${cameraRows(it.meta)}${detailRows(it.meta)}
        <div>Status</div><div>${esc(it.status)}${it.ocr_source === "vision" ? " · text read by AI vision" : ""}${it.error ? ` · <span class="err">${esc(it.error)}</span>` : ""}</div>
      </div>
      ${it.copies && it.copies.length ? `<h3>Identical copies (${it.copies.length})</h3>${it.copies.map(c => `<div class="small"><a href="javascript:void 0" data-act="open" data-id="${c.id}">${esc(c.path)}</a></div>`).join("")}` : ""}
      ${media && it.text_preview ? `<h3>Extracted text</h3><pre>${esc(it.text_preview)}${it.text_len > 8000 ? "\n…" : ""}</pre>` : ""}
    </div>`;
  pv.classList.add("open"); pv.setAttribute("aria-hidden", "false");
  $("#pvcat").onchange = e => saveItem({ category: e.target.value });
  $$("[data-d]", pv).forEach(el => el.onchange = () => saveItem({ [el.dataset.d]: el.value.trim() }));
  const sum = $("#pvsum"); if (sum) sum.onchange = e => saveItem({ summary: e.target.value });
  $("#pvtag").onkeydown = e => {
    if (e.key === "Enter" && e.target.value.trim()) { e.preventDefault(); saveItem({ tags: [...(S.current.tags || []), e.target.value.trim()] }, true); }
  };
}
async function saveItem(patch, reopen) {
  await guard(async () => {
    const it = await api("/api/items/" + S.current.id, { method: "PATCH", body: patch });
    S.current = it; toast("Saved");
    const old = S.byId.get(it.id); if (old) Object.assign(old, { tags: it.tags, category: it.category, summary: it.summary, title: it.title, doc_type: it.doc_type, correspondent: it.correspondent, amount: it.amount, doc_date: it.doc_date, expires: it.expires, locked: true });
    const card = $(`#results .it[data-id="${it.id}"]`); if (card && old) card.outerHTML = itemHTML(old);
    if (reopen) { await openPreview(it.id); $("#pvtag")?.focus(); }
  });
}
function closePreview() { const pv = $("#pv"); pv.classList.remove("open"); pv.setAttribute("aria-hidden", "true"); setTimeout(() => { if (!pv.classList.contains("open")) pv.innerHTML = ""; }, 250); }

// ---------------------------------------------------------------- selection & bulk edit
function updateBulk() {
  let bar = $(".bulkbar");
  if (!S.sel.size) { bar?.remove(); return; }
  if (!bar) { bar = document.createElement("div"); bar.className = "bulkbar"; document.body.appendChild(bar); }
  bar.innerHTML = `<strong>${S.sel.size} selected</strong><button class="sm" data-act="bulkAddTag">Add tag</button><button class="sm" data-act="bulkRmTag">Remove tag</button><button class="sm" data-act="bulkCat">Set category</button><button class="sm" data-act="selAll">All on page</button><button class="sm" data-act="selClear">Clear</button>`;
}
async function bulkEdit(body) {
  await guard(async () => {
    await api("/api/items/bulk", { method: "POST", body: { ids: [...S.sel], ...body } });
    toast(`Updated ${S.sel.size} files`); S.sel.clear(); updateBulk(); render();
  });
}
function chooseCategory() {
  return new Promise(res => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal"><h2>Set category</h2><select id="bcat" style="width:100%"><option value="">(none)</option>${S.cfg.categories.map(c => `<option>${esc(c)}</option>`).join("")}</select><div class="actions" style="justify-content:flex-end"><button data-m="cancel">Cancel</button><button class="primary" data-m="ok">Apply</button></div></div>`;
    bg.onclick = e => { const m = e.target.dataset.m; if (e.target === bg || m === "cancel") { bg.remove(); res(null); } if (m === "ok") { const v = $("#bcat").value; bg.remove(); res({ v }); } };
    document.body.appendChild(bg);
  });
}

// ---------------------------------------------------------------- review view
const RV_BY = { to: "Where they'd go", from: "Where they are now", category: "Category" };
const rvKeyLabel = k => k === "" ? (S.rv.by === "category" ? "(no category)" : "(top folder)") : k;
// Review has two tabs: what's waiting, and what was decided (with Undo)
const rvTabs = (tab, n) => `<div class="tabs rvtabs"><a href="javascript:void 0" data-act="rvTab" data-v="queue" class="${tab === "queue" ? "on" : ""}">Waiting${n != null ? ` <span class="badge">${n.toLocaleString()}</span>` : ""}</a><a href="javascript:void 0" data-act="rvTab" data-v="history" class="${tab === "history" ? "on" : ""}">History</a></div>`;
const RV_STATUS = { approved: "Approved", rejected: "Rejected", failed: "Failed" };
async function viewReviewHistory() {
  S.rvh = S.rvh || { status: "", q: "", rows: [], offset: 0 };
  if (!S.rvh.offset || !S.rvh.sel) S.rvh.sel = new Set();
  const d = await api(`/api/suggestions/history?status=${S.rvh.status}&q=${encodeURIComponent(S.rvh.q || "")}&limit=100&offset=${S.rvh.offset}`);
  S.rvh.rows = S.rvh.offset ? S.rvh.rows.concat(d.rows) : d.rows;
  S.rvh.total = d.total;
  const c = d.counts, all = Object.values(c).reduce((t, n) => t + n, 0);
  const undoable = S.rvh.rows.filter(r => r.can_undo), filtered = S.rvh.status || S.rvh.q;
  view().innerHTML = `<h2>Review</h2>${rvTabs("history", S.pending)}
    <div class="toolbar"><label class="small">Show <select data-act="rvhStatus">${[["", `All (${all.toLocaleString()})`], ["approved", `Approved (${(c.approved || 0).toLocaleString()})`], ["rejected", `Rejected (${(c.rejected || 0).toLocaleString()})`], ["failed", `Failed (${(c.failed || 0).toLocaleString()})`]].map(([v, l]) => `<option value="${v}" ${v === S.rvh.status ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <input type="search" class="rvhq" data-act="rvhQ" placeholder="Filter by folder or name" value="${esc(S.rvh.q || "")}" aria-label="Filter History by folder or name">
      <span class="muted small">Undo an approval to move the file back; undo a rejection to see the suggestion again.</span></div>
    ${undoable.length ? `<div class="rvbulk"><label class="small"><input type="checkbox" data-act="rvhAll" ${S.rvh.sel.size && undoable.every(r => S.rvh.sel.has(r.id)) ? "checked" : ""}> Select all shown</label>
      <button class="sm" data-act="rvhUndoSel" ${S.rvh.sel.size ? "" : "disabled"}>Undo selected${S.rvh.sel.size ? ` (${S.rvh.sel.size.toLocaleString()})` : ""}</button>
      <button class="sm" data-act="rvhUndoAll">Undo all ${d.total.toLocaleString()}${filtered ? " matching" : ""}</button></div>` : ""}
    <div class="list">${S.rvh.rows.length ? S.rvh.rows.map(s => `
      <div class="it" data-hid="${s.id}">
        ${s.can_undo ? `<input type="checkbox" class="rvck" data-act="rvhPick" data-id="${s.id}" aria-label="Select" ${S.rvh.sel.has(s.id) ? "checked" : ""}>` : `<span class="rvck"></span>`}
        <div class="tn" data-act="open" data-id="${s.item_id}">${thumbHTML({ id: s.item_id, kind: s.kind, ext: s.ext })}</div>
        <div class="grow"><div class="name"><a href="javascript:void 0" data-act="open" data-id="${s.item_id}">${esc((s.status === "approved" && !s.undone_at ? s.to_path : s.from_path).split("/").pop())}</a></div>
          <div class="path"><span class="rvst ${s.status}">${RV_STATUS[s.status] || esc(s.status)}</span> ${s.decided_at ? new Date(s.decided_at).toLocaleString() : ""}${s.undone_at ? ` · <span class="muted">moved back ${new Date(s.undone_at).toLocaleString()}</span>` : ""}</div>
          <div class="path" style="margin-top:4px">${esc(s.from_path)} → ${esc(s.to_path)}</div>
          ${s.error ? `<div class="err small">${esc(s.error)}</div>` : ""}</div>
        <div>${s.can_undo ? `<button class="sm" data-act="rvUndo" data-id="${s.id}" data-st="${s.status}" data-moved="${s.status === "approved" && !s.undone_at ? 1 : 0}">${s.status === "approved" && !s.undone_at ? "Undo move" : "Back to Review"}</button>` : `<span class="muted small">${s.has_pending ? "Has a newer suggestion" : ""}</span>`}</div>
      </div>`).join("") : `<div class="empty">${filtered ? "Nothing matches." : "No decisions yet."}</div>`}</div>
    ${d.rows.length === 100 ? `<div class="toolbar"><button class="sm" data-act="rvhMore">Show more</button></div>` : ""}`;
}
function rvhBar() {
  const b = $('[data-act="rvhUndoSel"]'); if (!b) return;
  const n = S.rvh.sel.size; b.disabled = !n; b.textContent = `Undo selected${n ? ` (${n.toLocaleString()})` : ""}`;
}
// Undo many History decisions at once. rows: the ones picked (null: everything matching the filter).
function rvhBulk(body, n, rows) {
  return guard(async () => {
    if (!n) return;
    const moves = rows ? rows.filter(r => r.status === "approved" && !r.undone_at).length
      : S.rvh.status === "approved" || !S.rvh.status ? -1 : 0;
    const what = `${n.toLocaleString()} decision${n === 1 ? "" : "s"}`;
    const msg = moves > 0 ? `Undo ${what}? ${moves.toLocaleString()} file${moves === 1 ? "" : "s"} will move back where ${moves === 1 ? "it was" : "they were"}, and everything goes back in Review.`
      : moves < 0 ? `Undo ${what}? Approved files move back where they were, and everything goes back in Review.`
      : `Put ${what} back in Review?`;
    if (!confirm(msg)) return;
    toast("Undoing…");
    const r = await api("/api/suggestions/undo", { method: "POST", body: JSON.stringify(body) });
    toast(`${r.done.toLocaleString()} back in Review${r.moved_back ? `, ${r.moved_back.toLocaleString()} moved back` : ""}${r.skipped ? `. ${r.skipped.toLocaleString()} skipped (${r.why[0].reason})` : ""}.`);
    S.pending = (S.pending || 0) + r.done; renderNav("review");
    S.rvh.offset = 0; S.rvh.sel = new Set(); viewReviewHistory();
  });
}
// Review's filters, as sent to the API (a saved view stores the same things)
const RV_SURE = [["0-1", "Any confidence"], ["0.7-1", "70%+ sure"], ["0.8-1", "80%+ sure"], ["0.9-1", "90%+ sure"], ["0-0.7", "Under 70% sure"], ["0-0.5", "Under 50% sure"]];
const RV_KIND = [["", "All types"], ["document", "Documents"], ["image", "Photos"], ["video", "Videos"], ["other", "Other"]];
const rvFilt = () => ({ min_conf: S.rv.min, max_conf: S.rv.max, kind: S.rv.kind, src: S.rv.src, q: S.rv.q });
const rvQS = (by = true) => Object.entries({ ...(by ? { by: S.rv.by } : {}), ...rvFilt() }).map(([k, v]) => `${k}=${encodeURIComponent(v ?? "")}`).join("&");
const rvFiltered = () => S.rv.min > 0 || S.rv.max < 1 || S.rv.kind || S.rv.src || S.rv.q;
const rvViewMatch = v => (v.by || "to") === S.rv.by && (v.min || 0) === S.rv.min && (v.max ?? 1) === S.rv.max && (v.kind || "") === S.rv.kind && (v.src || "") === S.rv.src && (v.q || "") === S.rv.q;
function rvWhy(s) {
  const rule = /^Rule: /.test(s.reason || "");
  const facts = [s.correspondent, s.doc_type].filter(Boolean).map(esc).join(" · ");
  return `<div class="rvwhy"><span class="rvsrc ${rule ? "rule" : ""}">${rule ? "Rule" : "AI"}</span>
    <span>${rule ? `Matched rule <a href="#/rules">${esc(s.reason.slice(6))}</a>` : esc(s.reason || "No reason given")}${!rule && facts ? ` <span class="muted">(${facts})</span>` : ""}</span>
    <span class="rvconf ${s.confidence < 0.7 ? "low" : ""}">${(s.confidence * 100).toFixed(0)}% sure</span></div>`;
}
// "Always file files like this in <folder>?" shown in place of a Review row
async function rvRulePrompt(id, folder, row, done) {
  if (!row) return;
  let p;
  try { p = await api(`/api/suggestions/${id}/rule?folder=${encodeURIComponent(folder)}`); }
  catch (e) { if (done) row.remove(); else toast(e.message); return; }
  row.classList.add("rvlearn"); if (done) row.dataset.done = "1";
  row.innerHTML = `<div class="grow">${done ? "<b>Moved.</b> " : ""}Always file <b>${esc(p.describe)}</b> in <b>${esc(p.folder)}</b>?
      <div class="small muted">${p.waiting ? `${p.waiting.toLocaleString()} more waiting in Review would go there too. ` : ""}You can change or delete it in Rules.</div></div>
    <div class="row"><button class="sm primary" data-act="rvMakeRule" data-id="${id}" data-folder="${esc(p.folder)}">Make a rule</button><button class="sm" data-act="rvLearnNo">${done ? "No thanks" : "Cancel"}</button></div>`;
}
async function viewReview() {
  S.rv = { by: "to", min: 0, max: 1, kind: "", src: "", q: "", key: null, tab: "queue", ...(S.rv || {}) };
  if (S.rv.tab === "history") return viewReviewHistory();
  const q = rvQS();
  const [g, rows, views] = await Promise.all([api(`/api/suggestions/groups?${q}`),
    api(S.rv.key !== null ? `/api/suggestions?${q}&key=${encodeURIComponent(S.rv.key)}&limit=500` : `/api/suggestions?${rvQS(false)}&limit=200`),
    S.rvViews ? Promise.resolve(S.rvViews) : api("/api/review/views")]);
  S.rvViews = views;
  S.pending = g.total; renderNav("review");
  const shown = g.groups.reduce((t, x) => t + x.n, 0), active = views.find(rvViewMatch);
  view().innerHTML = `<h2>Review</h2>${rvTabs("queue", g.total)}
    <div class="rvviews"><button class="chip ${!rvFiltered() && S.rv.by === "to" ? "on" : ""}" data-act="rvView" data-i="-1">Everything</button>
      ${views.map((v, i) => `<span class="chip ${v === active ? "on" : ""}"><a href="javascript:void 0" data-act="rvView" data-i="${i}">${esc(v.name)}</a><button class="x" data-act="rvViewDel" data-i="${i}" aria-label="Delete view ${esc(v.name)}">×</button></span>`).join("")}
      ${rvFiltered() && !active ? `<button class="chip add" data-act="rvViewSave">+ Save this view</button>` : ""}</div>
    <div class="toolbar rvfilters"><label class="small">Group by <select data-act="rvBy">${Object.entries(RV_BY).map(([k, v]) => `<option value="${k}" ${k === S.rv.by ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <select data-act="rvSure" aria-label="Confidence">${RV_SURE.map(([v, l]) => `<option value="${v}" ${v === `${S.rv.min}-${S.rv.max}` ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select data-act="rvKind" aria-label="Type">${RV_KIND.map(([v, l]) => `<option value="${v}" ${v === S.rv.kind ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input type="search" data-act="rvSrc" placeholder="In folder…" value="${esc(S.rv.src)}" aria-label="Only files in a folder">
      <input type="search" data-act="rvQ" placeholder="Name contains…" value="${esc(S.rv.q)}" aria-label="Only names containing"></div>
    <div class="toolbar"><span class="muted small">${g.total.toLocaleString()} waiting${rvFiltered() ? ` · ${shown.toLocaleString()} match these filters` : ""}. Nothing moves until you approve it, and every move can be undone in History.</span>
      ${shown ? `<button class="sm right" data-act="rvEverything">Approve all ${shown.toLocaleString()} shown</button>` : ""}</div>
    ${g.groups.length ? `<div class="card rvgroups"><table>${g.groups.map(x => `<tr class="${x.key === S.rv.key ? "on" : ""}">
        <td><a href="javascript:void 0" data-act="rvShow" data-k="${esc(x.key)}"><b>${esc(rvKeyLabel(x.key))}</b></a><div class="muted small">${esc((x.examples || []).join(", "))}</div></td>
        <td class="small">${x.n.toLocaleString()} file${x.n === 1 ? "" : "s"}<div class="muted">${Math.round(x.avg_conf * 100)}% sure</div></td>
        <td class="rvact"><div class="row" style="justify-content:flex-end"><button class="sm primary" data-act="rvGroup" data-v="approve" data-k="${esc(x.key)}" data-n="${x.n}">Approve ${x.n.toLocaleString()}</button><button class="sm" data-act="rvGroup" data-v="reject" data-k="${esc(x.key)}" data-n="${x.n}">Reject</button></div></td></tr>`).join("")}</table>
      ${g.groups.length >= 200 ? '<div class="muted small">Showing the 200 biggest groups.</div>' : ""}</div>` : ""}
    <div class="toolbar"><b>${S.rv.key !== null ? `${esc(rvKeyLabel(S.rv.key))} <a class="small" href="javascript:void 0" data-act="rvShow" data-k="__all__">show all</a>` : `Most confident first${g.total > rows.length ? ` (top ${rows.length})` : ""}`}</b>
      <button class="sm" data-act="rvAll">Select all</button><button class="sm primary" data-act="rvBulk" data-v="approve">Approve selected</button><button class="sm" data-act="rvBulk" data-v="reject">Reject selected</button></div>
    <div class="list">${rows.length ? rows.map(s => `
      <div class="it" data-sid="${s.id}">
        <input type="checkbox" class="ck rvck" value="${s.id}">
        <div class="tn" data-act="open" data-id="${s.item_id}">${thumbHTML({ id: s.item_id, kind: s.kind, ext: s.ext })}</div>
        <div class="grow"><div class="name"><a href="javascript:void 0" data-act="open" data-id="${s.item_id}">${esc(s.from_path.split("/").pop())}</a></div>
          ${s.summary ? `<div class="sum">${esc(s.summary)}</div>` : ""}
          <div class="path" style="margin-top:6px">From ${esc(s.from_path)}</div>
          <div class="row" style="margin-top:4px"><span class="small muted">To</span><input class="grow rvto" data-id="${s.id}" data-orig="${esc(s.to_path)}" value="${esc(s.to_path)}" list="folderlist"></div>
          ${rvWhy(s)}</div>
        <div class="row wrap" style="flex-direction:column"><button class="sm primary" data-act="rvOne" data-v="approve" data-id="${s.id}">Approve</button><button class="sm" data-act="rvOne" data-v="reject" data-id="${s.id}">Reject</button>
          <button class="sm ghost" data-act="rvRule" data-id="${s.id}" title="Always file files like this here">Make a rule</button></div>
      </div>`).join("") : `<div class="empty">Nothing waiting for review.</div>`}</div>`;
  ensureFolderList();
}

// ---------------------------------------------------------------- duplicates view
async function viewDupes() {
  const d = await api("/api/duplicates?limit=100");
  view().innerHTML = `<h2>Duplicates</h2>
    <div class="card"><b>${d.total_groups.toLocaleString()}</b> sets of identical files · <b>${fmtBytes(d.total_wasted)}</b> reclaimable.
      <div class="small muted" style="margin-top:4px">Extra copies move to a <code>_to_delete</code> folder in your share. Nothing is deleted. Empty that folder yourself when you're sure, or undo from History.</div></div>
    ${d.groups.length ? `<div class="toolbar"><button class="sm" data-act="dupAuto">Keep oldest copy in every set below</button></div>` : ""}
    <div id="dgroups">${d.groups.map(g => `
      <div class="card dgroup" data-hash="${esc(g.hash)}">
        <div class="row"><b>${g.copies} copies</b><span class="muted">${fmtBytes(g.size)} each</span><button class="sm right" data-act="dupResolve" data-hash="${esc(g.hash)}">Move extras to _to_delete</button></div>
        ${g.files.map((f, i) => `<label class="row" style="margin-top:6px"><input type="radio" name="k-${esc(g.hash)}" value="${f.id}" ${i === 0 ? "checked" : ""}>
          <span class="grow path" style="color:var(--ink)">${esc(f.path)}</span><span class="small muted">${fmtDate(f.mtime)}</span>
          <a href="javascript:void 0" class="small" data-act="open" data-id="${f.id}">view</a></label>`).join("")}
        <div class="small muted" style="margin-top:6px">The selected copy is kept.</div>
      </div>`).join("") || `<div class="empty">No duplicates found (files are hashed as they're processed).</div>`}</div>`;
  S.dupes = Object.fromEntries(d.groups.map(g => [g.hash, g]));
}
async function resolveGroup(hash) {
  const g = S.dupes[hash]; const keep = Number($(`input[name="k-${CSS.escape(hash)}"]:checked`).value);
  const res = await api("/api/duplicates/resolve", { method: "POST", body: { keep_id: keep, remove_ids: g.files.map(f => f.id).filter(id => id !== keep) } });
  $(`.dgroup[data-hash="${CSS.escape(hash)}"]`)?.remove();
  return res;
}

// ---------------------------------------------------------------- rules view
async function viewRules() {
  const rows = await api("/api/rules");
  const desc = r => {
    const what = r.match_type === "ext" ? `extension is ${esc(r.pattern)}` : `${{ any: "name, path or text", name: "name", path: "path", text: "text" }[r.field]} ${r.match_type === "regex" ? "matches" : "contains"} <b>${esc(r.pattern)}</b>`;
    const then = [r.set_category && `category <b>${esc(r.set_category)}</b>`, r.add_tags.length && `tags ${r.add_tags.map(t => "#" + esc(t)).join(" ")}`, r.target_folder && `file into <b>${esc(r.target_folder)}</b>`].filter(Boolean).join(", ");
    return `If ${what} → ${then || "nothing"}`;
  };
  view().innerHTML = `<h2>Filing rules</h2>
    <div class="toolbar"><button class="primary" data-act="ruleEdit">New rule</button><span class="muted small">Rules run before the AI and win over it. Moves still wait in Review.</span></div>
    ${rows.map(r => `<div class="card"><div class="row wrap">
      <button class="toggle ${r.enabled ? "on" : ""}" data-act="ruleToggle" data-id="${r.id}" aria-label="Enabled"></button>
      <b class="grow">${esc(r.name)}</b>
      <button class="sm" data-act="ruleApply" data-id="${r.id}">Apply to existing files</button><button class="sm" data-act="ruleEdit" data-id="${r.id}">Edit</button><button class="sm danger" data-act="ruleDel" data-id="${r.id}">Delete</button></div>
      <div class="small" style="margin-top:6px">${desc(r)}</div></div>`).join("") || `<div class="empty">No rules yet. Example: if the text contains "electric company", file into Bills/Utilities and tag #utility.</div>`}`;
  S.rules = Object.fromEntries(rows.map(r => [r.id, r]));
}
function ruleForm(r = {}) {
  ensureFolderList();
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<form class="modal" id="rform"><h2>${r.id ? "Edit rule" : "New rule"}</h2>
    <div class="field"><label>Name</label><input name="name" value="${esc(r.name || "")}" placeholder="Electric bills" required></div>
    <div class="grid2"><div class="field"><label>Look in</label><select name="field">${[["any", "Name, path or text"], ["name", "File name"], ["path", "Folder path"], ["text", "Document text"]].map(([v, l]) => `<option value="${v}" ${r.field === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label>Match</label><select name="match_type">${[["contains", "Contains"], ["regex", "Regex"], ["ext", "File extension(s)"]].map(([v, l]) => `<option value="${v}" ${r.match_type === v ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>
    <div class="field"><label>Pattern</label><input name="pattern" value="${esc(r.pattern || "")}" placeholder="power company   ·   or   pdf, docx" required></div>
    <div class="grid2"><div class="field"><label>Set category</label><select name="set_category"><option value="">(leave as is)</option>${S.cfg.categories.map(c => `<option ${r.set_category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></div>
      <div class="field"><label>Add tags (comma separated)</label><input name="add_tags" value="${esc((r.add_tags || []).join(", "))}" placeholder="utility, bills"></div></div>
    <div class="field"><label>File into folder (optional, goes to Review)</label><input name="target_folder" list="folderlist" value="${esc(r.target_folder || "")}" placeholder="Bills/Utilities"></div>
    <div class="field"><label>Priority (lower runs first)</label><input name="priority" type="number" value="${r.priority || 100}"></div>
    <div class="note small" id="rtest">Type a pattern to see how many files match.</div>
    <div class="actions" style="justify-content:flex-end"><button type="button" data-m="cancel">Cancel</button><button class="primary">Save rule</button></div></form>`;
  document.body.appendChild(bg);
  const form = $("#rform");
  const body = () => { const f = new FormData(form); const o = Object.fromEntries(f); o.add_tags = (o.add_tags || "").split(",").map(s => s.trim()).filter(Boolean); o.enabled = r.enabled ?? true; return o; };
  const test = debounce(async () => {
    if (!form.pattern.value.trim()) return;
    try {
      const t = await api("/api/rules/test", { method: "POST", body: body() });
      $("#rtest").innerHTML = `Matches <b>${t.matched.toLocaleString()}</b> files${t.sample.length ? `<div class="sample">${t.sample.map(s => esc(s.path)).join("<br>")}</div>` : ""}`;
    } catch (e) { $("#rtest").innerHTML = `<span class="err">${esc(e.message)}</span>`; }
  }, 400);
  form.oninput = test; test();
  bg.onclick = e => { if (e.target === bg || e.target.dataset.m === "cancel") bg.remove(); };
  form.onsubmit = async e => {
    e.preventDefault();
    await guard(async () => {
      await api(r.id ? `/api/rules/${r.id}` : "/api/rules", { method: r.id ? "PUT" : "POST", body: body() });
      bg.remove(); toast("Rule saved. It applies to newly tagged files; use Apply to run it on existing ones."); viewRules();
    });
  };
}

// ---------------------------------------------------------------- history & status
async function viewHistory() {
  const rows = await api("/api/moves");
  view().innerHTML = `<h2>History</h2>${rows.length ? `<div class="card" style="overflow:auto"><table><tr><th>When</th><th>From</th><th>To</th><th></th></tr>${rows.map(m => `
    <tr><td class="small">${new Date(m.moved_at).toLocaleString()}</td><td class="small">${esc(m.from_path)}</td><td class="small">${esc(m.to_path)}</td>
    <td>${m.undone_at ? '<span class="muted small">undone</span>' : `<button class="sm" data-act="undo" data-id="${m.id}">Undo</button>`}</td></tr>`).join("")}</table></div>` : `<div class="empty">No files moved yet.</div>`}`;
}
async function viewStatus() {
  const [s, ib, bk] = await Promise.all([api("/api/stats"), api("/api/intake").catch(() => null), api("/api/backups").catch(() => null)]);
  const by = Object.fromEntries(s.status.map(x => [x.status, x.n]));
  const total = s.status.reduce((t, x) => t + x.n, 0), bytes = Number(s.totals.bytes);
  const maxK = Math.max(1, ...s.kinds.map(k => Number(k.bytes)));
  S.pending = s.pending; renderNav("status");
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Status</h2><button class="primary right" data-act="scan">Scan now</button></div>
    <div class="stats">
      <div class="card stat"><div class="muted">Indexed</div><div class="v">${total.toLocaleString()}</div><div class="muted">${fmtBytes(bytes)}</div></div>
      <div class="card stat"><div class="muted">Fully processed</div><div class="v">${(by.done || 0).toLocaleString()}</div><div class="muted">${(by.new || 0).toLocaleString()} to extract · ${(by.extracted || 0).toLocaleString()} to tag</div></div>
      <div class="card stat"><div class="muted">Waiting for review</div><div class="v">${s.pending}</div><div class="muted"><a href="#/review">Review now</a></div></div>
      <div class="card stat"><div class="muted">AI (Ollama)</div><div class="v">${s.state.ollama_ok === "0" ? '<span class="err">Offline</span>' : "OK"}</div><div class="muted small">Last scan ${s.state.last_scan ? new Date(s.state.last_scan).toLocaleString() : "never"}${s.state.scan_running === "1" ? " · scanning" : ""}</div></div>
    </div>
    <div class="card"><b>Connections</b><div style="margin-top:4px">Immich: ${s.immich ? "connected" : '<span class="muted">not configured</span>'}</div></div>
    ${ib ? intakeCard(ib) : ""}
    ${bk ? backupCard(bk) : ""}
    <div class="card"><b>Key details</b> <span class="muted small">(title, type, sender, amount, dates)</span>
      <div class="small" style="margin-top:4px">${s.due_30 ? `<a href="#/deadlines">${s.due_30} things due or ending in the next 30 days</a> · ` : ""}${s.missing_details ? `${s.missing_details.toLocaleString()} documents were read before key details existed. <button class="sm" data-act="reprocess" data-scope="missing_details">Extract them now</button>` : "All documents have key details."}
      ${by.error ? ` · <button class="sm" data-act="reprocess" data-scope="errors">Retry ${by.error.toLocaleString()} errors</button>` : ""}</div></div>
    <div class="card"><b>Storage by type</b>${s.kinds.map(k => `<div class="bar-row"><span>${esc(KIND_LABEL[k.kind] || k.kind)}</span><span class="b"><i style="width:${(Number(k.bytes) / maxK * 100).toFixed(1)}%"></i></span><span class="small muted">${fmtBytes(k.bytes)}</span></div>`).join("")}</div>
    <div class="card"><b>Categories</b><table>${s.categories.map(c => `<tr><td><a href="#/search?category=${encodeURIComponent(c.category === "(untagged)" ? "__none__" : c.category)}">${esc(c.category)}</a></td><td>${c.n.toLocaleString()}</td></tr>`).join("")}</table></div>
    ${s.errors.length ? `<div class="card"><b>Recent errors</b> <span class="muted">(${(by.error || 0).toLocaleString()} total)</span><table>${s.errors.map(e => `<tr><td class="small">${esc(e.path)}</td><td class="small err">${esc(e.error)}</td></tr>`).join("")}</table></div>` : ""}`;
}


// OneNAS's own backups (the database and .env), made by the backup container
function backupCard(b) {
  const st = b.status || {}, last = b.files[0];
  const when = d => new Date(d).toLocaleString();
  const head = !b.online ? '<span class="err small">· backup service not running (run install.sh on the NAS once to add it)</span>'
    : st.state === "running" ? '<span class="small muted">· backing up now…</span>'
    : st.state === "failed" ? `<span class="err small">· last backup failed: ${esc(st.message || "")}</span>` : "";
  const age = last ? (Date.now() - new Date(`${last.day}T${last.time}`).getTime()) / 864e5 : null;
  return `<div class="card"><b>Backups of OneNAS</b> ${head}
    <div class="small" style="margin-top:4px">${last
      ? `Last: <b>${esc(last.day)} ${esc(last.time)}</b> (${fmtBytes(last.bytes)})${age > 2 ? ' <span class="err">· more than 2 days old</span>' : ""} · ${b.count} kept (newest ${b.keep}), ${fmtBytes(b.total_bytes)} in all`
      : "No backups yet."} ${b.online ? '<button class="sm" data-act="backupNow">Back up now</button>' : ""}</div>
    <div class="muted small" style="margin-top:4px">Every night at ${esc(String(b.hour))}:00: OneNAS's database (tags, summaries, filing history, settings) and its <code>.env</code>, into ${esc(b.dir)}. Your files aren't copied. Set <code>BACKUP_DIR</code> in <code>.env</code> to another disk so a failed drive can't take them too.${st.at && st.state === "done" ? ` Last run ${when(st.at)}.` : ""}</div></div>`;
}

function intakeCard(ib) {
  const o = ib.ocr || {};
  const inbox = ib.inbox ? `<a href="#/browse/${ib.inbox.split("/").map(encodeURIComponent).join("/")}">${esc(ib.inbox)}</a>: ${ib.in_inbox.toLocaleString()} file${ib.in_inbox === 1 ? "" : "s"} waiting${ib.auto_file ? " · auto-filing on" : ""}` : '<span class="muted">Inbox off</span>';
  const mail = !ib.mail_enabled ? '<span class="muted">Email import off</span>'
    : `Email: ${ib.mail_files.toLocaleString()} attachment${ib.mail_files === 1 ? "" : "s"} from ${ib.mail_emails.toLocaleString()} email${ib.mail_emails === 1 ? "" : "s"} · ${ib.mail_last ? "checked " + new Date(ib.mail_last).toLocaleString() : "not checked yet"} <button class="sm" data-act="mailCheck">Check now</button>${ib.mail_error ? `<div class="err small">${esc(ib.mail_error)}</div>` : ""}`;
  const pdf = `Searchable PDFs: ${(o.done || 0).toLocaleString()} made${o.queued ? ` · ${o.queued.toLocaleString()} in line` : ""}${o.failed ? ` · <span class="err">${o.failed} failed</span>` : ""}${ib.pdf_unchecked ? ` · <button class="sm" data-act="searchableAll">Check ${ib.pdf_unchecked.toLocaleString()} PDFs for scans</button>` : ""}`;
  return `<div class="card"><b>Inbox</b> ${ib.online ? "" : '<span class="err small">· intake container not running</span>'}
    <div class="small" style="margin-top:4px;line-height:1.9">${inbox}<br>${mail}<br>${pdf}</div></div>`;
}



// ---------------------------------------------------------------- analytics
// Charts follow one rule set: single-hue ranked bars, a segmented bar for "what's using the space"
// (fixed color per group), values in text ink beside the marks, hover tooltips, and a table view.
const GROUP_SLOT = { "Your files": 1, "Photo library": 2, "Backups": 3, "Apps (Docker)": 4, "Recycle bin": 5, "System & other": 6 };
const ago = t => { if (!t) return "never"; const s = (Date.now() - (typeof t === "number" ? t * 1000 : new Date(t))) / 1000;
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : Math.round(s / 86400) === 1 ? "1 day ago" : `${Math.round(s / 86400)} days ago`; };
const pct = (a, b) => b ? (a / b * 100) : 0;
function vizCard(title, sub, body, tableRows, cols) {
  const id = "t" + Math.random().toString(36).slice(2, 8);
  return `<div class="card viz"><div class="viz-head"><div><b>${title}</b>${sub ? `<div class="small muted">${sub}</div>` : ""}</div>
    ${tableRows ? `<button class="sm ghost" data-act="vizTable" data-t="${id}">Table</button>` : ""}</div>${body}
    ${tableRows ? `<div class="viz-table hidden" id="${id}"><table><tr>${cols.map(c => `<th>${c}</th>`).join("")}</tr>${tableRows.map(r => `<tr>${r.map((v, i) => `<td class="${i ? "num" : ""}">${v}</td>`).join("")}</tr>`).join("")}</table></div>` : ""}</div>`;
}
function hbars(rows, opts = {}) {
  const max = Math.max(1, ...rows.map(r => Number(r.value)));
  return `<div class="hbars">${rows.map(r => `<div class="hb" tabindex="0" data-tip="${esc(r.tip || "")}">
      <div class="hb-l" title="${esc(r.label)}">${r.href ? `<a href="${r.href}">${esc(r.label)}</a>` : esc(r.label)}</div>
      <div class="hb-t"><i style="width:${Math.max(0.6, Number(r.value) / max * 100)}%"></i><span>${esc(r.text)}</span></div></div>`).join("")}</div>`;
}
function segbar(groups, total) {
  const parts = groups.filter(g => g.bytes > 0);
  const free = Math.max(0, total - parts.reduce((t, g) => t + g.bytes, 0));
  const all = [...parts, ...(free ? [{ name: "Free", bytes: free, free: true }] : [])];
  return `<div class="segbar">${all.map(g => { const p = pct(g.bytes, total);
      return `<i class="${g.free ? "free" : "s" + GROUP_SLOT[g.name]}" style="flex-grow:${g.bytes}" tabindex="0" data-tip="${esc(`${g.name}: ${fmtBytes(g.bytes)} (${p.toFixed(1)}%)`)}">${p >= 9 ? `<span>${Math.round(p)}%</span>` : ""}</i>`; }).join("")}</div>
    <div class="seglegend">${all.map(g => `<span><b class="sw ${g.free ? "free" : "s" + GROUP_SLOT[g.name]}"></b>${esc(g.name)} <span class="muted">${fmtBytes(g.bytes)}</span></span>`).join("")}</div>`;
}
function columns(rows) {
  const max = Math.max(1, ...rows.map(r => r.value));
  const every = Math.ceil(rows.length / 12);
  return `<div class="cols">${rows.map((r, i) => `<div class="col" tabindex="0" data-tip="${esc(r.tip)}"><div class="col-t"><i style="height:${Math.max(1, r.value / max * 100)}%"></i></div>
    <div class="col-l">${i % every === 0 || i === rows.length - 1 ? esc(r.label) : ""}</div></div>`).join("")}</div>`;
}
function lineChart(points) {   // points: [{x: Date, y: bytes}]
  const W = 600, H = 180, P = { l: 52, r: 12, t: 10, b: 22 };
  const xs = points.map(p => +p.x), ys = points.map(p => p.y);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y1 = Math.max(...ys) * 1.05, y0 = 0;
  const X = v => P.l + (v - x0) / Math.max(1, x1 - x0) * (W - P.l - P.r), Y = v => H - P.b - (v - y0) / Math.max(1, y1 - y0) * (H - P.t - P.b);
  const d = points.map((p, i) => `${i ? "L" : "M"}${X(+p.x).toFixed(1)},${Y(p.y).toFixed(1)}`).join("");
  const ticks = [0, 0.5, 1].map(f => y0 + f * (y1 - y0));
  return `<svg class="line" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" data-pts='${JSON.stringify(points.map(p => [X(+p.x), Y(p.y), p.x.toLocaleDateString(), fmtBytes(p.y)]))}'>
    ${ticks.map(t => `<line class="grid" x1="${P.l}" x2="${W - P.r}" y1="${Y(t)}" y2="${Y(t)}"/><text class="ax" x="${P.l - 6}" y="${Y(t) + 4}" text-anchor="end">${fmtBytes(t)}</text>`).join("")}
    <path class="area" d="${d}L${X(x1)},${Y(0)}L${X(x0)},${Y(0)}Z"/><path class="ln" d="${d}"/>
    <text class="ax" x="${P.l}" y="${H - 4}">${points[0].x.toLocaleDateString()}</text><text class="ax" x="${W - P.r}" y="${H - 4}" text-anchor="end">${points[points.length - 1].x.toLocaleDateString()}</text>
    <line class="xh hidden" y1="${P.t}" y2="${H - P.b}"/><circle class="dot hidden" r="4.5"/></svg>`;
}
function statusChip(b) {
  if (!b.status) return `<span class="small muted">changed ${ago(b.last)}</span>`;
  const [ic, word] = { good: ["✓", "Up to date"], warning: ["!", "Getting old"], serious: ["✕", "Overdue"] }[b.status];
  return `<span class="chipst ${b.status}"><b>${ic}</b>${word} · last ${ago(b.last)}</span>`;
}
const BACKUP_ICON = { "Time Machine": "🕘", "Windows File History": "🪟", "Windows system image": "🪟", "iPhone / iPad": "📱", "Carbon Copy Cloner": "🧬", "Folder backup": "🗂️" };

async function viewAnalytics() {
  renderNav("analytics");
  view().innerHTML = `<div class="empty">Crunching numbers…</div>`;
  const a = await api("/api/analytics");
  const ix = a.index, v = a.volume, t = ix.totals;
  const disk = v && v.disk;
  const hero = disk ? (() => { const used = pct(disk.used, disk.total);
      return `<div class="card viz hero"><div class="row wrap" style="justify-content:space-between;align-items:flex-end;gap:12px">
        <div><div class="muted small">Used on this NAS</div><div class="hero-n">${fmtBytes(disk.used)}</div>
          <div class="muted">of ${fmtBytes(disk.total)} · <b>${fmtBytes(disk.free)}</b> free</div></div>
        <div class="small muted" style="text-align:right">${a.running ? "Measuring now…" : `Measured ${ago(v.at)}${v.seconds ? ` in ${Math.round(v.seconds / 60) || "<1"} min` : ""}`}<br>
          <button class="sm" data-act="anScan" ${a.running ? "disabled" : ""}>Measure again</button></div></div>
        <div class="meter ${used > 90 ? "serious" : used > 80 ? "warning" : ""}" tabindex="0" data-tip="${used.toFixed(1)}% used"><i style="width:${used}%"></i></div>
        ${used > 80 ? `<div class="small" style="margin-top:6px"><span class="chipst ${used > 90 ? "serious" : "warning"}"><b>!</b>${used > 90 ? "Almost full" : "Getting full"}</span></div>` : ""}
        <h3 style="margin:18px 0 8px">What's using the space</h3>${segbar(v.groups, disk.total)}
        ${!v.whole_volume ? `<div class="small muted" style="margin-top:8px">Only your OneNAS folder is measured. Update OneNAS (it adds a read-only view of the whole volume) to include Immich, apps and backups stored elsewhere.</div>` : ""}
        ${v.truncated ? `<div class="small muted" style="margin-top:8px">The volume is very large, so this measurement stopped early; numbers are a lower bound.</div>` : ""}</div>`; })()
    : `<div class="card viz hero"><b>Measuring your NAS…</b><div class="small muted" style="margin-top:4px">The first full measurement runs in the background and can take a while on a big NAS. Indexed files are shown below in the meantime.</div>
        <button class="sm" style="margin-top:8px" data-act="anScan" ${a.running ? "disabled" : ""}>${a.running ? "Measuring…" : "Measure now"}</button></div>`;

  const c = ix.cleanup;
  const tiles = [
    ["Indexed files", Number(t.files).toLocaleString(), fmtBytes(t.bytes)],
    ["Duplicates", fmtBytes(c.duplicates.bytes), `${Number(c.duplicates.files).toLocaleString()} extra copies`, "#/dupes"],
    ["Recycle bin", v ? fmtBytes(v.recycle) : "–", "deleted, not yet emptied"],
    ["Backups", v ? String(v.backups.length) : "–", v && v.backups.length ? fmtBytes(v.backups.reduce((s, b) => s + b.bytes, 0)) : "none found"],
  ].map(([k, val, sub, href]) => `<div class="card stat"><div class="muted">${k}</div><div class="v">${val}</div><div class="muted small">${href ? `<a href="${href}">${sub}</a>` : sub}</div></div>`).join("");

  const backups = v && v.backups.length ? `<div class="card viz"><div class="viz-head"><div><b>Backups</b><div class="small muted">Found on the NAS. Scheduled backups older than ${a.backup_warn_days} days are flagged.</div></div></div>
      ${v.backups.map(b => `<div class="bk"><div class="bk-i">${BACKUP_ICON[b.kind] || "🗂️"}</div><div class="grow" style="min-width:0"><b>${esc(b.name)}</b> <span class="muted small">${esc(b.kind)}${b.snapshots ? ` · ${b.snapshots} backups kept` : ""}</span>
        <div class="small muted ellip" title="${esc(b.path)}">${esc(b.path)}</div></div><div style="text-align:right"><div><b>${fmtBytes(b.bytes)}</b></div>${statusChip(b)}</div></div>`).join("")}</div>`
    : v ? `<div class="card viz"><b>Backups</b><div class="small muted" style="margin-top:4px">No backups found on this NAS. Mac Time Machine, Windows File History, iPhone backups and folders named "Backup" show up here automatically. To back up a Mac: on the NAS, turn on Time Machine for a shared folder; on the Mac, System Settings → General → Time Machine → Add Backup Disk.</div></div>` : "";

  const cleanup = [
    [c.duplicates.bytes, "Duplicate files", `${Number(c.duplicates.files).toLocaleString()} extra copies of files you already have`, "#/dupes", "Review duplicates"],
    [v ? v.recycle : 0, "Recycle bin", "Files deleted over the network but still taking space", "", ""],
    [c.installers.bytes, "Installers and disk images", `${Number(c.installers.files).toLocaleString()} .dmg, .exe, .iso and similar files`, "#/search?ext=" + encodeURIComponent(".dmg,.pkg,.exe,.msi,.iso"), "Show them"],
    [c.big_videos.bytes, "Large videos (over 1 GB)", `${Number(c.big_videos.files).toLocaleString()} videos`, "#/search?kind=video&sort=size", "Show them"],
    [c.old.bytes, "Not changed in 5+ years", `${Number(c.old.files).toLocaleString()} files: good candidates for an archive drive`, "", ""],
    [v ? v.thumb_cache : 0, "Thumbnail caches", "Made by the NAS's own apps; safe, rebuilt if removed", "", ""],
  ].filter(r => r[0] > 0).sort((x, y) => y[0] - x[0]);
  const cleanupCard = cleanup.length ? `<div class="card viz"><div class="viz-head"><div><b>Where you could free space</b><div class="small muted">Nothing is deleted from here; this just points the way.</div></div></div>
    ${cleanup.map(([b, title, sub, href, cta]) => `<div class="bk"><div class="grow" style="min-width:0"><b>${title}</b><div class="small muted">${sub}</div></div><div style="text-align:right"><b>${fmtBytes(b)}</b>${href ? `<div class="small"><a href="${href}">${cta}</a></div>` : ""}</div></div>`).join("")}</div>` : "";

  const kinds = ix.kinds.filter(k => Number(k.bytes) > 0).map(k => ({ label: KIND_LABEL[k.kind] || k.kind, value: Number(k.bytes), text: fmtBytes(k.bytes), tip: `${KIND_LABEL[k.kind] || k.kind}: ${fmtBytes(k.bytes)} in ${Number(k.files).toLocaleString()} files`, href: `#/search?kind=${encodeURIComponent(k.kind)}` }));
  const exts = ix.exts.map(e => ({ label: e.ext, value: Number(e.bytes), text: fmtBytes(e.bytes), tip: `${e.ext}: ${fmtBytes(e.bytes)} in ${Number(e.files).toLocaleString()} files` }));
  const volFolders = v ? v.folders.slice(0, 15) : null;
  const folders = (volFolders || ix.subfolders).map(f => ({ label: f.path, value: Number(f.bytes), text: fmtBytes(f.bytes), tip: `${f.path}: ${fmtBytes(f.bytes)} · ${Number(f.files).toLocaleString()} files` }));
  const years = ix.years.map(y => ({ label: String(y.year), value: Number(y.bytes), tip: `${y.year}: ${fmtBytes(y.bytes)} in ${Number(y.files).toLocaleString()} files` }));
  const cams = ix.cameras.map(k => ({ label: k.camera || "Unknown", value: Number(k.files), text: Number(k.files).toLocaleString(), tip: `${k.camera}: ${Number(k.files).toLocaleString()} photos${Number(k.raw) ? ` (${Number(k.raw).toLocaleString()} RAW)` : ""}, ${fmtBytes(k.bytes)}` }));
  const hist = ix.history.map(h => ({ x: new Date(h.day), y: Number(h.used) }));

  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Analytics</h2></div>
    ${hero}<div class="stats">${tiles}</div>
    <div class="vgrid">${backups}${cleanupCard}
      ${vizCard("By file type", "Space used by each kind of file OneNAS has indexed", hbars(kinds), kinds.map(k => [esc(k.label), k.text]), ["Type", "Size"])}
      ${vizCard("Biggest folders", volFolders ? "Across the whole NAS" : "In your OneNAS folder", hbars(folders), folders.map(f => [esc(f.label), f.text]), ["Folder", "Size"])}
      ${vizCard("By file extension", "Top 15 by size", hbars(exts), exts.map(e => [esc(e.label), e.text]), ["Extension", "Size"])}
      ${years.length ? vizCard("By age", "Size of files by the year they were last changed", columns(years), years.map(y => [y.label, fmtBytes(y.value)]), ["Year", "Size"]) : ""}
      ${vizCard("Used space over time", hist.length < 2 ? "Builds up as OneNAS measures once a day" : `${hist[0].x.toLocaleDateString()} to today`,
          hist.length >= 2 ? lineChart(hist) : `<div class="small muted" style="padding:20px 0">Check back tomorrow: the line starts once there are two days of measurements.</div>`,
          hist.length ? hist.map(h => [h.x.toLocaleDateString(), fmtBytes(h.y)]) : null, ["Day", "Used"])}
      ${cams.length ? vizCard("Cameras", "Photos with camera details, by camera", hbars(cams), cams.map(k => [esc(k.label), k.text]), ["Camera", "Photos"]) : ""}
      ${vizCard("Largest files", "", `<div class="lf">${ix.largest.map(f => `<a href="javascript:void 0" data-act="open" data-id="${f.id}" class="lf-r"><span class="ellip" title="${esc(f.path)}">${esc(f.name)}<span class="muted small"> · ${esc(dirOf(f.path) || "/")}</span></span><b>${fmtBytes(f.size)}</b></a>`).join("")}</div>`)}
    </div>`;
  wireViz();
  if (a.running) { clearTimeout(S.anPoll); S.anPoll = setTimeout(() => parseHash().route === "analytics" && viewAnalytics(), 15000); }
}
function wireViz() {
  let tip = $("#vtip"); if (!tip) { tip = document.createElement("div"); tip.id = "vtip"; tip.className = "vtip hidden"; document.body.appendChild(tip); }
  const show = (el, x, y) => { const t = el.dataset.tip; if (!t) return; tip.textContent = t; tip.classList.remove("hidden");
    const r = tip.getBoundingClientRect(); tip.style.left = Math.min(innerWidth - r.width - 8, x + 12) + "px"; tip.style.top = Math.max(8, y - r.height - 12) + "px"; };
  view().querySelectorAll("[data-tip]").forEach(el => {
    el.onmousemove = e => show(el, e.clientX, e.clientY);
    el.onmouseleave = el.onblur = () => tip.classList.add("hidden");
    el.onfocus = () => { const r = el.getBoundingClientRect(); show(el, r.left + r.width / 2, r.top); };
  });
  view().querySelectorAll("svg.line").forEach(svg => {
    const pts = JSON.parse(svg.dataset.pts), xh = svg.querySelector(".xh"), dot = svg.querySelector(".dot");
    svg.onmousemove = e => { const b = svg.getBoundingClientRect(), x = (e.clientX - b.left) / b.width * 600;
      const p = pts.reduce((m, q) => Math.abs(q[0] - x) < Math.abs(m[0] - x) ? q : m);
      xh.setAttribute("x1", p[0]); xh.setAttribute("x2", p[0]); dot.setAttribute("cx", p[0]); dot.setAttribute("cy", p[1]);
      xh.classList.remove("hidden"); dot.classList.remove("hidden"); tip.textContent = `${p[2]}: ${p[3]} used`; tip.classList.remove("hidden");
      tip.style.left = Math.min(innerWidth - 180, e.clientX + 12) + "px"; tip.style.top = (e.clientY - 40) + "px"; };
    svg.onmouseleave = () => { xh.classList.add("hidden"); dot.classList.add("hidden"); tip.classList.add("hidden"); };
  });
}

// ---------------------------------------------------------------- ask (chat with your files)
S.chat = [];
const EXAMPLES = ["When does my car insurance renew?", "How much did I pay for electricity last year?", "Which warranties expire in the next 3 months?", "Find the manual for the dishwasher"];
async function viewAsk() {
  view().innerHTML = `<div class="chat"><div id="chatlog" class="chatlog"></div>
    <form id="askform" class="askbar"><textarea id="askq" rows="1" placeholder="Ask about your files…" enterkeyhint="send"></textarea><button class="primary">Ask</button></form></div>`;
  renderChat();
  const f = $("#askform"), q = $("#askq");
  q.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); f.requestSubmit(); } };
  f.onsubmit = e => { e.preventDefault(); const t = q.value.trim(); if (!t || S.asking) return; q.value = ""; sendAsk(t); };
  if (!isPhone()) q.focus();
}
function fmtAnswer(m) {
  if (m.pending && !m.content && !m.error) return '<span class="muted">Searching your files…</span>';
  let h = esc(m.content || "").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>")
    .replace(/\[(\d+)\]/g, (x, n) => { const s = (m.sources || []).find(s => s.n == n); return s ? `<a href="javascript:void 0" class="cite" data-act="open" data-id="${s.id}">[${n}]</a>` : x; });
  if (m.error) h += `<div class="err small">${esc(m.error)}</div>`;
  return h;
}
function renderChat() {
  const log = $("#chatlog"); if (!log) return;
  if (!S.chat.length) {
    log.innerHTML = `<div class="empty"><h2>Ask your files</h2><p>Answers come only from your own indexed files, with links to the sources.</p>
      <div class="chips" style="justify-content:center;margin-top:12px">${EXAMPLES.map(x => `<button class="sm" data-act="askEx">${esc(x)}</button>`).join("")}</div></div>`;
    return;
  }
  log.innerHTML = S.chat.map(m => m.role === "user" ? `<div class="msg me">${esc(m.content)}</div>`
    : `<div class="msg ai">${fmtAnswer(m)}${m.sources && m.sources.length ? `<div class="srcs">${m.sources.map(s => `<a href="javascript:void 0" class="src" data-act="open" data-id="${s.id}"><b>${s.n}</b> ${esc(s.title)}</a>`).join("")}</div>` : ""}</div>`).join("")
    + `<div class="row" style="justify-content:center"><button class="sm ghost" data-act="askClear">New conversation</button></div>`;
  window.scrollTo(0, document.body.scrollHeight);
}
async function sendAsk(text) {
  S.chat.push({ role: "user", content: text });
  const a = { role: "assistant", content: "", sources: [], pending: true };
  const history = S.chat.filter(m => !m.error).map(({ role, content }) => ({ role, content }));
  S.chat.push(a); S.asking = true; renderChat();
  try {
    const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages: history }) });
    if (r.status === 401) { location.href = "/login"; return; }
    if (!r.ok) a.error = (await r.json().catch(() => ({}))).detail || r.statusText;
    else {
      const rd = r.body.getReader(), dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done } = await rd.read(); if (done) break;
        buf += dec.decode(value, { stream: true }); let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, i); buf = buf.slice(i + 1); if (!line.trim()) continue;
          const d = JSON.parse(line);
          if (d.sources) a.sources = d.sources; if (d.t) a.content += d.t; if (d.error) a.error = d.error;
          if (parseHash().route === "ask") renderChat();
        }
      }
    }
  } catch (e) { a.error = e.message; }
  a.pending = false; S.asking = false; if (parseHash().route === "ask") renderChat();
}

// ---------------------------------------------------------------- coming up (deadlines)
const dlRow = r => `<div class="it" data-act="open" data-id="${r.id}"><div class="tn">${thumbHTML(r)}</div>
  <div class="grow"><div class="name">${esc(r.title || r.name)}</div>
  <div class="path">${[r.doc_type, r.correspondent, r.amount != null ? money(r.amount) : ""].filter(Boolean).map(esc).join(" · ")}</div>
  <div class="chips" style="margin-top:6px">${dueChip(r.expires)}<span class="chip lock">${fmtDate(r.expires + "T00:00:00")}</span></div></div></div>`;
// A month calendar of the dates found in documents. It shows even before there are any.
function calendarHTML(events) {
  const now = new Date(), c = S.cal || (S.cal = { y: now.getFullYear(), m: now.getMonth() });
  const first = new Date(c.y, c.m, 1), start = new Date(c.y, c.m, 1 - first.getDay());
  const key = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const today = key(now), by = {};
  events.forEach(r => (by[r.expires] = by[r.expires] || []).push(r));
  const weeks = Math.ceil((first.getDay() + new Date(c.y, c.m + 1, 0).getDate()) / 7);
  const cells = Array.from({ length: weeks * 7 }, (_, i) => {
    const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i), k = key(d), ev = by[k] || [];
    return `<div class="calday ${d.getMonth() !== c.m ? "out" : ""} ${k === today ? "today" : ""} ${ev.length ? "has" : ""}">
      <span class="caln" ${k === today ? 'aria-current="date"' : ""}>${d.getDate()}</span>
      ${ev.slice(0, 2).map(r => `<a href="javascript:void 0" class="calev ${r.days_left < 0 ? "past" : r.days_left <= 30 ? "soon" : ""}" data-act="open" data-id="${r.id}" title="${esc(r.title || r.name)}">${esc(r.title || r.name)}</a>`).join("")}
      ${ev.length > 2 ? `<span class="calmore">+${ev.length - 2} more</span>` : ""}</div>`;
  }).join("");
  const wd = Array.from({ length: 7 }, (_, i) => new Date(2026, 1, i + 1).toLocaleDateString(undefined, { weekday: "short" }));  // Feb 1, 2026 is a Sunday
  const inMonth = events.filter(r => r.expires.startsWith(`${c.y}-${String(c.m + 1).padStart(2, "0")}`)).length;
  return `<div class="cal"><div class="calbar"><b>${first.toLocaleDateString(undefined, { month: "long", year: "numeric" })}</b>
      <span class="muted small">${inMonth ? `${inMonth} date${inMonth === 1 ? "" : "s"}` : "Nothing this month"}</span>
      <span class="right row"><button class="sm" data-act="calNav" data-d="0">Today</button>
      <button class="sm" data-act="calNav" data-d="-1" aria-label="Previous month">‹</button><button class="sm" data-act="calNav" data-d="1" aria-label="Next month">›</button></span></div>
    <div class="calgrid">${wd.map(w => `<div class="calwd">${w}</div>`).join("")}${cells}</div></div>`;
}
async function viewDeadlines(params) {
  const days = Number(params.days || 120);
  const [rows, cal] = await Promise.all([api("/api/deadlines?days=" + days), api("/api/deadlines?days=730&past=365")]);
  rows.forEach(r => S.byId.set(r.id, r)); cal.forEach(r => S.byId.set(r.id, r));
  S.calEvents = cal;
  const groups = [["Ended or overdue", r => r.days_left < 0], ["Next 30 days", r => r.days_left >= 0 && r.days_left <= 30],
    ["31–90 days", r => r.days_left > 30 && r.days_left <= 90], ["Later", r => r.days_left > 90]];
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Coming up</h2>
      <select data-act="ddays" aria-label="Range">${[60, 120, 365].map(d => `<option value="${d}" ${d === days ? "selected" : ""}>Next ${d === 365 ? "year" : d + " days"}</option>`).join("")}</select></div>
    <p class="muted small">Lease ends, renewals, due dates and warranties found in your documents. Fix any date in the file's preview.</p>
    <div id="calbox">${calendarHTML(cal)}</div>
    ${rows.length ? groups.map(([label, f]) => { const g = rows.filter(f); return g.length ? `<h3>${label}</h3><div class="list">${g.map(dlRow).join("")}</div>` : ""; }).join("")
      : `<div class="empty small">Nothing in this range yet. Dates appear as the AI reads your documents; on the Status page you can queue older documents for key details.</div>`}`;
}

// ---------------------------------------------------------------- setup wizard & settings
// One line under each page's title in Settings
const SET_SUB = { welcome: "What OneNAS should know about you and your files.", ai: "The local AI that reads, tags and files your documents.",
  immich: "Show your Immich library in Photos, Videos and Map.", organize: "Where things go, and which folders to leave alone.",
  inbox: "A drop folder, scans to searchable PDFs, and attachments from email.", alerts: "Notifications on your phone or anywhere else.",
  connect: "Calendars, Home Assistant, transcripts and photo descriptions.", cloud: "Copy cloud drives onto the NAS.",
  appearance: "Make OneNAS yours. Changes apply right away on this browser.", updates: "New versions of OneNAS, and how often to look for them." };
const STEPS = [["welcome", "Welcome"], ["ai", "AI"], ["immich", "Immich"], ["organize", "Organizing"], ["inbox", "Inbox & email"], ["alerts", "Alerts"], ["connect", "Connections"], ["cloud", "Cloud drives"], ["appearance", "Appearance"], ["updates", "Updates"], ["done", "Finish"]];
const RECOMMENDED = ["gemma4:26b", "nomic-embed-text"];
const V = k => S.st.values[k];
async function viewSettings(params, rest) {
  S.st = await api("/api/settings");
  const wizard = parseHash().route === "setup";
  S.step = rest || "welcome";
  if (S.step === "updates") S.upd = await api("/api/updates");
  if (["alerts", "connect", "cloud"].includes(S.step)) S.conn = await api("/api/connections");
  const steps = wizard ? STEPS.filter(s => s[0] !== "appearance") : STEPS.filter(s => s[0] !== "done");
  const i = Math.max(0, steps.findIndex(s => s[0] === S.step));
  const base = wizard ? "setup" : "settings";
  const buttons = S.step === "appearance" ? "" : `<div class="row wrap setbtns">
      ${wizard && i > 0 ? `<button data-act="wzGo" data-to="${steps[i - 1][0]}">Back</button>` : ""}
      <span class="right row">
        ${wizard && !["welcome", "done"].includes(S.step) ? `<button class="ghost" data-act="wzGo" data-to="${steps[i + 1][0]}">Skip</button>` : ""}
        ${S.step === "appearance" ? "" : S.step === "done" ? `<button class="primary" data-act="wzFinish">Start scanning</button>`
          : `<button class="primary" data-act="wzSave" data-next="${wizard ? steps[i + 1][0] : ""}">${wizard ? "Save & continue" : "Save"}</button>`}
      </span></div>`;
  view().innerHTML = wizard ? `<div class="wizard">
    <h2>Set up OneNAS</h2><p class="muted">A few quick steps. You can change any of this later in Settings.</p>
    <div class="steps">${steps.map(([k, l], j) => `<a href="#/${base}/${k}" class="${k === S.step ? "on" : ""} ${j < i ? "done" : ""}"><span class="num">${j < i ? "✓" : j + 1}</span>${l}</a>`).join("")}</div>
    <div class="card wz" id="wz">${WZ[S.step]()}</div>${buttons}</div>`
    : `<div class="setwrap">
    <nav class="setnav" aria-label="Settings"><div class="setnav-h">Settings</div>
      ${steps.map(([k, l]) => `<a href="#/settings/${k}" class="${k === S.step ? "on" : ""}" ${k === S.step ? 'aria-current="page"' : ""}>${l}</a>`).join("")}
      <div class="setnav-v">OneNAS v${esc(S.st.version)}</div></nav>
    <div class="setmain"><h2>${steps[i][1]}</h2>${SET_SUB[S.step] ? `<p class="muted setsub">${SET_SUB[S.step]}</p>` : ""}
      <div class="wz" id="wz">${WZ[S.step]()}</div>${buttons}</div></div>`;
  const on = $(".setnav a.on"); if (on && matchMedia("(max-width:820px)").matches) on.scrollIntoView({ inline: "center", block: "nearest" });
  if (S.step === "ai" && V("ollama_url")) A.testOllama();
  if (S.step === "done") doneChecks();
  if (S.step === "updates") { const lp = $(".upd-log pre"); if (lp) lp.scrollTop = lp.scrollHeight; }
  if (S.step === "updates" && S.upd && S.upd.status && ["queued", "running"].includes(S.upd.status.state)) pollUpdate();
}
function svcStep(svc, ku, kp, kt, label, help, port) {
  const saved = V(kt) && V(kt).set;
  return `<p class="muted small">Optional. Shows your Immich photos on the Photos page.</p>
    <div class="row wrap" style="margin-bottom:8px"><button data-act="detect" data-svc="${svc}" data-port="${port}">Find it on this NAS</button><span id="detectMsg" class="small muted"></span></div>
    <div class="field"><label>Address OneNAS uses to reach it</label><input data-k="${ku}" value="${esc(V(ku))}" placeholder="http://host.docker.internal:${port}"></div>
    <div class="field"><label>Address you open in your browser (for links)</label><input data-k="${kp}" value="${esc(V(kp))}" placeholder="${esc(location.protocol + "//" + location.hostname + ":" + port)}"></div>
    <div class="field"><label>${label}</label><input type="password" data-k="${kt}" autocomplete="off" placeholder="${saved ? "Saved. Leave blank to keep it" : "Paste it here"}"><div class="small muted" style="margin-top:4px">${help}</div></div>
    <div class="row wrap"><button data-act="testSvc" data-svc="${svc}">Test connection</button><span id="svcMsg" class="small"></span></div>`;
}
const WZ = {
  welcome: () => `<h3 style="margin-top:0">About your files</h3>
    <div class="field"><label>Describe yourself and what's on this NAS. The AI uses this to file things the way you think.</label>
      <textarea data-k="about" rows="3" placeholder="e.g. Family NAS. Household bills, taxes, the kids' school papers, my small business's invoices, and family photos.">${esc(V("about") || "")}</textarea></div>
    <h3>Password</h3>
    ${parseHash().route === "setup" ? `<p class="small">✓ Your password is set. You can change it later in Settings.</p>`
    : `<p class="small">A password protects OneNAS. Changing it signs out every other browser. <button class="sm" data-act="signOut">Sign out</button></p>
      <div class="grid2"><div class="field"><label>Current password</label><input type="password" id="pw0" autocomplete="current-password" maxlength="1024"></div><div></div>
      <div class="field"><label>New password</label><input type="password" id="pw1" autocomplete="new-password" maxlength="128"></div><div class="field"><label>Type it again</label><input type="password" id="pw2" autocomplete="new-password" maxlength="128"></div></div>
      <p class="small muted">At least 12 characters. A few unrelated words make a strong password that's easy to remember.</p>`}`,
  ai: () => `<p class="muted small">Optional, but it's what makes filing, summaries, key details and Ask work. OneNAS uses <a href="https://ollama.com" target="_blank" rel="noopener">Ollama</a>, running on this NAS (if it has enough memory) or on another computer: a Mac with Apple Silicon or a PC with a GPU works best. On that computer, install Ollama and let it listen on your network (<code>scripts/setup-ollama.sh</code> in the OneNAS repo does both). Nothing leaves your network.</p>
    <div class="field"><label>Ollama address</label><div class="row"><input class="grow" data-k="ollama_url" value="${esc(V("ollama_url"))}" placeholder="http://192.168.1.20:11434"><button data-act="testOllama">Test</button></div></div>
    <div id="ollamaMsg" class="small" style="margin-bottom:8px"></div><div id="models"></div>
    <div class="grid2">
      <div class="field"><label>Model for filing & summaries</label><input data-k="ollama_model" list="modellist" value="${esc(V("ollama_model"))}"></div>
      <div class="field"><label>Model for smart search</label><input data-k="embed_model" list="modellist" value="${esc(V("embed_model"))}"></div>
      <div class="field"><label>Model for reading scans</label><input data-k="vision_model" list="modellist" value="${esc(V("vision_model") || "")}" placeholder="same as filing model"></div>
      <div class="field"><label>Read scans & document photos with AI</label><select data-k="vision_mode"><option value="scans" ${V("vision_mode") === "scans" ? "selected" : ""}>On, when normal OCR finds little text</option><option value="off" ${V("vision_mode") === "off" ? "selected" : ""}>Off</option></select></div>
    </div>
    <div class="field"><label>Photo folders (left to Immich, never read by the AI)</label><input data-k="photo_folders" value="${esc((V("photo_folders") || []).join(", "))}"></div>
    <datalist id="modellist"></datalist>`,
  immich: () => svcStep("immich", "immich_url", "immich_public_url", "immich_api_key", "API key", "In Immich: profile icon → Account Settings → API Keys → New API Key.", 2283)
    + `<h3>Photos and videos</h3><div class="field"><label>Show them as</label><select data-k="media_tabs">
        <option value="separate" ${V("media_tabs") !== "together" ? "selected" : ""}>Separate Photos and Videos tabs</option>
        <option value="together" ${V("media_tabs") === "together" ? "selected" : ""}>One Photos tab with both (filter with All / Photos / Videos)</option></select></div>`,
  organize: () => `<div class="field"><label>Categories the AI can use (one per line)</label><textarea data-k="categories" data-list="lines" rows="8">${esc((V("categories") || []).join("\n"))}</textarea></div>
    <div class="field"><label>Only suggest moves when the AI is at least <b id="confv">${Math.round(V("suggest_min_confidence") * 100)}%</b> sure</label>
      <input type="range" min="0.5" max="0.98" step="0.01" data-k="suggest_min_confidence" data-num="1" value="${V("suggest_min_confidence")}" oninput="document.getElementById('confv').textContent=Math.round(this.value*100)+'%'"></div>
    <div class="field"><label>Skip these folders and files (comma separated, * wildcards ok)</label><textarea data-k="exclude_patterns" id="excl" rows="3">${esc((V("exclude_patterns") || []).join(", "))}</textarea>
      ${(S.st.top_folders || []).length ? `<div class="small muted" style="margin:6px 0 4px">Tap a folder to skip it:</div><div class="chips">${S.st.top_folders.map(f => `<button class="chip" data-act="addExclude" data-v="${esc(f)}">+ ${esc(f)}</button>`).join("")}</div>` : ""}</div>
    <p class="small muted" style="margin:-4px 0 14px">Always left alone, as one piece: app libraries such as Lightroom catalogs and their previews, Apple Photos and Final Cut libraries, Capture One catalogs, <code>.git</code> and <code>node_modules</code> folders, and Time Machine backups. Moving a file inside one would break the app.</p>
    <div class="grid2"><div class="field"><label>Look for new files every (minutes)</label><input type="number" min="5" data-k="scan_interval_min" data-num="1" value="${V("scan_interval_min")}"></div>
      <div class="field"><label>Files to read at once</label><input type="number" min="1" max="16" data-k="extract_workers" data-num="1" value="${V("extract_workers")}"></div></div>`,
  inbox: () => inboxHTML(),
  alerts: () => alertsHTML(),
  connect: () => connectHTML(),
  cloud: () => cloudHTML(),
  appearance: () => appearanceHTML(true),
  updates: () => updatesHTML(),
  done: () => `<h3 style="margin-top:0">Ready</h3><p>OneNAS will scan your folders, read your documents, and start putting filing suggestions in Review. The first pass over a big NAS takes a while; the Status page shows progress.</p><div id="doneChecks"></div>`,
};
function wzCollect() {
  const o = {};
  $$("#wz [data-k]").forEach(el => {
    let v = el.value;
    if (el.dataset.list === "lines") v = v.split("\n").map(x => x.trim()).filter(Boolean);
    else if (el.dataset.list === "checks") v = [...el.querySelectorAll("input:checked")].map(i => i.value);
    else if (el.dataset.num) v = Number(v);
    else if (el.dataset.bool) v = v === "true";
    o[el.dataset.k] = v;
  });
  return o;
}
async function doneChecks() {
  const out = [];
  const t = await api("/api/setup/test", { method: "POST", body: { service: "ollama", url: V("ollama_url") } }).catch(e => ({ ok: false, message: e.message }));
  out.push(`AI (Ollama): ${t.ok ? "✓ " + esc(t.message) : `<span class="err">${esc(t.message)}</span>`}`);
  out.push(`Immich: ${V("immich_url") ? "set" : '<span class="muted">skipped</span>'} · Password: on`);
  const el = $("#doneChecks"); if (el) el.innerHTML = out.map(x => `<div class="small" style="margin:4px 0">${x}</div>`).join("");
}
async function pollPulls() {
  const st = await api("/api/setup/pull").catch(() => ({}));
  const el = $("#pulls");
  if (el) el.innerHTML = Object.entries(st).map(([m, p]) => `<div class="small">${esc(m)}: ${p.error ? `<span class="err">${esc(p.error)}</span>` : p.done ? "✓ downloaded" : `${esc(p.status)} ${p.pct}%`}</div>`).join("");
  if (Object.values(st).some(p => !p.done)) setTimeout(pollPulls, 2000); else if (Object.keys(st).length && parseHash().rest === "ai") A.testOllama();
}




// ---------------------------------------------------------------- inbox & email settings
const yesNo = (k, yes, no) => `<select data-k="${k}" data-bool="1"><option value="true" ${V(k) ? "selected" : ""}>${yes}</option><option value="false" ${V(k) ? "" : "selected"}>${no}</option></select>`;
function inboxHTML() {
  const pw = V("mail_password") && V("mail_password").set;
  return `<p class="muted small">Drop anything into the inbox folder: scans from your scanner, phone photos of receipts, downloads. OneNAS reads it, suggests where it belongs in Review, and turns scans into searchable PDFs.</p>
    <div class="grid2"><div class="field"><label>Inbox folder (inside your NAS folder)</label><input data-k="inbox_folder" value="${esc(V("inbox_folder") || "")}" placeholder="Inbox"><div class="small muted" style="margin-top:4px">Leave blank to turn the inbox off. Created if it doesn't exist.</div></div>
      <div class="field"><label>Turn scans into searchable PDFs</label>${yesNo("ocr_inbox", "Yes (original kept in _originals)", "No")}</div></div>
    <div class="grid2"><div class="field"><label>File inbox items without asking</label>${yesNo("auto_file", "Yes, when the AI is sure enough", "No, wait for me in Review")}</div>
      <div class="field"><label>…when the AI is at least <b id="afv">${Math.round((V("auto_file_min") || 0.9) * 100)}%</b> sure</label>
        <input type="range" min="0.75" max="0.99" step="0.01" data-k="auto_file_min" data-num="1" value="${V("auto_file_min") || 0.9}" oninput="document.getElementById('afv').textContent=Math.round(this.value*100)+'%'"></div></div>
    <h3>Email import</h3>
    <p class="muted small">Saves attachments (bills, statements, receipts) from your email into the inbox. Gmail: <code>imap.gmail.com</code> with an <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">app password</a>. iCloud: <code>imap.mail.me.com</code> with an app-specific password. Email is never deleted.</p>
    <div class="field"><label>Import email attachments</label>${yesNo("mail_enabled", "On", "Off")}</div>
    <div class="grid2"><div class="field"><label>Mail server (IMAP)</label><input data-k="mail_host" value="${esc(V("mail_host") || "")}" placeholder="imap.gmail.com"></div>
      <div class="field"><label>Port</label><input type="number" data-k="mail_port" data-num="1" value="${V("mail_port") || 993}"></div>
      <div class="field"><label>Email address / username</label><input data-k="mail_user" autocomplete="off" value="${esc(V("mail_user") || "")}"></div>
      <div class="field"><label>App password</label><input type="password" data-k="mail_password" autocomplete="off" placeholder="${pw ? "Saved. Leave blank to keep it" : "Paste it here"}"></div>
      <div class="field"><label>Mail folder to read</label><input data-k="mail_folder" value="${esc(V("mail_folder") || "INBOX")}"></div>
      <div class="field"><label>Which emails</label>${yesNo("mail_only_unread", "Unread only", "Everything from the last 30 days")}</div></div>
    <div class="field"><label>Only from these senders (optional, comma separated: addresses, domains, or a word in the address)</label><input data-k="mail_from" value="${esc((V("mail_from") || []).join(", "))}" placeholder="power-company.com, statements@bank.com, duke"><div class="muted small">Matched against the sender\'s address, not their name, and only when your mail provider has verified the sender, so a fake look-alike can\'t get attachments in.</div></div>
    <div class="grid2"><div class="field"><label>After importing an email</label><select data-k="mail_after">
        ${[["read", "Mark it as read"], ["move", "Move it to a folder"], ["none", "Leave it alone"]].map(([v, l]) => `<option value="${v}" ${V("mail_after") === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label>Folder to move it to</label><input data-k="mail_move_to" value="${esc(V("mail_move_to") || "OneNAS")}"></div>
      <div class="field"><label>Check every (minutes)</label><input type="number" min="2" data-k="mail_interval_min" data-num="1" value="${V("mail_interval_min") || 10}"></div></div>
    <div class="row wrap"><button data-act="testMail">Test connection</button><span id="mailMsg" class="small"></span></div>`;
}

// ---------------------------------------------------------------- alerts, connections, cloud drives
const NOTIFY_HELP = {
  off: "",
  ntfy: 'Free, no account needed. Install the <a href="https://ntfy.sh" target="_blank" rel="noopener">ntfy</a> app on your phone, subscribe to a hard-to-guess topic name, and put <code>https://ntfy.sh/that-topic</code> below (or your own ntfy server).',
  pushover: 'Create an application at <a href="https://pushover.net" target="_blank" rel="noopener">pushover.net</a>. Its API token goes in Token; your user key goes in User / chat.',
  telegram: 'Message <b>@BotFather</b> in Telegram to create a bot and get its token. Send your bot a message, then put your chat id in User / chat (message <b>@userinfobot</b> to see it).',
  webhook: 'OneNAS POSTs JSON <code>{title, message, event, url}</code> to this address. A Home Assistant webhook automation works well here.',
};
const EVENTS = [["due", "Things coming due"], ["review", "Files waiting in Review or the inbox"], ["backup", "A backup is overdue"], ["disk", "The NAS is almost full"], ["update", "A OneNAS update is out"]];
function alertsHTML() {
  const p = V("notify_provider") || "off", tok = V("notify_token") && V("notify_token").set, ev = V("notify_events") || [];
  return `<p class="muted small">Get alerts on your phone, plus one short summary a day. Nothing is sent when there's nothing to say.</p>
    <div class="field"><label>Send notifications with</label><select data-k="notify_provider" onchange="document.querySelectorAll('[data-for]').forEach(e=>e.classList.toggle('hidden',!e.dataset.for.split(' ').includes(this.value)));document.getElementById('nhelp').innerHTML=NOTIFY_HELP[this.value]">
      ${[["off", "Off"], ["ntfy", "ntfy (free phone app)"], ["pushover", "Pushover"], ["telegram", "Telegram"], ["webhook", "Webhook (Home Assistant, Discord, …)"]].map(([v, l]) => `<option value="${v}" ${p === v ? "selected" : ""}>${l}</option>`).join("")}</select>
      <div class="small muted" id="nhelp" style="margin-top:6px">${NOTIFY_HELP[p]}</div></div>
    <div class="grid2">
      <div class="field ${["ntfy", "webhook"].includes(p) ? "" : "hidden"}" data-for="ntfy webhook"><label>Topic or webhook URL</label><input data-k="notify_url" value="${esc(V("notify_url") || "")}" placeholder="https://ntfy.sh/my-nas-8f3k2"></div>
      <div class="field ${["ntfy", "pushover", "telegram"].includes(p) ? "" : "hidden"}" data-for="ntfy pushover telegram"><label>Token / API key</label><input type="password" data-k="notify_token" autocomplete="off" placeholder="${tok ? "Saved. Leave blank to keep it" : ""}"></div>
      <div class="field ${["pushover", "telegram"].includes(p) ? "" : "hidden"}" data-for="pushover telegram"><label>User key / chat id</label><input data-k="notify_user" value="${esc(V("notify_user") || "")}"></div>
    </div>
    <div class="field"><label>Tell me about</label><div class="checks" data-k="notify_events" data-list="checks">${EVENTS.map(([k, l]) => `<label class="chk"><input type="checkbox" value="${k}" ${ev.includes(k) ? "checked" : ""}> ${l}</label>`).join("")}</div></div>
    <div class="grid2"><div class="field"><label>Daily summary at (hour, 0–23, NAS time)</label><input type="number" min="0" max="23" data-k="notify_digest_hour" data-num="1" value="${V("notify_digest_hour") ?? 8}"></div>
      <div class="field"><label>"Coming due" means within (days)</label><input type="number" min="1" max="90" data-k="notify_due_days" data-num="1" value="${V("notify_due_days") ?? 7}"></div></div>
    <div class="field"><label>Address you open OneNAS at (for tap-to-open links)</label><input data-k="onenas_url" value="${esc(V("onenas_url") || "")}" placeholder="${esc(location.origin)}"></div>
    <div class="row wrap"><button data-act="notifyTest">Send a test</button><span id="ntMsg" class="small">${S.conn && S.conn.notify_error ? `<span class="err">Last error: ${esc(S.conn.notify_error)}</span>` : ""}</span></div>`;
}
function copyBox(id, text, rotate) {
  return `<div class="copybox"><input readonly id="${id}" value="${esc(text)}" onclick="this.select()"><button class="sm" data-act="copyText" data-t="${id}">Copy</button>${rotate ? `<button class="sm ghost" data-act="rotate" data-which="${rotate}" title="Make a new private link; the old one stops working">New link</button>` : ""}</div>`;
}
function connectHTML() {
  const c = S.conn || {}, key = V("transcribe_key") && V("transcribe_key").set, tr = c.transcripts || {};
  return `<h3 style="margin-top:0">Calendar feed</h3>
    <p class="muted small">Everything in Coming up (lease ends, renewals, bills due) as a calendar you subscribe to. iPhone/Mac: Settings → Calendar → Accounts → Add Subscribed Calendar. Google Calendar: Other calendars → From URL. The link is private: anyone who has it can see these dates.</p>
    ${copyBox("calurl", c.calendar_url || "", "calendar")}
    <h3>Home Assistant</h3>
    <p class="muted small">Adds sensors for Review, the inbox, things due, disk space and overdue backups. Paste this into <code>configuration.yaml</code> and restart Home Assistant. For instant events, point Alerts at a Home Assistant webhook.</p>
    ${copyBox("haurl", c.ha_url || "", "ha")}
    <details style="margin-top:8px"><summary class="small">Home Assistant YAML</summary><pre class="yaml" id="hayaml">${esc(c.ha_yaml || "")}</pre><button class="sm" data-act="copyText" data-t="hayaml">Copy YAML</button></details>
    <h3>Speech to text</h3>
    <p class="muted small">Voice memos, recorded calls and (optionally) videos get a transcript you can search and ask about. Use any OpenAI-compatible speech-to-text server, for example <a href="https://github.com/speaches-ai/speaches" target="_blank" rel="noopener">speaches</a> or whisper.cpp's server on a computer with a good CPU or GPU, or OpenAI itself. Music is skipped.</p>
    <div class="grid2"><div class="field"><label>Server address (ending in /v1)</label><input data-k="transcribe_url" value="${esc(V("transcribe_url") || "")}" placeholder="http://192.168.1.20:8000/v1"></div>
      <div class="field"><label>Model</label><input data-k="transcribe_model" value="${esc(V("transcribe_model") || "whisper-1")}"></div>
      <div class="field"><label>API key (if the server needs one)</label><input type="password" data-k="transcribe_key" autocomplete="off" placeholder="${key ? "Saved. Leave blank to keep it" : ""}"></div>
      <div class="field"><label>Transcribe</label><select data-k="transcribe_scope">${[["audio", "Audio recordings"], ["audio+video", "Audio and videos (not in photo folders)"], ["off", "Nothing"]].map(([v, l]) => `<option value="${v}" ${(V("transcribe_scope") || "audio") === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label>Longest recording to transcribe (minutes)</label><input type="number" min="1" max="600" data-k="transcribe_max_min" data-num="1" value="${V("transcribe_max_min") ?? 120}"></div></div>
    <div class="row wrap"><button data-act="sttTest">Test connection</button><span id="sttMsg" class="small"></span></div>
    <div class="small muted" style="margin-top:6px">${tr.done || 0} transcribed${tr.waiting ? ` · ${tr.waiting} waiting` : ""}${tr.failed ? ` · ${tr.failed} failed` : ""}</div>
    <h3>Photo descriptions</h3>
    <p class="muted small">Your vision model writes a sentence about each Immich photo ("water stain on a ceiling near a light fixture"), so you can find photos by what's in them. Descriptions are kept in OneNAS; Immich isn't changed. It works newest first, a few at a time, when the AI is free.</p>
    <div class="field"><label>Describe photos</label><select data-k="photo_captions" data-bool="1"><option value="true" ${V("photo_captions") ? "selected" : ""}>On</option><option value="false" ${V("photo_captions") ? "" : "selected"}>Off</option></select>
      <div class="small muted" style="margin-top:4px">${(c.captions || 0).toLocaleString()} photos described so far.</div></div>`;
}
function cloudHTML() {
  const c = S.conn || {};
  const list = (c.cloud || []).map(d => { const st = d.status;
    return `<div class="bk"><div class="bk-i">☁️</div><div class="grow" style="min-width:0"><b>${esc(d.name)}</b> <span class="muted small">${esc(d.label)}${d.folder ? " · /" + esc(d.folder) : ""} → ${esc(d.dest)}</span>
      <div class="small ${st && !st.ok ? "err" : "muted"}">${st ? (st.ok ? `Last copy ${ago(st.at)}: ${st.copied} new or changed file${st.copied === 1 ? "" : "s"}` : `Last copy failed: ${esc(st.error || "")}`) : "Not copied yet"}</div></div>
      <div class="row" style="gap:6px"><button class="sm" data-act="cloudTest" data-n="${esc(d.name)}">Test</button><button class="sm ghost" data-act="cloudRemove" data-n="${esc(d.name)}">Remove</button></div></div>`; }).join("");
  return `<p class="muted small">Copy Google Drive, Dropbox or OneDrive onto the NAS so it's searched, filed and backed up with everything else. It's one-way: files are added and updated on the NAS, and nothing is ever deleted (on the NAS or in the cloud). Google Drive is connected read-only.</p>
    ${!c.has_rclone ? '<div class="note small err">rclone isn\'t in this OneNAS image yet. Update OneNAS, then come back.</div>' : ""}
    ${list || '<div class="small muted">No cloud drives yet.</div>'}
    ${(c.cloud || []).length ? `<div class="row wrap" style="margin-top:8px"><button class="sm" data-act="cloudSync" ${c.cloud_running ? "disabled" : ""}>${c.cloud_running ? "Copying…" : "Copy now"}</button>
      <span class="small muted">Copies every</span><input type="number" min="1" max="168" data-k="cloud_interval_hours" data-num="1" value="${V("cloud_interval_hours") ?? 6}" style="width:70px"><span class="small muted">hours</span></div>` : ""}
    <h3>Add a cloud drive</h3>
    <ol class="small steps-ol"><li>On any computer with a web browser, install <a href="https://rclone.org/install/" target="_blank" rel="noopener">rclone</a> (Mac: <code>brew install rclone</code>; Windows: <code>winget install Rclone.Rclone</code>).</li>
      <li>In a terminal run <code>rclone authorize "drive"</code> (or <code>"dropbox"</code>, or <code>"onedrive"</code>) and sign in when the browser opens.</li>
      <li>Copy the token it prints (it starts with <code>{</code>) and paste it below.</li></ol>
    <div class="grid2"><div class="field"><label>Name</label><input id="cdName" placeholder="Google Drive"></div>
      <div class="field"><label>Service</label><select id="cdType"><option value="drive">Google Drive</option><option value="dropbox">Dropbox</option><option value="onedrive">OneDrive</option></select></div>
      <div class="field"><label>Only this folder in the cloud (optional)</label><input id="cdFolder" placeholder="everything"></div>
      <div class="field"><label>Into this NAS folder</label><input id="cdDest" placeholder="Cloud/&lt;name&gt;"></div></div>
    <div class="field"><label>Token from rclone</label><textarea id="cdTok" rows="3" placeholder='{"access_token":"…","token_type":"Bearer",…}' autocomplete="off" spellcheck="false"></textarea></div>
    <div class="row wrap"><button class="primary" data-act="cloudAdd">Add cloud drive</button><span id="cdMsg" class="small"></span></div>`;
}
// ---------------------------------------------------------------- updates
function refreshUpdatePill() {
  const p = $("#updPill"); if (!p) return;
  p.classList.toggle("hidden", !S.cfg.update_available);
  p.innerHTML = S.cfg.update_available ? `Update<span class="hide-sm"> ${esc(S.cfg.update_latest)}</span>` : "";
}
function mdLite(md) {
  return esc(md).split("\n").map(l => l.startsWith("## ") ? `<h4>${l.slice(3)}</h4>` : l.startsWith("- ") ? `<li>${l.slice(2)}</li>` : l.startsWith("  ") ? ` ${l.trim()}` : l ? `<p>${l}</p>` : "")
    .join("").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>").replace(/(<li>[\s\S]*?)(?=<h4>|$)/g, "<ul>$1</ul>");
}
function updatesHTML() {
  const u = S.upd || {}, st = u.status || {};
  const busy = ["queued", "running"].includes(st.state);
  const saved = V("github_token") && V("github_token").set;
  return `<div class="row wrap"><div class="grow"><div class="muted small">Installed</div><div class="stat-v">v${esc(u.current || "")}</div></div>
      <div class="grow"><div class="muted small">Latest on GitHub</div><div class="stat-v">${u.latest ? esc(u.latest) : "–"}</div></div>
      <button data-act="updCheck">Check now</button></div>
    <div class="small muted" style="margin:6px 0 10px">${u.checked ? "Checked " + new Date(u.checked).toLocaleString() : "Not checked yet"}${u.error ? ` · <span class="err">${esc(u.error)}</span>` : ""}</div>
    ${busy || st.state ? `<div id="updStatus">${updStatusHTML(u)}</div>` : ""}
    ${u.available && !busy ? `<div class="card" style="background:var(--soft);border-color:var(--accent)"><div class="row wrap"><b class="grow">${esc(u.latest)} is available</b>
        <button class="primary" data-act="updApply" ${u.updater_online ? "" : "disabled"}>Update now</button></div>
        ${u.updater_online ? "" : '<div class="small err" style="margin-top:6px">The updater isn\'t running on the NAS yet. Run <code>install.sh</code> on the NAS once (see the README); after that, updates install from here.</div>'}
        ${u.notes ? `<div class="notes">${mdLite(u.notes)}</div>` : ""}</div>` : !busy && u.latest ? `<div class="small">✓ You're on the latest version.</div>` : ""}
    <h3>Update source</h3>
    <p class="small">Updates come from <code>${esc(u.repo || "")}</code>, branch <code>${esc(u.branch || "main")}</code>. For safety this can only be changed in <code>.env</code> on the NAS (<code>UPDATE_REPO</code>, <code>UPDATE_BRANCH</code>), not here.</p>
    <div class="field"><label>GitHub token (needed for a private repo)</label><input type="password" data-k="github_token" autocomplete="off" placeholder="${saved ? "Saved. Leave blank to keep it" : "Paste a read-only token"}">
      <div class="small muted" style="margin-top:4px">On GitHub: Settings → Developer settings → Fine-grained tokens → Generate. Repository access: only this repo. Permissions: Contents → Read-only.</div></div>
    <div class="field"><label>Check for updates automatically</label><select data-k="update_check">${[["daily", "Once a day"], ["weekly", "Once a week"], ["monthly", "Once a month"], ["off", "Never (only when I click Check now)"]].map(([v, l]) => `<option value="${v}" ${V("update_check") === v ? "selected" : ""}>${l}</option>`).join("")}</select>
      <div class="small muted" style="margin-top:4px">OneNAS only tells you about a new version; nothing installs until you click Update.</div></div>`;
}
// Progress is read from the updater's status and its build log, and never goes backwards.
const UPD_STAGES = ["Download", "Build", "Restart", "Done"];
function updProgress(u, offline) {
  const st = u.status || {}, log = u.log || "";
  let pct = 2, stage = 0, label = st.message || "Waiting for the updater…";
  if (offline) { pct = 95; stage = 2; label = "Restarting OneNAS…"; }
  else if (st.state === "done") { pct = 100; stage = 3; }
  else if (st.state === "queued") { pct = 3; label = "Waiting for the updater to start…"; }
  else if (st.state === "running" || st.state === "failed") {
    const started = (log.match(/Container \S+\s+Started/g) || []).length;
    const recreating = /Container \S+\s+(Recreate|Starting)/.test(log);
    const ids = [...log.matchAll(/^#(\d+) /gm)].map(m => +m[1]);
    const finished = new Set([...log.matchAll(/^#(\d+) (DONE|CACHED)/gm)].map(m => m[1])).size;
    if (started || recreating) { stage = 2; pct = 88 + Math.min(3, started) * 3; label = "Restarting OneNAS…"; }
    else if (ids.length || /Rebuilding/.test(st.message || "")) {
      stage = 1; pct = 12 + Math.round(70 * Math.min(1, finished / Math.max(18, ...ids)));
      if (/exporting to image/.test(log)) pct = Math.max(pct, 84);
      label = "Building the new version";
    } else { stage = 0; pct = 8; label = st.message || "Downloading"; }
  }
  if (st.state !== "failed") S.updPct = Math.max(S.updPct || 0, pct); else S.updPct = S.updPct || pct;
  return { pct: st.state === "failed" ? S.updPct : Math.max(S.updPct, pct), stage, label };
}
function updStatusHTML(u, offline) {
  const st = u.status || {};
  const failed = st.state === "failed", done = st.state === "done" && !offline;
  const p = updProgress(u, offline);
  const secs = S.updStart ? Math.round((Date.now() - S.updStart) / 1000) : 0;
  const open = S.updLogOpen ?? failed;
  return `<div class="upd ${failed ? "failed" : done ? "done" : ""}">
      <div class="upd-head"><b>${failed ? "Update failed" : done ? esc(st.message || "Updated") : esc(p.label)}</b>
        <span class="muted small">${failed || done ? "" : `${p.pct}%${secs ? ` · ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}` : ""}`}</span></div>
      <div class="bar"><i style="width:${p.pct}%"></i></div>
      <div class="upd-steps">${UPD_STAGES.map((s, i) => `<span class="${failed && i === p.stage ? "bad" : i < p.stage || done ? "ok" : i === p.stage ? "now" : ""}">${i < p.stage || done ? "✓" : failed && i === p.stage ? "✕" : i + 1} ${s}</span>`).join("")}</div>
      ${failed ? `<div class="small err" style="margin-top:8px">${esc(st.message || "")}</div>` : !done ? `<div class="small muted" style="margin-top:8px">This takes a few minutes. You can leave this page; the update keeps going, and OneNAS reloads itself when it's done.</div>` : ""}
      ${u.log ? `<details class="upd-log" ${open ? "open" : ""} ontoggle="S.updLogOpen=this.open;if(this.open){const p=this.querySelector('pre');p.scrollTop=p.scrollHeight}"><summary class="small">Details</summary><pre>${esc(u.log)}</pre></details>` : ""}
    </div>`;
}
function renderUpdStatus(u, offline) {
  const el = $("#updStatus"); if (!el) return;
  const pre = el.querySelector(".upd-log pre");
  const stick = !pre || pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 20;
  el.innerHTML = updStatusHTML(u, offline);
  const np = el.querySelector(".upd-log pre"); if (np && stick) np.scrollTop = np.scrollHeight;
}
async function pollUpdate() {
  const before = S.cfg.version;
  S.updStart = S.updStart || Date.now(); S.updPct = S.updPct || 0;
  for (let i = 0; i < 600; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const u = await api("/api/updates").catch(() => null);
    if (!u) { renderUpdStatus(S.upd || {}, true); continue; }
    if (u.current !== before) {
      S.upd = { ...u, status: { state: "done", message: `Updated to v${u.current}` } }; renderUpdStatus(S.upd);
      toast(`Updated to v${u.current}`); setTimeout(() => location.reload(), 2000); return;
    }
    S.upd = u;
    const busy = u.status && ["queued", "running"].includes(u.status.state);
    if ($("#updStatus")) renderUpdStatus(u);
    else if (parseHash().rest === "updates") { const wz = $("#wz"); if (wz) wz.innerHTML = updatesHTML(); }
    if (!busy) { S.updStart = null; S.updPct = 0; return; }
  }
}

// ---------------------------------------------------------------- themes (saved per browser)
// ---------------------------------------------------------------- appearance
// Any accent color works: tameAccent keeps its hue, fixes its lightness for the mode and caps its
// chroma (OKLCH), so a loud pick still reads as calm and passes contrast in light and dark.
const ACCENTS = [["Indigo", "#4f5bd5"], ["Sage", "#3f7d6b"], ["Ocean", "#2f7fa8"], ["Plum", "#8a5a9e"], ["Clay", "#b86a4b"],
  ["Rose", "#b23a6b"], ["Sand", "#8a6a1f"], ["Nord", "#5e81ac"], ["Graphite", "#3a3a40"]];
const OLD_THEMES = { forest: "#3f7d6b", ocean: "#2f7fa8", sunset: "#b86a4b", lavender: "#8a5a9e", rose: "#b23a6b", sand: "#8a6a1f", nord: "#5e81ac", graphite: "#3a3a40" };
const HEX = /^#[0-9a-f]{6}$/i;
const accentPick = () => { const a = ls("accent"); return HEX.test(a || "") ? a.toLowerCase() : OLD_THEMES[ls("theme")] || ACCENTS[0][1]; };
function tameAccent(hex, dark) {
  const lin = c => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  const n = parseInt(hex.slice(1), 16), r = lin(n >> 16 & 255), g = lin(n >> 8 & 255), b = lin(n & 255);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b),
    m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b),
    s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s, B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s;
  const L = dark ? 0.78 : 0.5, h = Math.atan2(B, A);
  for (let C = Math.min(Math.hypot(A, B), 0.12); ; C -= 0.004) {
    const a = C * Math.cos(h), bb = C * Math.sin(h);
    const l3 = (L + 0.3963377774 * a + 0.2158037573 * bb) ** 3, m3 = (L - 0.1055613458 * a - 0.0638541728 * bb) ** 3,
      s3 = (L - 0.0894841775 * a - 1.2914855480 * bb) ** 3;
    const rgb = [4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3, -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3,
      -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3];
    if (C <= 0.004 || rgb.every(v => v >= -1e-4 && v <= 1.0001))
      return "#" + rgb.map(v => { v = Math.min(1, Math.max(0, v)); v = v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055; return Math.round(v * 255).toString(16).padStart(2, "0"); }).join("");
  }
}
function applyTheme() {
  let m = ls("mode") || "auto";
  if (m === "auto") m = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const pick = accentPick(), light = tameAccent(pick, false), dark = tameAccent(pick, true), d = document.documentElement;
  ls("accentCss", JSON.stringify({ light, dark }));      // read before first paint by index.html
  d.dataset.mode = m;
  d.style.setProperty("--accent", m === "dark" ? dark : light);
  d.style.setProperty("--accent-ink", m === "dark" ? "#0d0d0f" : "#ffffff");
  const meta = document.querySelector('meta[name="theme-color"]'); if (meta) meta.content = m === "dark" ? "#0d0d0f" : "#f4f4f2";
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if ((ls("mode") || "auto") === "auto") applyTheme(); });
function appearanceHTML(full) {
  const mode = ls("mode") || "auto", pick = accentPick(), preset = ACCENTS.some(([, h]) => h === pick), dark = document.documentElement.dataset.mode === "dark";
  if (full) return `<div class="appear full"><div class="appear-controls">
    <h5>Mode</h5><div class="seg">${[["light", "Light"], ["dark", "Dark"], ["auto", "System"]].map(([m, l]) => `<button data-act="setMode" data-mode="${m}" class="${m === mode ? "on" : ""}">${l}</button>`).join("")}</div>
    <h5>Accent color</h5>
    <p class="appear-note" style="margin:0 0 12px">Pick any color. OneNAS keeps its brightness and strength in a range that reads well in light and dark, so even a loud pick stays calm.</p>
    <div class="swatches">${ACCENTS.map(([n, h]) => `<button class="sw ${h === pick ? "on" : ""}" data-act="setAccent" data-hex="${h}" title="${n}" aria-label="${n}" style="background:${tameAccent(h, dark)}"></button>`).join("")}
      <label class="swcustom ${preset ? "" : "on"}" title="Any color"><input type="color" data-act="accentPick" value="${pick}" aria-label="Custom accent color">Custom</label></div>
    <div class="appear-chips"><span><i style="background:${pick}"></i>You picked ${pick.toUpperCase()}</span><span><i style="background:var(--accent)"></i>OneNAS uses this</span></div>
  </div>
  <div class="appear-preview" aria-hidden="true"><div class="small muted" style="margin-bottom:8px">Preview</div>
    <div class="apv">
      <div class="apv-brand"><span class="apv-logo"></span>OneNAS</div>
      <div class="apv-nav on">Photos<span>18k</span></div>
      <div class="apv-nav">Review<span>12</span></div>
      <div class="apv-card"><div class="row small"><b class="grow" style="font-weight:500">Storage</b><span class="muted">34%</span></div><div class="apv-bar"><i></i></div></div>
      <div class="row"><button class="primary grow" tabindex="-1">Approve 8</button><button class="grow" tabindex="-1">Not now</button></div>
      <a class="small" style="font-weight:500">View history →</a>
    </div></div></div>`;
  return `<div class="appear">
    <h5>Mode</h5><div class="seg">${[["auto", "System"], ["light", "Light"], ["dark", "Dark"]].map(([m, l]) => `<button data-act="setMode" data-mode="${m}" class="${m === mode ? "on" : ""}">${l}</button>`).join("")}</div>
    <h5>Accent color</h5>
    <div class="swatches">${ACCENTS.map(([n, h]) => `<button class="sw ${h === pick ? "on" : ""}" data-act="setAccent" data-hex="${h}" title="${n}" aria-label="${n}" style="background:${tameAccent(h, dark)}"></button>`).join("")}
      <label class="swcustom ${preset ? "" : "on"}" title="Any color"><input type="color" data-act="accentPick" value="${pick}" aria-label="Custom accent color">Custom</label></div>
    <p class="appear-note">${full ? "Pick any color. OneNAS keeps its brightness and strength in a range that reads well in light and dark, so even a loud color stays calm. Saved in this browser." : `Any color works; OneNAS keeps it calm. <a href="#/settings/appearance">More in Settings</a>`}</p>
    ${full ? `<div class="preview"><button class="primary">Approve</button><button>Not now</button><span class="chip">Bills</span><span class="badge" style="background:var(--soft);color:var(--accent);border-radius:99px;padding:1px 8px;font-size:12px;font-weight:600">12</span><a href="javascript:void 0">A link</a></div>` : ""}
  </div>`;
}
function refreshAppearance() {
  applyTheme();
  const pop = $(".themepop"); if (pop) pop.innerHTML = appearanceHTML(false);
  const wz = $("#wz .appear"); if (wz) wz.outerHTML = appearanceHTML(true);
}
function themeMenu() {
  const old = $(".themepop"); if (old) { old.remove(); $("#themeBtn").classList.remove("on"); return; }
  const pop = document.createElement("div"); pop.className = "themepop";
  pop.innerHTML = appearanceHTML(false);
  $(".top-actions").appendChild(pop); $("#themeBtn").classList.add("on");
}
document.addEventListener("click", e => {
  if ($(".themepop") && !e.target.closest(".themepop") && !e.target.closest("#themeBtn")) { $(".themepop").remove(); $("#themeBtn").classList.remove("on"); }
});

// ---------------------------------------------------------------- actions (event delegation)
const A = {
  themeMenu: () => themeMenu(),
  setMode: el => { ls("mode", el.dataset.mode); refreshAppearance(); },
  setAccent: el => { ls("accent", el.dataset.hex); refreshAppearance(); },
  updCheck: () => guard(async () => { S.upd = await api("/api/updates/check", { method: "POST" }); if (S.upd.check && !S.upd.check.ok) toast(S.upd.check.message, 4000); $("#wz").innerHTML = updatesHTML(); S.cfg = await api("/api/config"); refreshUpdatePill(); }),
  updApply: () => guard(async () => {
    if (!confirm(`Install ${S.upd.latest}? OneNAS will be unavailable for a few minutes while it rebuilds. Your settings and index are kept.`)) return;
    await api("/api/updates/apply", { method: "POST" });
    S.updStart = Date.now(); S.updPct = 0; S.updLogOpen = false;
    S.upd = await api("/api/updates"); $("#wz").innerHTML = updatesHTML(); pollUpdate();
  }),
  searchable: () => guard(async () => { await api(`/api/items/${S.current.id}/searchable`, { method: "POST" }); toast("Queued: it'll be a searchable PDF in a minute or two."); openPreview(S.current.id); }),
  restoreOrig: el => guard(async () => {
    if (!confirm("Put the original file back? The searchable copy moves to _to_delete.")) return;
    await api(`/api/conversions/${el.dataset.id}/restore`, { method: "POST" }); toast("Original restored"); openPreview(S.current.id);
  }),
  searchableAll: () => guard(async () => {
    if (!confirm("Check every PDF and turn scans into searchable PDFs? Files that already have text are left alone. Each original is kept in _originals/. This runs in the background and can take hours on a big NAS.")) return;
    const r = await api("/api/searchable/all", { method: "POST" }); toast(`${r.queued.toLocaleString()} PDFs queued`); viewStatus();
  }),
  mailCheck: () => guard(async () => { await api("/api/mail/check", { method: "POST" }); toast("Checking email…"); setTimeout(() => parseHash().route === "status" && viewStatus(), 8000); }),
  testMail: () => guard(async () => {
    const g = k => $(`[data-k="${k}"]`).value.trim();
    $("#mailMsg").innerHTML = '<span class="muted">Testing…</span>';
    const t = await api("/api/setup/test", { method: "POST", body: { service: "mail", host: g("mail_host"), port: Number(g("mail_port")) || 993, user: g("mail_user"), token: $('[data-k="mail_password"]').value, folder: g("mail_folder") } });
    $("#mailMsg").innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`;
  }),
  vision: () => guard(async () => { await api(`/api/items/${S.current.id}/vision`, { method: "POST" }); toast("Queued: the AI will read this file next."); }),
  askEx: el => sendAsk(el.textContent),
  askClear: () => { S.chat = []; renderChat(); },
  reprocess: el => guard(async () => { const r = await api("/api/reprocess", { method: "POST", body: { scope: el.dataset.scope } }); toast(`Queued ${r.queued.toLocaleString()} files`); viewStatus(); }),
  wzGo: el => go(parseHash().route, {}, el.dataset.to),
  wzSaveQuiet: async () => { const vals = wzCollect(); if (Object.keys(vals).length) S.st = await api("/api/settings", { method: "PUT", body: vals }); },
  wzSave: el => guard(async () => {
    const vals = wzCollect();
    const p0 = $("#pw0")?.value || "", p1 = $("#pw1")?.value || "", p2 = $("#pw2")?.value || "";
    if (p1 && p1 !== p2) throw new Error("The new passwords don't match");
    if (p1 && !p0) throw new Error("Enter your current password to change it");
    if (Object.keys(vals).length) S.st = await api("/api/settings", { method: "PUT", body: vals });
    if (p1) { await api("/api/settings/password", { method: "POST", body: { current_password: p0, password: p1, confirm: p2 } }); ["#pw0", "#pw1", "#pw2"].forEach(k => { $(k).value = ""; }); toast("Password changed. Other browsers are signed out.", 4000); }
    S.cfg = await api("/api/config"); renderNav(parseHash().route);
    toast("Saved");
    if (el.dataset.next) go(parseHash().route, {}, el.dataset.next); else viewSettings({}, S.step);
  }),
  wzFinish: () => guard(async () => { await api("/api/setup/complete", { method: "POST" }); S.cfg = await api("/api/config"); toast("Scanning started"); go("status"); }),
  signOut: () => guard(async () => { await api("/api/logout", { method: "POST" }); location.href = "/login"; }),
  testOllama: () => guard(async () => {
    const url = $('[data-k="ollama_url"]')?.value.trim(); if (!url) return;
    const msg = $("#ollamaMsg"); if (msg) msg.innerHTML = '<span class="muted">Testing…</span>';
    const t = await api("/api/setup/test", { method: "POST", body: { service: "ollama", url } });
    if (!msg) return;
    msg.innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span> Is that computer awake, and is Ollama set to listen on the network?`;
    if (!t.ok) return;
    $("#modellist").innerHTML = t.models.map(m => `<option value="${esc(m)}">`).join("");
    const has = m => t.models.some(x => x === m || x === m + ":latest");
    const want = [...new Set([...RECOMMENDED, $('[data-k="ollama_model"]').value, $('[data-k="embed_model"]').value].filter(Boolean))];
    const missing = want.filter(m => !has(m));
    $("#models").innerHTML = (missing.length ? `<div class="note small">Not downloaded on the Ollama computer yet: ${missing.map(m => `<b>${esc(m)}</b> <button class="sm" data-act="pull" data-m="${esc(m)}">Download</button>`).join(" ")}</div>` : `<div class="small">✓ Recommended models are installed.</div>`) + '<div id="pulls"></div>';
    const e = await api("/api/setup/test-embed", { method: "POST", body: { url, model: $('[data-k="embed_model"]').value } }).catch(() => null);
    if (e && !e.ok && has($('[data-k="embed_model"]').value)) $("#models").insertAdjacentHTML("beforeend", `<div class="err small">${esc(e.message)}</div>`);
  }),
  pull: el => guard(async () => { await api("/api/setup/pull", { method: "POST", body: { model: el.dataset.m, url: $('[data-k="ollama_url"]').value.trim() } }); el.disabled = true; el.textContent = "Downloading…"; pollPulls(); }),
  detect: el => guard(async () => {
    $("#detectMsg").textContent = "Looking…";
    const f = await api("/api/setup/detect", { method: "POST" }); const hit = f[el.dataset.svc];
    if (!hit) { $("#detectMsg").textContent = "Not found on the usual ports. Enter the address yourself."; return; }
    const pre = "immich";
    $(`[data-k="${pre}_url"]`).value = hit.url;
    const pub = $(`[data-k="${pre}_public_url"]`); if (!pub.value) pub.value = `${location.protocol}//${location.hostname}:${hit.port}`;
    $("#detectMsg").textContent = `Found on port ${hit.port}.`;
  }),
  testSvc: el => guard(async () => {
    const svc = el.dataset.svc, pre = "immich";
    const tok = $('[data-k="immich_api_key"]').value.trim();
    $("#svcMsg").innerHTML = '<span class="muted">Testing…</span>';
    const t = await api("/api/setup/test", { method: "POST", body: { service: svc, url: $(`[data-k="${pre}_url"]`).value.trim(), token: tok } });
    $("#svcMsg").innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`;
  }),
  addExclude: el => { const t = $("#excl"); const cur = t.value.split(",").map(x => x.trim()).filter(Boolean); if (!cur.includes(el.dataset.v)) cur.push(el.dataset.v); t.value = cur.join(", "); el.remove(); },
  open: el => guard(() => openPreview(Number(el.dataset.id))),
  closePv: () => closePreview(),
  pick: (el, e) => { e.stopPropagation(); const id = Number(el.dataset.id); el.checked ? S.sel.add(id) : S.sel.delete(id); el.closest(".it")?.classList.toggle("sel", el.checked); updateBulk(); },
  layout: el => { S.layout = el.dataset.v; ls("layout", S.layout); rerenderItems(); },
  selecting: () => { S.selecting = !S.selecting; if (!S.selecting) { S.sel.clear(); updateBulk(); } rerenderItems(); },
  selAll: () => { S.results.forEach(r => S.sel.add(r.id)); S.selecting = true; rerenderItems(); updateBulk(); },
  selClear: () => { S.sel.clear(); updateBulk(); rerenderItems(); },
  bulkAddTag: () => { const t = prompt("Tag to add to the selected files:"); if (t && t.trim()) bulkEdit({ add_tags: [t.trim()] }); },
  bulkRmTag: () => { const t = prompt("Tag to remove from the selected files:"); if (t && t.trim()) bulkEdit({ remove_tags: [t.trim()] }); },
  bulkCat: async () => { const r = await chooseCategory(); if (r) bulkEdit({ category: r.v }); },
  more: () => guard(() => loadResults(false)),
  exactSearch: (el, e) => { e?.preventDefault?.(); setParams({ exact: "1" }); },
  facet: el => toggleCsv(el.dataset.k, el.dataset.v),
  year: el => { const y = el.dataset.v; const on = S.params.date_from === `${y}-01-01` && S.params.date_to === `${y}-12-31`; setParams(on ? { date_from: "", date_to: "" } : { date_from: `${y}-01-01`, date_to: `${y}-12-31` }); },
  rmFilter: el => { const k = el.dataset.k; if (CSV_KEYS.includes(k)) toggleCsv(k, el.dataset.v); else setParams({ [k]: "" }); },
  clearFilters: () => go("search", S.params.q ? { q: S.params.q } : {}),
  toggleFacets: () => {
    const f = $("#facets"); if (!f) return;
    if (f.classList.contains("open")) return closeFacets();
    f.classList.add("open"); const bg = document.createElement("div"); bg.className = "drawer-bg"; bg.onclick = closeFacets; document.body.appendChild(bg);
  },
  saveSearch: async () => {
    const name = prompt("Name this search:", S.params.q || ""); if (!name) return;
    await guard(async () => { await api("/api/saved", { method: "POST", body: { name, params: S.params } }); await loadSaved(); toast("Saved"); });
  },
  runSaved: el => { const s = S.saved.find(x => x.id === Number(el.dataset.id)); if (s) go("search", s.params); $(".modal-bg")?.remove(); },
  delSaved: async (el, e) => { e.stopPropagation(); if (!confirm("Delete this saved search?")) return; await guard(() => api("/api/saved/" + el.dataset.id, { method: "DELETE" })); loadSaved(); },
  cd: el => { closePreview(); go("browse", {}, el.dataset.path); },
  searchHere: el => go("search", { folder: el.dataset.path }),
  rmTag: el => saveItem({ tags: (S.current.tags || []).filter(t => t !== el.dataset.v) }, true),
  lightbox: el => lightbox(el.dataset.id),
  anScan: () => guard(async () => { await api("/api/analytics/scan", { method: "POST" }); toast("Measuring the NAS in the background. This page updates when it's done."); viewAnalytics(); }),
  notifyTest: () => guard(async () => { await A.wzSaveQuiet(); $("#ntMsg").innerHTML = '<span class="muted">Sending…</span>'; const t = await api("/api/notify/test", { method: "POST" }); $("#ntMsg").innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`; }),
  sttTest: () => guard(async () => { const g = k => $(`[data-k="${k}"]`).value.trim(); $("#sttMsg").innerHTML = '<span class="muted">Testing… (a first run can take a minute while the server loads its model)</span>';
    const t = await api("/api/transcribe/test", { method: "POST", body: { url: g("transcribe_url"), model: g("transcribe_model"), key: $('[data-k="transcribe_key"]').value } });
    $("#sttMsg").innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`; }),
  copyText: el => { const t = $("#" + el.dataset.t); const v = t.value !== undefined && t.tagName === "INPUT" ? t.value : t.textContent; navigator.clipboard?.writeText(v).then(() => toast("Copied"), () => { if (t.select) t.select(); toast("Press Cmd/Ctrl+C to copy"); }); },
  rotate: el => guard(async () => { if (!confirm("Make a new private link? The old one stops working, so anything using it needs the new one.")) return; await api("/api/connections/rotate", { method: "POST", body: { which: el.dataset.which } }); S.conn = await api("/api/connections"); $("#wz").innerHTML = connectHTML(); toast("New link made"); }),
  cloudAdd: () => guard(async () => { const name = $("#cdName").value.trim();
    $("#cdMsg").innerHTML = '<span class="muted">Checking…</span>';
    await api("/api/cloud", { method: "POST", body: { name, type: $("#cdType").value, folder: $("#cdFolder").value, dest: $("#cdDest").value || "", token: $("#cdTok").value } });
    const t = await api(`/api/cloud/${encodeURIComponent(name)}/test`, { method: "POST" });
    S.conn = await api("/api/connections"); $("#wz").innerHTML = cloudHTML(); toast(t.ok ? `Added. ${t.message}. Starting the first copy.` : `Added, but the test failed: ${t.message}`, 5000);
    if (t.ok) await api("/api/cloud/sync", { method: "POST" }); }),
  cloudTest: el => guard(async () => { const t = await api(`/api/cloud/${encodeURIComponent(el.dataset.n)}/test`, { method: "POST" }); toast(t.ok ? t.message : "Failed: " + t.message, 5000); }),
  cloudRemove: el => guard(async () => { if (!confirm(`Stop copying ${el.dataset.n}? Files already copied stay on the NAS.`)) return; await api(`/api/cloud/${encodeURIComponent(el.dataset.n)}`, { method: "DELETE" }); S.conn = await api("/api/connections"); $("#wz").innerHTML = cloudHTML(); }),
  cloudSync: () => guard(async () => { await api("/api/cloud/sync", { method: "POST" }); toast("Copying in the background. New files show up as they arrive."); S.conn = await api("/api/connections"); $("#wz").innerHTML = cloudHTML(); }),
  vizTable: el => { const t = $("#" + el.dataset.t); t.classList.toggle("hidden"); el.classList.toggle("on", !t.classList.contains("hidden")); },
  mapPhoto: el => { S.photoList = [{ id: el.dataset.id, url: `${S.cfg.immich_url}/photos/${el.dataset.id}` }]; lightbox(el.dataset.id); },
  backupNow: () => guard(async () => { await api("/api/backups/run", { method: "POST" }); toast("Backing up. It takes a minute or so."); setTimeout(() => { renderSideFoot(); if (location.hash.startsWith("#/status")) viewStatus(); }, 8000); }),
  rvAll: () => $$(".rvck").forEach(c => c.checked = true),
  rvTab: el => { S.rv.tab = el.dataset.v; if (S.rvh) S.rvh.offset = 0; viewReview(); },
  calNav: el => {
    const d = Number(el.dataset.d), now = new Date(), c = S.cal || { y: now.getFullYear(), m: now.getMonth() };
    const t = d ? new Date(c.y, c.m + d, 1) : now;
    S.cal = { y: t.getFullYear(), m: t.getMonth() };
    $("#calbox").innerHTML = calendarHTML(S.calEvents || []);
  },
  rvhMore: () => { S.rvh.offset += 100; viewReviewHistory(); },
  rvhUndoSel: () => rvhBulk({ ids: [...S.rvh.sel] }, S.rvh.sel.size, S.rvh.rows.filter(r => S.rvh.sel.has(r.id))),
  rvhUndoAll: () => rvhBulk({ filter: { status: S.rvh.status, q: S.rvh.q || "" } }, S.rvh.total, null),
  rvUndo: el => guard(async () => {
    const moved = el.dataset.moved === "1";
    if (moved && !confirm("Move this file back where it was and put the suggestion back in Review?")) return;
    const r = await api(`/api/suggestions/${el.dataset.id}/undo`, { method: "POST" });
    toast(r.result === "moved back and back in Review" ? "Moved back. It's waiting in Review again." : "It's waiting in Review again.");
    S.pending = (S.pending || 0) + 1; renderNav("review");
    S.rvh.offset = 0; viewReviewHistory();
  }),
  rvShow: el => { S.rv.key = el.dataset.k === "__all__" || S.rv.key === el.dataset.k ? null : el.dataset.k; viewReview(); },
  rvGroup: async el => {
    const v = el.dataset.v, n = Number(el.dataset.n), k = el.dataset.k;
    const what = `${n.toLocaleString()} file${n === 1 ? "" : "s"} in "${rvKeyLabel(k)}"${rvFiltered() ? " (matching your filters)" : ""}`;
    if (!confirm(v === "approve" ? `Move ${what} to their suggested locations? You can undo each move in History.` : `Reject the suggestions for ${what}?`)) return;
    await guard(async () => {
      const r = await api("/api/suggestions/bulk", { method: "POST", body: { action: v, group: { by: S.rv.by, key: k, ...rvFilt() } } });
      toast(`${v === "approve" ? "Moved" : "Rejected"} ${r.done.length.toLocaleString()}${r.failed.length ? `, ${r.failed.length} couldn't be` : ""}`, 5000);
      if (r.failed.length) alert(`${r.failed.length} failed:\n` + r.failed.slice(0, 20).map(f => f.error).join("\n"));
      if (S.rv.key === k) S.rv.key = null;
      viewReview();
    });
  },
  rvEverything: async () => {
    const n = $$(".rvgroups [data-act=rvGroup][data-v=approve]").reduce((t, b) => t + Number(b.dataset.n), 0);
    if (!confirm(`Move all ${n.toLocaleString()} files shown${rvFiltered() ? " (matching your filters)" : ""} to their suggested locations? You can undo each move in History.`)) return;
    await guard(async () => {
      const r = await api("/api/suggestions/bulk", { method: "POST", body: { action: "approve", group: { all: true, ...rvFilt() } } });
      toast(`Moved ${r.done.length.toLocaleString()}${r.failed.length ? `, ${r.failed.length} couldn't be` : ""}`, 5000);
      S.rv.key = null; viewReview();
    });
  },
  rvOne: async el => {
    const id = el.dataset.id, v = el.dataset.v;
    await guard(async () => {
      const to = $(`.rvto[data-id="${id}"]`), dir = p => p.replace(/\/?[^/]*$/, "");
      if (v === "approve") await api(`/api/suggestions/${id}/approve`, { method: "POST", body: { to_path: to.value } });
      else await api(`/api/suggestions/${id}/reject`, { method: "POST" });
      S.pending = Math.max(0, S.pending - 1); renderNav("review");
      toast(v === "approve" ? "Moved" : "Rejected");
      // a corrected folder: offer to make it a rule, so the next ones go there by themselves
      const row = $(`[data-sid="${id}"]`);
      if (v === "approve" && dir(to.value) !== dir(to.dataset.orig)) await rvRulePrompt(id, dir(to.value), row, true);
      else row?.remove();
    });
  },
  rvRule: el => guard(() => rvRulePrompt(el.dataset.id, $(`.rvto[data-id="${el.dataset.id}"]`).value.replace(/\/?[^/]*$/, ""), $(`[data-sid="${el.dataset.id}"]`), false)),
  rvMakeRule: el => guard(async () => {
    const r = await api(`/api/suggestions/${el.dataset.id}/rule`, { method: "POST", body: { folder: el.dataset.folder } });
    toast(`Rule made: ${r.name}.${r.retargeted ? ` ${r.retargeted.toLocaleString()} waiting now go there too.` : ""}`, 5000);
    viewReview();
  }),
  rvLearnNo: el => { const row = el.closest(".it"); if (row.dataset.done) row.remove(); else viewReview(); },
  rvView: el => {
    const i = Number(el.dataset.i), v = i < 0 ? {} : S.rvViews[i];
    S.rv = { ...S.rv, by: v.by || "to", min: v.min || 0, max: v.max ?? 1, kind: v.kind || "", src: v.src || "", q: v.q || "", key: null };
    viewReview();
  },
  rvViewSave: () => guard(async () => {
    const name = (prompt("Name this view", [RV_KIND.find(k => k[0] === S.rv.kind && k[0])?.[1], S.rv.src && `in ${S.rv.src}`, S.rv.max < 1 && `under ${Math.round(S.rv.max * 100)}%`, S.rv.min > 0 && `${Math.round(S.rv.min * 100)}%+`, S.rv.q && `"${S.rv.q}"`].filter(Boolean).join(" ") || "My view") || "").trim();
    if (!name) return;
    S.rvViews = await api("/api/review/views", { method: "PUT", body: [...S.rvViews, { name, by: S.rv.by, min: S.rv.min, max: S.rv.max, kind: S.rv.kind, src: S.rv.src, q: S.rv.q }] });
    viewReview();
  }),
  rvViewDel: el => guard(async () => {
    const v = S.rvViews[Number(el.dataset.i)]; if (!confirm(`Delete the view "${v.name}"? Nothing waiting changes.`)) return;
    S.rvViews = await api("/api/review/views", { method: "PUT", body: S.rvViews.filter(x => x !== v) });
    viewReview();
  }),
  rvBulk: async el => {
    const ids = $$(".rvck:checked").map(c => Number(c.value)); if (!ids.length) return;
    if (el.dataset.v === "approve" && !confirm(`Move ${ids.length} file(s) to their suggested locations?`)) return;
    await guard(async () => {
      const r = await api("/api/suggestions/bulk", { method: "POST", body: { action: el.dataset.v, ids } });
      if (r.failed.length) alert(`${r.failed.length} failed:\n` + r.failed.map(f => f.error).join("\n"));
      viewReview();
    });
  },
  dupResolve: el => guard(async () => { const r = await resolveGroup(el.dataset.hash); toast(`Moved ${r.moved.length} file(s) to _to_delete`); }),
  dupAuto: async () => {
    const hashes = $$(".dgroup").map(g => g.dataset.hash); if (!hashes.length) return;
    if (!confirm(`Keep the oldest copy in ${hashes.length} sets and move the rest to _to_delete?`)) return;
    let n = 0;
    for (const h of hashes) { const radios = $$(`input[name="k-${CSS.escape(h)}"]`); radios[0].checked = true; const r = await resolveGroup(h).catch(() => null); if (r) n += r.moved.length; }
    toast(`Moved ${n} extra copies to _to_delete`);
  },
  ruleEdit: el => ruleForm(el.dataset.id ? S.rules[el.dataset.id] : {}),
  ruleToggle: el => guard(async () => { const r = S.rules[el.dataset.id]; await api(`/api/rules/${r.id}`, { method: "PUT", body: { ...r, enabled: !r.enabled } }); viewRules(); }),
  ruleDel: el => guard(async () => { if (!confirm("Delete this rule?")) return; await api(`/api/rules/${el.dataset.id}`, { method: "DELETE" }); viewRules(); }),
  ruleApply: el => guard(async () => {
    const r = await api(`/api/rules/${el.dataset.id}/apply`, { method: "POST" });
    toast(`Matched ${r.matched} · tagged ${r.updated} · ${r.suggested} moves sent to Review`, 4000); refreshPending();
  }),
  undo: el => guard(async () => { await api(`/api/moves/${el.dataset.id}/undo`, { method: "POST" }); toast("Undone"); viewHistory(); }),
  scan: () => guard(async () => { await api("/api/scan", { method: "POST" }); toast("Scan queued; the worker picks it up within a minute."); }),
  moreMenu: () => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal"><div class="nav">${navItems().filter(([r]) => MORE.includes(r)).map(([r, l, ic]) => `<a href="#/${r}">${icon(ic)}${l}</a>`).join("")}</div>
      <h3>Saved searches</h3><div class="saved">${S.saved.map(s => `<a href="javascript:void 0" data-act="runSaved" data-id="${s.id}">${icon("star")}${esc(s.name)}</a>`).join("") || '<div class="muted small">None yet.</div>'}</div></div>`;
    bg.onclick = e => { if (e.target === bg || e.target.closest("a[href]")) bg.remove(); };
    document.body.appendChild(bg);
  },
};
function rerenderItems() {
  const r = $("#results"); if (!r) return;
  const { route } = parseHash();
  if (route === "search" || route === "browse") { if (S.results.length) r.innerHTML = itemsHTML(S.results); }
  $$(".toolbar .right").forEach(el => { const keep = [...el.children].filter(c => !["layout", "selecting"].includes(c.dataset.act)); el.innerHTML = layoutButtons(); keep.forEach(c => el.appendChild(c)); });
}
document.addEventListener("click", e => {
  const el = e.target.closest("[data-act]");
  if (!el || el.tagName === "SELECT" || (el.tagName === "INPUT" && el.dataset.act !== "pick")) return;
  const fn = A[el.dataset.act]; if (!fn) return;
  if (el.tagName === "A" && el.getAttribute("href") === "javascript:void 0") e.preventDefault();
  if (el.dataset.act === "open" && S.selecting && el.classList.contains("it")) { const ck = $(".ck", el); ck.checked = !ck.checked; return A.pick(ck, e); }
  fn(el, e);
});
document.addEventListener("input", e => {
  if (e.target.dataset.act === "ptile") { ls("ptile", e.target.value); applyTileSize(); }
  // live while the picker is open; the swatches redraw on "change", when it closes
  if (e.target.dataset.act === "accentPick" && HEX.test(e.target.value)) {
    ls("accent", e.target.value.toLowerCase()); applyTheme();
    const c = $(".appear-chips span:first-child"); if (c) c.innerHTML = `<i style="background:${e.target.value}"></i>You picked ${e.target.value.toUpperCase()}`;
  }
});
document.addEventListener("change", e => {
  const el = e.target, act = el.dataset.act;
  if (act === "sort") setParams({ sort: el.value === "relevance" ? "" : el.value });
  if (act === "mode") setParams({ mode: el.value === "hybrid" ? "" : el.value });
  if (act === "fin") setParams({ [el.dataset.k]: el.value.trim() });
  if (act === "ddays") go("deadlines", { days: el.value });
  if (act === "rvBy") { S.rv = { ...S.rv, by: el.value, key: null }; viewReview(); }
  if (act === "accentPick") refreshAppearance();
  if (act === "rvhStatus") { S.rvh.status = el.value; S.rvh.offset = 0; viewReviewHistory(); }
  if (act === "rvhQ") { S.rvh.q = el.value.trim(); S.rvh.offset = 0; viewReviewHistory(); }
  if (act === "rvhPick") { const id = Number(el.dataset.id); el.checked ? S.rvh.sel.add(id) : S.rvh.sel.delete(id); rvhBar(); }
  if (act === "rvhAll") { S.rvh.rows.filter(r => r.can_undo).forEach(r => el.checked ? S.rvh.sel.add(r.id) : S.rvh.sel.delete(r.id)); $$(".rvck[data-id]").forEach(ck => { ck.checked = el.checked; }); rvhBar(); }
  if (act === "rvSure") { const [a, b] = el.value.split("-").map(Number); S.rv.min = a; S.rv.max = b; S.rv.key = null; viewReview(); }
  if (act === "rvKind") { S.rv.kind = el.value; S.rv.key = null; viewReview(); }
  if (act === "rvSrc" || act === "rvQ") { S.rv[act === "rvSrc" ? "src" : "q"] = el.value.trim(); S.rv.key = null; viewReview(); }
  if (act === "bsort") { const { rest } = parseHash(); go("browse", { sort: el.value }, rest); }
});
$("#qform").addEventListener("submit", e => {
  e.preventDefault(); $("#q").blur();
  const q = $("#q").value.trim(); const { route } = parseHash();
  route === "search" ? setParams({ q, sort: "", exact: "" }) : go("search", q ? { q } : {});
});
document.addEventListener("keydown", e => {
  if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) { e.preventDefault(); $("#q").focus(); }
  if (e.key === "Escape" && $(".themepop")) { $(".themepop").remove(); return; }
  if (e.key === "Escape") { if ($(".modal-bg")) $(".modal-bg").remove(); else if ($("#pv").classList.contains("open")) closePreview(); else closeFacets(); }
});

// ---------------------------------------------------------------- boot
async function loadSaved() { S.saved = await api("/api/saved").catch(() => []); renderSaved(); }
async function refreshPending() { const s = await api("/api/stats").catch(() => null); if (s) { S.pending = s.pending; S.due = s.due_30; renderNav(parseHash().route); } }
window.addEventListener("hashchange", () => { if ($(".themepop")) { $(".themepop").remove(); $("#themeBtn").classList.remove("on"); } if (S.cleanup) { S.cleanup(); S.cleanup = null; } closePreview(); render(); });
(async () => {
  applyTheme();   // also moves an older saved theme to the new accent colors
  S.cfg = await api("/api/config").catch(() => S.cfg);
  loadSaved(); refreshPending(); renderSideFoot();   // the version is in the sidebar's footer
  if (S.cfg.setup_done === false && !location.hash.startsWith("#/setup")) location.hash = "#/setup"; else render();
  setInterval(refreshPending, 60000);
  setInterval(renderSideFoot, 120000);
})();
