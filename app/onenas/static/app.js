/* OneNAS: built from web/src by esbuild. Edit the .ts files, not this. */
"use strict";
(() => {
  // src/dom.ts
  var $ = (s, r = document) => r.querySelector(s);
  var $maybe = (s, r = document) => r.querySelector(s);
  var $$ = (s, r = document) => [...r.querySelectorAll(s)];
  var ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  var esc = (s) => (s ?? "").toString().replace(/[&<>"']/g, (c) => ESC[c] ?? c);
  var snip = (s) => esc(s).replace(/&lt;mark&gt;/g, "<mark>").replace(/&lt;\/mark&gt;/g, "</mark>");
  var fmtBytes = (v) => {
    let b = Number(v) || 0;
    const u = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (b >= 1024 && i < 4) {
      b /= 1024;
      i++;
    }
    return b.toFixed(i ? 1 : 0) + " " + u[i];
  };
  var fmtDate = (d) => d ? new Date(d).toLocaleDateString(void 0, { year: "numeric", month: "short", day: "numeric" }) : "";
  var isPhone = () => matchMedia("(max-width:820px)").matches;
  function ls(k, v) {
    try {
      if (v === void 0) return localStorage.getItem("onenas." + k) ?? localStorage.getItem("hub." + k);
      localStorage.setItem("onenas." + k, v);
    } catch {
      return null;
    }
  }
  var debounce = (fn, ms) => {
    let t;
    return (...a) => {
      clearTimeout(t);
      t = setTimeout(() => fn(...a), ms);
    };
  };
  var dirOf = (p) => p.includes("/") ? p.slice(0, p.lastIndexOf("/")) : "";
  async function api(path, opts = {}) {
    const body = opts.body === void 0 ? void 0 : typeof opts.body === "string" ? opts.body : JSON.stringify(opts.body);
    const r = await fetch(path, { method: opts.method ?? "GET", headers: { "Content-Type": "application/json", ...opts.headers }, ...body === void 0 ? {} : { body } });
    if (r.status === 401) {
      location.href = "/login";
      throw new Error("Please sign in");
    }
    if (!r.ok) {
      let m = r.statusText;
      try {
        m = (await r.json()).detail || m;
      } catch {
      }
      throw new Error(m);
    }
    return await r.json();
  }
  var errText = (e) => e instanceof Error ? e.message : String(e);
  function toast(msg, ms = 2600) {
    const t = document.createElement("div");
    t.className = "toast";
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), ms);
  }
  async function guard(fn) {
    try {
      return await fn();
    } catch (e) {
      toast(errText(e) || String(e), 4e3);
      return void 0;
    }
  }
  var ICONS = {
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
    plus: '<path d="M12 5v14M5 12h14"/>',
    upload: '<path d="M12 16V4M7 9l5-5 5 5M5 20h14"/>',
    box: '<path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
    trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    taxes: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
    similar: '<rect x="3" y="7" width="12" height="12" rx="2"/><path d="M9 3h10a2 2 0 0 1 2 2v10"/>',
    lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    ask: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12z"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.4V14"/><path d="M12 17h.01"/>',
    cal: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    palette: '<path d="M12 21a9 9 0 1 1 9-9c0 2.5-2 3.5-3.5 3.5H15a2 2 0 0 0-1.4 3.4c.4.4.4 1.1 0 1.5-.4.4-1 .6-1.6.6z"/><circle cx="7.5" cy="10.5" r="1.2"/><circle cx="12" cy="7.5" r="1.2"/><circle cx="16.5" cy="10.5" r="1.2"/>',
    eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    camera: '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3z"/><circle cx="12" cy="13" r="3"/>',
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
    arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>'
  };
  var icon = (n) => `<svg class="i" viewBox="0 0 24 24">${ICONS[n] || ""}</svg>`;
  var KIND_LABEL = { image: "Images", video: "Videos", audio: "Audio", pdf: "PDFs", document: "Documents", spreadsheet: "Spreadsheets", presentation: "Presentations", archive: "Archives", code: "Code & config", email: "Email", model3d: "3D & CAD", design: "Design files", ebook: "E-books", calendar: "Calendars", contact: "Contacts", track: "GPS tracks", finance: "Bank exports", sidecar: "Photo sidecars", other: "Other" };
  var SORT_LABEL = { relevance: "Best match", newest: "Newest", oldest: "Oldest", largest: "Largest", smallest: "Smallest", name: "Name" };
  var tgt = (e) => e.target;
  function need(v, what = "That") {
    if (v === null || v === void 0) throw new Error(`${what} isn't loaded yet. Reload the page and try again.`);
    return v;
  }
  var tgtEl = (e) => e.target;
  var qs = (p) => new URLSearchParams(Object.entries(p).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)])).toString();

  // src/state.ts
  var S = {
    cfg: { categories: [] },
    params: {},
    results: [],
    total: 0,
    sel: /* @__PURE__ */ new Set(),
    selecting: false,
    layout: ls("layout") || "list",
    saved: [],
    pending: 0,
    folders: null,
    byId: /* @__PURE__ */ new Map(),
    photoList: [],
    chat: [],
    muList: [],
    muCont: [],
    plPending: [],
    links: [],
    accts: [],
    calEvents: [],
    unitSug: [],
    ivFiles: [],
    sim: [],
    trash: [],
    trashSel: /* @__PURE__ */ new Set(),
    rulesList: [],
    dupes: {},
    rules: {},
    act: { kind: "", q: "", offset: 0 },
    rv: { by: "to", min: 0, max: 1, kind: "", src: "", q: "", key: null, tab: "queue" }
  };
  var view = () => $("#view");

  // src/items.ts
  function extBadge(it) {
    return `<span class="badge-ext">${esc((it.ext || "").replace(".", "") || it.kind || "file").slice(0, 5)}</span>`;
  }
  function thumbHTML(it) {
    const tryThumb = it.kind === "image" || it.kind === "pdf" || (S.cfg.thumb_exts || []).includes((it.ext || "").toLowerCase());
    return tryThumb ? `<img loading="lazy" src="/api/thumb/${it.id}" alt="" data-fallback="${esc((it.ext || "").replace(".", "") || it.kind)}">` : extBadge(it);
  }
  document.addEventListener("error", (e) => {
    const img = e.target;
    if (!(img instanceof HTMLElement)) return;
    if (img.tagName === "IMG" && img.dataset.fallback !== void 0 && !img.dataset.failed) {
      img.dataset.failed = "1";
      img.outerHTML = `<span class="badge-ext">${esc((img.dataset.fallback ?? "").slice(0, 5))}</span>`;
    }
  }, true);
  var money = (a) => a == null ? "" : (Number(a) < 0 ? "-$" : "$") + Math.abs(Number(a)).toLocaleString(void 0, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  function dueChip(exp) {
    if (!exp) return "";
    const d = Math.round(((/* @__PURE__ */ new Date(exp + "T00:00:00")).getTime() - new Date((/* @__PURE__ */ new Date()).toDateString()).getTime()) / 864e5);
    const cls = d < 0 ? "chip due over" : d <= 30 ? "chip due soon" : "chip due";
    const label = d < 0 ? `ended ${fmtDate(exp + "T00:00:00")}` : d === 0 ? "due today" : d <= 60 ? `due in ${d}d` : `ends ${fmtDate(exp + "T00:00:00")}`;
    return `<span class="${cls}">${esc(label)}</span>`;
  }
  function chipsHTML(it) {
    const dt = (it.doc_type ? `<span class="chip kind">${esc(it.doc_type)}</span>` : "") + (it.amount != null ? `<span class="chip kind">${money(it.amount)}</span>` : "") + dueChip(it.expires);
    const c = dt + (it.category ? `<span class="chip cat">${esc(it.category)}</span>` : "");
    const t = (it.tags || []).slice(0, 6).map((x) => `<span class="chip">${esc(x)}</span>`).join("");
    const l = it.locked ? `<span class="chip lock" title="Edited by you; the AI won't change it">${icon("lock")}edited</span>` : "";
    return c || t || l ? `<div class="chips">${c}${t}${l}</div>` : "";
  }
  function where(it) {
    return esc(dirOf(it.path) || "/");
  }
  var tnHTML = (it) => it.live_id ? `<div class="tn islive" data-live-src="/api/file/${it.live_id}">${thumbHTML(it)}<span class="livebadge">LIVE</span></div>` : it.kind === "video" ? `<div class="tn hoverplay" data-live-src="/api/file/${it.id}">${thumbHTML(it)}</div>` : `<div class="tn">${thumbHTML(it)}</div>`;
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
  function itemsHTML(items) {
    return `<div class="${S.layout}">${items.map(itemHTML).join("")}</div>`;
  }
  function layoutButtons() {
    return `<button class="sm ${S.layout === "list" ? "primary" : ""}" data-act="layout" data-v="list" aria-label="List">${icon("list")}</button>
          <button class="sm ${S.layout === "grid" ? "primary" : ""}" data-act="layout" data-v="grid" aria-label="Grid">${icon("grid")}</button>
          <button class="sm ${S.selecting ? "primary" : ""}" data-act="selecting">Select</button>`;
  }
  function updateBulk() {
    let bar = $(".bulkbar");
    if (!S.sel.size) {
      bar?.remove();
      return;
    }
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "bulkbar";
      document.body.appendChild(bar);
    }
    bar.innerHTML = `<strong>${S.sel.size} selected</strong><button class="sm" data-act="bulkAddTag">Add tag</button><button class="sm" data-act="bulkRmTag">Remove tag</button><button class="sm" data-act="bulkCat">Set category</button><button class="sm" data-act="bulkRename">Rename…</button>${canManage() ? `<button class="sm" data-act="fsMoveSel">Move to…</button><button class="sm" data-act="fsTrashSel">Delete</button>` : ""}<button class="sm" data-act="selAll">All on page</button><button class="sm" data-act="selClear">Clear</button>`;
  }
  async function bulkEdit(body) {
    await guard(async () => {
      await api("/api/items/bulk", { method: "POST", body: { ids: [...S.sel], ...body } });
      toast(`Updated ${S.sel.size} files`);
      S.sel.clear();
      updateBulk();
      render();
    });
  }
  function chooseCategory() {
    return new Promise((res) => {
      const bg = document.createElement("div");
      bg.className = "modal-bg";
      bg.innerHTML = `<div class="modal"><h2>Set category</h2><select id="bcat" style="width:100%"><option value="">(none)</option>${S.cfg.categories.map((c) => `<option>${esc(c)}</option>`).join("")}</select><div class="actions" style="justify-content:flex-end"><button data-m="cancel">Cancel</button><button class="primary" data-m="ok">Apply</button></div></div>`;
      bg.onclick = (e) => {
        const m = tgtEl(e).dataset.m;
        if (e.target === bg || m === "cancel") {
          bg.remove();
          res(null);
        }
        if (m === "ok") {
          const v = $("#bcat").value;
          bg.remove();
          res({ v });
        }
      };
      document.body.appendChild(bg);
    });
  }
  var actions = {
    pick: (el, e) => {
      e.stopPropagation();
      const id = Number(el.dataset.id);
      el.checked ? S.sel.add(id) : S.sel.delete(id);
      el.closest(".it")?.classList.toggle("sel", el.checked);
      updateBulk();
    },
    selecting: () => {
      S.selecting = !S.selecting;
      if (!S.selecting) {
        S.sel.clear();
        updateBulk();
      }
      rerenderItems();
    },
    selAll: () => {
      S.results.forEach((r) => S.sel.add(r.id));
      S.selecting = true;
      rerenderItems();
      updateBulk();
    },
    selClear: () => {
      S.sel.clear();
      updateBulk();
      rerenderItems();
    },
    bulkAddTag: () => {
      const t = prompt("Tag to add to the selected files:");
      if (t && t.trim()) bulkEdit({ add_tags: [t.trim()] });
    },
    bulkRmTag: () => {
      const t = prompt("Tag to remove from the selected files:");
      if (t && t.trim()) bulkEdit({ remove_tags: [t.trim()] });
    },
    bulkCat: async () => {
      const r = await chooseCategory();
      if (r) bulkEdit({ category: r.v });
    }
  };

  // src/photos.ts
  async function viewPhotos(params) {
    const kind = params.kind || "";
    const together = S.cfg.media_tabs === "together";
    const what = kind === "videos" ? "videos" : kind === "photos" ? "photos" : "photos and videos";
    const base = kind === "videos" && !together ? "videos" : "photos";
    renderNav(base);
    if (!S.cfg.immich) {
      view().innerHTML = `<div class="empty">Immich isn't connected. Add it in Settings → Immich.</div>`;
      return;
    }
    const q = params.q || "";
    const seg = together ? `<div class="segl">${[["", "All"], ["photos", "Photos"], ["videos", "Videos"]].map(([k2, l]) => `<a href="#/photos${k2 || q ? "?" + new URLSearchParams({ ...k2 ? { kind: k2 } : {}, ...q ? { q } : {} }) : ""}" class="${kind === k2 ? "on" : ""}">${l}</a>`).join("")}</div>` : "";
    view().innerHTML = `<div class="row wrap" style="margin-bottom:12px;gap:10px"><form class="row grow" id="pform" style="max-width:560px"><input class="grow" name="q" placeholder="Search ${what}: beach, birthday, a person's name…" value="${esc(q)}"><button class="primary">Search</button></form>${seg}
    ${q ? `<a href="#/${base}${together && kind ? "?kind=" + kind : ""}" class="small">Back to timeline</a>` : ""}
    <label class="psize small muted" title="Thumbnail size">${icon("grid")}<input type="range" min="70" max="340" step="10" value="${tileSize()}" data-act="ptile" aria-label="Thumbnail size"></label></div><div id="pbody"></div><div id="psent" style="height:40px"></div>`;
    applyTileSize();
    $("#pform").onsubmit = (e) => {
      e.preventDefault();
      const v = String(new FormData(e.target).get("q") ?? "").trim();
      go(base, { ...together && kind ? { kind } : {}, ...v ? { q: v } : {} });
    };
    S.photoList = [];
    const k = kind ? "&kind=" + kind : "";
    if (q) {
      const r = await api("/api/photos?q=" + encodeURIComponent(q) + k);
      const seenQ = /* @__PURE__ */ new Set();
      S.photoList = (r.results || []).filter((a) => {
        const key = a.checksum || a.id;
        if (seenQ.has(key)) return false;
        seenQ.add(key);
        return true;
      });
      $("#pbody").innerHTML = S.photoList.length ? `<div class="pgrid">${S.photoList.map(photoTile).join("")}</div>` : `<div class="empty">${esc(r.error || `No ${what} matched.`)}</div>`;
      return;
    }
    let page = 1, lastMonth = "", loading = false, done = false, grid = null;
    const body = $("#pbody"), seen = /* @__PURE__ */ new Set();
    const load = async () => {
      if (loading || done) return;
      loading = true;
      const r = await api(`/api/photos/timeline?page=${page}${k}`).catch((e) => ({ items: [], error: errText(e) }));
      if (r.error && page === 1) body.innerHTML = `<div class="empty">${esc(r.error)}</div>`;
      for (const a of r.items) {
        const key = a.checksum || a.id;
        if (seen.has(a.id) || seen.has(key)) continue;
        seen.add(a.id);
        seen.add(key);
        const m = a.taken ? new Date(a.taken).toLocaleDateString(void 0, { year: "numeric", month: "long" }) : "Undated";
        if (m !== lastMonth || !grid) {
          body.insertAdjacentHTML("beforeend", `<div class="month">${esc(m)}</div><div class="pgrid"></div>`);
          grid = body.lastElementChild;
          lastMonth = m;
        }
        grid.insertAdjacentHTML("beforeend", photoTile(a));
        S.photoList.push(a);
      }
      if (page === 1 && !r.items.length && !r.error) body.innerHTML = `<div class="empty">No ${what} yet. Has Immich finished scanning your library?</div>`;
      if (r.next) page = r.next;
      else done = true;
      loading = false;
    };
    await load();
    const io = new IntersectionObserver((es) => es.some((e) => e.isIntersecting) && load(), { rootMargin: "800px" });
    io.observe($("#psent"));
    S.cleanup = () => io.disconnect();
  }
  function loadMapLib() {
    if (window.L && "markerClusterGroup" in window.L) return Promise.resolve();
    const V2 = "/static/vendor/leaflet/";
    for (const f of ["leaflet.css", "MarkerCluster.css", "MarkerCluster.Default.css"])
      if (!document.querySelector(`link[href="${V2 + f}"]`)) document.head.insertAdjacentHTML("beforeend", `<link rel="stylesheet" href="${V2 + f}">`);
    const js = (src) => new Promise((ok, bad) => {
      const s = document.createElement("script");
      s.src = src;
      s.onload = () => ok();
      s.onerror = () => bad(new Error("Couldn't load the map"));
      document.head.appendChild(s);
    });
    return (window.L ? Promise.resolve() : js(V2 + "leaflet.js")).then(() => js(V2 + "leaflet.markercluster.js"));
  }
  async function viewMap(params) {
    renderNav("map");
    const show = params.show || "all";
    view().innerHTML = `<div class="toolbar wrap"><h2 style="margin:0">Map</h2>
      <div class="segl" id="mapseg">${[["all", "Everything"], ["media", "Photos & videos"], ["files", "Files"]].map(([k, l]) => `<a href="#/map${k === "all" ? "" : "?show=" + k}" class="${show === k ? "on" : ""}">${l}</a>`).join("")}</div>
      <span id="mapinfo" class="small muted"></span></div>
    <div id="map" class="mapbox"><div class="empty">Loading map…</div></div>`;
    let pts;
    try {
      [, pts] = await Promise.all([loadMapLib(), api("/api/map/points")]);
    } catch (e) {
      $("#map").innerHTML = `<div class="empty">${esc(errText(e))}</div>`;
      return;
    }
    if (!$("#map")) return;
    $("#map").innerHTML = "";
    const map = L.map("map", { worldCopyJump: true, zoomControl: !isPhone() });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>' }).addTo(map);
    const thumbHTML2 = (src, cls, n) => `<div class="mthumb ${cls}${n ? " stack" : ""}"><img src="${src}" alt="" loading="lazy" onerror="this.remove()">${n ? `<span class="mbadge">${n > 999 ? Math.round(n / 100) / 10 + "k" : n}</span>` : ""}</div>`;
    const pin = (src, cls) => L.divIcon({ html: thumbHTML2(src, cls), className: "mpin", iconSize: [44, 44], iconAnchor: [22, 22], popupAnchor: [0, -20] });
    const cluster = (cls) => L.markerClusterGroup({
      showCoverageOnHover: false,
      maxClusterRadius: 60,
      chunkedLoading: true,
      spiderfyDistanceMultiplier: 1.8,
      iconCreateFunction: (c) => {
        const first = c.getAllChildMarkers()[0];
        return L.divIcon({ html: thumbHTML2(first.options.thumb, cls, c.getChildCount()), className: "mpin", iconSize: [56, 56], iconAnchor: [28, 28] });
      }
    });
    const bounds = [];
    const media = show !== "files" ? pts.immich : [], files = show !== "media" ? pts.files : [];
    if (media.length) {
      const g = cluster("media");
      for (const p of media) {
        const thumb = `/api/immich/thumb/${encodeURIComponent(p.id)}`;
        const m = L.marker([p.lat, p.lon], { icon: pin(thumb, "media"), thumb });
        m.bindPopup(() => `<div class="mpop"><img src="/api/immich/thumb/${esc(p.id)}" alt="" onerror="this.remove()"><div class="small">${esc(p.place || "")}</div>
        <div class="row" style="gap:6px;margin-top:6px"><button class="sm primary" data-act="mapPhoto" data-id="${esc(p.id)}">View</button>${S.cfg.immich_url ? `<a href="${esc(S.cfg.immich_url)}/photos/${esc(p.id)}" target="_blank" rel="noopener"><button class="sm">Open in Immich</button></a>` : ""}</div></div>`, { minWidth: 180 });
        g.addLayer(m);
        bounds.push([p.lat, p.lon]);
      }
      map.addLayer(g);
    }
    if (files.length) {
      const g = cluster("files");
      for (const p of files) {
        if (p.track) {
          const line = L.polyline(p.track, { color: "#e0892b", weight: 3, opacity: 0.9 }).addTo(map);
          line.bindPopup(`<div class="mpop"><b class="small">${esc(p.name)}</b><div class="small muted">${esc(p.folder || "/")}</div>
          <div class="row" style="gap:6px;margin-top:6px"><button class="sm primary" data-act="open" data-id="${p.id}">Open</button></div></div>`);
          p.track.forEach((pt) => bounds.push(pt));
          const m2 = L.marker([p.lat, p.lon], { icon: L.divIcon({ className: "mtrack", iconSize: [14, 14] }) });
          m2.on("click", () => line.openPopup());
          g.addLayer(m2);
          bounds.push([p.lat, p.lon]);
          continue;
        }
        const thumb = `/api/thumb/${p.id}`;
        const m = L.marker([p.lat, p.lon], { icon: pin(thumb, "files"), thumb });
        m.bindPopup(() => `<div class="mpop"><img src="/api/thumb/${p.id}" alt="" onerror="this.remove()"><b class="small">${esc(p.name)}</b><div class="small muted">${esc(p.folder || "/")}</div>
        <div class="row" style="gap:6px;margin-top:6px"><button class="sm primary" data-act="open" data-id="${p.id}">Open</button></div></div>`, { minWidth: 180 });
        g.addLayer(m);
        bounds.push([p.lat, p.lon]);
      }
      map.addLayer(g);
    }
    if (bounds.length) map.fitBounds(bounds, { padding: [30, 30], maxZoom: 15 });
    else map.setView([30, -40], 2);
    $("#mapinfo").innerHTML = [
      pts.immich.length ? `<span class="mkey media"></span>${pts.immich.length.toLocaleString()} photos & videos` : "",
      pts.files.length ? `<span class="mkey files"></span>${pts.files.length.toLocaleString()} files` : "",
      pts.immich_error ? `<span class="err">${esc(pts.immich_error)}</span>` : "",
      !bounds.length && !pts.immich_error ? "Nothing with a location yet. Photos from a phone usually have one; Immich needs to finish reading them first." : ""
    ].filter(Boolean).join(" · ");
    S.cleanup = () => map.remove();
  }
  var tileSize = () => {
    const n = Number(ls("ptile"));
    return n >= 70 && n <= 340 ? n : 130;
  };
  var applyTileSize = () => document.documentElement.style.setProperty("--ptile", tileSize() + "px");
  function photoInfo(a) {
    const d = a.taken ? new Date(a.taken.replace(/Z$|[+-]\d\d:\d\d$/, "")) : null;
    const when = d && !isNaN(d.getTime()) ? d.toLocaleString(void 0, { dateStyle: "medium", timeStyle: "short" }) : "";
    const lines = [
      `<b>${esc(when || a.name || "")}</b>${a.type === "VIDEO" && a.duration ? ` · ${esc(a.duration)}` : ""}${a.live ? " · Live" : ""}`,
      a.place && `${icon("map")}${esc(a.place)}`,
      a.people && `${esc(a.people.join(", "))}`,
      (a.camera || a.settings) && `${esc([a.camera, a.settings].filter(Boolean).join(" · "))}`,
      a.caption && `<span class="pcap">${esc(a.caption)}</span>`,
      `<span class="pdim">${esc([a.name, a.dims, a.bytes ? fmtBytes(a.bytes) : ""].filter(Boolean).join(" · "))}</span>`
    ].filter(Boolean);
    return `<span class="pinfo">${lines.map((l) => `<span>${l}</span>`).join("")}</span>`;
  }
  var photoTile = (a) => `<a href="javascript:void 0" data-act="lightbox" data-id="${esc(a.id)}" data-url="${esc(a.url)}" class="${a.type === "VIDEO" ? "isvid hoverplay" : ""}${a.live ? " islive" : ""}" ${a.live ? `data-live="${esc(a.live)}"` : a.type === "VIDEO" ? `data-live-src="/api/immich/video/${esc(a.id)}"` : ""} aria-label="${esc([a.caption || a.name, a.place].filter(Boolean).join(", "))}">
  <img loading="lazy" src="/api/immich/thumb/${esc(a.id)}${a.type === "VIDEO" ? "?kind=video" : ""}" alt="" onerror="this.parentNode.classList.add('nothumb');this.remove()">
  ${a.type === "VIDEO" ? `<span class="vid">${icon("play")}${a.duration ? esc(a.duration) : ""}</span>` : ""}${a.live ? `<span class="livebadge">LIVE</span>` : ""}${photoInfo(a)}</a>`;
  function livePlay(el, sound) {
    const src = el && (el.dataset.liveSrc || el.dataset.live && `/api/immich/video/${el.dataset.live}`);
    if (!src || el.querySelector("video.livevid")) return;
    const v = Object.assign(document.createElement("video"), { className: "livevid", muted: !sound, playsInline: true, src });
    v.setAttribute("playsinline", "");
    v.onerror = () => liveStop(el);
    if (el.classList.contains("hoverplay")) v.loop = true;
    else v.onended = () => liveStop(el);
    el.appendChild(v);
    el.classList.add("liveon");
    v.play().catch(() => {
      v.muted = true;
      v.play().catch(() => liveStop(el));
    });
  }
  function liveStop(el) {
    const v = el && el.querySelector("video.livevid");
    if (v) {
      v.pause();
      v.removeAttribute("src");
      v.load();
      v.remove();
    }
    if (el) el.classList.remove("liveon");
  }
  (function liveEvents() {
    const hover = matchMedia("(hover: hover)").matches;
    if (hover) {
      let hoverT;
      document.addEventListener("mouseover", (e) => {
        const el = e.target.closest(".islive:not(.lbmedia), .hoverplay");
        if (el && !el.contains(e.relatedTarget)) {
          clearTimeout(hoverT);
          hoverT = setTimeout(() => livePlay(el, false), 220);
        }
      });
      document.addEventListener("mouseout", (e) => {
        const el = e.target.closest(".islive:not(.lbmedia), .hoverplay");
        if (el && !el.contains(e.relatedTarget)) {
          clearTimeout(hoverT);
          liveStop(el);
        }
      });
    }
    let timer, held = null;
    document.addEventListener("pointerdown", (e) => {
      const el = e.target.closest(".islive, .hoverplay");
      if (!el || hover && !el.matches(".lbmedia") && e.pointerType === "mouse") return;
      timer = setTimeout(() => {
        held = el;
        liveStop(el);
        livePlay(el, true);
      }, 280);
    });
    const up = () => {
      clearTimeout(timer);
      if (held) {
        const el = held;
        setTimeout(() => {
          liveStop(el);
          if (held === el) held = null;
        }, 0);
      }
    };
    document.addEventListener("pointerup", up);
    document.addEventListener("pointercancel", up);
    document.addEventListener("click", (e) => {
      if (held && held.contains(e.target)) {
        e.preventDefault();
        e.stopPropagation();
        held = null;
      }
    }, true);
    document.addEventListener("contextmenu", (e) => {
      if (e.target.closest(".islive, .hoverplay")) e.preventDefault();
    });
  })();
  var DETAIL_KEYS = [
    "Format",
    "Title",
    "Designer",
    "Printer",
    "Plates",
    "Objects",
    "Filament types",
    "Filament",
    "Print time",
    "Layer height",
    "Nozzle",
    "Slicer",
    "Triangles",
    "Size",
    "Name",
    "Author",
    "Organization",
    "Made with",
    "Parts",
    "Description",
    "Length",
    "Resolution",
    "Frame rate",
    "Video codec",
    "Audio codec",
    "Artist",
    "Album",
    "Album artist",
    "Year",
    "Genre",
    "Track",
    "Bitrate",
    "Events",
    "First event",
    "Last event",
    "Contacts",
    "Distance",
    "Points",
    "Start",
    "End",
    "Institution",
    "Account",
    "Period",
    "Ending balance",
    "Transactions",
    "Messages",
    "Publisher",
    "Published",
    "Language",
    "Rating",
    "Label",
    "Keywords",
    "Caption"
  ];
  function detailRows(m) {
    if (!m) return "";
    return DETAIL_KEYS.filter((k) => m[k] !== void 0 && m[k] !== "" && !(k === "Format" && m["RAW format"])).map((k) => {
      let v = m[k];
      if (k === "Rating") v = typeof v === "number" ? "★".repeat(v) + "☆".repeat(5 - v) : v;
      if (k === "Description" || k === "Parts") v = String(v).slice(0, 200);
      return `<div>${k === "Size" ? "Size (model units)" : k}</div><div>${esc(String(v))}${k === "Distance" ? ' · <a href="#/map?show=files">show on map</a>' : ""}</div>`;
    }).join("");
  }
  function cameraRows(m) {
    if (!m) return "";
    const g = (...ks) => {
      for (const k of ks) if (m[k]) return String(m[k]);
      return "";
    };
    const make = g("Make", "tiff:Make", "exif:Make"), model = g("Model", "tiff:Model", "exif:Model");
    const camera = model && make && !model.toLowerCase().startsWith(make.toLowerCase().split(" ")[0]) ? `${make} ${model}` : model || make;
    const exp = g("ExposureTime", "exif:ExposureTime");
    const settings = [g("FNumber"), exp && (exp.includes("/") || Number(exp) >= 1 ? exp + "s" : "1/" + Math.round(1 / Number(exp)) + "s"), g("ISO", "exif:IsoSpeedRatings") && "ISO " + g("ISO", "exif:IsoSpeedRatings"), g("FocalLength")].filter(Boolean).join(" · ");
    const taken = g("DateTimeOriginal", "exif:DateTimeOriginal");
    const rows = [
      ["Format", g("RAW format")],
      ["Camera", camera],
      ["Lens", g("Lens")],
      ["Settings", settings],
      ["Taken", taken && !isNaN(new Date(taken).getTime()) ? new Date(taken).toLocaleString() : taken],
      ["GPS", m["geo:lat"] ? `<a href="#/map">${Number(m["geo:lat"]).toFixed(4)}, ${Number(m["geo:long"]).toFixed(4)}</a>` : ""]
    ];
    return rows.filter((r) => r[1]).map(([k, v]) => `<div>${k}</div><div>${k === "GPS" ? v : esc(v)}</div>`).join("");
  }
  function lightbox(id) {
    const list = S.photoList || [];
    let i = Math.max(0, list.findIndex((a) => a.id === id));
    const lb = document.createElement("div");
    lb.className = "lightbox";
    const show = () => {
      const a = list[i] || { id, url: "#" };
      if (a.live === void 0 && a.type === void 0 && a.id) {
        a.live = null;
        api(`/api/immich/asset/${encodeURIComponent(a.id)}`).then((d) => {
          Object.assign(a, d);
          if (list[i] === a && document.body.contains(lb)) show();
        }).catch(() => {
        });
      }
      const media = a.type === "VIDEO" ? `<video controls autoplay playsinline preload="metadata" poster="/api/immich/thumb/${esc(a.id)}?size=preview" src="/api/immich/video/${esc(a.id)}"></video>` : `<div class="lbmedia${a.live ? " islive" : ""}" ${a.live ? `data-live="${esc(a.live)}"` : ""}><img src="/api/immich/thumb/${esc(a.id)}?size=preview" alt="" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'lb-missing',textContent:'Immich hasn't made a preview for this yet.'}))">${a.live ? `<span class="livebadge">LIVE</span>` : ""}</div>`;
      lb.innerHTML = `${media}${a.caption ? `<div class="lb-cap">${esc(a.caption)}</div>` : ""}<div class="bar">
      <button data-lb="prev" ${i <= 0 ? "disabled" : ""}>‹ Prev</button><a class="primary" href="${esc(a.url)}" target="_blank" rel="noopener"><button class="primary">Open in Immich</button></a>
      <button data-lb="next" ${i >= list.length - 1 ? "disabled" : ""}>Next ›</button>${a.live ? `<button data-lb="live" title="Or press and hold the photo">Play Live</button>` : ""}<button data-lb="close">Close</button></div>`;
      if (a.live) livePlay(lb.querySelector(".lbmedia"), false);
    };
    lb.onclick = (e) => {
      const b = e.target.closest("[data-lb]");
      if (e.target === lb || b && b.dataset.lb === "close") return close();
      if (b && b.dataset.lb === "prev" && i > 0) {
        i--;
        show();
      }
      if (b && b.dataset.lb === "next" && i < list.length - 1) {
        i++;
        show();
      }
      if (b && b.dataset.lb === "live") {
        const m = lb.querySelector(".lbmedia");
        liveStop(m);
        livePlay(m, true);
      }
    };
    const key = (e) => {
      if (e.key === "Escape") close();
      if (e.key === "ArrowLeft" && i > 0) {
        i--;
        show();
      }
      if (e.key === "ArrowRight" && i < list.length - 1) {
        i++;
        show();
      }
    };
    const close = () => {
      lb.remove();
      document.removeEventListener("keydown", key);
    };
    document.addEventListener("keydown", key);
    show();
    document.body.appendChild(lb);
  }
  var actions2 = {
    lightbox: (el) => lightbox(el.dataset.id ?? ""),
    mapPhoto: (el) => {
      const id = el.dataset.id ?? "";
      S.photoList = [{ id, url: `${S.cfg.immich_url}/photos/${id}` }];
      lightbox(id);
    }
  };

  // src/search.ts
  var FILTER_KEYS = ["kind", "doc_type", "correspondent", "category", "tag", "folder", "ext", "date_from", "date_to", "size_min", "size_max"];
  var CSV_KEYS = ["kind", "category", "tag", "doc_type", "correspondent"];
  async function viewSearch(params) {
    S.params = params;
    S.results = [];
    S.offset = 0;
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
        if (k === "date_from") label = "From " + v;
        if (k === "date_to") label = "To " + v;
        if (k === "size_min") label = "≥ " + v + " MB";
        if (k === "size_max") label = "≤ " + v + " MB";
        if (k === "folder") label = "In " + v;
        if (k === "tag") label = "#" + v;
        if (k === "correspondent") label = "From " + v;
        out.push(`<span class="chip">${esc(label)}<button data-act="rmFilter" data-k="${k}" data-v="${esc(v)}" aria-label="Remove">${icon("x")}</button></span>`);
      }
    }
    if (out.length > 1) out.push(`<button class="sm ghost" data-act="clearFilters">Clear all</button>`);
    $("#activef").innerHTML = out.join("");
  }
  async function loadResults(reset) {
    const p = { ...S.params, limit: 60, offset: reset ? 0 : S.results.length };
    const data = await api("/api/search?" + qs(p));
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
    const f = await api("/api/facets?" + qs(p));
    const P = S.params, has = (k, v) => (P[k] || "").split(",").includes(v);
    const list = (key, rows, label) => rows.length ? `<div class="facet"><h5>${label}</h5>${rows.map((r) => `<div class="fv ${has(key, String(r.v)) ? "on" : ""}" data-act="facet" data-k="${key}" data-v="${esc(r.v)}">${esc(key === "kind" ? KIND_LABEL[r.v] || r.v : key === "category" && r.v === "__none__" ? "Uncategorized" : r.v)}<span class="n">${r.n.toLocaleString()}</span></div>`).join("")}</div>` : "";
    const years = f.year.length ? `<div class="facet"><h5>Year</h5>${f.year.slice(0, 12).map((r) => {
      const on = P.date_from === `${r.v}-01-01` && P.date_to === `${r.v}-12-31`;
      return `<div class="fv ${on ? "on" : ""}" data-act="year" data-v="${r.v}">${r.v}<span class="n">${r.n.toLocaleString()}</span></div>`;
    }).join("")}</div>` : "";
    $("#facets").innerHTML = `
    <div class="row mobile-only" style="margin-bottom:10px"><strong class="grow">Filters</strong><button class="ghost" data-act="toggleFacets">${icon("x")}</button></div>
    ${list("kind", f.kind, "File type")}${list("doc_type", f.doc_type || [], "Document type")}${list("correspondent", f.correspondent || [], "From")}${list("category", f.category, "Category")}
    ${f.tag.length ? `<div class="facet"><h5>Tags</h5><div class="chips">${f.tag.map((r) => `<span class="chip" style="cursor:pointer;${has("tag", r.v) ? "background:var(--accent);color:var(--accent-ink)" : ""}" data-act="facet" data-k="tag" data-v="${esc(r.v)}">${esc(r.v)} <span class="muted">${r.n}</span></span>`).join("")}</div></div>` : ""}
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
      const dl = document.createElement("datalist");
      dl.id = "folderlist";
      dl.innerHTML = (S.folders ?? []).map((f) => `<option value="${esc(f)}">`).join("");
      document.body.appendChild(dl);
    }
  }
  function toggleCsv(key, v) {
    const set = new Set((S.params[key] || "").split(",").filter(Boolean));
    set.has(v) ? set.delete(v) : set.add(v);
    setParams({ [key]: [...set].join(",") });
  }
  function closeFacets() {
    $("#facets")?.classList.remove("open");
    $(".drawer-bg")?.remove();
  }
  var actions3 = {
    detect: (el) => guard(async () => {
      $("#detectMsg").textContent = "Looking…";
      const f = await api("/api/setup/detect", { method: "POST" });
      const hit = f[el.dataset.svc ?? ""];
      if (!hit) {
        $("#detectMsg").textContent = "Not found on the usual ports. Enter the address yourself.";
        return;
      }
      const pre = "immich";
      $(`[data-k="${pre}_url"]`).value = hit.url;
      const pub = $(`[data-k="${pre}_public_url"]`);
      if (!pub.value) pub.value = `${location.protocol}//${location.hostname}:${hit.port}`;
      $("#detectMsg").textContent = `Found on port ${hit.port}.`;
    }),
    more: () => guard(() => loadResults(false)),
    exactSearch: (el, e) => {
      e?.preventDefault?.();
      setParams({ exact: "1" });
    },
    facet: (el) => toggleCsv(el.dataset.k ?? "", el.dataset.v ?? ""),
    year: (el) => {
      const y = el.dataset.v;
      const on = S.params.date_from === `${y}-01-01` && S.params.date_to === `${y}-12-31`;
      setParams(on ? { date_from: "", date_to: "" } : { date_from: `${y}-01-01`, date_to: `${y}-12-31` });
    },
    rmFilter: (el) => {
      const k = el.dataset.k ?? "";
      if (CSV_KEYS.includes(k)) toggleCsv(k, el.dataset.v ?? "");
      else setParams({ [k]: "" });
    },
    clearFilters: () => go("search", S.params.q ? { q: S.params.q } : {}),
    toggleFacets: () => {
      const f = $("#facets");
      if (!f) return;
      if (f.classList.contains("open")) return closeFacets();
      f.classList.add("open");
      const bg = document.createElement("div");
      bg.className = "drawer-bg";
      bg.onclick = closeFacets;
      document.body.appendChild(bg);
    },
    runSaved: (el) => {
      const s = S.saved.find((x) => x.id === Number(el.dataset.id));
      if (s) go("search", s.params);
      $(".modal-bg")?.remove();
    }
  };

  // src/trash.ts
  async function viewTrash() {
    const d = await api("/api/trash");
    S.trash = d.items;
    S.trashSel = /* @__PURE__ */ new Set();
    view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Trash</h2><span class="muted small">${d.items.length.toLocaleString()} item${d.items.length === 1 ? "" : "s"} · ${fmtBytes(d.bytes)}</span>
      <span class="right row">${d.items.length ? `<button class="sm" data-act="trRestoreSel" disabled>Put back</button>${meRole() === "owner" ? `<button class="sm" data-act="trDelSel" disabled>Delete for good</button><button class="sm" data-act="trEmpty">Empty Trash</button>` : ""}` : ""}</span></div>
    <p class="muted small">Things you deleted, duplicates set aside, and originals OneNAS replaced. ${d.days ? `Each is deleted for good ${d.days} days after it came in (change it in Settings → Rules).` : "Nothing is deleted automatically (Settings → Rules)."}</p>
    ${d.items.length ? `<div class="list">${d.items.map((e, i) => `<label class="it trit"><input type="checkbox" data-act="trPick" data-i="${i}"><div class="tn"><span class="tnicon">${icon(e.folder ? "folder" : "file")}</span></div>
      <div class="grow"><div class="name">${esc(e.from.split("/").pop())}${e.folder ? ` <span class="muted small">· folder, ${e.files} file${e.files === 1 ? "" : "s"}</span>` : ""}</div>
      <div class="path">was in ${esc(e.from.split("/").slice(0, -1).join("/") || "the top folder")} · ${fmtBytes(e.bytes)} · ${fmtDate(e.at)}${e.empties ? ` · deleted ${fmtDate(e.empties)}` : ""}</div></div>
      <button class="sm" data-act="trRestore" data-i="${i}">Put back</button></label>`).join("")}</div>` : `<div class="empty">The Trash is empty.</div>`}`;
  }
  var trPaths = () => [...S.trashSel].map((i) => S.trash[i].path);
  function trButtons() {
    const n = S.trashSel.size;
    $$('[data-act="trRestoreSel"],[data-act="trDelSel"]').forEach((b) => {
      b.disabled = !n;
      b.textContent = b.dataset.act === "trRestoreSel" ? n ? `Put back ${n}` : "Put back" : n ? `Delete ${n} for good` : "Delete for good";
    });
  }
  var actions4 = {
    trPick: (el, e) => {
      e.stopPropagation();
      const i = Number(el.dataset.i);
      el.checked ? S.trashSel.add(i) : S.trashSel.delete(i);
      trButtons();
    },
    trRestore: (el, e) => guard(async () => {
      e.preventDefault();
      const r = await api("/api/trash/restore", { method: "POST", body: { paths: [need(S.trash[Number(el.dataset.i)]).path] } });
      toast(`Put back in ${r.paths[0]}`, 3500);
      viewTrash();
    }),
    trRestoreSel: () => guard(async () => {
      const r = await api("/api/trash/restore", { method: "POST", body: { paths: trPaths() } });
      toast(`Put back ${r.restored}`);
      viewTrash();
    }),
    trDelSel: () => guard(async () => {
      const n = S.trashSel.size;
      if (!confirm(`Delete ${n} item${n === 1 ? "" : "s"} for good? This can't be undone.`)) return;
      const r = await api("/api/trash/delete", { method: "POST", body: { paths: trPaths() } });
      toast(`Deleted ${r.deleted} (${fmtBytes(r.bytes)})`);
      viewTrash();
    }),
    trEmpty: () => guard(async () => {
      if (!confirm(`Empty the Trash? Everything in it (${S.trash.length} item${S.trash.length === 1 ? "" : "s"}) is deleted for good. This can't be undone.`)) return;
      const r = await api("/api/trash/delete", { method: "POST", body: { all: true } });
      toast(`Emptied: ${fmtBytes(r.bytes)} freed`);
      viewTrash();
    })
  };

  // src/b64.ts
  var b64u = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  var unb64u = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));

  // src/appearance.ts
  var ACCENTS = [
    ["Indigo", "#4f5bd5"],
    ["Sage", "#3f7d6b"],
    ["Ocean", "#2f7fa8"],
    ["Plum", "#8a5a9e"],
    ["Clay", "#b86a4b"],
    ["Rose", "#b23a6b"],
    ["Sand", "#8a6a1f"],
    ["Nord", "#5e81ac"],
    ["Graphite", "#3a3a40"]
  ];
  var OLD_THEMES = { forest: "#3f7d6b", ocean: "#2f7fa8", sunset: "#b86a4b", lavender: "#8a5a9e", rose: "#b23a6b", sand: "#8a6a1f", nord: "#5e81ac", graphite: "#3a3a40" };
  var HEX = /^#[0-9a-f]{6}$/i;
  var accentPick = () => {
    const a = ls("accent");
    return a && HEX.test(a) ? a.toLowerCase() : OLD_THEMES[ls("theme") ?? ""] || ACCENTS[0][1];
  };
  function tameAccent(hex, dark) {
    const lin = (c) => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    const n = parseInt(hex.slice(1), 16), r = lin(n >> 16 & 255), g = lin(n >> 8 & 255), b = lin(n & 255);
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b), m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b), s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    const A2 = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, B = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
    const L2 = dark ? 0.78 : 0.5, h = Math.atan2(B, A2);
    for (let C = Math.min(Math.hypot(A2, B), 0.12); ; C -= 4e-3) {
      const a = C * Math.cos(h), bb = C * Math.sin(h);
      const l3 = (L2 + 0.3963377774 * a + 0.2158037573 * bb) ** 3, m3 = (L2 - 0.1055613458 * a - 0.0638541728 * bb) ** 3, s3 = (L2 - 0.0894841775 * a - 1.291485548 * bb) ** 3;
      const rgb = [
        4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3,
        -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3,
        -0.0041960863 * l3 - 0.7034186147 * m3 + 1.707614701 * s3
      ];
      if (C <= 4e-3 || rgb.every((v) => v >= -1e-4 && v <= 1.0001))
        return "#" + rgb.map((v) => {
          v = Math.min(1, Math.max(0, v));
          v = v <= 31308e-7 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055;
          return Math.round(v * 255).toString(16).padStart(2, "0");
        }).join("");
    }
  }
  function applyTheme() {
    let m = ls("mode") || "auto";
    if (m === "auto") m = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    const pick = accentPick(), light = tameAccent(pick, false), dark = tameAccent(pick, true), d = document.documentElement;
    ls("accentCss", JSON.stringify({ light, dark }));
    d.dataset.mode = m;
    d.style.setProperty("--accent", m === "dark" ? dark : light);
    d.style.setProperty("--accent-ink", m === "dark" ? "#0d0d0f" : "#ffffff");
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = m === "dark" ? "#0d0d0f" : "#f4f4f2";
  }
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    if ((ls("mode") || "auto") === "auto") applyTheme();
  });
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
    const pop = $(".themepop");
    if (pop) pop.innerHTML = appearanceHTML(false);
    const wz = $("#wz .appear");
    if (wz) wz.outerHTML = appearanceHTML(true);
  }
  function themeMenu() {
    const old = $(".themepop");
    if (old) {
      old.remove();
      $("#themeBtn").classList.remove("on");
      return;
    }
    const pop = document.createElement("div");
    pop.className = "themepop";
    pop.innerHTML = appearanceHTML(false);
    $(".top-actions").appendChild(pop);
    $("#themeBtn").classList.add("on");
  }
  document.addEventListener("click", (e) => {
    if ($(".themepop") && !tgt(e).closest(".themepop") && !tgt(e).closest("#themeBtn")) {
      $(".themepop").remove();
      $("#themeBtn").classList.remove("on");
    }
  });
  var actions5 = {
    themeMenu: () => themeMenu(),
    setMode: (el) => {
      ls("mode", el.dataset.mode ?? "auto");
      refreshAppearance();
    },
    setAccent: (el) => {
      if (el.dataset.hex) ls("accent", el.dataset.hex);
      refreshAppearance();
    }
  };

  // src/connections.ts
  var NOTIFY_HELP = {
    off: "",
    ntfy: 'Free, no account needed. Install the <a href="https://ntfy.sh" target="_blank" rel="noopener">ntfy</a> app on your phone, subscribe to a hard-to-guess topic name, and put <code>https://ntfy.sh/that-topic</code> below (or your own ntfy server).',
    pushover: 'Create an application at <a href="https://pushover.net" target="_blank" rel="noopener">pushover.net</a>. Its API token goes in Token; your user key goes in User / chat.',
    telegram: "Message <b>@BotFather</b> in Telegram to create a bot and get its token. Send your bot a message, then put your chat id in User / chat (message <b>@userinfobot</b> to see it).",
    webhook: "OneNAS POSTs JSON <code>{title, message, event, url}</code> to this address. A Home Assistant webhook automation works well here."
  };
  var EVENTS = [["due", "Things coming due"], ["review", "Files waiting in Review or the inbox"], ["backup", "A backup is overdue"], ["disk", "The NAS is almost full"], ["update", "A OneNAS update is out"], ["signin", "Someone signs in from a new browser, or keeps typing a wrong password"]];
  function alertsHTML() {
    const p = V("notify_provider") || "off", tok = V("notify_token").set, ev = V("notify_events") || [];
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
    <div class="row wrap"><button data-act="notifyTest">Send a test</button><span id="ntMsg" class="small">${S.conn && S.conn.notify_error ? `<span class="err">Last error: ${esc(S.conn.notify_error)}</span>` : ""}</span></div>
    <h4 style="margin:22px 0 6px">Weekly email</h4>
    <p class="small muted" style="margin-top:0">Monday morning: new files, what got filed, what's waiting in Review, what's coming up in the next two weeks, backups, drives and free space. It's sent with the email account in Settings → Security → Password reset by email.</p>
    <label class="row" style="gap:8px"><input type="checkbox" data-k="weekly_email" ${V("weekly_email") ? "checked" : ""}> Send me the weekly email</label>
    <div class="field" style="margin-top:8px"><label>Send it to</label><input data-k="weekly_email_to" type="email" value="${esc(V("weekly_email_to") || "")}" placeholder="Leave blank for the recovery address"></div>
    <div class="row wrap"><button class="sm" data-act="weeklyPreview">Preview</button><button class="sm" data-act="weeklySend">Send one now</button></div><pre id="wkPrev" class="small wkprev" hidden></pre>`;
  }
  function copyBox(id, text, rotate) {
    return `<div class="copybox"><input readonly id="${id}" value="${esc(text)}" onclick="this.select()"><button class="sm" data-act="copyText" data-t="${id}">Copy</button>${rotate ? `<button class="sm ghost" data-act="rotate" data-which="${rotate}" title="Make a new private link; the old one stops working">New link</button>` : ""}</div>`;
  }
  function connectHTML() {
    const c = S.conn || {}, key = V("transcribe_key").set, tr = c.transcripts || {};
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
    const list = (c.cloud || []).map((d) => {
      const st = d.status;
      return `<div class="bk"><div class="bk-i">☁️</div><div class="grow" style="min-width:0"><b>${esc(d.name)}</b> <span class="muted small">${esc(d.label)}${d.folder ? " · /" + esc(d.folder) : ""} → ${esc(d.dest)}</span>
      <div class="small ${st && !st.ok ? "err" : "muted"}">${st ? st.ok ? `Last copy ${ago(st.at)}: ${st.copied} new or changed file${st.copied === 1 ? "" : "s"}` : `Last copy failed: ${esc(st.error || "")}` : "Not copied yet"}</div></div>
      <div class="row" style="gap:6px"><button class="sm" data-act="cloudTest" data-n="${esc(d.name)}">Test</button><button class="sm ghost" data-act="cloudRemove" data-n="${esc(d.name)}">Remove</button></div></div>`;
    }).join("");
    return `<p class="muted small">Copy Google Drive, Dropbox or OneDrive onto the NAS so it's searched, filed and backed up with everything else. It's one-way: files are added and updated on the NAS, and nothing is ever deleted (on the NAS or in the cloud). Google Drive is connected read-only.</p>
    ${!c.has_rclone ? `<div class="note small err">rclone isn't in this OneNAS image yet. Update OneNAS, then come back.</div>` : ""}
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
  var actions6 = {
    testMail: () => guard(async () => {
      const g = (k) => $(`[data-k="${k}"]`).value.trim();
      $("#mailMsg").innerHTML = '<span class="muted">Testing…</span>';
      const t = await api("/api/setup/test", { method: "POST", body: { service: "mail", host: g("mail_host"), port: Number(g("mail_port")) || 993, user: g("mail_user"), token: $('[data-k="mail_password"]').value, folder: g("mail_folder") } });
      $("#mailMsg").innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`;
    }),
    vision: () => guard(async () => {
      await api(`/api/items/${need(S.current, "The file").id}/vision`, { method: "POST" });
      toast("Queued: the AI will read this file next.");
    }),
    testSvc: (el) => guard(async () => {
      const svc = el.dataset.svc, pre = "immich";
      const tok = $('[data-k="immich_api_key"]').value.trim();
      $("#svcMsg").innerHTML = '<span class="muted">Testing…</span>';
      const t = await api("/api/setup/test", { method: "POST", body: { service: svc, url: $(`[data-k="${pre}_url"]`).value.trim(), token: tok } });
      $("#svcMsg").innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`;
    }),
    notifyTest: () => guard(async () => {
      await A.wzSaveQuiet();
      $("#ntMsg").innerHTML = '<span class="muted">Sending…</span>';
      const t = await api("/api/notify/test", { method: "POST" });
      $("#ntMsg").innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`;
    }),
    sttTest: () => guard(async () => {
      const g = (k) => $(`[data-k="${k}"]`).value.trim();
      $("#sttMsg").innerHTML = '<span class="muted">Testing… (a first run can take a minute while the server loads its model)</span>';
      const t = await api("/api/transcribe/test", { method: "POST", body: { url: g("transcribe_url"), model: g("transcribe_model"), key: $('[data-k="transcribe_key"]').value } });
      $("#sttMsg").innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`;
    }),
    cloudTest: (el) => guard(async () => {
      const t = await api(`/api/cloud/${encodeURIComponent(el.dataset.n ?? "")}/test`, { method: "POST" });
      toast(t.ok ? t.message : "Failed: " + t.message, 5e3);
    }),
    calSub: () => guard(async () => {
      const c = await api("/api/connections"), url = c.calendar_url, web = url.replace(/^https?:/, "webcal:");
      const local = /\/\/(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|[^/]*\.local\b|[^/.:]+[:/])/.test(url);
      const bg = document.createElement("div");
      bg.className = "modal-bg";
      bg.innerHTML = `<div class="modal" style="max-width:520px"><h3 style="margin-top:0">Add Coming up to your calendar</h3>
      <p class="muted small">Your calendar app checks OneNAS for new dates by itself, every few hours. The link has a private key in it, so share it only with people who may see these dates.</p>
      <div class="col" style="gap:8px;margin:14px 0">
        <a class="btn primary" href="${esc(web)}">Open in Apple Calendar (Mac, iPhone, iPad)</a>
        <button data-act="copyText" data-v="${esc(url)}">Copy the link, for Outlook, Thunderbird or anything else</button>
        <a class="btn" href="https://calendar.google.com/calendar/r?cid=${encodeURIComponent(web)}" target="_blank" rel="noopener">Add to Google Calendar</a></div>
      ${local ? `<p class="small warn-note">Google and Outlook.com fetch the calendar from their own servers, so they can only use it if OneNAS is reachable from the internet. On your home network or Tailscale, use Apple Calendar or a desktop app instead.</p>` : ""}
      <p class="small muted">A new private link can be made in Settings → Connections.</p>
      <div class="row" style="justify-content:flex-end"><button data-act="closeModal">Done</button></div></div>`;
      bg.onclick = (e) => {
        if (e.target === bg) bg.remove();
      };
      document.body.appendChild(bg);
    }),
    weeklyPreview: () => guard(async () => {
      const r = await api("/api/weekly/preview");
      const p = $("#wkPrev");
      p.textContent = r.text;
      p.hidden = false;
    }),
    weeklySend: () => guard(async () => {
      await api("/api/weekly/send", { method: "POST" });
      toast("Sent. Check your inbox (and spam).");
    })
  };

  // src/status.ts
  async function viewHistory() {
    const rows = await api("/api/moves");
    const seen = /* @__PURE__ */ new Set(), list = [];
    for (const m of rows) {
      if (!m.batch) {
        list.push(m);
        continue;
      }
      if (seen.has(m.batch)) continue;
      seen.add(m.batch);
      const all = rows.filter((x) => x.batch === m.batch);
      list.push({ ...m, group: all, open: all.filter((x) => !x.undone_at).length });
    }
    view().innerHTML = `<h2>History</h2>${list.length ? `<div class="card" style="overflow:auto"><table><tr><th>When</th><th>From</th><th>To</th><th></th></tr>${list.map((m) => m.group ? `
    <tr><td class="small">${new Date(m.moved_at).toLocaleString()}</td><td class="small" colspan="2"><b>Renamed ${m.group.length.toLocaleString()} file${m.group.length === 1 ? "" : "s"}</b>, e.g. ${esc(m.from_path.split("/").pop())} → ${esc(m.to_path.split("/").pop())}
      <details class="small"><summary class="muted">show all</summary>${m.group.map((x) => `<div>${esc(x.from_path)} → ${esc(x.to_path.split("/").pop())}${x.undone_at ? ' <span class="muted">(undone)</span>' : ""}</div>`).join("")}</details></td>
    <td>${m.open ? `<button class="sm" data-act="undoBatch" data-b="${esc(m.batch)}" data-n="${m.open}">Undo all ${m.open.toLocaleString()}</button>` : '<span class="muted small">undone</span>'}</td></tr>` : `
    <tr><td class="small">${new Date(m.moved_at).toLocaleString()}</td><td class="small">${esc(m.from_path)}</td><td class="small">${esc(m.to_path)}</td>
    <td>${m.undone_at ? '<span class="muted small">undone</span>' : `<button class="sm" data-act="undo" data-id="${m.id}">Undo</button>`}</td></tr>`).join("")}</table></div>` : `<div class="empty">No files moved yet.</div>`}`;
  }
  async function viewStatus() {
    const [s, ib, bk, hl] = await Promise.all([api("/api/stats"), api("/api/intake").catch(() => null), api("/api/backups").catch(() => null), api("/api/drives").catch(() => null)]);
    const by = Object.fromEntries(s.status.map((x) => [x.status, x.n]));
    const total = s.status.reduce((t, x) => t + x.n, 0), bytes = Number(s.totals.bytes);
    const maxK = Math.max(1, ...s.kinds.map((k) => Number(k.bytes)));
    S.pending = s.pending;
    renderNav("status");
    view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Status</h2><button class="primary right" data-act="scan">Scan now</button></div>
    <div class="stats">
      <div class="card stat"><div class="muted">Indexed</div><div class="v">${total.toLocaleString()}</div><div class="muted">${fmtBytes(bytes)}</div></div>
      <div class="card stat"><div class="muted">Fully processed</div><div class="v">${(by.done || 0).toLocaleString()}</div><div class="muted">${(by.new || 0).toLocaleString()} to extract · ${(by.extracted || 0).toLocaleString()} to tag</div></div>
      <div class="card stat"><div class="muted">Waiting for review</div><div class="v">${s.pending}</div><div class="muted"><a href="#/review">Review now</a></div></div>
      <div class="card stat"><div class="muted">AI (Ollama)</div><div class="v">${s.state.ollama_ok === "0" ? '<span class="err">Offline</span>' : "OK"}</div><div class="muted small">Last scan ${s.state.last_scan ? new Date(s.state.last_scan).toLocaleString() : "never"}${s.state.scan_running === "1" ? " · scanning" : ""}</div></div>
    </div>
    <div class="card"><b>Connections</b><div style="margin-top:4px">Immich: ${s.immich ? "connected" : '<span class="muted">not configured</span>'}</div></div>
    ${ib ? intakeCard(ib) : ""}
    ${hl ? drivesCard(hl) : ""}
    ${bk ? backupCard(bk) : ""}
    <div class="card"><b>Key details</b> <span class="muted small">(title, type, sender, amount, dates)</span>
      <div class="small" style="margin-top:4px">${s.due_30 ? `<a href="#/deadlines">${s.due_30} things due or ending in the next 30 days</a> · ` : ""}${s.missing_details ? `${s.missing_details.toLocaleString()} documents were read before key details existed. <button class="sm" data-act="reprocess" data-scope="missing_details">Extract them now</button>` : "All documents have key details."}
      ${by.error ? ` · <button class="sm" data-act="reprocess" data-scope="errors">Retry ${by.error.toLocaleString()} errors</button>` : ""}</div></div>
    <div class="card"><b>Storage by type</b>${s.kinds.map((k) => `<div class="bar-row"><span>${esc(KIND_LABEL[k.kind] || k.kind)}</span><span class="b"><i style="width:${(Number(k.bytes) / maxK * 100).toFixed(1)}%"></i></span><span class="small muted">${fmtBytes(k.bytes)}</span></div>`).join("")}</div>
    <div class="card"><b>Categories</b><table>${s.categories.map((c) => `<tr><td><a href="#/search?category=${encodeURIComponent(c.category === "(untagged)" ? "__none__" : c.category)}">${esc(c.category)}</a></td><td>${c.n.toLocaleString()}</td></tr>`).join("")}</table></div>
    ${s.errors.length ? `<div class="card"><b>Recent errors</b> <span class="muted">(${(by.error || 0).toLocaleString()} total)</span><table>${s.errors.map((e) => `<tr><td class="small">${esc(e.path)}</td><td class="small err">${esc(e.error)}</td></tr>`).join("")}</table></div>` : ""}`;
  }
  function backupCard(b) {
    const st = b.status || {}, last = b.files[0];
    const when = (d) => new Date(d).toLocaleString();
    const head = !b.online ? '<span class="err small">· backup service not running (run install.sh on the NAS once to add it)</span>' : st.state === "running" ? '<span class="small muted">· backing up now…</span>' : st.state === "failed" ? `<span class="err small">· last backup failed: ${esc(st.message || "")}</span>` : "";
    const age = last ? (Date.now() - (/* @__PURE__ */ new Date(`${last.day}T${last.time}`)).getTime()) / 864e5 : null;
    return `<div class="card"><b>Backups of OneNAS</b> ${head}
    <div class="small" style="margin-top:4px">${last ? `Last: <b>${esc(last.day)} ${esc(last.time)}</b> (${fmtBytes(last.bytes)})${age !== null && age > 2 ? ' <span class="err">· more than 2 days old</span>' : ""} · ${b.count} kept (newest ${b.keep}), ${fmtBytes(b.total_bytes)} in all` : "No backups yet."} ${b.online ? '<button class="sm" data-act="backupNow">Back up now</button>' : ""}</div>
    ${last ? `<div class="small" style="margin-top:6px">${b.verify ? b.verify.ok ? `<span class="chip">restore checked</span> ${esc(b.verify.file)} restored into a scratch database on ${when(b.verify.at)}, with ${Number(b.verify.items).toLocaleString()} file records.` : `<span class="chip due over">restore check failed</span> ${esc(b.verify.message || "")} (${when(b.verify.at)})` : "The newest backup hasn't been test-restored yet."} ${b.online ? '<button class="sm" data-act="verifyNow">Test a restore now</button>' : ""}
      <span class="muted">Checked by itself every ${b.verify_days || 30} days.</span></div>` : ""}
    <div class="muted small" style="margin-top:4px">Every night at ${esc(String(b.hour))}:00: OneNAS's database (tags, summaries, filing history, settings) and its <code>.env</code>, into ${esc(b.dir)}. Your files aren't copied. Set <code>BACKUP_DIR</code> in <code>.env</code> to another disk so a failed drive can't take them too.${st.at && st.state === "done" ? ` Last run ${when(st.at)}.` : ""}</div></div>`;
  }
  function drivesCard(h) {
    const st = { ok: ["Healthy", ""], warn: ["Needs attention", "due soon"], fail: ["Failing", "due over"], unknown: ["No health data", "lock"] };
    return `<div class="card"><div class="row"><b class="grow">Drives</b>${h.online ? '<button class="sm" data-act="healthNow">Check now</button>' : ""}</div>
    ${h.drives.length ? `<div class="list" style="margin-top:8px">${h.drives.map((d) => `<div class="it drive"><div class="tn">${icon("drive")}</div><div class="grow">
        <div class="name">${esc(d.name)} <span class="chip ${st[d.status][1]}">${st[d.status][0]}</span></div>
        <div class="path">${[d.device, d.size && fmtBytes(d.size), d.serial && `serial …${d.serial}`, d.temp != null && `${d.temp}°C`, d.hours != null && `${Math.round(d.hours / 24).toLocaleString()} days powered on`, d.wear != null && `${d.wear}% worn`].filter(Boolean).map(esc).join(" · ")}</div>
        ${d.notes.length ? `<div class="small ${d.status === "fail" ? "err" : "muted"}" style="margin-top:4px">${d.notes.map(esc).join(" · ")}</div>` : ""}</div></div>`).join("")}</div>` : `<div class="small muted" style="margin-top:4px">${esc(h.note || "No drive reports yet.")}</div>`}
    <div class="muted small" style="margin-top:6px">${h.checked ? `Checked ${new Date(h.checked).toLocaleString()}. ` : ""}Read once an hour. A drive that needs attention or is failing sends an alert if "Disk" alerts are on.</div></div>`;
  }
  function intakeCard(ib) {
    const o = ib.ocr || {};
    const inbox = ib.inbox ? `<a href="#/browse/${ib.inbox.split("/").map(encodeURIComponent).join("/")}">${esc(ib.inbox)}</a>: ${ib.in_inbox.toLocaleString()} file${ib.in_inbox === 1 ? "" : "s"} waiting${ib.auto_file ? " · auto-filing on" : ""}` : '<span class="muted">Inbox off</span>';
    const mail = !ib.mail_enabled ? '<span class="muted">Email import off</span>' : `Email: ${ib.mail_files.toLocaleString()} attachment${ib.mail_files === 1 ? "" : "s"} from ${ib.mail_emails.toLocaleString()} email${ib.mail_emails === 1 ? "" : "s"} · ${ib.mail_last ? "checked " + new Date(ib.mail_last).toLocaleString() : "not checked yet"} <button class="sm" data-act="mailCheck">Check now</button>${ib.mail_error ? `<div class="err small">${esc(ib.mail_error)}</div>` : ""}`;
    const pdf = `Searchable PDFs: ${(o.done || 0).toLocaleString()} made${o.queued ? ` · ${o.queued.toLocaleString()} in line` : ""}${o.failed ? ` · <span class="err">${o.failed} failed</span>` : ""}${ib.pdf_unchecked ? ` · <button class="sm" data-act="searchableAll">Check ${ib.pdf_unchecked.toLocaleString()} PDFs for scans</button>` : ""}`;
    return `<div class="card"><b>Inbox</b> ${ib.online ? "" : '<span class="err small">· intake container not running</span>'}
    <div class="small" style="margin-top:4px;line-height:1.9">${inbox}<br>${mail}<br>${pdf}</div></div>`;
  }
  var actions7 = {
    searchableAll: () => guard(async () => {
      if (!confirm("Check every PDF and turn scans into searchable PDFs? Files that already have text are left alone. Each original is kept in _originals/. This runs in the background and can take hours on a big NAS.")) return;
      const r = await api("/api/searchable/all", { method: "POST" });
      toast(`${r.queued.toLocaleString()} PDFs queued`);
      viewStatus();
    }),
    mailCheck: () => guard(async () => {
      await api("/api/mail/check", { method: "POST" });
      toast("Checking email…");
      setTimeout(() => parseHash().route === "status" && viewStatus(), 8e3);
    }),
    reprocess: (el) => guard(async () => {
      const r = await api("/api/reprocess", { method: "POST", body: { scope: el.dataset.scope } });
      toast(`Queued ${r.queued.toLocaleString()} files`);
      viewStatus();
    }),
    verifyNow: () => guard(async () => {
      await api("/api/backups/verify", { method: "POST" });
      toast("Restoring the newest backup into a scratch database. It takes a minute or so.");
      setTimeout(() => {
        if (location.hash.startsWith("#/status")) viewStatus();
        else if (location.hash.startsWith("#/settings/backups")) viewSettingsGroup("backups");
      }, 2e4);
    }),
    healthNow: () => guard(async () => {
      await api("/api/drives/check", { method: "POST" });
      toast("Reading the drives. This takes up to a minute.");
      setTimeout(() => {
        if (location.hash.startsWith("#/status")) viewStatus();
        else if (location.hash.startsWith("#/settings/backups")) viewSettingsGroup("backups");
      }, 45e3);
    }),
    backupNow: () => guard(async () => {
      await api("/api/backups/run", { method: "POST" });
      toast("Backing up. It takes a minute or so.");
      setTimeout(() => {
        renderSideFoot();
        if (location.hash.startsWith("#/status")) viewStatus();
        else if (location.hash.startsWith("#/settings/backups")) viewSettingsGroup("backups");
      }, 8e3);
    }),
    undoBatch: (el) => guard(async () => {
      if (!confirm(`Put the ${el.dataset.n} renamed files back to their old names?`)) return;
      const r = await api(`/api/moves/batch/${encodeURIComponent(el.dataset.b ?? "")}/undo`, { method: "POST" });
      toast(`${r.done.toLocaleString()} back to their old names${r.skipped.length ? `, ${r.skipped.length} skipped (${r.skipped[0].reason})` : ""}`, 5e3);
      viewHistory();
    }),
    undo: (el) => guard(async () => {
      await api(`/api/moves/${el.dataset.id}/undo`, { method: "POST" });
      toast("Undone");
      viewHistory();
    })
  };

  // src/updates.ts
  function refreshUpdatePill() {
    const p = $("#updPill");
    if (!p) return;
    p.classList.toggle("hidden", !S.cfg.update_available);
    p.innerHTML = S.cfg.update_available ? `Update<span class="hide-sm"> ${esc(S.cfg.update_latest)}</span>` : "";
  }
  function mdLite(md) {
    return esc(md).split("\n").map((l) => l.startsWith("## ") ? `<h4>${l.slice(3)}</h4>` : l.startsWith("- ") ? `<li>${l.slice(2)}</li>` : l.startsWith("  ") ? ` ${l.trim()}` : l ? `<p>${l}</p>` : "").join("").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>").replace(/(<li>[\s\S]*?)(?=<h4>|$)/g, "<ul>$1</ul>");
  }
  function updatesHTML() {
    const u = S.upd || {}, st = u.status || {};
    const busy = ["queued", "running"].includes(st.state ?? "");
    const saved = V("github_token").set;
    return `<div class="row wrap"><div class="grow"><div class="muted small">Installed</div><div class="stat-v">v${esc(u.current || "")}</div></div>
      <div class="grow"><div class="muted small">Latest on GitHub</div><div class="stat-v">${u.latest ? esc(u.latest) : "–"}</div></div>
      <button data-act="updCheck">Check now</button></div>
    <div class="small muted" style="margin:6px 0 10px">${u.checked ? "Checked " + new Date(u.checked).toLocaleString() : "Not checked yet"}${u.error ? ` · <span class="err">${esc(u.error)}</span>` : ""}</div>
    ${busy || st.state ? `<div id="updStatus">${updStatusHTML(u, false)}</div>` : ""}
    ${u.available && !busy ? `<div class="card" style="background:var(--soft);border-color:var(--accent)"><div class="row wrap"><b class="grow">${esc(u.latest)} is available</b>
        <button class="primary" data-act="updApply" ${u.updater_online ? "" : "disabled"}>Update now</button></div>
        ${u.updater_online ? "" : `<div class="small err" style="margin-top:6px">The updater isn't running on the NAS yet. Run <code>install.sh</code> on the NAS once (see the README); after that, updates install from here.</div>`}
        ${u.notes ? `<div class="notes">${mdLite(u.notes)}</div>` : ""}</div>` : !busy && u.latest ? `<div class="small">✓ You're on the latest version.</div>` : ""}
    <h3>Update source</h3>
    <p class="small">Updates come from <code>${esc(u.repo || "")}</code>, branch <code>${esc(u.branch || "main")}</code>. For safety this can only be changed in <code>.env</code> on the NAS (<code>UPDATE_REPO</code>, <code>UPDATE_BRANCH</code>), not here.</p>
    <div class="field"><label>GitHub token (needed for a private repo)</label><input type="password" data-k="github_token" autocomplete="off" placeholder="${saved ? "Saved. Leave blank to keep it" : "Paste a read-only token"}">
      <div class="small muted" style="margin-top:4px">On GitHub: Settings → Developer settings → Fine-grained tokens → Generate. Repository access: only this repo. Permissions: Contents → Read-only.</div></div>
    <div class="field"><label>Check for updates automatically</label><select data-k="update_check">${[["daily", "Once a day"], ["weekly", "Once a week"], ["monthly", "Once a month"], ["off", "Never (only when I click Check now)"]].map(([v, l]) => `<option value="${v}" ${V("update_check") === v ? "selected" : ""}>${l}</option>`).join("")}</select>
      <div class="small muted" style="margin-top:4px">OneNAS only tells you about a new version; nothing installs until you click Update.</div></div>`;
  }
  var UPD_STAGES = ["Download", "Build", "Restart", "Done"];
  function updProgress(u, offline) {
    const st = u.status || {}, log = u.log || "";
    let pct2 = 2, stage = 0, label = st.message || "Waiting for the updater…";
    if (offline) {
      pct2 = 95;
      stage = 2;
      label = "Restarting OneNAS…";
    } else if (st.state === "done") {
      pct2 = 100;
      stage = 3;
    } else if (st.state === "queued") {
      pct2 = 3;
      label = "Waiting for the updater to start…";
    } else if (st.state === "running" || st.state === "failed") {
      const started = (log.match(/Container \S+\s+Started/g) || []).length;
      const recreating = /Container \S+\s+(Recreate|Starting)/.test(log);
      const ids = [...log.matchAll(/^#(\d+) /gm)].map((m) => +m[1]);
      const finished = new Set([...log.matchAll(/^#(\d+) (DONE|CACHED)/gm)].map((m) => m[1])).size;
      if (started || recreating) {
        stage = 2;
        pct2 = 88 + Math.min(3, started) * 3;
        label = "Restarting OneNAS…";
      } else if (ids.length || /Rebuilding/.test(st.message || "")) {
        stage = 1;
        pct2 = 12 + Math.round(70 * Math.min(1, finished / Math.max(18, ...ids)));
        if (/exporting to image/.test(log)) pct2 = Math.max(pct2, 84);
        label = "Building the new version";
      } else {
        stage = 0;
        pct2 = 8;
        label = st.message || "Downloading";
      }
    }
    if (st.state !== "failed") S.updPct = Math.max(S.updPct || 0, pct2);
    else S.updPct = S.updPct || pct2;
    return { pct: st.state === "failed" ? S.updPct : Math.max(S.updPct, pct2), stage, label };
  }
  function updStatusHTML(u, offline) {
    const st = u.status || {};
    const failed = st.state === "failed", done = st.state === "done" && !offline;
    const p = updProgress(u, offline);
    const secs = S.updStart ? Math.round((Date.now() - S.updStart) / 1e3) : 0;
    const open = S.updLogOpen ?? failed;
    return `<div class="upd ${failed ? "failed" : done ? "done" : ""}">
      <div class="upd-head"><b>${failed ? "Update failed" : done ? esc(st.message || "Updated") : esc(p.label)}</b>
        <span class="muted small">${failed || done ? "" : `${p.pct}%${secs ? ` · ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}` : ""}`}</span></div>
      <div class="bar"><i style="width:${p.pct}%"></i></div>
      <div class="upd-steps">${UPD_STAGES.map((s, i) => `<span class="${failed && i === p.stage ? "bad" : i < p.stage || done ? "ok" : i === p.stage ? "now" : ""}">${i < p.stage || done ? "✓" : failed && i === p.stage ? "✕" : i + 1} ${s}</span>`).join("")}</div>
      ${failed ? `<div class="small err" style="margin-top:8px">${esc(st.message || "")}</div>` : !done ? `<div class="small muted" style="margin-top:8px">This takes a few minutes. You can leave this page; the update keeps going, and OneNAS reloads itself when it's done.</div>` : ""}
      ${u.log ? `<details class="upd-log" ${open ? "open" : ""}><summary class="small">Details</summary><pre>${esc(u.log)}</pre></details>` : ""}
    </div>`;
  }
  function renderUpdStatus(u, offline = false) {
    const el = $("#updStatus");
    if (!el) return;
    const pre = el.querySelector(".upd-log pre");
    const stick = !pre || pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 20;
    el.innerHTML = updStatusHTML(u, offline);
    const np = el.querySelector(".upd-log pre");
    if (np && stick) np.scrollTop = np.scrollHeight;
  }
  async function pollUpdate() {
    const before = S.cfg.version;
    S.updStart = S.updStart || Date.now();
    S.updPct = S.updPct || 0;
    for (let i = 0; i < 600; i++) {
      await new Promise((r) => setTimeout(r, 2e3));
      const u = await api("/api/updates").catch(() => null);
      if (!u) {
        renderUpdStatus(S.upd || {}, true);
        continue;
      }
      if (u.current !== before) {
        S.upd = { ...u, status: { state: "done", message: `Updated to v${u.current}` } };
        renderUpdStatus(S.upd);
        toast(`Updated to v${u.current}`);
        setTimeout(() => location.reload(), 2e3);
        return;
      }
      S.upd = u;
      const busy = !!u.status && ["queued", "running"].includes(u.status.state ?? "");
      if ($("#updStatus")) renderUpdStatus(u);
      else if (parseHash().rest === "updates") {
        const wz = wzPart("updates");
        if (wz) wz.innerHTML = updatesHTML();
      }
      if (!busy) {
        S.updStart = void 0;
        S.updPct = 0;
        return;
      }
    }
  }
  var actions8 = {
    updCheck: () => guard(async () => {
      const upd = S.upd = await api("/api/updates/check", { method: "POST" });
      if (upd.check && !upd.check.ok) toast(upd.check.message ?? "Couldn't check for updates", 4e3);
      $("#wz").innerHTML = updatesHTML();
      S.cfg = await api("/api/config");
      refreshUpdatePill();
    }),
    updApply: () => guard(async () => {
      if (!confirm(`Install ${S.upd?.latest ?? "the update"}? OneNAS will be unavailable for a few minutes while it rebuilds. Your settings and index are kept.`)) return;
      await api("/api/updates/apply", { method: "POST" });
      S.updStart = Date.now();
      S.updPct = 0;
      S.updLogOpen = false;
      S.upd = await api("/api/updates");
      wzPart("updates").innerHTML = updatesHTML();
      pollUpdate();
    })
  };
  document.addEventListener("toggle", (e) => {
    const d = e.target;
    if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("upd-log")) return;
    S.updLogOpen = d.open;
    const pre = d.querySelector("pre");
    if (d.open && pre) pre.scrollTop = pre.scrollHeight;
  }, true);

  // src/settings.ts
  var SET_SUB = {
    welcome: "What OneNAS should know about you and your files.",
    ai: "The local AI that reads, tags and files your documents.",
    immich: "Show your Immich library in Photos, Videos and Map.",
    organize: "Where things go, and which folders to leave alone.",
    inbox: "A drop folder, scans to searchable PDFs, and attachments from email.",
    alerts: "Notifications on your phone or anywhere else.",
    connect: "Calendars, Home Assistant, transcripts and photo descriptions.",
    cloud: "Copy cloud drives onto the NAS.",
    appearance: "Make OneNAS yours. Changes apply right away on this browser.",
    updates: "New versions of OneNAS, and how often to look for them."
  };
  var STEPS = [["welcome", "Welcome"], ["ai", "AI"], ["immich", "Immich"], ["organize", "Organizing"], ["inbox", "Inbox & email"], ["alerts", "Alerts"], ["connect", "Connections"], ["cloud", "Cloud drives"], ["appearance", "Appearance"], ["updates", "Updates"], ["done", "Finish"]];
  var SET_GROUPS = [
    ["general", "General", ["welcome", "ai"]],
    ["appearance", "Appearance", ["appearance"]],
    ["connections", "Connections", ["immich", "inbox", "alerts", "connect", "cloud"]],
    ["rules", "Rules", ["organize", "music", "myrules"]],
    ["security", "Security", ["password", "reset", "twofa", "passkeys", "sessions", "activity"]],
    ["people", "People & sharing", ["accounts", "links"]],
    ["updates", "Updates", ["updates"]],
    ["backups", "Backups", ["backups", "offsite", "cfgfile"]]
  ];
  var GROUP_SUB = {
    general: "About you and your files, and the AI that reads them.",
    appearance: SET_SUB.appearance,
    connections: "Immich, the inbox and email, alerts, calendars and other apps, and cloud drives.",
    rules: "How sure the AI must be, which folders to leave alone, and your filing rules.",
    updates: SET_SUB.updates,
    backups: "OneNAS's own backups and the health of your drives.",
    security: "Your password and how to reset it, two-step sign-in, passkeys, the browsers signed in, and everything that happened.",
    people: "Accounts for family or friends, and links that share a file or folder with anyone."
  };
  var STEP_LABEL = Object.fromEntries([...STEPS, ["welcome", "About you"], ["password", "Password"], ["music", "Music & audio"], ["myrules", "Filing rules"], ["twofa", "Two-step sign-in"], ["sessions", "Signed-in browsers"], ["activity", "Activity"], ["backups", "Backups"], ["cfgfile", "Settings file"], ["passkeys", "Passkeys"], ["reset", "Password reset by email"], ["accounts", "Accounts"], ["links", "Share links"], ["offsite", "Off-site copy"]]);
  SET_SUB["music"] = "A Music page, and where music and recordings get filed.";
  var groupOf = (k) => SET_GROUPS.find((g) => g[0] === k || g[2].includes(k)) || SET_GROUPS[0];
  var wzPart = (k) => $maybe(`#ws-${k}`) || $("#wz");
  var RECOMMENDED = ["gemma4:26b", "nomic-embed-text"];
  var V = (k) => need(S.st, "Settings").values[k];
  async function viewSettings(params, rest) {
    if (parseHash().route === "settings") return viewSettingsGroup(rest);
    S.st = await api("/api/settings");
    const wizard = parseHash().route === "setup";
    S.step = rest || "welcome";
    if (S.step === "updates") S.upd = await api("/api/updates");
    if (["alerts", "connect", "cloud"].includes(S.step)) S.conn = await api("/api/connections");
    const steps = wizard ? STEPS.filter((s) => s[0] !== "appearance") : STEPS.filter((s) => s[0] !== "done");
    const i = Math.max(0, steps.findIndex((s) => s[0] === S.step));
    const base = wizard ? "setup" : "settings";
    const buttons = S.step === "appearance" ? "" : `<div class="row wrap setbtns">
      ${wizard && i > 0 ? `<button data-act="wzGo" data-to="${steps[i - 1][0]}">Back</button>` : ""}
      <span class="right row">
        ${wizard && !["welcome", "done"].includes(S.step) ? `<button class="ghost" data-act="wzGo" data-to="${steps[i + 1][0]}">Skip</button>` : ""}
        ${S.step === "appearance" ? "" : S.step === "done" ? `<button class="primary" data-act="wzFinish">Start scanning</button>` : `<button class="primary" data-act="wzSave" data-next="${wizard ? steps[i + 1][0] : ""}">${wizard ? "Save & continue" : "Save"}</button>`}
      </span></div>`;
    view().innerHTML = wizard ? `<div class="wizard">
    <h2>Set up OneNAS</h2><p class="muted">A few quick steps. You can change any of this later in Settings.</p>
    <div class="steps">${steps.map(([k, l], j) => `<a href="#/${base}/${k}" class="${k === S.step ? "on" : ""} ${j < i ? "done" : ""}"><span class="num">${j < i ? "✓" : j + 1}</span>${l}</a>`).join("")}</div>
    <div class="card wz" id="wz">${WZ[S.step]()}</div>${buttons}</div>` : `<div class="setwrap">
    <nav class="setnav" aria-label="Settings"><div class="setnav-h">Settings</div>
      ${steps.map(([k, l]) => `<a href="#/settings/${k}" class="${k === S.step ? "on" : ""}" ${k === S.step ? 'aria-current="page"' : ""}>${l}</a>`).join("")}
      <div class="setnav-v">OneNAS v${esc(S.st?.version ?? "")}</div></nav>
    <div class="setmain"><h2>${steps[i][1]}</h2>${SET_SUB[S.step] ? `<p class="muted setsub">${SET_SUB[S.step]}</p>` : ""}
      <div class="wz" id="wz">${WZ[S.step]()}</div>${buttons}</div></div>`;
    const on = $(".setnav a.on");
    if (on && matchMedia("(max-width:820px)").matches) on.scrollIntoView({ inline: "center", block: "nearest" });
    if (S.step === "ai" && V("ollama_url")) A.testOllama();
    if (S.step === "done") doneChecks();
    if (S.step === "updates") {
      const lp = $(".upd-log pre");
      if (lp) lp.scrollTop = lp.scrollHeight;
    }
    if (S.step === "updates" && S.upd && S.upd.status && ["queued", "running"].includes(S.upd.status.state ?? "")) pollUpdate();
  }
  async function viewSettingsGroup(rest) {
    const [gk, label, parts] = groupOf(rest || "general"), jump = rest && rest !== gk ? rest : null;
    S.step = gk;
    S.wizard = false;
    const loads = [api("/api/settings").then((v) => {
      S.st = v;
    })];
    if (parts.includes("updates")) loads.push(api("/api/updates").then((v) => {
      S.upd = v;
    }));
    if (parts.some((p) => ["alerts", "connect", "cloud"].includes(p))) loads.push(api("/api/connections").then((v) => {
      S.conn = v;
    }));
    if (parts.includes("myrules")) loads.push(api("/api/rules").then((v) => {
      S.rulesList = v;
    }).catch(() => {
      S.rulesList = [];
    }));
    if (parts.includes("twofa")) loads.push(api("/api/security").then((v) => {
      S.sec = v;
    }));
    if (parts.includes("passkeys")) loads.push(api("/api/passkeys").then((v) => {
      S.pk = v;
    }));
    if (parts.includes("reset")) loads.push(api("/api/reset/setup").then((v) => {
      S.rs = v;
    }));
    if (parts.includes("accounts")) loads.push(api("/api/accounts").then((v) => {
      S.accts = v;
    }));
    if (parts.includes("links")) loads.push(api("/api/shares").then((v) => {
      S.links = v;
    }));
    if (parts.includes("offsite")) loads.push(api("/api/offsite").then((v) => {
      S.off = v;
    }));
    if (parts.includes("activity")) {
      const act = S.act = { ...S.act, offset: 0 };
      loads.push(api(actURL()).then((v) => {
        act.d = v;
      }));
    }
    if (parts.includes("backups")) loads.push(Promise.all([api("/api/backups").catch(() => null), api("/api/drives").catch(() => null)]).then(([b, h]) => {
      S.bk = b;
      S.hl = h;
    }));
    await Promise.all(loads);
    const multi = parts.length > 1, saves = !["appearance", "backups", "security", "people"].includes(gk);
    view().innerHTML = `<div class="setwrap">
    <nav class="setnav" aria-label="Settings"><div class="setnav-h">Settings</div>
      ${SET_GROUPS.map(([k, l]) => `<a href="#/settings/${k}" class="${k === gk ? "on" : ""}" ${k === gk ? 'aria-current="page"' : ""}>${l}</a>`).join("")}
      <div class="setnav-v">OneNAS v${esc(S.st?.version ?? "")}</div></nav>
    <div class="setmain"><h2>${label}</h2><p class="muted setsub">${GROUP_SUB[gk]}</p>
      ${multi ? `<div class="setjump">${parts.map((p) => `<a href="#/settings/${p}">${STEP_LABEL[p]}</a>`).join("")}</div>` : ""}
      <div class="wz" id="wz">${parts.map((p) => `<section class="wsec" id="ws-${p}">${multi ? `<h3 class="wsech">${STEP_LABEL[p]}</h3>${SET_SUB[p] ? `<p class="muted small wsecsub">${SET_SUB[p]}</p>` : ""}` : ""}${WZ[p]()}</section>`).join("")}</div>
      ${saves ? `<div class="row wrap setbtns"><span class="muted small">Saves everything on this page.</span><span class="right row"><button class="primary" data-act="wzSave">Save</button></span></div>` : ""}</div></div>`;
    const on = $(".setnav a.on");
    if (on && matchMedia("(max-width:820px)").matches) on.scrollIntoView({ inline: "center", block: "nearest" });
    if (jump) {
      const sec = $(`#ws-${jump}`);
      if (sec) setTimeout(() => sec.scrollIntoView({ block: "start" }), 30);
    }
    if (parts.includes("ai") && V("ollama_url")) A.testOllama();
    if (parts.includes("updates")) {
      const lp = $(".upd-log pre");
      if (lp) lp.scrollTop = lp.scrollHeight;
      if (S.upd && S.upd.status && ["queued", "running"].includes(S.upd.status.state ?? "")) pollUpdate();
    }
  }
  function svcStep(svc, ku, kp, kt, label, help, port) {
    const saved = V(kt).set;
    return `<p class="muted small">Optional. Shows your Immich photos on the Photos page.</p>
    <div class="row wrap" style="margin-bottom:8px"><button data-act="detect" data-svc="${svc}" data-port="${port}">Find it on this NAS</button><span id="detectMsg" class="small muted"></span></div>
    <div class="field"><label>Address OneNAS uses to reach it</label><input data-k="${ku}" value="${esc(V(ku))}" placeholder="http://host.docker.internal:${port}"></div>
    <div class="field"><label>Address you open in your browser (for links)</label><input data-k="${kp}" value="${esc(V(kp))}" placeholder="${esc(location.protocol + "//" + location.hostname + ":" + port)}"></div>
    <div class="field"><label>${label}</label><input type="password" data-k="${kt}" autocomplete="off" placeholder="${saved ? "Saved. Leave blank to keep it" : "Paste it here"}"><div class="small muted" style="margin-top:4px">${help}</div></div>
    <div class="row wrap"><button data-act="testSvc" data-svc="${svc}">Test connection</button><span id="svcMsg" class="small"></span></div>`;
  }
  var WZ = {
    welcome: () => `<h3 style="margin-top:0">About your files</h3>
    <div class="field"><label>Describe yourself and what's on this NAS. The AI uses this to file things the way you think.</label>
      <textarea data-k="about" rows="3" placeholder="e.g. Family NAS. Household bills, taxes, the kids' school papers, my small business's invoices, and family photos.">${esc(V("about") || "")}</textarea></div>
    ${parseHash().route === "setup" ? `<h3>Password</h3><p class="small">✓ Your password is set. Change it, and set up resetting it by email, in Settings → Security.</p>` : ""}`,
    password: () => `<div id="pwbox"><p class="small muted">A password protects OneNAS. Changing it signs out every other browser.</p>
      <div class="grid2"><div class="field"><label>Current password</label><input type="password" id="pw0" autocomplete="current-password" maxlength="1024"></div><div></div>
      <div class="field"><label>New password</label><input type="password" id="pw1" autocomplete="new-password" maxlength="128"></div><div class="field"><label>Type it again</label><input type="password" id="pw2" autocomplete="new-password" maxlength="128"></div></div>
      <p class="small muted">At least 12 characters. A few unrelated words make a strong password that's easy to remember.</p>
      <div class="row wrap"><button class="primary sm" data-act="pwChange">Change password</button><button class="sm" data-act="signOut">Sign out</button></div></div>`,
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
    immich: () => svcStep("immich", "immich_url", "immich_public_url", "immich_api_key", "API key", "In Immich: profile icon → Account Settings → API Keys → New API Key.", 2283) + `<h3>Photos and videos</h3><div class="field"><label>Show them as</label><select data-k="media_tabs">
        <option value="separate" ${V("media_tabs") !== "together" ? "selected" : ""}>Separate Photos and Videos tabs</option>
        <option value="together" ${V("media_tabs") === "together" ? "selected" : ""}>One Photos tab with both (filter with All / Photos / Videos)</option></select></div>`,
    organize: () => `<div class="field"><label>Categories the AI can use (one per line)</label><textarea data-k="categories" data-list="lines" rows="8">${esc((V("categories") || []).join("\n"))}</textarea></div>
    <div class="field"><label>Only suggest moves when the AI is at least <b id="confv">${Math.round(V("suggest_min_confidence") * 100)}%</b> sure</label>
      <input type="range" min="0.5" max="0.98" step="0.01" data-k="suggest_min_confidence" data-num="1" value="${V("suggest_min_confidence")}" oninput="document.getElementById('confv').textContent=Math.round(this.value*100)+'%'"></div>
    <div class="field"><label>Skip these folders and files (comma separated, * wildcards ok)</label><textarea data-k="exclude_patterns" id="excl" rows="3">${esc((V("exclude_patterns") || []).join(", "))}</textarea>
      ${(S.st?.top_folders || []).length ? `<div class="small muted" style="margin:6px 0 4px">Tap a folder to skip it:</div><div class="chips">${(S.st?.top_folders ?? []).map((f) => `<button class="chip" data-act="addExclude" data-v="${esc(f)}">+ ${esc(f)}</button>`).join("")}</div>` : ""}</div>
    <p class="small muted" style="margin:-4px 0 14px">Always left alone, as one piece: app libraries such as Lightroom catalogs and their previews, Apple Photos and Final Cut libraries, Capture One catalogs, <code>.git</code> and <code>node_modules</code> folders, and Time Machine backups. Moving a file inside one would break the app.</p>
    <div class="grid2"><div class="field"><label>Look for new files every (minutes)</label><input type="number" min="5" data-k="scan_interval_min" data-num="1" value="${V("scan_interval_min")}"></div>
      <div class="field"><label>Files to read at once</label><input type="number" min="1" max="16" data-k="extract_workers" data-num="1" value="${V("extract_workers")}"></div></div>
    <div class="field"><label>Empty the Trash of things older than (days; 0 keeps everything)</label><input type="number" min="0" max="3650" data-k="trash_days" data-num="1" value="${V("trash_days") ?? 30}" style="max-width:140px"></div>`,
    inbox: () => inboxHTML(),
    alerts: () => alertsHTML(),
    connect: () => connectHTML(),
    cloud: () => cloudHTML(),
    appearance: () => appearanceHTML(true),
    music: () => {
      const yn = (k, on, off) => `<select data-k="${k}" data-bool="1"><option value="true" ${V(k) ? "selected" : ""}>${on}</option><option value="false" ${V(k) ? "" : "selected"}>${off}</option></select>`;
      return `<div class="grid2"><div class="field"><label>Music page</label>${yn("music_menu", "Show Music in the menu", "Hide it")}</div>
        <div class="field"><label>File music and recordings</label>${yn("music_organize", "Suggest where they go, in Review", "Leave audio files alone")}</div></div>
      <div class="grid2"><div class="field"><label>Music folder</label><input data-k="music_folder" value="${esc(V("music_folder") || "Music")}" list="folderlist"></div>
        <div class="field"><label>Recordings folder</label><input data-k="recordings_folder" value="${esc(V("recordings_folder") || "Audio/Recordings")}" list="folderlist"></div></div>
      <p class="small muted">Tagged music is filed as <code>${esc(V("music_folder") || "Music")}/Artist/Album/01 Title.mp3</code>, using the artist, album, track number and title in the file. Audio with no tags (voice memos, recordings) goes to <code>${esc(V("recordings_folder") || "Audio/Recordings")}/2026</code> by year. Files already in the music folder, or in iTunes or Apple Music's library, are never moved, and nothing moves until you approve it in Review.</p>`;
    },
    passkeys: () => passkeysHTML(),
    reset: () => resetHTML(),
    accounts: () => accountsHTML(),
    links: () => linksHTML(S.links, false),
    offsite: () => offsiteHTML(),
    twofa: () => {
      const s = S.sec || {};
      return `<div id="twofa">${s.twofa ? `<p><span class="chip">On</span> Signing in needs your password and a code from your authenticator app. ${s.recovery_left} recovery code${s.recovery_left === 1 ? "" : "s"} left.</p>
         <div class="row wrap"><button class="sm" data-act="tfRecovery">New recovery codes</button><button class="sm" data-act="tfOff">Turn off</button></div>` : `<p class="small muted">Add a second step to signing in: a 6-digit code from an authenticator app on your phone (Google Authenticator, 1Password, Authy, Microsoft Authenticator…). Someone who learns your password still can't get in.</p>
         <button class="primary sm" data-act="tfStart">Turn on two-step sign-in</button>`}
      <p class="small muted" style="margin-top:10px">Passkeys need OneNAS on an https address (for example through Tailscale's HTTPS names), so they aren't offered on <code>${esc(location.host)}</code>.</p></div>`;
    },
    sessions: () => {
      const ss = S.sec?.sessions || [];
      return `<div class="list">${ss.map((x) => `<div class="it"><div class="grow"><div class="name">${esc(x.agent || "Unknown browser")}${x.current ? ' <span class="chip">this browser</span>' : ""}</div>
        <div class="path">${esc(x.ip || "")} · signed in ${fmtDate(x.created)} · last used ${new Date(x.last_seen).toLocaleString()}</div></div>
        ${x.current ? "" : `<button class="sm" data-act="sesEnd" data-id="${x.id}">Sign out</button>`}</div>`).join("")}</div>
      ${ss.filter((x) => !x.current).length ? `<button class="sm" data-act="sesOthers" style="margin-top:10px">Sign out everywhere else</button>` : ""}`;
    },
    activity: () => actHTML(),
    myrules: () => {
      const r = S.rulesList || [];
      return `${r.length ? `<div class="list">${r.slice(0, 12).map((x) => `<div class="it"><div class="grow"><div class="name">${esc(x.name)}${x.enabled ? "" : ' <span class="chip lock">off</span>'}</div>
        <div class="path">${esc({ any: "Name, folder or text", name: "Name", path: "Folder", text: "Text" }[x.field] || x.field)} ${x.match_type === "ext" ? "is" : x.match_type === "regex" ? "matches" : "contains"} “${esc(x.pattern)}”${x.target_folder ? ` → ${esc(x.target_folder)}` : ""}${x.set_category ? ` · category ${esc(x.set_category)}` : ""}</div></div></div>`).join("")}</div>
        ${r.length > 12 ? `<div class="muted small">…and ${r.length - 12} more</div>` : ""}` : `<p class="muted small">No filing rules yet. Make one here, or from a correction in Review.</p>`}
      <a class="btn sm" href="#/rules" style="margin-top:10px">Manage rules</a>`;
    },
    backups: () => `${S.bk ? backupCard(S.bk) : `<div class="card muted small">Backups aren't reachable right now.</div>`}${S.hl ? drivesCard(S.hl) : ""}
    <p class="small muted">Where backups go (<code>BACKUP_DIR</code>), when they run (<code>BACKUP_HOUR</code>), how many are kept (<code>BACKUP_KEEP</code>) and how often one is test-restored (<code>BACKUP_VERIFY_DAYS</code>) are set in <code>.env</code> on the NAS. Run <code>install.sh</code> again after changing them.</p>`,
    cfgfile: () => `<p class="small muted">One file with your settings, filing rules, saved searches, Review views, properties, playlists and how OneNAS looks: to keep somewhere safe, or to load into a new or rebuilt OneNAS. It has no files and no history (the backups above have those). Every backup also keeps one of these, without passwords and keys.</p>
    <div class="card" style="padding:16px">
      <label class="row" style="gap:8px"><input type="checkbox" id="cfgSecrets"> Include passwords and keys (mail, Immich, GitHub, calendar link…), locked with a passphrase</label>
      <div id="cfgPhrase" hidden style="margin-top:10px"><div class="field"><label>Passphrase for this file (8+ characters; you'll need it to load them)</label><input id="cfgP1" type="password" autocomplete="new-password" maxlength="256"></div>
        <div class="field"><label>Type it again</label><input id="cfgP2" type="password" autocomplete="new-password" maxlength="256"></div></div>
      <div class="row wrap" style="margin-top:12px"><button class="primary sm" data-act="cfgExport">${icon("download")} Download settings file</button>
        <button class="sm" data-act="cfgPick">Load a settings file…</button><input type="file" id="cfgFile" accept=".json,application/json" hidden></div>
      <div id="cfgPlan"></div></div>`,
    updates: () => updatesHTML(),
    done: () => `<h3 style="margin-top:0">Ready</h3><p>OneNAS will scan your folders, read your documents, and start putting filing suggestions in Review. The first pass over a big NAS takes a while; the Status page shows progress.</p><div id="doneChecks"></div>`
  };
  function wzCollect() {
    const o = {};
    $$("#wz [data-k]").forEach((el) => {
      const raw = el.value;
      let v = raw;
      if (el.dataset.list === "lines") v = raw.split("\n").map((x) => x.trim()).filter(Boolean);
      else if (el.dataset.list === "checks") v = [...el.querySelectorAll("input:checked")].map((i) => i.value);
      else if (el.dataset.num) v = Number(raw);
      else if (el.dataset.bool) v = raw === "true";
      o[el.dataset.k] = v;
    });
    return o;
  }
  async function doneChecks() {
    const out = [];
    const t = await api("/api/setup/test", { method: "POST", body: { service: "ollama", url: V("ollama_url") } }).catch((e) => ({ ok: false, message: errText(e) }));
    out.push(`AI (Ollama): ${t.ok ? "✓ " + esc(t.message) : `<span class="err">${esc(t.message)}</span>`}`);
    out.push(`Immich: ${V("immich_url") ? "set" : '<span class="muted">skipped</span>'} · Password: on`);
    const el = $("#doneChecks");
    if (el) el.innerHTML = out.map((x) => `<div class="small" style="margin:4px 0">${x}</div>`).join("");
  }
  async function pollPulls() {
    const st = await api("/api/setup/pull").catch(() => ({}));
    const el = $("#pulls");
    if (el) el.innerHTML = Object.entries(st).map(([m, p]) => `<div class="small">${esc(m)}: ${p.error ? `<span class="err">${esc(p.error)}</span>` : p.done ? "✓ downloaded" : `${esc(p.status)} ${p.pct}%`}</div>`).join("");
    if (Object.values(st).some((p) => !p.done)) setTimeout(pollPulls, 2e3);
    else if (Object.keys(st).length && parseHash().rest === "ai") A.testOllama();
  }
  var yesNo = (k, yes, no) => `<select data-k="${k}" data-bool="1"><option value="true" ${V(k) ? "selected" : ""}>${yes}</option><option value="false" ${V(k) ? "" : "selected"}>${no}</option></select>`;
  function inboxHTML() {
    const pw = V("mail_password").set;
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
    <div class="field"><label>Only from these senders (optional, comma separated: addresses, domains, or a word in the address)</label><input data-k="mail_from" value="${esc((V("mail_from") || []).join(", "))}" placeholder="power-company.com, statements@bank.com, duke"><div class="muted small">Matched against the sender's address, not their name, and only when your mail provider has verified the sender, so a fake look-alike can't get attachments in.</div></div>
    <div class="grid2"><div class="field"><label>After importing an email</label><select data-k="mail_after">
        ${[["read", "Mark it as read"], ["move", "Move it to a folder"], ["none", "Leave it alone"]].map(([v, l]) => `<option value="${v}" ${V("mail_after") === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label>Folder to move it to</label><input data-k="mail_move_to" value="${esc(V("mail_move_to") || "OneNAS")}"></div>
      <div class="field"><label>Check every (minutes)</label><input type="number" min="2" data-k="mail_interval_min" data-num="1" value="${V("mail_interval_min") || 10}"></div></div>
    <div class="row wrap"><button data-act="testMail">Test connection</button><span id="mailMsg" class="small"></span></div>`;
  }
  var actions9 = {
    testOllama: () => guard(async () => {
      const url = $maybe('[data-k="ollama_url"]')?.value.trim();
      if (!url) return;
      const msg = $("#ollamaMsg");
      if (msg) msg.innerHTML = '<span class="muted">Testing…</span>';
      const t = await api("/api/setup/test", { method: "POST", body: { service: "ollama", url } });
      if (!msg) return;
      msg.innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span> Is that computer awake, and is Ollama set to listen on the network?`;
      if (!t.ok) return;
      const models = t.models ?? [];
      $("#modellist").innerHTML = models.map((m) => `<option value="${esc(m)}">`).join("");
      const has = (m) => models.some((x) => x === m || x === m + ":latest");
      const want = [...new Set([...RECOMMENDED, $('[data-k="ollama_model"]').value, $('[data-k="embed_model"]').value].filter(Boolean))];
      const missing = want.filter((m) => !has(m));
      $("#models").innerHTML = (missing.length ? `<div class="note small">Not downloaded on the Ollama computer yet: ${missing.map((m) => `<b>${esc(m)}</b> <button class="sm" data-act="pull" data-m="${esc(m)}">Download</button>`).join(" ")}</div>` : `<div class="small">✓ Recommended models are installed.</div>`) + '<div id="pulls"></div>';
      const e = await api("/api/setup/test-embed", { method: "POST", body: { url, model: $('[data-k="embed_model"]').value } }).catch(() => null);
      if (e && !e.ok && has($('[data-k="embed_model"]').value)) $("#models").insertAdjacentHTML("beforeend", `<div class="err small">${esc(e.message)}</div>`);
    }),
    pull: (el) => guard(async () => {
      await api("/api/setup/pull", { method: "POST", body: { model: el.dataset.m, url: $('[data-k="ollama_url"]').value.trim() } });
      el.disabled = true;
      el.textContent = "Downloading…";
      pollPulls();
    }),
    rotate: (el) => guard(async () => {
      if (!confirm("Make a new private link? The old one stops working, so anything using it needs the new one.")) return;
      await api("/api/connections/rotate", { method: "POST", body: { which: el.dataset.which } });
      S.conn = await api("/api/connections");
      wzPart("connect").innerHTML = connectHTML();
      toast("New link made");
    }),
    cloudAdd: () => guard(async () => {
      const name = $("#cdName").value.trim();
      $("#cdMsg").innerHTML = '<span class="muted">Checking…</span>';
      await api("/api/cloud", { method: "POST", body: { name, type: $("#cdType").value, folder: $("#cdFolder").value, dest: $("#cdDest").value || "", token: $("#cdTok").value } });
      const t = await api(`/api/cloud/${encodeURIComponent(name)}/test`, { method: "POST" });
      S.conn = await api("/api/connections");
      wzPart("cloud").innerHTML = cloudHTML();
      toast(t.ok ? `Added. ${t.message}. Starting the first copy.` : `Added, but the test failed: ${t.message}`, 5e3);
      if (t.ok) await api("/api/cloud/sync", { method: "POST" });
    }),
    cloudRemove: (el) => guard(async () => {
      if (!confirm(`Stop copying ${el.dataset.n}? Files already copied stay on the NAS.`)) return;
      await api(`/api/cloud/${encodeURIComponent(el.dataset.n ?? "")}`, { method: "DELETE" });
      S.conn = await api("/api/connections");
      wzPart("cloud").innerHTML = cloudHTML();
    }),
    cloudSync: () => guard(async () => {
      await api("/api/cloud/sync", { method: "POST" });
      toast("Copying in the background. New files show up as they arrive.");
      S.conn = await api("/api/connections");
      wzPart("cloud").innerHTML = cloudHTML();
    })
  };

  // src/security.ts
  var ACT_KINDS = [
    ["", "Everything"],
    ["signin,signin_failed,signout", "Sign-ins"],
    ["signin_failed", "Failed sign-ins"],
    ["security", "Security changes"],
    ["download", "Files opened"],
    ["move", "Moves"],
    ["delete", "Deletions"],
    ["settings", "Settings"],
    ["system", "Updates & backups"]
  ];
  var ACT_LABEL = { signin: "Signed in", signin_failed: "Failed sign-in", signout: "Signed out", security: "Security", download: "Opened", move: "Moved", delete: "Deleted", settings: "Settings", system: "System" };
  var actURL = () => `/api/activity?kind=${encodeURIComponent(S.act.kind)}&q=${encodeURIComponent(S.act.q)}&limit=100&offset=${S.act.offset}`;
  function actHTML() {
    const d = S.act.d || { rows: [], total: 0, failed_7d: 0 };
    return `<div id="actbox">${d.failed_7d ? `<p class="small warn-note">${d.failed_7d} failed sign-in${d.failed_7d === 1 ? "" : "s"} in the last 7 days. <a href="javascript:void 0" data-act="actFails">Show them</a></p>` : ""}
    <div class="toolbar"><select data-act="actKind" aria-label="Show">${ACT_KINDS.map(([k, l]) => `<option value="${k}" ${k === S.act.kind ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input type="search" data-act="actQ" placeholder="Filter by file, address or browser" value="${esc(S.act.q)}" style="flex:1 1 220px;max-width:360px">
      <span class="muted small right">${d.total.toLocaleString()} event${d.total === 1 ? "" : "s"} · kept for a year</span></div>
    ${d.rows.length ? `<div class="card tablewrap acttab"><table class="small">${d.rows.map((r) => `<tr class="${r.kind === "signin_failed" ? "bad" : ""}"><td class="nowrap">${new Date(r.at).toLocaleString()}</td>
      <td><span class="chip ${r.kind === "signin_failed" ? "due over" : ""}">${ACT_LABEL[r.kind] || esc(r.kind)}</span></td><td class="wrap">${esc(r.detail)}</td><td class="muted nowrap">${esc(r.agent || "")}<br>${esc(r.ip || "")}</td></tr>`).join("")}</table></div>
      ${d.total > S.act.offset + d.rows.length ? `<div class="row" style="justify-content:center"><button class="sm" data-act="actMore">Show older</button></div>` : ""}` : `<div class="empty small">Nothing yet.</div>`}</div>`;
  }
  async function actReload(more = false) {
    const d = await api(actURL());
    S.act.d = more ? { ...d, rows: [...S.act.d?.rows ?? [], ...d.rows] } : d;
    const b = $("#actbox");
    if (b) b.outerHTML = actHTML();
  }
  async function secReload() {
    S.sec = await api("/api/security");
    const a = $("#ws-twofa"), b = $("#ws-sessions");
    if (a) a.innerHTML = a.querySelector(".wsech") ? a.innerHTML.replace(/<div id="twofa">[\s\S]*$/, need(WZ["twofa"])()) : need(WZ["twofa"])();
    if (b) {
      const h = b.querySelector(".wsech")?.outerHTML || "", sub = b.querySelector(".wsecsub")?.outerHTML || "";
      b.innerHTML = h + sub + need(WZ["sessions"])();
    }
  }
  function askPassword(why) {
    return prompt(`${why}

Type your OneNAS password:`);
  }
  function showCodes(codes) {
    const bg = document.createElement("div");
    bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:460px"><h3 style="margin-top:0">Save your recovery codes</h3>
    <p class="small muted">If you lose your phone, each of these lets you sign in once. Keep them somewhere safe, like your password manager. They won't be shown again.</p>
    <pre class="codes">${codes.map(esc).join("\n")}</pre>
    <div class="row" style="justify-content:flex-end"><button data-act="copyText" data-v="${esc(codes.join("\n"))}">Copy</button><button class="primary" data-act="closeModal">I've saved them</button></div></div>`;
    document.body.appendChild(bg);
  }
  async function viewMe() {
    const me = await api("/api/me");
    S.pk = await api("/api/passkeys").catch(() => void 0);
    const what = me.owner ? "the owner" : me.folders.length ? `${(ROLE_LABEL[me.role] ?? me.role).toLowerCase()}, in ${me.folders.map((f) => `<code>${esc(f)}</code>`).join(", ")}` : (ROLE_LABEL[me.role] ?? me.role).toLowerCase();
    view().innerHTML = `<div style="max-width:640px"><h2>${esc(me.name)}</h2><p class="muted">Your account on this OneNAS: ${what}.</p>
    <section class="card" style="padding:18px;margin-bottom:16px"><h3 style="margin-top:0">Password</h3>
      <div class="field"><label>Current password</label><input id="mp0" type="password" autocomplete="current-password"></div>
      <div class="grid2"><div class="field"><label>New password (12+ characters)</label><input id="mp1" type="password" autocomplete="new-password"></div>
        <div class="field"><label>Type it again</label><input id="mp2" type="password" autocomplete="new-password"></div></div>
      <button class="primary sm" data-act="myPw">Change password</button></section>
    <section class="card" style="padding:18px;margin-bottom:16px"><h3 style="margin-top:0">Passkeys</h3>${passkeysHTML()}</section>
    <button data-act="signOut">Sign out</button></div>`;
  }
  function credJSON(c) {
    const r = c.response;
    const response = { clientDataJSON: b64u(r.clientDataJSON) };
    if (r.attestationObject) {
      response.attestationObject = b64u(r.attestationObject);
      if (r.getTransports) response.transports = r.getTransports();
    }
    if (r.authenticatorData && r.signature) {
      response.authenticatorData = b64u(r.authenticatorData);
      response.signature = b64u(r.signature);
      if (r.userHandle) response.userHandle = b64u(r.userHandle);
    }
    return {
      id: c.id,
      rawId: b64u(c.rawId),
      type: c.type,
      clientExtensionResults: c.getClientExtensionResults ? c.getClientExtensionResults() : {},
      response,
      ...c.authenticatorAttachment ? { authenticatorAttachment: c.authenticatorAttachment } : {}
    };
  }
  function passkeysHTML() {
    const p = S.pk || { passkeys: [] };
    const list = p.passkeys.length ? `<div class="list">${p.passkeys.map((k) => `<div class="it"><div class="grow"><div class="name">${esc(k.name || "Passkey")}</div>
      <div class="path">for ${esc(k.rp_id)} · added ${fmtDate(k.created_at)}${k.last_used ? ` · last used ${fmtDate(k.last_used)}` : ""}</div></div>
      <button class="sm" data-act="pkRemove" data-id="${k.id}">Remove</button></div>`).join("")}</div>` : "";
    return `<div id="pkbox"><p class="small muted">Sign in with Face ID, Touch ID, Windows Hello or a security key instead of typing your password. A passkey also stands in for the two-step code.</p>
    ${list}${p.usable ? `<button class="primary sm" data-act="pkAdd" style="margin-top:10px">Add a passkey on this device</button>` : `<div class="card note small">Passkeys need OneNAS on an <b>https</b> address with a name. You're on <code>${esc(location.host)}</code>. With Tailscale, run <code>tailscale serve --bg 8484</code> on the NAS and open the <code>https://….ts.net</code> address it prints; then add a passkey there. <a href="https://github.com/willy9e/onenas#https-with-tailscale" target="_blank" rel="noopener">How to set it up</a></div>`}</div>`;
  }
  async function pkReload() {
    S.pk = await api("/api/passkeys");
    const b = $("#pkbox");
    if (b) b.outerHTML = passkeysHTML();
  }
  function resetHTML() {
    const r = S.rs || {}, sm = r.smtp || {};
    const saved = V("smtp_password").set;
    return `<div id="rsbox"><p class="small muted">If you forget your password, "Forgot password?" on the sign-in page emails a one-time code to the address below. ${r.twofa ? "Because two-step sign-in is on, a reset also needs your authenticator app or a recovery code." : "Turn on two-step sign-in too: then someone who gets into your email still can't reset it."} Every browser is signed out after a reset, and you're told by email${S.cfg.alerts ? " and on your phone" : ""}.</p>
    <div class="card" style="padding:14px 16px;margin-bottom:12px"><b class="small">Sending email</b>
      <p class="small muted" style="margin:4px 0 10px">Any email account can send the codes. Gmail, iCloud and Outlook need an <i>app password</i>, not your normal one.${V("mail_user") ? " Blank fields use your email-import account." : ""}</p>
      <div class="grid2"><div class="field"><label>Server</label><input data-k="smtp_host" value="${esc(V("smtp_host") || "")}" placeholder="${esc(sm.host || "smtp.gmail.com")}"></div>
        <div class="field"><label>Port</label><input data-k="smtp_port" value="${esc(V("smtp_port") || 587)}" placeholder="587"></div></div>
      <div class="grid2"><div class="field"><label>User name</label><input data-k="smtp_user" value="${esc(V("smtp_user") || "")}" placeholder="${esc(sm.user || "you@gmail.com")}" autocomplete="off"></div>
        <div class="field"><label>App password</label><input type="password" data-k="smtp_password" autocomplete="off" placeholder="${saved ? "Saved. Leave blank to keep it" : r.can_send ? "Using the email-import password" : "Paste it here"}"></div></div>
      <div class="field"><label>Send as (optional)</label><input data-k="smtp_from" value="${esc(V("smtp_from") || "")}" placeholder="${esc(sm.from || "same as the user name")}"></div>
      <button class="sm" data-act="wzSave">Save</button></div>
    ${r.email ? `<p><span class="chip">On</span> Reset codes go to <b>${esc(r.email)}</b>. <a href="javascript:void 0" data-act="rsRemove">Turn off</a></p>` : ""}
    <div class="field"><label>${r.email ? "Use a different address" : "Recovery email address"}</label><div class="row"><input id="rsEmail" type="email" placeholder="you@example.com" value="${esc(r.pending || "")}" autocomplete="email">
      <button class="sm ${r.email ? "" : "primary"}" data-act="rsSend" ${r.can_send ? "" : "disabled title='Set up sending email first'"}>Send a confirmation code</button></div>
      <div class="small muted" style="margin-top:4px">Pick one only you can read, ideally not the same account OneNAS sends from.</div></div>
    <div id="rsConfirm" ${r.pending ? "" : "hidden"} class="field"><label>Code from that email</label><div class="row"><input id="rsCode" inputmode="numeric" maxlength="12" placeholder="1234 5678" autocomplete="one-time-code"><button class="primary sm" data-act="rsConfirm">Confirm</button></div></div></div>`;
  }
  async function rsReload() {
    S.rs = await api("/api/reset/setup");
    const b = $("#rsbox");
    if (b) b.outerHTML = resetHTML();
  }
  var ROLE_LABEL = { viewer: "Can look", editor: "Can look and file" };
  function accountsHTML() {
    const a = S.accts || [];
    return `<div id="acctbox"><p class="small muted">Give family or a friend their own sign-in. Everyone signs in at the same page with their name and password. Settings, security, updates, backups and the activity log stay yours.</p>
    ${a.length ? `<div class="list">${a.map((u) => `<div class="it"><div class="tn">${icon("users")}</div><div class="grow"><div class="name">${esc(u.name)}${u.disabled ? ' <span class="chip">off</span>' : ""}</div>
      <div class="path">${ROLE_LABEL[u.role]}${u.folders.length ? ` · only ${u.folders.map((f) => `<code>${esc(f)}</code>`).join(", ")}` : " · every folder"}${u.last_login ? ` · last signed in ${fmtDate(u.last_login)}` : " · hasn't signed in yet"}</div></div>
      <button class="sm" data-act="acctEdit" data-id="${u.id}">Edit</button></div>`).join("")}</div>` : ""}
    <div id="acctform"></div>
    <button class="primary sm" data-act="acctNew" style="margin-top:10px">Add an account</button></div>`;
  }
  function acctForm(acct) {
    const f = $maybe("#acctform");
    if (!f) return;
    const isNew = !acct, u = acct || { name: "", role: "viewer", folders: [] };
    f.innerHTML = `<div class="card" style="padding:16px;margin-top:12px"><h4 style="margin-top:0">${isNew ? "New account" : `Edit ${esc(u.name)}`}</h4>
    <div class="grid2"><div class="field"><label>Name they sign in with</label><input id="acName" value="${esc(u.name)}" maxlength="40" autocomplete="off"></div>
      <div class="field"><label>What they can do</label><select id="acRole"><option value="viewer" ${u.role === "viewer" ? "selected" : ""}>Look at everything, change nothing</option>
        <option value="editor" ${u.role === "editor" ? "selected" : ""}>Look and file (Review, moves, renames, playlists)</option></select></div></div>
    <div class="field"><label>Folders (leave empty for all)</label><textarea id="acFolders" rows="2" placeholder="Photos/Family&#10;Documents/Shared">${esc(u.folders.join("\n"))}</textarea>
      <div class="small muted">One per line. With folders, they can only search, browse and open files inside them.</div></div>
    <div class="field"><label>${isNew ? "Password" : "New password (leave empty to keep it)"}</label><input id="acPw" type="password" autocomplete="new-password" maxlength="128">
      <div class="small muted">At least 12 characters. Give it to them in person or in a password manager; they can change it after signing in.</div></div>
    ${isNew ? "" : `<label class="row" style="gap:8px"><input type="checkbox" id="acOff" ${u.disabled ? "checked" : ""}> Turned off (can't sign in)</label>`}
    <div class="row" style="margin-top:12px">${isNew ? "" : `<button class="sm" data-act="acctDelete" data-id="${u.id}">Delete account</button>`}
      <span class="right row"><button class="sm" data-act="acctCancel">Cancel</button><button class="primary sm" data-act="acctSave" data-id="${isNew ? "" : u.id}">${isNew ? "Make account" : "Save"}</button></span></div></div>`;
    $("#acName").focus();
  }
  async function acctReload() {
    S.accts = await api("/api/accounts");
    const b = $("#acctbox");
    if (b) b.outerHTML = accountsHTML();
  }
  function linksHTML(list, compact) {
    const live = list.filter((x) => x.live), old = list.filter((x) => !x.live);
    const row = (x) => `<div class="it"><div class="tn">${icon(x.is_dir ? "folder" : "link")}</div><div class="grow"><div class="name">${esc(x.path.split("/").pop())}${x.note ? ` <span class="muted small">· ${esc(x.note)}</span>` : ""}</div>
    <div class="path">${x.live ? x.expires_at ? `until ${fmtDate(x.expires_at)}` : "no end date" : x.revoked_at ? `turned off ${fmtDate(x.revoked_at)}` : `ended ${fmtDate(x.expires_at)}`}
      · opened ${x.views} time${x.views === 1 ? "" : "s"}${x.download ? "" : " · view only"}${x.created_by ? ` · by ${esc(x.created_by)}` : ""}${compact ? "" : ` · <code>${esc(x.path)}</code>`}</div></div>
    ${x.live ? `<button class="sm" data-act="copyText" data-v="${esc(x.url)}">Copy link</button><button class="sm" data-act="linkEnd" data-id="${x.id}">Turn off</button>` : ""}</div>`;
    return `<div id="linkbox">${compact ? "" : `<p class="small muted">Links that open one file or folder without signing in. Make one from a file's details (Share) or from a folder in Browse. Anyone with the link can see what it points to until it ends.</p>`}
    ${live.length ? `<div class="list">${live.map(row).join("")}</div>` : `<div class="muted small">${compact ? "" : "No links yet."}</div>`}
    ${old.length && !compact ? `<details style="margin-top:10px"><summary class="small muted">${old.length} ended</summary><div class="list">${old.slice(0, 50).map(row).join("")}</div></details>` : ""}</div>`;
  }
  function shareDialog(target) {
    const bg = document.createElement("div");
    bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:460px"><h3 style="margin-top:0">Share ${esc(target.label)}</h3>
    <p class="small muted">Anyone with the link can ${target.path ? "see the files in this folder (and its folders)" : "see this file"} without signing in, until the link ends. You can turn it off any time in Settings → People &amp; sharing.</p>
    <div class="grid2"><div class="field"><label>Link works for</label><select id="shDays"><option value="1">1 day</option><option value="7" selected>7 days</option><option value="30">30 days</option><option value="365">1 year</option>${accounts_owner() ? `<option value="">No end date</option>` : ""}</select></div>
      <div class="field"><label>They can</label><select id="shDl"><option value="1">View and download</option><option value="0">View only</option></select></div></div>
    <div class="field"><label>Note for them (optional)</label><input id="shNote" maxlength="200" placeholder="Receipts for the driveway job"></div>
    <div id="shOut"></div>
    <div class="row" style="justify-content:flex-end"><button data-act="closeModal">Close</button><button class="primary" data-act="shMake">Make link</button></div></div>`;
    S.shTarget = target;
    document.body.appendChild(bg);
  }
  var accounts_owner = () => !S.cfg.me || S.cfg.me.owner;
  var canShare = () => !S.cfg.me || S.cfg.me.owner || S.cfg.me.role === "editor" && !S.cfg.me.folders.length;
  function offsiteHTML() {
    const o = S.off || {}, k = V("offsite_kind") || "", st = o.status;
    const sec = (key, lbl, ph) => `<div class="field"><label>${lbl}</label><input type="password" data-k="${key}" autocomplete="off" placeholder="${V(key).set ? "Saved. Leave blank to keep it" : ph}"></div>`;
    const txt = (key, lbl, ph, extra = "") => `<div class="field"><label>${lbl}</label><input data-k="${key}" value="${esc(V(key) ?? "")}" placeholder="${ph}" ${extra}></div>`;
    return `<div id="offbox"><p class="small muted">Also send each night's backup somewhere that isn't this NAS, so a fire, theft or a failed array doesn't take the backups with it. Everything is encrypted with your passphrase before it leaves, so the storage company can't read it.</p>
    ${st ? `<div class="card note small ${st.state === "failed" ? "bad" : ""}" style="margin-bottom:12px">${st.state === "done" ? "✓ " : st.state === "failed" ? "✕ " : "… "}${esc(st.message)} · ${new Date(st.at).toLocaleString()}${st.kept ? ` · ${st.kept} kept there` : ""}</div>` : ""}
    <div class="field"><label>Send backups to</label><select data-k="offsite_kind" data-act="offKind"><option value="" ${!k ? "selected" : ""}>Nowhere (off)</option>
      <option value="s3" ${k === "s3" ? "selected" : ""}>${esc(o.kinds ? o.kinds.s3 : "S3")}</option><option value="sftp" ${k === "sftp" ? "selected" : ""}>${esc(o.kinds ? o.kinds.sftp : "SFTP")}</option></select></div>
    <div ${k === "s3" ? "" : "hidden"} id="offS3"><div class="grid2">${txt("offsite_endpoint", "Endpoint", "s3.us-west-004.backblazeb2.com")}${txt("offsite_region", "Region (if it asks)", "us-west-004")}</div>
      <div class="grid2">${txt("offsite_bucket", "Bucket", "my-onenas-backups")}${txt("offsite_path", "Folder in the bucket", "onenas")}</div>
      <div class="grid2">${txt("offsite_key_id", "Key ID", "keyID / access key", 'autocomplete="off"')}${sec("offsite_secret", "Secret key", "applicationKey / secret")}</div>
      <p class="small muted">Make a bucket just for this, and a key that can only reach that bucket.</p></div>
    <div ${k === "sftp" ? "" : "hidden"} id="offSftp"><div class="grid2">${txt("offsite_host", "Computer or NAS", "parents-nas.tailnet.ts.net")}${txt("offsite_port", "Port", "22")}</div>
      <div class="grid2">${txt("offsite_user", "User name", "backup")}${k === "sftp" ? sec("offsite_secret", "Password", "its SFTP password") : ""}</div>
      ${txt("offsite_path", "Folder there", "onenas-backups")}<p class="small muted">Another NAS at a friend's or family member's house works well, reached over Tailscale.</p></div>
    <div ${k ? "" : "hidden"} id="offCommon"><div class="grid2">${sec("offsite_passphrase", "Encryption passphrase (10+ characters)", "Keep it in your password manager")}${txt("offsite_keep", "Copies to keep there", "14", 'type="number" min="1" max="365"')}</div>
      <div class="card note small">Without the passphrase, the copies can't be opened, by anyone, you included. Save it in your password manager now.</div></div>
    <div class="row wrap" style="margin-top:12px"><button class="primary sm" data-act="wzSave">Save</button>${o.configured ? `<button class="sm" data-act="offTest">Test it</button><button class="sm" data-act="offSend">Send the newest backup now</button>` : ""}</div></div>`;
  }
  var CFG_LABEL = { settings: "Settings", rules: "Filing rules", saved_searches: "Saved searches", properties: "Properties", playlists: "Playlists", review_views: "Review views", play_positions: "Places in audiobooks and podcasts" };
  var browserPrefs = () => {
    const o = {};
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k?.startsWith("onenas.")) o[k] = localStorage.getItem(k) ?? "";
      }
    } catch {
    }
    return o;
  };
  async function cfgPreview() {
    const box = $("#cfgPlan"), c = S.cfgFile;
    if (!box || !c) return;
    const body = { file: c.text, replace: c.replace, passphrase: c.phrase || void 0 };
    let p;
    try {
      p = await api("/api/config-backup/preview", { method: "POST", body });
    } catch (e) {
      box.innerHTML = `<div class="err small" style="margin-top:12px">${esc(errText(e))}</div>`;
      if (c.phrase) {
        c.phrase = "";
      }
      return;
    }
    c.plan = p;
    const row = (k, v) => v && (v.in_file || k === "settings") ? `<tr><td>${CFG_LABEL[k]}</td><td class="num">${v.in_file ?? ""}</td><td class="muted">${k === "settings" ? (v.in_file ? (v.change ?? []).length ? `${v.change?.length} will change` : "same as now" : "none chosen (defaults)") + ((v.skipped ?? []).length ? `, ${v.skipped?.length} not used here` : "") : v.add !== void 0 ? v.add ? `${v.add} ${c.replace ? "replace what's here" : "new"}` : "already here" : c.replace ? "replace what's here" : "added if missing"}</td></tr>` : "";
    box.innerHTML = `<div style="margin-top:16px;border-top:1px solid var(--line);padding-top:14px">
    <div class="small muted">${esc(c.name)} · made ${p.made ? new Date(p.made).toLocaleString() : "?"}${p.onenas ? ` by OneNAS ${esc(p.onenas)}` : ""}</div>
    <table class="small cfgtab"><tr class="muted"><td></td><td class="num">In file</td><td></td></tr>${Object.keys(CFG_LABEL).map((k) => row(k, p[k])).join("")}
      ${p.browser ? `<tr><td>Look and feel</td><td></td><td class="muted">this browser</td></tr>` : ""}</table>
    ${p.files_found.of ? `<div class="small muted">${p.files_found.found} of ${p.files_found.of} songs in playlists and audiobooks are on this NAS; the rest are skipped.</div>` : ""}
    ${p.has_secrets ? p.secrets_opened ? `<div class="small" style="margin-top:8px">🔓 Passwords and keys will be loaded too.</div>` : `<div class="field" style="margin-top:10px"><label>This file has passwords and keys. Its passphrase, to load them too (optional):</label><div class="row"><input id="cfgOpen" type="password" maxlength="256"><button class="sm" data-act="cfgUnlock">Unlock</button></div></div>` : ""}
    <div class="row wrap" style="margin-top:10px"><label class="row" style="gap:6px"><input type="radio" name="cfgMode" value="merge" ${c.replace ? "" : "checked"}> Add what's missing, keep what's here</label>
      <label class="row" style="gap:6px"><input type="radio" name="cfgMode" value="replace" ${c.replace ? "checked" : ""}> Replace rules, searches, properties and playlists with the file's</label></div>
    <div class="row" style="justify-content:flex-end;margin-top:10px"><button class="sm" data-act="cfgCancel">Cancel</button><button class="primary sm" data-act="cfgLoad">Load it</button></div></div>`;
  }
  async function tfConfirm() {
    try {
      const r = await api("/api/security/2fa/confirm", { method: "POST", body: { code: $("#tfcode").value } });
      $maybe(".modal-bg")?.remove();
      showCodes(r.recovery_codes);
      toast("Two-step sign-in is on");
      secReload();
      actReload();
    } catch (e) {
      $("#tferr").textContent = errText(e);
    }
  }
  var actions10 = {
    wzGo: (el) => go(parseHash().route, {}, el.dataset.to),
    wzSaveQuiet: async () => {
      const vals = wzCollect();
      if (Object.keys(vals).length) S.st = await api("/api/settings", { method: "PUT", body: vals });
    },
    wzSave: (el) => guard(async () => {
      const vals = wzCollect();
      const p0 = $maybe("#pw0")?.value || "", p1 = $maybe("#pw1")?.value || "", p2 = $maybe("#pw2")?.value || "";
      if (p1 && p1 !== p2) throw new Error("The new passwords don't match");
      if (p1 && !p0) throw new Error("Enter your current password to change it");
      if (Object.keys(vals).length) S.st = await api("/api/settings", { method: "PUT", body: vals });
      if (p1) {
        await api("/api/settings/password", { method: "POST", body: { current_password: p0, password: p1, confirm: p2 } });
        ["#pw0", "#pw1", "#pw2"].forEach((k) => {
          $(k).value = "";
        });
        toast("Password changed. Other browsers are signed out.", 4e3);
      }
      S.cfg = await api("/api/config");
      renderNav(parseHash().route);
      toast("Saved");
      if (el.dataset.next) go(parseHash().route, {}, el.dataset.next);
      else viewSettings({}, S.step);
    }),
    wzFinish: () => guard(async () => {
      await api("/api/setup/complete", { method: "POST" });
      S.cfg = await api("/api/config");
      toast("Scanning started");
      go("status");
    }),
    signOut: () => guard(async () => {
      await api("/api/logout", { method: "POST" });
      location.href = "/login";
    }),
    pwChange: () => guard(async () => {
      const p0 = $("#pw0").value, p1 = $("#pw1").value, p2 = $("#pw2").value;
      if (!p0) throw new Error("Enter your current password");
      if (!p1) throw new Error("Enter a new password");
      if (p1 !== p2) throw new Error("The new passwords don't match");
      await api("/api/settings/password", { method: "POST", body: { current_password: p0, password: p1, confirm: p2 } });
      ["#pw0", "#pw1", "#pw2"].forEach((k) => {
        $(k).value = "";
      });
      toast("Password changed. Other browsers are signed out.", 4e3);
    }),
    rsSend: () => guard(async () => {
      const email = $("#rsEmail").value.trim();
      if (!email) {
        $("#rsEmail").focus();
        return;
      }
      const pw = askPassword("Set the recovery email");
      if (!pw) return;
      const r = await api("/api/reset/email", { method: "POST", body: { email, password: pw } });
      await rsReload();
      $("#rsConfirm").hidden = false;
      $("#rsCode").focus();
      toast(`Code sent to ${r.sent_to}. Check spam if it isn't there in a minute.`, 4500);
    }),
    rsConfirm: () => guard(async () => {
      const r = await api("/api/reset/email/confirm", { method: "POST", body: { code: $("#rsCode").value } });
      toast(`Password reset by email is on, to ${r.email}`, 4e3);
      rsReload();
    }),
    rsRemove: () => guard(async () => {
      const pw = askPassword("Turn off password reset by email");
      if (!pw) return;
      await api("/api/reset/email/remove", { method: "POST", body: { password: pw } });
      toast("Password reset by email is off");
      rsReload();
    }),
    myPw: () => guard(async () => {
      if ($("#mp1").value !== $("#mp2").value) throw new Error("The new passwords don't match");
      await api("/api/me/password", { method: "POST", body: { current_password: $("#mp0").value, password: $("#mp1").value } });
      ["#mp0", "#mp1", "#mp2"].forEach((k) => {
        $(k).value = "";
      });
      toast("Password changed. Your other browsers are signed out.", 4e3);
    }),
    folderMenu: (el, e) => {
      e.stopPropagation();
      document.querySelector(".popmenu")?.remove();
      const p = el.dataset.path, lk = !!el.dataset.locked, m = document.createElement("div");
      m.className = "popmenu card";
      m.innerHTML = [
        lk ? "" : `<button data-act="fsRenameFolder" data-path="${esc(p)}">Rename</button>`,
        lk ? "" : `<button data-act="fsMoveFolder" data-path="${esc(p)}">Move to…</button>`,
        lk || !canShare() ? "" : `<button data-act="shareFolder" data-path="${esc(p)}">Share</button>`,
        lk ? "" : `<button data-act="askHere" data-path="${esc(p)}">Ask about it</button>`,
        meRole() === "owner" ? lk ? `<button data-act="unlockFolder" data-path="${esc(p)}">Stop locking</button>` : `<button data-act="lockFolder" data-path="${esc(p)}">Lock folder…</button>` : "",
        lk ? "" : `<button data-act="fsTrashFolder" data-path="${esc(p)}">Delete</button>`
      ].join("");
      const b = el.getBoundingClientRect();
      m.style.cssText = `position:fixed;top:${b.bottom + 4}px;left:${Math.min(b.left, innerWidth - 200)}px;z-index:60`;
      document.body.appendChild(m);
      setTimeout(() => addEventListener("click", () => m.remove(), { once: true }), 0);
    },
    shareItem: (el) => shareDialog({ item_id: Number(el.dataset.id), label: el.dataset.name ?? "this file" }),
    shareFolder: (el) => {
      const path = el.dataset.path ?? "";
      shareDialog({ path, label: path.split("/").pop() || path });
    },
    shMake: () => guard(async () => {
      const t = need(S.shTarget, "The share"), d = $("#shDays").value;
      const r = await api("/api/shares", { method: "POST", body: { ...t.item_id ? { item_id: t.item_id } : { path: t.path }, days: d ? Number(d) : null, download: $("#shDl").value === "1", note: $("#shNote").value } });
      $("#shOut").innerHTML = `<div class="field"><label>Link</label><div class="row"><input readonly value="${esc(r.url)}" id="shUrl" onfocus="this.select()"><button class="primary" data-act="copyText" data-v="${esc(r.url)}">Copy</button></div>
      <div class="small muted" style="margin-top:4px">${r.expires_at ? `Works until ${new Date(r.expires_at).toLocaleString()}` : "Works until you turn it off"}. ${location.hostname.match(/^(\d+\.){3}\d+$|^100\.|\.ts\.net$/) ? "This address only works for people on your Tailscale network or home network: set OneNAS's public address in Settings → Connections if you have one." : ""}</div></div>`;
      $maybe('[data-act="shMake"]')?.remove();
      if (r.url && navigator.share && matchMedia("(pointer:coarse)").matches) navigator.share({ url: r.url }).catch(() => {
      });
    }),
    linkEnd: (el) => guard(async () => {
      if (!confirm("Turn off this link? It stops working right away.")) return;
      await api(`/api/shares/${el.dataset.id}/end`, { method: "POST" });
      S.links = await api("/api/shares");
      const b = $maybe("#linkbox");
      if (b) b.outerHTML = linksHTML(S.links, false);
      toast("Link turned off");
    }),
    pkAdd: () => guard(async () => {
      if (!window.PublicKeyCredential) throw new Error("This browser can't make passkeys");
      const pw = askPassword("Add a passkey");
      if (!pw) return;
      const st = await api("/api/passkeys/register/start", { method: "POST", body: { password: pw } }), o = st.options;
      const publicKey = {
        ...o,
        challenge: unb64u(o.challenge),
        user: { ...o.user, id: unb64u(o.user.id) },
        excludeCredentials: (o.excludeCredentials || []).map((c) => ({ ...c, id: unb64u(c.id) }))
      };
      const cred = await navigator.credentials.create({ publicKey });
      if (!cred) return;
      await api("/api/passkeys/register/finish", { method: "POST", body: { handle: st.handle, credential: credJSON(cred) } });
      toast("Passkey added. Next time, choose “Sign in with a passkey”.");
      pkReload();
    }),
    pkRemove: (el) => guard(async () => {
      if (!confirm("Remove this passkey? You can still sign in with your password.")) return;
      await api(`/api/passkeys/${el.dataset.id}`, { method: "DELETE" });
      pkReload();
    }),
    acctNew: () => acctForm(null),
    acctEdit: (el) => acctForm(S.accts.find((u) => u.id === Number(el.dataset.id))),
    acctCancel: () => {
      $("#acctform").innerHTML = "";
    },
    acctSave: (el) => guard(async () => {
      const body = { name: $("#acName").value.trim(), role: $("#acRole").value, folders: $("#acFolders").value };
      if ($("#acPw").value) body.password = $("#acPw").value;
      if ($maybe("#acOff")) body.disabled = $("#acOff").checked;
      if (el.dataset.id) await api(`/api/accounts/${el.dataset.id}`, { method: "PUT", body });
      else await api("/api/accounts", { method: "POST", body });
      toast(el.dataset.id ? "Saved. They'll sign in again if their rights changed." : `Account made. ${body.name} signs in with their name and password.`, 4e3);
      acctReload();
    }),
    acctDelete: (el) => guard(async () => {
      if (!confirm("Delete this account? They're signed out everywhere. Their share links keep working until they end.")) return;
      await api(`/api/accounts/${el.dataset.id}`, { method: "DELETE" });
      acctReload();
    }),
    offTest: () => guard(async () => {
      toast("Testing…", 1500);
      await api("/api/offsite/test", { method: "POST" });
      toast("It works: OneNAS wrote, read back and deleted a test file there, encrypted.");
    }),
    offSend: () => guard(async () => {
      await api("/api/offsite/send", { method: "POST" });
      toast("Sending. This page shows how it went when it's done.", 3500);
    }),
    cfgExport: () => guard(async () => {
      const body = { browser: browserPrefs() };
      if ($("#cfgSecrets").checked) {
        const p1 = $("#cfgP1").value, p2 = $("#cfgP2").value;
        if (p1.length < 8) {
          toast("Use a passphrase of at least 8 characters");
          $("#cfgP1").focus();
          return;
        }
        if (p1 !== p2) {
          toast("The passphrases don't match");
          $("#cfgP2").focus();
          return;
        }
        const pw = askPassword("Include passwords and keys in the file");
        if (!pw) return;
        Object.assign(body, { passphrase: p1, password: pw });
      }
      const r = await fetch("/api/config-backup/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (!r.ok) {
        let m = "Couldn't make the file";
        try {
          m = (await r.json()).detail || m;
        } catch {
        }
        throw new Error(m);
      }
      const blob = await r.blob(), a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = (r.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "onenas-settings.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 5e3);
      $("#cfgP1").value = $("#cfgP2").value = "";
      toast(body.passphrase ? "Downloaded. Keep the passphrase with it, somewhere else." : "Downloaded");
    }),
    cfgPick: () => $("#cfgFile").click(),
    cfgUnlock: () => {
      if (!S.cfgFile) return;
      S.cfgFile.phrase = $("#cfgOpen").value;
      cfgPreview();
    },
    cfgCancel: () => {
      S.cfgFile = null;
      $("#cfgPlan").innerHTML = "";
    },
    cfgLoad: () => guard(async () => {
      const c = S.cfgFile;
      if (!c) return;
      if (c.replace && !confirm("Replace your filing rules, saved searches, properties, playlists and Review views with the ones in this file?")) return;
      const pw = askPassword("Load this settings file");
      if (!pw) return;
      const r = await api("/api/config-backup/restore", { method: "POST", body: { file: c.text, replace: c.replace, passphrase: c.phrase || void 0, password: pw } });
      if (r.browser) for (const [k, v] of Object.entries(r.browser)) {
        try {
          if (k.startsWith("onenas.")) localStorage.setItem(k, v);
        } catch {
        }
      }
      S.cfgFile = null;
      toast("Settings loaded");
      setTimeout(() => location.reload(), 700);
    }),
    tfStart: () => guard(async () => {
      const pw = askPassword("Turn on two-step sign-in");
      if (!pw) return;
      const r = await api("/api/security/2fa/start", { method: "POST", body: { password: pw } });
      const bg = document.createElement("div");
      bg.className = "modal-bg";
      bg.innerHTML = `<div class="modal" style="max-width:460px"><h3 style="margin-top:0">Scan this with your authenticator app</h3>
      <div class="qr">${r.qr || ""}</div>
      <p class="small muted">Can't scan? Add an account by hand with this key: <code class="selectable">${esc(r.secret.replace(/(.{4})/g, "$1 ").trim())}</code></p>
      <div class="field"><label>Then type the 6-digit code it shows</label><input id="tfcode" inputmode="numeric" autocomplete="one-time-code" maxlength="6" style="letter-spacing:.2em;font-size:18px"></div>
      <div class="err small" id="tferr"></div>
      <div class="row" style="justify-content:flex-end"><button data-act="closeModal">Cancel</button><button class="primary" data-act="tfConfirm">Turn on</button></div></div>`;
      document.body.appendChild(bg);
      $("#tfcode").focus();
      $("#tfcode").onkeydown = (e) => {
        if (e.key === "Enter") tfConfirm();
      };
    }),
    tfConfirm: () => tfConfirm(),
    tfRecovery: () => guard(async () => {
      const pw = askPassword("Make new recovery codes? The old ones stop working.");
      if (!pw) return;
      const r = await api("/api/security/2fa/recovery", { method: "POST", body: { password: pw } });
      showCodes(r.recovery_codes);
      secReload();
      actReload();
    }),
    tfOff: () => guard(async () => {
      const pw = askPassword("Turn off two-step sign-in? Signing in will need only your password.");
      if (!pw) return;
      await api("/api/security/2fa/disable", { method: "POST", body: { password: pw } });
      toast("Two-step sign-in is off");
      secReload();
      actReload();
    }),
    sesEnd: (el) => guard(async () => {
      await api(`/api/security/sessions/${el.dataset.id}/end`, { method: "POST" });
      toast("Signed out");
      secReload();
      actReload();
    }),
    sesOthers: () => guard(async () => {
      if (!confirm("Sign out every other browser and phone? They'll need the password again.")) return;
      const r = await api("/api/security/sessions/others/end", { method: "POST" });
      toast(`Signed out ${r.ended}`);
      secReload();
      actReload();
    }),
    actMore: () => guard(async () => {
      S.act.offset += 100;
      await actReload(true);
    }),
    actFails: () => guard(async () => {
      S.act.kind = "signin_failed";
      S.act.offset = 0;
      await actReload();
    })
  };

  // src/preview.ts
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
    const text = !media && it.text_preview ? `<pre>${esc(it.text_preview)}${(it.text_len ?? 0) > 8e3 ? "\n…" : ""}</pre>` : "";
    pv.innerHTML = `<header><div class="t">${esc(it.name)}</div><button class="ghost" data-act="closePv" aria-label="Close">${icon("x")}</button></header>
    <div class="body">
      ${media ? `<div class="media">${media}</div>` : text || `<div class="media">${extBadge(it)}</div>`}
      <div class="actions">
        <a href="${file}" target="_blank" rel="noopener"><button class="primary">Open</button></a><a href="${file}?download=true"><button>Download</button></a><button data-act="cd" data-path="${esc(dirOf(it.path))}">Show in folder</button>${canShare() ? `<button data-act="shareItem" data-id="${it.id}" data-name="${esc(it.name)}">${icon("link")} Share</button>` : ""}${canManage() ? `<button data-act="fsRenameItem" data-id="${it.id}" data-name="${esc(it.name)}">Rename</button><button data-act="fsTrashItem" data-id="${it.id}">Delete</button>` : ""}${canManage() && (it.amount || /receipt|invoice|order/i.test(`${it.doc_type || ""} ${it.title || ""}`)) ? `<button data-act="invFrom" data-id="${it.id}">${icon("box")} Add to inventory</button>` : ""}
        ${it.kind === "pdf" || it.kind === "image" ? `<button data-act="vision" title="Read the text with the AI vision model">${icon("eye")}${it.ocr_source === "vision" ? "Re-read with AI" : "Read with AI vision"}</button>` : ""}
        ${(it.ext || "").toLowerCase() === ".pdf" && !it.conversion && !["done", "skipped", "queued"].includes(it.ocr_state ?? "") ? `<button data-act="searchable" title="Add a text layer so this scan can be searched and copied from anywhere">Make searchable</button>` : ""}
      </div>
      ${it.ocr_state === "queued" ? `<div class="note small">Making this a searchable PDF… (a minute or two)</div>` : ""}
      ${it.ocr_state === "failed" ? `<div class="note small err">Couldn't make it searchable: ${esc(it.ocr_error || "")}</div>` : ""}
      ${it.conversion ? `<div class="note small">Searchable PDF made by OneNAS. The original is kept in <code>${esc(it.conversion.original)}</code>. <button class="sm" data-act="restoreOrig" data-id="${it.conversion.id}">Restore original</button></div>` : ""}
      <div class="details">
        <div class="field span2"><label>Title</label><input data-d="title" value="${esc(it.title || "")}" placeholder="${esc(it.name)}"></div>
        <div class="field"><label>Document type</label><select data-d="doc_type"><option value="">(none)</option>${(S.cfg.doc_types || []).map((t) => `<option ${it.doc_type === t ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></div>
        <div class="field"><label>From</label><input data-d="correspondent" value="${esc(it.correspondent || "")}" placeholder="Company or person"></div>
        <div class="field"><label>Amount</label><input data-d="amount" inputmode="decimal" value="${it.amount != null ? esc(it.amount) : ""}" placeholder="0.00"></div>
        <div class="field"><label>Document date</label><input data-d="doc_date" type="date" value="${esc(it.doc_date || "")}"></div>
        <div class="field span2"><label>Ends / due ${dueChip(it.expires)}</label><input data-d="expires" type="date" value="${esc(it.expires || "")}"></div>
      </div>
      ${it.summary !== void 0 ? `<div class="field"><label>Summary ${it.locked ? "· edited" : ""}</label><textarea id="pvsum" rows="3" placeholder="No summary yet">${esc(it.summary || "")}</textarea></div>` : ""}
      <div class="field"><label>Category</label><select id="pvcat"><option value="">(none)</option>${S.cfg.categories.map((c) => `<option ${it.category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></div>
      <div class="field"><label>Tags</label><div class="tagbox" id="pvtags">${(it.tags || []).map((t) => `<span class="chip">${esc(t)}<button data-act="rmTag" data-v="${esc(t)}" aria-label="Remove tag">${icon("x")}</button></span>`).join("")}<input id="pvtag" placeholder="add tag, Enter" enterkeyhint="done"></div></div>
      ${it.locked ? `<div class="small muted">${icon("lock")} You've edited this file, so the AI won't overwrite its tags or category.</div>` : ""}
      ${it.suggestion ? `<div class="note small">Suggested move to <b>${esc(it.suggestion.to_path)}</b>, waiting in <a href="#/review">Review</a>.</div>` : ""}
      <div class="kv">
        <div>Location</div><div>${esc(it.path)}</div>
        <div>Type</div><div>${esc(KIND_LABEL[it.kind ?? ""] || it.kind || "")} ${esc(ext)}</div>
        <div>Size</div><div>${fmtBytes(it.size)}</div>
        <div>Modified</div><div>${it.mtime ? new Date(it.mtime).toLocaleString() : ""}</div>
        ${cameraRows(it.meta)}${detailRows(it.meta)}
        <div>Status</div><div>${esc(it.status)}${it.ocr_source === "vision" ? " · text read by AI vision" : ""}${it.error ? ` · <span class="err">${esc(it.error)}</span>` : ""}</div>
      </div>
      ${it.copies && it.copies.length ? `<h3>Identical copies (${it.copies.length})</h3>${it.copies.map((c) => `<div class="small"><a href="javascript:void 0" data-act="open" data-id="${c.id}">${esc(c.path)}</a></div>`).join("")}` : ""}
      ${media && it.text_preview ? `<h3>Extracted text</h3><pre>${esc(it.text_preview)}${(it.text_len ?? 0) > 8e3 ? "\n…" : ""}</pre>` : ""}
    </div>`;
    pv.classList.add("open");
    pv.setAttribute("aria-hidden", "false");
    $("#pvcat").onchange = (e) => saveItem({ category: tgt(e).value });
    $$("[data-d]", pv).forEach((el) => el.onchange = () => saveItem({ [el.dataset.d ?? ""]: el.value.trim() }));
    const sum = $("#pvsum");
    if (sum) sum.onchange = (e) => saveItem({ summary: tgt(e).value });
    $("#pvtag").onkeydown = (e) => {
      const v = tgt(e).value.trim();
      if (e.key === "Enter" && v) {
        e.preventDefault();
        saveItem({ tags: [...S.current?.tags || [], v] }, true);
      }
    };
  }
  async function saveItem(patch, reopen = false) {
    await guard(async () => {
      const it = await api("/api/items/" + need(S.current).id, { method: "PATCH", body: patch });
      S.current = it;
      toast("Saved");
      const old = S.byId.get(it.id);
      if (old) Object.assign(old, { tags: it.tags, category: it.category, summary: it.summary, title: it.title, doc_type: it.doc_type, correspondent: it.correspondent, amount: it.amount, doc_date: it.doc_date, expires: it.expires, locked: true });
      const card = $(`#results .it[data-id="${it.id}"]`);
      if (card && old) card.outerHTML = itemHTML(old);
      if (reopen) {
        await openPreview(it.id);
        $("#pvtag")?.focus();
      }
    });
  }
  function closePreview() {
    const pv = $("#pv");
    pv.classList.remove("open");
    pv.setAttribute("aria-hidden", "true");
    setTimeout(() => {
      if (!pv.classList.contains("open")) pv.innerHTML = "";
    }, 250);
  }
  var actions11 = {
    searchable: () => guard(async () => {
      await api(`/api/items/${need(S.current).id}/searchable`, { method: "POST" });
      toast("Queued: it'll be a searchable PDF in a minute or two.");
      openPreview(need(S.current).id);
    }),
    restoreOrig: (el) => guard(async () => {
      if (!confirm("Put the original file back? The searchable copy moves to _to_delete.")) return;
      await api(`/api/conversions/${el.dataset.id}/restore`, { method: "POST" });
      toast("Original restored");
      openPreview(need(S.current).id);
    }),
    open: (el) => guard(() => openPreview(Number(el.dataset.id))),
    rmTag: (el) => saveItem({ tags: (S.current?.tags || []).filter((t) => t !== el.dataset.v) }, true)
  };

  // src/inventory.ts
  async function viewInventory() {
    const d = await api("/api/inventory");
    S.inv = d;
    const byCat = {};
    d.items.forEach((i) => {
      var _a;
      return (byCat[_a = i.category || "Other"] || (byCat[_a] = [])).push(i);
    });
    view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Home inventory</h2><span class="muted small">${d.items.length} item${d.items.length === 1 ? "" : "s"} · ${money(d.total)}</span>
      <span class="right row"><button class="primary sm" data-act="invNew">${icon("plus")} Add</button>${d.items.length ? `<a class="btn sm" href="/api/inventory/export.csv" download>Spreadsheet</a><a class="btn sm" href="/api/inventory/claim.zip" download>${icon("download")} Claim pack</a>` : ""}</span></div>
    <p class="muted small">What you'd claim after a theft, fire or flood, with receipts, photos and serial numbers. The claim pack is a spreadsheet plus every linked file. Open a receipt and choose “Add to inventory” to fill one in from it.${d.missing_receipts ? ` <b>${d.missing_receipts} without a receipt or photo.</b>` : ""}</p>
    <div id="invform"></div>
    ${d.items.length ? Object.entries(byCat).map(([c, items]) => `<h3>${esc(c)} <span class="muted small">${money(items.reduce((a, i) => a + Number(i.price || 0), 0))}</span></h3>
      <div class="list">${items.map((i) => `<div class="it" data-act="invEdit" data-id="${i.id}"><div class="tn">${i.file_rows[0] ? thumbHTML(i.file_rows[0]) : `<span class="tnicon">${icon("box")}</span>`}</div>
        <div class="grow"><div class="name">${esc(i.name)}</div><div class="path">${[i.brand, i.model, i.serial && "S/N " + i.serial, i.room, i.purchased, i.price != null ? money(i.price) : ""].filter(Boolean).map(esc).join(" · ")}</div>
        <div class="chips" style="margin-top:4px">${i.warranty_until ? `<span class="chip">warranty to ${fmtDate(i.warranty_until + "T00:00:00")}</span>` : ""}${i.file_rows.length ? `<span class="chip">${i.file_rows.length} file${i.file_rows.length === 1 ? "" : "s"}</span>` : `<span class="chip due over">no receipt</span>`}</div></div></div>`).join("")}</div>`).join("") : `<div class="empty">Nothing yet. Add your most valuable things first: the car, electronics, appliances, jewelry, tools.</div>`}`;
    if (S.invDraft) {
      invForm(S.invDraft);
      S.invDraft = null;
    }
  }
  function invForm(item) {
    const f = $maybe("#invform");
    if (!f) return;
    const it = item || {};
    const v = (k) => esc(it[k] ?? "");
    f.innerHTML = `<div class="card" style="padding:16px;margin-bottom:14px"><h4 style="margin-top:0">${it.id ? `Edit ${esc(it.name)}` : "Add to the inventory"}</h4>
    <div class="grid2"><div class="field"><label>What it is</label><input id="ivName" value="${v("name")}" maxlength="200"></div>
      <div class="field"><label>Category</label><select id="ivCat">${(S.inv?.categories ?? []).map((c) => `<option ${it.category === c ? "selected" : ""}>${c}</option>`).join("")}</select></div></div>
    <div class="grid2"><div class="field"><label>Brand or store</label><input id="ivBrand" value="${v("brand")}"></div><div class="field"><label>Model</label><input id="ivModel" value="${v("model")}"></div></div>
    <div class="grid2"><div class="field"><label>Serial number</label><input id="ivSerial" value="${v("serial")}"></div><div class="field"><label>Room</label><input id="ivRoom" value="${v("room")}" placeholder="Garage, office…"></div></div>
    <div class="grid2"><div class="field"><label>Bought</label><input id="ivBought" type="date" value="${v("purchased")}"></div><div class="field"><label>Price</label><input id="ivPrice" inputmode="decimal" value="${v("price")}"></div></div>
    <div class="grid2"><div class="field"><label>Warranty until</label><input id="ivWarr" type="date" value="${v("warranty_until")}"></div><div class="field"><label>Notes</label><input id="ivNotes" value="${v("notes")}"></div></div>
    <div class="field"><label>Receipts, photos, manuals</label><div id="ivFiles" class="chips">${(it.file_rows || (it.files || []).map((id) => ({ id, name: `file ${id}` }))).map((x) => `<span class="chip">${esc(x.title || x.name)} <a href="javascript:void 0" data-act="ivUnlink" data-id="${x.id}" aria-label="Remove">✕</a></span>`).join("")}</div>
      <div class="row" style="margin-top:6px"><input id="ivFind" placeholder="Search for a receipt or photo to link"><button class="sm" data-act="ivFindGo">Find</button></div><div id="ivHits" class="list"></div></div>
    <div class="row" style="margin-top:12px">${it.id ? `<button class="sm" data-act="invDelete" data-id="${it.id}">Delete</button>` : ""}<span class="right row"><button class="sm" data-act="invCancel">Cancel</button><button class="primary sm" data-act="invSave" data-id="${it.id || ""}">Save</button></span></div></div>`;
    S.ivFiles = [...it.files || []];
    f.scrollIntoView({ behavior: "smooth", block: "start" });
    $("#ivName").focus();
  }
  var actions12 = {
    invNew: () => invForm(null),
    invEdit: (el) => invForm(S.inv?.items.find((i) => i.id === Number(el.dataset.id))),
    invCancel: () => {
      $("#invform").innerHTML = "";
    },
    ivUnlink: (el) => {
      S.ivFiles = S.ivFiles.filter((i) => i !== Number(el.dataset.id));
      el.closest(".chip")?.remove();
    },
    ivFindGo: () => guard(async () => {
      const q = $("#ivFind").value.trim();
      if (!q) return;
      const r = await api(`/api/search?q=${encodeURIComponent(q)}&limit=8`);
      $("#ivHits").innerHTML = r.results.map((x) => `<a class="it" href="javascript:void 0" data-act="ivLink" data-id="${x.id}" data-name="${esc(x.title || x.name)}"><div class="grow"><div class="name">${esc(x.title || x.name)}</div><div class="path">${esc(x.path)}</div></div><span class="small">Link</span></a>`).join("") || `<div class="muted small">Nothing found.</div>`;
    }),
    ivLink: (el) => {
      const id = Number(el.dataset.id);
      if (!S.ivFiles.includes(id)) {
        S.ivFiles.push(id);
        $("#ivFiles").insertAdjacentHTML("beforeend", `<span class="chip">${esc(el.dataset.name)} <a href="javascript:void 0" data-act="ivUnlink" data-id="${id}">✕</a></span>`);
      }
      el.remove();
    },
    invSave: (el) => guard(async () => {
      const body = {
        name: $("#ivName").value,
        category: $("#ivCat").value,
        brand: $("#ivBrand").value,
        model: $("#ivModel").value,
        serial: $("#ivSerial").value,
        room: $("#ivRoom").value,
        purchased: $("#ivBought").value || null,
        price: $("#ivPrice").value,
        warranty_until: $("#ivWarr").value || null,
        notes: $("#ivNotes").value,
        files: S.ivFiles
      };
      if (el.dataset.id) await api(`/api/inventory/${el.dataset.id}`, { method: "PUT", body });
      else await api("/api/inventory", { method: "POST", body });
      toast("Saved");
      viewInventory();
    }),
    invDelete: (el) => guard(async () => {
      if (!confirm("Remove this from the inventory? Its files stay where they are.")) return;
      await api(`/api/inventory/${el.dataset.id}`, { method: "DELETE" });
      viewInventory();
    }),
    invFrom: (el) => guard(async () => {
      const pre = await api(`/api/inventory/from/${el.dataset.id}`);
      closePreview();
      S.invDraft = pre;
      go("inventory");
    })
  };

  // src/similar.ts
  async function viewSimilar() {
    const d = await api("/api/similar?limit=60");
    S.sim = d.groups;
    view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Similar photos</h2><span class="muted small">${d.total} group${d.total === 1 ? "" : "s"}${d.still_checking ? ` · still looking at ${d.still_checking.toLocaleString()} photos` : ""}</span></div>
    <p class="muted small">Bursts and near-copies (not just identical files). The sharpest is marked; keeping it moves the others to the Trash, where you can put them back. Nothing happens unless you choose.${S.cfg.immich ? " Immich drops moved photos on its next scan." : ""}</p>
    ${d.groups.length ? d.groups.map((g, gi) => `<div class="card simg" style="padding:12px;margin-bottom:12px"><div class="row"><b class="small">${g.photos.length} photos</b><span class="muted small">· frees ${fmtBytes(g.bytes_saved)}</span>
        <span class="right row"><button class="sm" data-act="simSkip" data-g="${gi}">Leave them</button><button class="primary sm" data-act="simKeep" data-g="${gi}">Keep the marked one</button></span></div>
      <div class="simrow">${g.photos.map((p) => `<label class="simph ${p.id === g.best ? "best" : ""}"><input type="radio" name="sim${gi}" value="${p.id}" ${p.id === g.best ? "checked" : ""} data-act="simPick" data-g="${gi}">
        <img src="/api/thumb/${p.id}?size=large" alt="" loading="lazy"><span class="small">${p.id === g.best ? "★ Best · " : ""}${p.px ? Math.round(p.px / 1e5) / 10 + " MP · " : ""}${fmtBytes(p.size)}</span>
        <a class="small" href="javascript:void 0" data-act="open" data-id="${p.id}">${esc(p.name)}</a></label>`).join("")}</div></div>`).join("") : `<div class="empty">${d.still_checking ? "Still looking at your photos. Check back in a while." : "No similar photos found."}</div>`}`;
  }
  var actions13 = {
    simPick: (el) => {
      const g = need(S.sim?.[Number(el.dataset.g)]);
      g.best = Number(el.value);
      el.closest(".simrow")?.querySelectorAll(".simph").forEach((x) => x.classList.toggle("best", !!x.querySelector("input")?.checked));
    },
    simKeep: (el) => guard(async () => {
      const g = need(S.sim?.[Number(el.dataset.g)]), rm = g.photos.map((p) => p.id).filter((i) => i !== g.best);
      const r = await api("/api/similar/keep", { method: "POST", body: { keep: g.best, remove: rm } });
      toast(`Kept one; ${r.trashed} in the Trash`);
      el.closest(".simg")?.remove();
    }),
    simSkip: (el) => {
      el.closest(".simg")?.remove();
    }
  };

  // src/review.ts
  var RV_BY = { to: "Where they'd go", from: "Where they are now", category: "Category" };
  var rvKeyLabel = (k) => k === "" ? S.rv.by === "category" ? "(no category)" : "(top folder)" : k;
  var rvTabs = (tab, n) => `<div class="tabs rvtabs"><a href="javascript:void 0" data-act="rvTab" data-v="queue" class="${tab === "queue" ? "on" : ""}">Waiting${n != null ? ` <span class="badge">${n.toLocaleString()}</span>` : ""}</a><a href="javascript:void 0" data-act="rvTab" data-v="history" class="${tab === "history" ? "on" : ""}">History</a></div>`;
  var RV_STATUS = { approved: "Approved", rejected: "Rejected", failed: "Failed" };
  async function viewReviewHistory() {
    var _a;
    const h = (_a = S).rvh ?? (_a.rvh = { status: "", q: "", rows: [], offset: 0 });
    const sel = !h.offset || !h.sel ? h.sel = /* @__PURE__ */ new Set() : h.sel;
    const d = await api(`/api/suggestions/history?status=${h.status}&q=${encodeURIComponent(h.q || "")}&limit=100&offset=${h.offset}`);
    h.rows = h.offset ? h.rows.concat(d.rows) : d.rows;
    h.total = d.total;
    const c = d.counts, all = Object.values(c).reduce((t, n) => t + n, 0);
    const undoable = h.rows.filter((r) => r.can_undo), filtered = h.status || h.q;
    view().innerHTML = `<h2>Review</h2>${rvTabs("history", S.pending)}
    <div class="toolbar"><label class="small">Show <select data-act="rvhStatus">${[["", `All (${all.toLocaleString()})`], ["approved", `Approved (${(c.approved || 0).toLocaleString()})`], ["rejected", `Rejected (${(c.rejected || 0).toLocaleString()})`], ["failed", `Failed (${(c.failed || 0).toLocaleString()})`]].map(([v, l]) => `<option value="${v}" ${v === h.status ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <input type="search" class="rvhq" data-act="rvhQ" placeholder="Filter by folder or name" value="${esc(h.q || "")}" aria-label="Filter History by folder or name">
      <span class="muted small">Undo an approval to move the file back; undo a rejection to see the suggestion again.</span></div>
    ${undoable.length ? `<div class="rvbulk"><label class="small"><input type="checkbox" data-act="rvhAll" ${sel.size && undoable.every((r) => sel.has(r.id)) ? "checked" : ""}> Select all shown</label>
      <button class="sm" data-act="rvhUndoSel" ${sel.size ? "" : "disabled"}>Undo selected${sel.size ? ` (${sel.size.toLocaleString()})` : ""}</button>
      <button class="sm" data-act="rvhUndoAll">Undo all ${d.total.toLocaleString()}${filtered ? " matching" : ""}</button></div>` : ""}
    <div class="list">${h.rows.length ? h.rows.map((s) => `
      <div class="it" data-hid="${s.id}">
        ${s.can_undo ? `<input type="checkbox" class="rvck" data-act="rvhPick" data-id="${s.id}" aria-label="Select" ${sel.has(s.id) ? "checked" : ""}>` : `<span class="rvck"></span>`}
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
    const b = $maybe('[data-act="rvhUndoSel"]');
    if (!b) return;
    const n = S.rvh?.sel?.size ?? 0;
    b.disabled = !n;
    b.textContent = `Undo selected${n ? ` (${n.toLocaleString()})` : ""}`;
  }
  function rvhBulk(body, n, rows) {
    return guard(async () => {
      if (!n) return;
      const moves = rows ? rows.filter((r2) => r2.status === "approved" && !r2.undone_at).length : S.rvh?.status === "approved" || !S.rvh?.status ? -1 : 0;
      const what = `${n.toLocaleString()} decision${n === 1 ? "" : "s"}`;
      const msg = moves > 0 ? `Undo ${what}? ${moves.toLocaleString()} file${moves === 1 ? "" : "s"} will move back where ${moves === 1 ? "it was" : "they were"}, and everything goes back in Review.` : moves < 0 ? `Undo ${what}? Approved files move back where they were, and everything goes back in Review.` : `Put ${what} back in Review?`;
      if (!confirm(msg)) return;
      toast("Undoing…");
      const r = await api("/api/suggestions/undo", { method: "POST", body: JSON.stringify(body) });
      toast(`${r.done.toLocaleString()} back in Review${r.moved_back ? `, ${r.moved_back.toLocaleString()} moved back` : ""}${r.skipped ? `. ${r.skipped.toLocaleString()} skipped (${r.why[0]?.reason ?? ""})` : ""}.`);
      S.pending = (S.pending || 0) + r.done;
      renderNav("review");
      if (S.rvh) {
        S.rvh.offset = 0;
        S.rvh.sel = /* @__PURE__ */ new Set();
      }
      viewReviewHistory();
    });
  }
  var RV_SURE = [["0-1", "Any confidence"], ["0.7-1", "70%+ sure"], ["0.8-1", "80%+ sure"], ["0.9-1", "90%+ sure"], ["0-0.7", "Under 70% sure"], ["0-0.5", "Under 50% sure"]];
  var RV_KIND = [["", "All types"], ["document", "Documents"], ["image", "Photos"], ["video", "Videos"], ["other", "Other"]];
  var rvFilt = () => ({ min_conf: S.rv.min, max_conf: S.rv.max, kind: S.rv.kind, src: S.rv.src, q: S.rv.q });
  var rvQS = (by = true) => Object.entries({ ...by ? { by: S.rv.by } : {}, ...rvFilt() }).map(([k, v]) => `${k}=${encodeURIComponent(v ?? "")}`).join("&");
  var rvFiltered = () => S.rv.min > 0 || S.rv.max < 1 || S.rv.kind || S.rv.src || S.rv.q;
  var rvViewMatch = (v) => (v.by || "to") === S.rv.by && (v.min || 0) === S.rv.min && (v.max ?? 1) === S.rv.max && (v.kind || "") === S.rv.kind && (v.src || "") === S.rv.src && (v.q || "") === S.rv.q;
  function rvWhy(s) {
    const rule = /^Rule: /.test(s.reason || "");
    const facts = [s.correspondent, s.doc_type].filter(Boolean).map(esc).join(" · ");
    return `<div class="rvwhy"><span class="rvsrc ${rule ? "rule" : ""}">${rule ? "Rule" : "AI"}</span>
    <span>${rule ? `Matched rule <a href="#/rules">${esc((s.reason ?? "").slice(6))}</a>` : esc(s.reason || "No reason given")}${!rule && facts ? ` <span class="muted">(${facts})</span>` : ""}</span>
    <span class="rvconf ${s.confidence < 0.7 ? "low" : ""}">${(s.confidence * 100).toFixed(0)}% sure</span></div>`;
  }
  async function rvRulePrompt(id, folder, row, done) {
    if (!row) return;
    let p;
    try {
      p = await api(`/api/suggestions/${id}/rule?folder=${encodeURIComponent(folder)}`);
    } catch (e) {
      if (done) row.remove();
      else toast(errText(e));
      return;
    }
    row.classList.add("rvlearn");
    if (done) row.dataset.done = "1";
    row.innerHTML = `<div class="grow">${done ? "<b>Moved.</b> " : ""}Always file <b>${esc(p.describe)}</b> in <b>${esc(p.folder)}</b>?
      <div class="small muted">${p.waiting ? `${p.waiting.toLocaleString()} more waiting in Review would go there too. ` : ""}You can change or delete it in Rules.</div></div>
    <div class="row"><button class="sm primary" data-act="rvMakeRule" data-id="${id}" data-folder="${esc(p.folder)}">Make a rule</button><button class="sm" data-act="rvLearnNo">${done ? "No thanks" : "Cancel"}</button></div>`;
  }
  async function viewReview() {
    if (S.rv.tab === "history") return viewReviewHistory();
    const q = rvQS();
    const [g, rows, views] = await Promise.all([
      api(`/api/suggestions/groups?${q}`),
      api(S.rv.key !== null ? `/api/suggestions?${q}&key=${encodeURIComponent(S.rv.key)}&limit=500` : `/api/suggestions?${rvQS(false)}&limit=200`),
      S.rvViews ? Promise.resolve(S.rvViews) : api("/api/review/views")
    ]);
    S.rvViews = views;
    S.pending = g.total;
    renderNav("review");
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
    ${g.groups.length ? `<div class="card rvgroups"><table>${g.groups.map((x) => `<tr class="${x.key === S.rv.key ? "on" : ""}">
        <td><a href="javascript:void 0" data-act="rvShow" data-k="${esc(x.key ?? "")}"><b>${esc(rvKeyLabel(x.key))}</b></a><div class="muted small">${esc((x.examples || []).join(", "))}</div></td>
        <td class="small">${x.n.toLocaleString()} file${x.n === 1 ? "" : "s"}<div class="muted">${Math.round(x.avg_conf * 100)}% sure</div></td>
        <td class="rvact"><div class="row" style="justify-content:flex-end"><button class="sm primary" data-act="rvGroup" data-v="approve" data-k="${esc(x.key)}" data-n="${x.n}">Approve ${x.n.toLocaleString()}</button><button class="sm" data-act="rvGroup" data-v="reject" data-k="${esc(x.key)}" data-n="${x.n}">Reject</button></div></td></tr>`).join("")}</table>
      ${g.groups.length >= 200 ? '<div class="muted small">Showing the 200 biggest groups.</div>' : ""}</div>` : ""}
    <div class="toolbar"><b>${S.rv.key !== null ? `${esc(rvKeyLabel(S.rv.key))} <a class="small" href="javascript:void 0" data-act="rvShow" data-k="__all__">show all</a>` : `Most confident first${g.total > rows.length ? ` (top ${rows.length})` : ""}`}</b>
      <button class="sm" data-act="rvAll">Select all</button><button class="sm primary" data-act="rvBulk" data-v="approve">Approve selected</button><button class="sm" data-act="rvBulk" data-v="reject">Reject selected</button></div>
    <div class="list">${rows.length ? rows.map((s) => `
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
  async function viewDupes() {
    const d = await api("/api/duplicates?limit=100");
    view().innerHTML = `<h2>Duplicates</h2>
    <div class="card"><b>${d.total_groups.toLocaleString()}</b> sets of identical files · <b>${fmtBytes(d.total_wasted)}</b> reclaimable.
      <div class="small muted" style="margin-top:4px">Extra copies move to a <code>_to_delete</code> folder in your share. Nothing is deleted. Empty that folder yourself when you're sure, or undo from History.</div></div>
    ${d.groups.length ? `<div class="toolbar"><button class="sm" data-act="dupAuto">Keep oldest copy in every set below</button></div>` : ""}
    <div id="dgroups">${d.groups.map((g) => `
      <div class="card dgroup" data-hash="${esc(g.hash)}">
        <div class="row"><b>${g.copies} copies</b><span class="muted">${fmtBytes(g.size)} each</span><button class="sm right" data-act="dupResolve" data-hash="${esc(g.hash)}">Move extras to _to_delete</button></div>
        ${g.files.map((f, i) => `<label class="row" style="margin-top:6px"><input type="radio" name="k-${esc(g.hash)}" value="${f.id}" ${i === 0 ? "checked" : ""}>
          <span class="grow path" style="color:var(--ink)">${esc(f.path)}</span><span class="small muted">${fmtDate(f.mtime)}</span>
          <a href="javascript:void 0" class="small" data-act="open" data-id="${f.id}">view</a></label>`).join("")}
        <div class="small muted" style="margin-top:6px">The selected copy is kept.</div>
      </div>`).join("") || `<div class="empty">No duplicates found (files are hashed as they're processed).</div>`}</div>`;
    S.dupes = Object.fromEntries(d.groups.map((g) => [g.hash, g]));
  }
  async function resolveGroup(hash) {
    const g = need(S.dupes[hash], "That set of copies");
    const keep = Number($(`input[name="k-${CSS.escape(hash)}"]:checked`).value);
    const res = await api("/api/duplicates/resolve", { method: "POST", body: { keep_id: keep, remove_ids: g.files.map((f) => f.id).filter((id) => id !== keep) } });
    $(`.dgroup[data-hash="${CSS.escape(hash)}"]`)?.remove();
    return res;
  }
  async function viewRules() {
    const rows = await api("/api/rules");
    const desc = (r) => {
      const what = r.match_type === "ext" ? `extension is ${esc(r.pattern)}` : `${{ any: "name, path or text", name: "name", path: "path", text: "text" }[r.field] ?? r.field} ${r.match_type === "regex" ? "matches" : "contains"} <b>${esc(r.pattern)}</b>`;
      const then = [r.set_category && `category <b>${esc(r.set_category)}</b>`, r.add_tags.length && `tags ${r.add_tags.map((t) => "#" + esc(t)).join(" ")}`, r.target_folder && `file into <b>${esc(r.target_folder)}</b>`].filter(Boolean).join(", ");
      return `If ${what} → ${then || "nothing"}`;
    };
    view().innerHTML = `<h2>Filing rules</h2>
    <div class="toolbar"><button class="primary" data-act="ruleEdit">New rule</button><span class="muted small">Rules run before the AI and win over it. Moves still wait in Review.</span></div>
    ${rows.map((r) => `<div class="card"><div class="row wrap">
      <button class="toggle ${r.enabled ? "on" : ""}" data-act="ruleToggle" data-id="${r.id}" aria-label="Enabled"></button>
      <b class="grow">${esc(r.name)}</b>
      <button class="sm" data-act="ruleApply" data-id="${r.id}">Apply to existing files</button><button class="sm" data-act="ruleEdit" data-id="${r.id}">Edit</button><button class="sm danger" data-act="ruleDel" data-id="${r.id}">Delete</button></div>
      <div class="small" style="margin-top:6px">${desc(r)}</div></div>`).join("") || `<div class="empty">No rules yet. Example: if the text contains "electric company", file into Bills/Utilities and tag #utility.</div>`}`;
    S.rules = Object.fromEntries(rows.map((r) => [r.id, r]));
  }
  function ruleForm(r = {}) {
    ensureFolderList();
    const bg = document.createElement("div");
    bg.className = "modal-bg";
    bg.innerHTML = `<form class="modal" id="rform"><h2>${r.id ? "Edit rule" : "New rule"}</h2>
    <div class="field"><label>Name</label><input name="name" value="${esc(r.name || "")}" placeholder="Electric bills" required></div>
    <div class="grid2"><div class="field"><label>Look in</label><select name="field">${[["any", "Name, path or text"], ["name", "File name"], ["path", "Folder path"], ["text", "Document text"]].map(([v, l]) => `<option value="${v}" ${r.field === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label>Match</label><select name="match_type">${[["contains", "Contains"], ["regex", "Regex"], ["ext", "File extension(s)"]].map(([v, l]) => `<option value="${v}" ${r.match_type === v ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>
    <div class="field"><label>Pattern</label><input name="pattern" value="${esc(r.pattern || "")}" placeholder="power company   ·   or   pdf, docx" required></div>
    <div class="grid2"><div class="field"><label>Set category</label><select name="set_category"><option value="">(leave as is)</option>${S.cfg.categories.map((c) => `<option ${r.set_category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></div>
      <div class="field"><label>Add tags (comma separated)</label><input name="add_tags" value="${esc((r.add_tags || []).join(", "))}" placeholder="utility, bills"></div></div>
    <div class="field"><label>File into folder (optional, goes to Review)</label><input name="target_folder" list="folderlist" value="${esc(r.target_folder || "")}" placeholder="Bills/Utilities"></div>
    <div class="field"><label>Priority (lower runs first)</label><input name="priority" type="number" value="${r.priority || 100}"></div>
    <div class="note small" id="rtest">Type a pattern to see how many files match.</div>
    <div class="actions" style="justify-content:flex-end"><button type="button" data-m="cancel">Cancel</button><button class="primary">Save rule</button></div></form>`;
    document.body.appendChild(bg);
    const form = $("#rform");
    const body = () => {
      const o = Object.fromEntries(new FormData(form));
      o.add_tags = String(o.add_tags || "").split(",").map((s) => s.trim()).filter(Boolean);
      o.enabled = r.enabled ?? true;
      return o;
    };
    const test = debounce(async () => {
      if (!form.elements.namedItem("pattern")?.value.trim()) return;
      try {
        const t = await api("/api/rules/test", { method: "POST", body: body() });
        $("#rtest").innerHTML = `Matches <b>${t.matched.toLocaleString()}</b> files${t.sample.length ? `<div class="sample">${t.sample.map((s) => esc(s.path)).join("<br>")}</div>` : ""}`;
      } catch (e) {
        $("#rtest").innerHTML = `<span class="err">${esc(errText(e))}</span>`;
      }
    }, 400);
    form.oninput = test;
    test();
    bg.onclick = (e) => {
      if (e.target === bg || tgtEl(e).dataset.m === "cancel") bg.remove();
    };
    form.onsubmit = async (e) => {
      e.preventDefault();
      await guard(async () => {
        await api(r.id ? `/api/rules/${r.id}` : "/api/rules", { method: r.id ? "PUT" : "POST", body: body() });
        bg.remove();
        toast("Rule saved. It applies to newly tagged files; use Apply to run it on existing ones.");
        viewRules();
      });
    };
  }
  var actions14 = {
    addExclude: (el) => {
      const t = $("#excl"), v = el.dataset.v ?? "";
      const cur = t.value.split(",").map((x) => x.trim()).filter(Boolean);
      if (!cur.includes(v)) cur.push(v);
      t.value = cur.join(", ");
      el.remove();
    },
    rvAll: () => $$(".rvck").forEach((c) => {
      c.checked = true;
    }),
    rvTab: (el) => {
      S.rv.tab = el.dataset.v === "history" ? "history" : "queue";
      if (S.rvh) S.rvh.offset = 0;
      viewReview();
    },
    rvhMore: () => {
      if (S.rvh) S.rvh.offset += 100;
      viewReviewHistory();
    },
    rvhUndoSel: () => {
      const h = S.rvh, sel = h?.sel;
      if (!h || !sel) return;
      return rvhBulk({ ids: [...sel] }, sel.size, h.rows.filter((r) => sel.has(r.id)));
    },
    rvhUndoAll: () => S.rvh && rvhBulk({ filter: { status: S.rvh.status, q: S.rvh.q || "" } }, S.rvh.total, null),
    rvUndo: (el) => guard(async () => {
      const moved = el.dataset.moved === "1";
      if (moved && !confirm("Move this file back where it was and put the suggestion back in Review?")) return;
      const r = await api(`/api/suggestions/${el.dataset.id}/undo`, { method: "POST" });
      toast(r.result === "moved back and back in Review" ? "Moved back. It's waiting in Review again." : "It's waiting in Review again.");
      S.pending = (S.pending || 0) + 1;
      renderNav("review");
      if (S.rvh) S.rvh.offset = 0;
      viewReviewHistory();
    }),
    rvShow: (el) => {
      const k = el.dataset.k ?? "";
      S.rv.key = k === "__all__" || S.rv.key === k ? null : k;
      viewReview();
    },
    rvGroup: async (el) => {
      const v = el.dataset.v, n = Number(el.dataset.n), k = el.dataset.k ?? "";
      const what = `${n.toLocaleString()} file${n === 1 ? "" : "s"} in "${rvKeyLabel(k)}"${rvFiltered() ? " (matching your filters)" : ""}`;
      if (!confirm(v === "approve" ? `Move ${what} to their suggested locations? You can undo each move in History.` : `Reject the suggestions for ${what}?`)) return;
      await guard(async () => {
        const r = await api("/api/suggestions/bulk", { method: "POST", body: { action: v, group: { by: S.rv.by, key: k, ...rvFilt() } } });
        toast(`${v === "approve" ? "Moved" : "Rejected"} ${r.done.length.toLocaleString()}${r.failed.length ? `, ${r.failed.length} couldn't be` : ""}`, 5e3);
        if (r.failed.length) alert(`${r.failed.length} failed:
` + r.failed.slice(0, 20).map((f) => f.error).join("\n"));
        if (S.rv.key === k) S.rv.key = null;
        viewReview();
      });
    },
    rvEverything: async () => {
      const n = $$(".rvgroups [data-act=rvGroup][data-v=approve]").reduce((t, b) => t + Number(b.dataset.n), 0);
      if (!confirm(`Move all ${n.toLocaleString()} files shown${rvFiltered() ? " (matching your filters)" : ""} to their suggested locations? You can undo each move in History.`)) return;
      await guard(async () => {
        const r = await api("/api/suggestions/bulk", { method: "POST", body: { action: "approve", group: { all: true, ...rvFilt() } } });
        toast(`Moved ${r.done.length.toLocaleString()}${r.failed.length ? `, ${r.failed.length} couldn't be` : ""}`, 5e3);
        S.rv.key = null;
        viewReview();
      });
    },
    rvOne: async (el) => {
      const id = el.dataset.id ?? "", v = el.dataset.v;
      await guard(async () => {
        const to = $(`.rvto[data-id="${id}"]`), dir = (p) => p.replace(/\/?[^/]*$/, "");
        if (v === "approve") await api(`/api/suggestions/${id}/approve`, { method: "POST", body: { to_path: to.value } });
        else await api(`/api/suggestions/${id}/reject`, { method: "POST" });
        S.pending = Math.max(0, (S.pending || 0) - 1);
        renderNav("review");
        toast(v === "approve" ? "Moved" : "Rejected");
        const row = $maybe(`[data-sid="${id}"]`);
        if (v === "approve" && dir(to.value) !== dir(to.dataset.orig ?? "")) await rvRulePrompt(id, dir(to.value), row, true);
        else row?.remove();
      });
    },
    rvRule: (el) => {
      const id = el.dataset.id ?? "";
      return guard(() => rvRulePrompt(id, $(`.rvto[data-id="${id}"]`).value.replace(/\/?[^/]*$/, ""), $maybe(`[data-sid="${id}"]`), false));
    },
    rvMakeRule: (el) => guard(async () => {
      const r = await api(`/api/suggestions/${el.dataset.id}/rule`, { method: "POST", body: { folder: el.dataset.folder } });
      toast(`Rule made: ${r.name}.${r.retargeted ? ` ${r.retargeted.toLocaleString()} waiting now go there too.` : ""}`, 5e3);
      viewReview();
    }),
    rvLearnNo: (el) => {
      const row = el.closest(".it");
      if (row?.dataset.done) row.remove();
      else viewReview();
    },
    rvView: (el) => {
      const i = Number(el.dataset.i), v = (i < 0 ? void 0 : S.rvViews?.[i]) ?? { name: "" };
      S.rv = { ...S.rv, by: v.by || "to", min: v.min || 0, max: v.max ?? 1, kind: v.kind || "", src: v.src || "", q: v.q || "", key: null };
      viewReview();
    },
    rvViewSave: () => guard(async () => {
      const name = (prompt("Name this view", [RV_KIND.find((k) => k[0] === S.rv.kind && k[0])?.[1], S.rv.src && `in ${S.rv.src}`, S.rv.max < 1 && `under ${Math.round(S.rv.max * 100)}%`, S.rv.min > 0 && `${Math.round(S.rv.min * 100)}%+`, S.rv.q && `"${S.rv.q}"`].filter(Boolean).join(" ") || "My view") || "").trim();
      if (!name) return;
      S.rvViews = await api("/api/review/views", { method: "PUT", body: [...S.rvViews ?? [], { name, by: S.rv.by, min: S.rv.min, max: S.rv.max, kind: S.rv.kind, src: S.rv.src, q: S.rv.q }] });
      viewReview();
    }),
    rvViewDel: (el) => guard(async () => {
      const views = S.rvViews ?? [], v = views[Number(el.dataset.i)];
      if (!v || !confirm(`Delete the view "${v.name}"? Nothing waiting changes.`)) return;
      S.rvViews = await api("/api/review/views", { method: "PUT", body: views.filter((x) => x !== v) });
      viewReview();
    }),
    rvBulk: async (el) => {
      const ids = $$(".rvck:checked").map((c) => Number(c.value));
      if (!ids.length) return;
      if (el.dataset.v === "approve" && !confirm(`Move ${ids.length} file(s) to their suggested locations?`)) return;
      await guard(async () => {
        const r = await api("/api/suggestions/bulk", { method: "POST", body: { action: el.dataset.v, ids } });
        if (r.failed.length) alert(`${r.failed.length} failed:
` + r.failed.map((f) => f.error).join("\n"));
        viewReview();
      });
    },
    dupResolve: (el) => guard(async () => {
      const r = await resolveGroup(el.dataset.hash ?? "");
      toast(`Moved ${r.moved.length} file(s) to _to_delete`);
    }),
    dupAuto: async () => {
      const hashes = $$(".dgroup").map((g) => g.dataset.hash ?? "");
      if (!hashes.length) return;
      if (!confirm(`Keep the oldest copy in ${hashes.length} sets and move the rest to _to_delete?`)) return;
      let n = 0;
      for (const h of hashes) {
        const radios = $$(`input[name="k-${CSS.escape(h)}"]`);
        if (radios[0]) radios[0].checked = true;
        const r = await resolveGroup(h).catch(() => null);
        if (r) n += r.moved.length;
      }
      toast(`Moved ${n} extra copies to _to_delete`);
    },
    ruleEdit: (el) => ruleForm(el.dataset.id ? S.rules[el.dataset.id] : {}),
    ruleToggle: (el) => guard(async () => {
      const r = need(S.rules[el.dataset.id ?? ""], "The rule");
      await api(`/api/rules/${r.id}`, { method: "PUT", body: { ...r, enabled: !r.enabled } });
      viewRules();
    }),
    ruleDel: (el) => guard(async () => {
      if (!confirm("Delete this rule?")) return;
      await api(`/api/rules/${el.dataset.id}`, { method: "DELETE" });
      viewRules();
    })
  };

  // src/home.ts
  async function viewHome() {
    const [side, g, due, recent, props, health] = await Promise.all([
      api("/api/sidebar").catch(() => null),
      api("/api/suggestions/groups?by=to").catch(() => ({ total: 0, groups: [] })),
      api("/api/deadlines?days=60&past=0").catch(() => []),
      api("/api/search?sort=newest&limit=12").catch(() => ({ results: [] })),
      api("/api/properties").catch(() => []),
      api("/api/drives").catch(() => null)
    ]);
    S.pending = g.total;
    renderNav("home");
    const h = (/* @__PURE__ */ new Date()).getHours(), hi = h < 5 ? "Good evening" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
    const pct2 = side && side.disk ? side.disk.used / side.disk.total * 100 : 0;
    const drives = health && health.drives || [], badDrives = drives.filter((d) => d.status !== "ok");
    const b = side && side.backup;
    const card = (title, href, body, cls = "") => `<section class="hcard ${cls}"><a class="hhead" href="${href}"><h3>${title}</h3>${icon("arrow")}</a>${body}</section>`;
    view().innerHTML = `<div class="home"><div class="hhello"><h2>${hi}</h2><span class="muted">${(/* @__PURE__ */ new Date()).toLocaleDateString(void 0, { weekday: "long", month: "long", day: "numeric" })}</span></div>
    <div class="hgrid">
    ${card("Review", "#/review", g.total ? `<div class="hbig">${g.total.toLocaleString()}<span>filing suggestion${g.total === 1 ? "" : "s"} waiting</span></div>
        <div class="hlist">${g.groups.slice(0, 3).map((x) => `<a href="#/review" data-act="homeGroup" data-k="${esc(x.key)}"><span class="grow">${esc(rvKeyLabel(x.key))}</span><span class="muted small">${x.n.toLocaleString()} · ${Math.round(x.avg_conf * 100)}% sure</span></a>`).join("")}</div>` : `<div class="hempty">${icon("review")}<span>All caught up. New files get a suggestion as the AI reads them.</span></div>`)}
    ${card("Coming up", "#/deadlines", due.length ? `<div class="hlist">${due.slice(0, 4).map((r) => `<a href="javascript:void 0" data-act="open" data-id="${r.id}"><span class="hdate"><b>${(/* @__PURE__ */ new Date(r.expires + "T00:00:00")).getDate()}</b>${(/* @__PURE__ */ new Date(r.expires + "T00:00:00")).toLocaleDateString(void 0, { month: "short" })}</span><span class="grow">${esc(r.title || r.name)}</span>${dueChip(r.expires)}</a>`).join("")}</div>` : `<div class="hempty">${icon("cal")}<span>Nothing in the next 60 days.</span></div>`)}
    ${card("Storage &amp; backups", "#/status", `<div class="hstore">
        ${side && side.disk ? `<div><div class="row small"><b class="grow" style="font-weight:500">Storage</b><span class="muted">${fmtBytes(side.disk.used)} of ${fmtBytes(side.disk.total)}</span></div><span class="sfbar ${pct2 > 90 ? "full" : ""}"><i style="width:${pct2.toFixed(1)}%"></i></span></div>` : ""}
        ${b ? `<div class="hrow">${icon(b.state === "off" || b.state === "failed" ? "cloudoff" : "cloud")}<span class="grow">${esc(b.label)}</span>${b.verified ? `<span class="chip ${b.verified.ok ? "" : "due over"}">${b.verified.ok ? "restore checked" : "restore check failed"}</span>` : ""}</div>` : ""}
        ${drives.length ? `<div class="hrow">${icon("drive")}<span class="grow">${badDrives.length ? `<b class="warnt">${badDrives.length} drive${badDrives.length === 1 ? "" : "s"} need${badDrives.length === 1 ? "s" : ""} attention</b>` : `${drives.length} drive${drives.length === 1 ? "" : "s"} healthy`}</span></div>` : health && health.note ? `<div class="hrow muted small">${icon("drive")}<span class="grow">${esc(health.note)}</span></div>` : ""}
      </div>`, badDrives.length ? "warn" : "")}
    ${props.length ? card("Properties", "#/properties", `<div class="hlist">${props.slice(0, 4).map((p) => `<a href="#/properties/${p.id}"><span class="grow">${esc(p.name)}</span><span class="muted small">${(p.n ?? 0).toLocaleString()} docs${p.year_total ? ` · ${money(p.year_total)} in ${p.year}` : ""}</span></a>`).join("")}</div>`) : ""}
    </div>
    <section class="hrecent"><a class="hhead" href="#/search?sort=newest"><h3>Recently added</h3>${icon("arrow")}</a>
      ${(recent.results || []).length ? `<div class="hthumbs">${recent.results.map((it) => `<a href="javascript:void 0" data-act="open" data-id="${it.id}" title="${esc(it.name)}"><span class="tn">${thumbHTML(it)}</span><span class="small">${esc(it.title || it.name)}</span></a>`).join("")}</div>` : `<div class="hempty">${icon("folder")}<span>Nothing indexed yet. OneNAS looks for new files every few minutes.</span></div>`}</section>
    <p class="muted small" style="margin-top:18px">Tip: press <kbd>${/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl"} K</kbd> to jump anywhere or run an action.</p></div>`;
    (recent.results || []).forEach((r) => S.byId.set(r.id, r));
    due.forEach((r) => S.byId.set(r.id, r));
  }
  var actions15 = {
    homeGroup: (el) => {
      S.rv = { ...S.rv, by: "to", key: el.dataset.k ?? null, tab: "queue" };
    }
  };

  // src/scan.ts
  var scanState = () => {
    var _a;
    return (_a = S).scan ?? (_a.scan = { pages: [], cur: -1, color: false });
  };
  async function viewScan() {
    scanState();
    view().innerHTML = `<div class="scanwrap"><div class="toolbar"><h2 style="margin:0">Scan</h2><span class="muted small">Pages go into <code>${esc(S.cfg.inbox || "Scans")}</code> as one PDF, made searchable and filed like anything else there.</span></div>
    <div id="scanbody"></div>
    <input type="file" id="scanCam" accept="image/*" capture="environment" hidden><input type="file" id="scanPick" accept="image/*" multiple hidden></div>`;
    scanRender();
  }
  function scanRender() {
    const sc = scanState(), b = $("#scanbody");
    if (!b) return;
    const p = sc.pages[sc.cur];
    if (!sc.pages.length) {
      b.innerHTML = `<div class="scanempty"><div class="scanico">${icon("camera")}</div><p>Lay the page on a darker surface, fill the screen with it, and take the photo straight on. OneNAS finds the edges and flattens it.</p>
      <div class="row wrap" style="justify-content:center"><button class="primary" data-act="scanCam">${icon("camera")} Take a photo</button><button data-act="scanPick">Choose photos</button></div></div>`;
      return;
    }
    const pts = p.corners.map(([x, y]) => [x * p.w, y * p.h]);
    b.innerHTML = `<div class="scanstage" style="aspect-ratio:${p.w}/${p.h}"><img src="/api/capture/page/${p.id}" alt="Page ${sc.cur + 1}" draggable="false">
      <svg viewBox="0 0 ${p.w} ${p.h}" id="scansvg"><polygon points="${pts.map((q) => q.join(",")).join(" ")}"/>
        ${pts.map((q, i) => `<circle cx="${q[0]}" cy="${q[1]}" r="${Math.max(p.w, p.h) / 34}" data-i="${i}" tabindex="0" role="slider" aria-label="Corner ${i + 1}"/>`).join("")}</svg></div>
    <div class="small muted scanhint">${p.found ? "Drag the corners if they're not on the page's edges." : "Couldn't find the page's edges: drag the corners onto them."}</div>
    <div class="row wrap scanbtns"><button class="sm" data-act="scanRot">↻ Turn</button><button class="sm" data-act="scanDel">Remove page</button>
      <span class="right row"><button class="sm" data-act="scanCam">${icon("camera")} Add a page</button></span></div>
    <div class="scanstrip">${sc.pages.map((q, i) => `<button class="${i === sc.cur ? "on" : ""}" data-act="scanGo" data-i="${i}"><img src="/api/capture/page/${q.id}" alt="" style="transform:rotate(${q.rotate || 0}deg)"><span>${i + 1}</span></button>`).join("")}</div>
    <div class="card scansave"><div class="grid2"><div class="field"><label>Name</label><input id="scanName" value="${esc(sc.name || "")}" placeholder="Scan ${(/* @__PURE__ */ new Date()).toLocaleDateString()}"></div>
      <div class="field"><label>Look</label><select id="scanColor"><option value="0" ${sc.color ? "" : "selected"}>Clean black and white (best for text)</option><option value="1" ${sc.color ? "selected" : ""}>Color, as photographed</option></select></div></div>
      <div class="row"><span class="muted small">${sc.pages.length} page${sc.pages.length === 1 ? "" : "s"}</span><button class="primary right" data-act="scanSave">Save PDF</button></div></div>`;
    scanDrag();
  }
  function scanDrag() {
    const svg = $maybe("#scansvg"), sc = scanState(), p = sc.pages[sc.cur];
    if (!svg || !p) return;
    let drag = null;
    const at = (e) => {
      const pt = svg.createSVGPoint();
      pt.x = e.clientX;
      pt.y = e.clientY;
      const q = pt.matrixTransform(need(svg.getScreenCTM(), "The page").inverse());
      return [Math.min(1, Math.max(0, q.x / p.w)), Math.min(1, Math.max(0, q.y / p.h))];
    };
    const draw = () => {
      const pts = p.corners.map(([x, y]) => [x * p.w, y * p.h]);
      svg.querySelector("polygon")?.setAttribute("points", pts.map((q) => q.join(",")).join(" "));
      svg.querySelectorAll("circle").forEach((c, i) => {
        c.setAttribute("cx", String(pts[i][0]));
        c.setAttribute("cy", String(pts[i][1]));
      });
    };
    svg.addEventListener("pointerdown", (e) => {
      const c = e.target.closest("circle");
      if (!c) return;
      drag = Number(c.dataset.i);
      svg.setPointerCapture(e.pointerId);
      e.preventDefault();
    });
    svg.addEventListener("pointermove", (e) => {
      if (drag === null) return;
      p.corners[drag] = at(e);
      draw();
    });
    svg.addEventListener("pointerup", () => {
      drag = null;
    });
    svg.addEventListener("keydown", (e) => {
      const c = e.target.closest("circle");
      if (!c) return;
      const i = Number(c.dataset.i), d = e.shiftKey ? 0.02 : 5e-3;
      const m = { ArrowLeft: [-d, 0], ArrowRight: [d, 0], ArrowUp: [0, -d], ArrowDown: [0, d] }[e.key];
      if (!m) return;
      e.preventDefault();
      p.corners[i] = [Math.min(1, Math.max(0, p.corners[i][0] + m[0])), Math.min(1, Math.max(0, p.corners[i][1] + m[1]))];
      draw();
    });
  }
  async function scanUpload(files) {
    const sc = scanState();
    for (const f of files) {
      toast(`Reading ${files.length > 1 ? "photos" : "the photo"}…`, 1500);
      const r = await fetch("/api/capture/page", { method: "POST", headers: { "Content-Type": f.type || "application/octet-stream" }, body: f });
      if (!r.ok) {
        let m = "Couldn't read that photo";
        try {
          m = (await r.json()).detail || m;
        } catch {
        }
        toast(m, 4e3);
        continue;
      }
      const d = await r.json();
      sc.pages.push({ id: d.id, w: d.width, h: d.height, corners: d.corners, found: d.found, rotate: 0 });
      sc.cur = sc.pages.length - 1;
    }
    scanRender();
  }
  var actions16 = {
    scanCam: () => $("#scanCam").click(),
    scanPick: () => $("#scanPick").click(),
    scanGo: (el) => {
      scanState().cur = Number(el.dataset.i);
      scanRender();
    },
    scanRot: () => {
      const p = scanState().pages[scanState().cur];
      p.rotate = ((p.rotate || 0) + 90) % 360;
      toast(`Turned to ${p.rotate}°`, 1200);
      scanRender();
    },
    scanDel: () => {
      scanState().pages.splice(scanState().cur, 1);
      scanState().cur = Math.min(scanState().cur, scanState().pages.length - 1);
      scanRender();
    },
    scanSave: (el) => guard(async () => {
      const sc = scanState();
      el.disabled = true;
      el.textContent = "Saving…";
      try {
        const r = await api("/api/capture/save", { method: "POST", body: {
          pages: sc.pages.map((p) => ({ id: p.id, corners: p.corners, rotate: p.rotate || 0 })),
          name: $("#scanName").value.trim(),
          color: $("#scanColor").value === "1"
        } });
        S.scan = null;
        toast(`Saved ${r.pages} page${r.pages === 1 ? "" : "s"} to ${r.path}${r.inbox ? ". OneNAS will make it searchable and suggest where it goes." : ""}`, 5e3);
        viewScan();
      } finally {
        if (el.isConnected) {
          el.disabled = false;
          el.textContent = "Save PDF";
        }
      }
    })
  };

  // src/music.ts
  var MU_TABS = [["albums", "Albums"], ["recent", "Recently added"], ["artists", "Artists"], ["songs", "Songs"], ["playlists", "Playlists"]];
  var shuffled = (a) => {
    const b = a.slice();
    for (let i = b.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [b[i], b[j]] = [b[j], b[i]];
    }
    return b;
  };
  var playBtns = (n, i = 0) => n ? `<button class="primary" data-act="muPlay" data-i="${i}">${icon("play")} Play</button><button data-act="muShuffle">${icon("shuffle")} Shuffle</button>` : "";
  var albumCards = (list) => `<div class="mugrid">${list.map((a) => `<a href="#/music?artist=${encodeURIComponent(a.artist)}&album=${encodeURIComponent(a.album)}" class="mucard">${coverHTML(a.cover)}
      <b>${esc(a.album)}</b><span class="muted small">${esc(a.artist)}${a.year ? ` · ${esc(a.year)}` : ""}</span></a>`).join("")}</div>`;
  var hms = (secs) => {
    const s = Math.round(secs || 0);
    const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
    return h ? `${h} h ${m} min` : `${m} min`;
  };
  function continueHTML(c) {
    if (!c.length) return "";
    S.muCont = c;
    return `<h3 style="margin:6px 0 10px">Continue listening</h3><div class="mucont">${c.map((x, i) => `<a href="javascript:void 0" class="card mucontc" data-act="muResume" data-i="${i}">${coverHTML(x.id)}
    <div class="grow"><b>${esc(x.title || x.name.replace(/\.[^.]+$/, ""))}</b><div class="muted small">${esc(x.track_artist || x.artist || x.album || "")}</div>
    <div class="mubar"><i style="width:${x.duration ? Math.min(100, (x.position ?? 0) / x.duration * 100).toFixed(1) : 0}%"></i></div>
    <div class="muted small">${x.duration ? `${hms(x.duration - (x.position ?? 0))} left` : `at ${hms(x.position)}`}</div></div></a>`).join("")}</div>`;
  }
  var coverHTML = (id, cls = "") => id ? `<span class="mucover ${cls}"><img loading="lazy" src="/api/thumb/${id}" alt="" data-fallback="♪"></span>` : `<span class="mucover ${cls}">${icon("music")}</span>`;
  async function viewMusic(params) {
    const tab = params.tab || "albums", q = params.q || "", artist = params.artist, album = params.album;
    const head = (n) => `<div class="toolbar"><h2 style="margin:0">Music</h2>${n}
      <input type="search" class="right" data-act="muQ" placeholder="Search music…" value="${esc(q)}" aria-label="Search music" style="max-width:260px">
      <button class="sm" data-act="muOrganize" title="Suggest where audio files outside your music folder belong">Find where music belongs</button></div>`;
    if (params.playlist) {
      const pl = await api(`/api/music/playlists/${Number(params.playlist)}`), t = pl.tracks;
      S.muList = t;
      S.muPl = pl;
      view().innerHTML = `${head("")}<a class="small" href="#/music?tab=playlists">‹ Playlists</a>
      <div class="mualbum">${coverHTML(t[0] && t[0].id, "big")}<div><div class="muted small">Playlist</div><h2 style="margin:4px 0">${esc(pl.name)}</h2>
        <div class="muted">${t.length} song${t.length === 1 ? "" : "s"}</div>
        <div class="row wrap" style="margin-top:14px">${playBtns(t.length)}<button class="sm" data-act="plRename">Rename</button><button class="sm" data-act="plDelete">Delete playlist</button></div></div></div>
      ${t.length ? tracksHTML(t, true, true) : `<div class="empty">Empty. Add songs with the + next to any song.</div>`}`;
      return;
    }
    if (tab === "playlists") {
      const pls = await api("/api/music/playlists");
      view().innerHTML = `${head("")}${muTabs(tab, q)}<div class="row" style="margin-bottom:12px"><button class="sm primary" data-act="plNew">New playlist</button></div>
      ${pls.length ? `<div class="mugrid">${pls.map((p) => `<a href="#/music?playlist=${p.id}" class="mucard">${coverHTML(p.cover)}<b>${esc(p.name)}</b><span class="muted small">${p.n} song${p.n === 1 ? "" : "s"}</span></a>`).join("")}</div>` : `<div class="empty">No playlists yet. Make one here, or press + next to any song.</div>`}`;
      return;
    }
    if (tab === "recent") {
      const [rec, cont2] = await Promise.all([api("/api/music/recent?limit=48"), api("/api/music/continue")]);
      view().innerHTML = `${head("")}${muTabs(tab, q)}${continueHTML(cont2)}${rec.length ? `<h3 style="margin:18px 0 10px">Newest albums</h3>${albumCards(rec)}` : muEmpty("")}`;
      return;
    }
    if (album !== void 0) {
      const t = await api(`/api/music/tracks?artist=${encodeURIComponent(artist || "")}&album=${encodeURIComponent(album)}`);
      S.muList = t;
      const year = t.find((x) => x.year)?.year;
      view().innerHTML = `${head("")}<a class="small" href="#/music${artist ? `?tab=albums&artist=${encodeURIComponent(artist)}` : ""}">‹ ${artist ? esc(artist) : "Albums"}</a>
      <div class="mualbum">${coverHTML(t[0] && t[0].id, "big")}<div><div class="muted small">Album</div><h2 style="margin:4px 0">${esc(album)}</h2>
        <div><a href="#/music?artist=${encodeURIComponent(artist || "")}">${esc(artist || "")}</a>${year ? ` · ${esc(year)}` : ""} · ${t.length} song${t.length === 1 ? "" : "s"}</div>
        <div class="row" style="margin-top:14px">${playBtns(t.length)}</div></div></div>
      ${tracksHTML(t, false, false)}`;
      return;
    }
    if (tab === "songs") {
      const t = await api(`/api/music/tracks?q=${encodeURIComponent(q)}&limit=1000`);
      S.muList = t;
      view().innerHTML = `${head(`<span class="muted small">${t.length.toLocaleString()} song${t.length === 1 ? "" : "s"}${t.length === 1e3 ? " (first 1,000)" : ""}</span>`)}${muTabs(tab, q)}${t.length ? `<div class="row" style="margin-bottom:12px">${playBtns(t.length)}</div>${tracksHTML(t, true, false)}` : muEmpty(q)}`;
      return;
    }
    if (tab === "artists" && !artist) {
      const a = await api(`/api/music/artists?q=${encodeURIComponent(q)}`);
      view().innerHTML = `${head(`<span class="muted small">${a.length.toLocaleString()} artist${a.length === 1 ? "" : "s"}</span>`)}${muTabs(tab, q)}
      ${a.length ? `<div class="list">${a.map((x) => `<a class="it" href="#/music?tab=albums&artist=${encodeURIComponent(x.artist)}"><div class="tn">${coverHTML(x.cover)}</div><div class="grow"><div class="name">${esc(x.artist)}</div>
        <div class="path">${x.albums} album${x.albums === 1 ? "" : "s"} · ${x.n} song${x.n === 1 ? "" : "s"}</div></div></a>`).join("")}</div>` : muEmpty(q)}`;
      return;
    }
    const [d, cont] = await Promise.all([
      api(`/api/music/albums?q=${encodeURIComponent(q)}${artist ? `&artist=${encodeURIComponent(artist)}` : ""}`),
      artist || q ? [] : api("/api/music/continue")
    ]);
    view().innerHTML = `${head(`<span class="muted small">${d.tracks.toLocaleString()} songs · ${d.artists.toLocaleString()} artists</span>`)}${artist ? `<a class="small" href="#/music?tab=artists">‹ Artists</a><h3>${esc(artist)}</h3>` : muTabs("albums", q)}
    ${continueHTML(cont)}${d.albums.length ? albumCards(d.albums) : muEmpty(q)}`;
  }
  var muTabs = (tab, q) => `<div class="rvtabs" role="tablist">${MU_TABS.map(([k, l]) => `<a href="#/music?tab=${k}${q ? `&q=${encodeURIComponent(q)}` : ""}" class="${k === tab ? "on" : ""}">${l}</a>`).join("")}</div>`;
  var muEmpty = (q) => `<div class="empty">${q ? "Nothing matches." : "No music yet. OneNAS shows audio files here as it finds them (MP3, M4A, FLAC, WAV and more), sorted by the artist and album in their tags."}</div>`;
  function tracksHTML(t, showAlbum, inPl) {
    return `<div class="card mutracks"><table>${t.map((x, i) => `<tr data-act="muPlay" data-i="${i}" class="${S.player?.cur?.id === x.id ? "on" : ""}">
    <td class="num muted">${(x.track || "").replace(/\/.*/, "") || "·"}</td><td><b>${esc(x.title || x.name.replace(/\.[^.]+$/, ""))}</b>${showAlbum || x.track_artist && x.track_artist !== x.artist ? `<div class="muted small">${esc([x.track_artist || x.artist, showAlbum && x.album].filter(Boolean).join(" · "))}</div>` : ""}</td>
    <td class="num muted">${esc(x.length || "")}</td><td class="rvact nowrap">${inPl ? `<a href="javascript:void 0" data-act="plMove" data-i="${i}" data-d="-1" class="small" title="Move up">↑</a> <a href="javascript:void 0" data-act="plMove" data-i="${i}" data-d="1" class="small" title="Move down">↓</a> <a href="javascript:void 0" data-act="plRemove" data-i="${i}" class="small" title="Remove from playlist">✕</a>` : `<a href="javascript:void 0" data-act="plAdd" data-id="${x.id}" class="small" title="Add to a playlist">+</a>`} <a href="javascript:void 0" data-act="open" data-id="${x.id}" class="small" title="Details">⋯</a></td></tr>`).join("")}</table></div>`;
  }
  function playQueue(list, i) {
    const x = list[i];
    if (!x) return;
    const player = S.player = { ...S.player || {}, queue: list, i, cur: x };
    let bar = $maybe("#player");
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "player";
      bar.className = "player";
      bar.innerHTML = `<span class="pcov"></span><div class="pmeta"><b></b><span class="muted small"></span></div>
      <div class="pbtns"><button class="iconbtn" data-act="muShufToggle" aria-label="Shuffle" aria-pressed="false" title="Shuffle">${icon("shuffle")}</button><button class="iconbtn" data-act="muPrev" aria-label="Previous">${icon("prev")}</button><button class="iconbtn" data-act="muNext" aria-label="Next">${icon("next")}</button></div>
      <audio controls preload="metadata"></audio><button class="iconbtn" data-act="muClose" aria-label="Close player">${icon("x")}</button>`;
      document.body.appendChild(bar);
      document.body.classList.add("hasplayer");
      const a0 = need(bar.querySelector("audio"), "The player");
      a0.addEventListener("ended", () => {
        savePos(true);
        A.muNext();
      });
      a0.addEventListener("pause", () => savePos(false));
      a0.addEventListener("timeupdate", () => {
        if (Date.now() - (S.player?.saved || 0) > 15e3) savePos(false);
      });
      a0.addEventListener("loadedmetadata", () => {
        const p = S.player;
        if (!p || !p.cur) return;
        p.long = isLong(p.cur, a0.duration);
        if (p.long && p.resumeAt == null) api(`/api/music/position/${p.cur.id}`).then((r) => {
          if (r.position > 5 && S.player?.cur === p.cur) a0.currentTime = r.position;
        }).catch(() => {
        });
        else if (p.resumeAt) a0.currentTime = p.resumeAt;
        p.resumeAt = null;
      });
    }
    const part = (sel) => need(need(bar).querySelector(sel), "The player");
    part('[data-act="muShufToggle"]').setAttribute("aria-pressed", player.shuffle ? "true" : "false");
    const au = part("audio");
    part(".pcov").innerHTML = coverHTML(x.id);
    part(".pmeta b").textContent = x.title || x.name.replace(/\.[^.]+$/, "");
    part(".pmeta span").textContent = [x.track_artist || x.artist, x.album].filter(Boolean).join(" · ");
    player.saved = Date.now();
    au.src = `/api/file/${x.id}`;
    au.play().catch(() => {
    });
    if ("mediaSession" in navigator) {
      navigator.mediaSession.metadata = new MediaMetadata({ title: x.title || x.name, artist: x.track_artist || x.artist || "", album: x.album || "", artwork: [{ src: `/api/thumb/${x.id}`, sizes: "400x400", type: "image/jpeg" }] });
      navigator.mediaSession.setActionHandler("nexttrack", () => A.muNext());
      navigator.mediaSession.setActionHandler("previoustrack", () => A.muPrev());
    }
    $$(".mutracks tr").forEach((tr) => tr.classList.toggle("on", S.muList[Number(tr.dataset.i)]?.id === x.id));
  }
  var LONG_GENRES = /audiobook|podcast|spoken|lecture|speech/i;
  var isLong = (x, dur) => /\.m4b$/i.test(x.name || "") || LONG_GENRES.test(x.genre || "") || dur >= 20 * 60;
  function savePos(done) {
    const p = S.player, au = $maybe("#player audio");
    if (!p || !p.cur || !au || !p.long) return;
    p.saved = Date.now();
    api(`/api/music/position/${p.cur.id}`, { method: "PUT", body: { position: done ? au.duration : au.currentTime, duration: au.duration || null } }).catch(() => {
    });
  }
  function pickPlaylist(ids) {
    return api("/api/music/playlists").then((pls) => {
      const bg = document.createElement("div");
      bg.className = "modal-bg";
      bg.innerHTML = `<div class="modal" style="max-width:380px"><h3 style="margin-top:0">Add to a playlist</h3>
      <div class="list">${pls.map((p) => `<a class="it" href="javascript:void 0" data-act="plPick" data-id="${p.id}"><div class="grow"><div class="name">${esc(p.name)}</div><div class="path">${p.n} song${p.n === 1 ? "" : "s"}</div></div></a>`).join("")}</div>
      <div class="field" style="margin-top:12px"><label>Or a new playlist</label><div class="row"><input id="plname" placeholder="Name" maxlength="80"><button class="primary" data-act="plPick" data-id="new">Make</button></div></div>
      <div class="row" style="justify-content:flex-end"><button data-act="closeModal">Cancel</button></div></div>`;
      S.plPending = ids;
      document.body.appendChild(bg);
    });
  }
  var actions17 = {
    muPlay: (el) => {
      if (S.muList && S.muList.length) playQueue(S.muList, Number(el.dataset.i) || 0);
    },
    muNext: () => {
      const p = S.player;
      if (p && p.i + 1 < p.queue.length) playQueue(p.queue, p.i + 1);
    },
    muShuffle: () => {
      if (S.muList.length) {
        const q = shuffled(S.muList);
        playQueue(q, 0);
        if (S.player) {
          S.player.shuffle = true;
          S.player.orig = S.muList;
        }
        $maybe('#player [data-act="muShufToggle"]')?.setAttribute("aria-pressed", "true");
      }
    },
    muShufToggle: (el) => {
      const p = S.player;
      if (!p) return;
      p.shuffle = !p.shuffle;
      el.setAttribute("aria-pressed", p.shuffle ? "true" : "false");
      const cur = p.cur;
      if (!cur) return;
      if (p.shuffle) {
        p.orig = p.queue;
        p.queue = [cur, ...shuffled(p.queue.filter((x) => x !== cur))];
        p.i = 0;
      } else if (p.orig) {
        p.queue = p.orig;
        p.i = Math.max(0, p.queue.findIndex((x) => x.id === cur.id));
      }
      toast(p.shuffle ? "Shuffle on" : "Shuffle off", 1400);
    },
    muResume: (el) => {
      const x = S.muCont[Number(el.dataset.i)];
      if (!x) return;
      playQueue([x], 0);
      if (S.player) S.player.resumeAt = x.position;
    },
    plAdd: (el) => guard(() => pickPlaylist([Number(el.dataset.id)])),
    plPick: (el) => guard(async () => {
      const id = el.dataset.id;
      let name;
      if (id === "new") {
        name = ($("#plname").value || "").trim();
        if (!name) {
          $("#plname").focus();
          return;
        }
        await api("/api/music/playlists", { method: "POST", body: { name, ids: S.plPending } });
      } else {
        const r = await api(`/api/music/playlists/${id}/add`, { method: "POST", body: { ids: S.plPending } });
        name = el.querySelector(".name")?.textContent ?? "the playlist";
        if (!r.added) {
          $(".modal-bg")?.remove();
          toast(`Already in ${name}`);
          return;
        }
      }
      $(".modal-bg")?.remove();
      toast(`Added to ${name}`);
    }),
    plNew: () => guard(async () => {
      const n = prompt("Name the playlist");
      if (!n || !n.trim()) return;
      const p = await api("/api/music/playlists", { method: "POST", body: { name: n.trim() } });
      location.hash = `#/music?playlist=${p.id}`;
    }),
    plRename: () => guard(async () => {
      const n = prompt("Rename the playlist", need(S.muPl, "The playlist").name);
      if (!n || !n.trim()) return;
      await api(`/api/music/playlists/${need(S.muPl, "The playlist").id}`, { method: "PUT", body: { name: n.trim() } });
      render();
    }),
    plDelete: () => guard(async () => {
      if (!confirm(`Delete the playlist "${need(S.muPl, "The playlist").name}"? The songs stay where they are.`)) return;
      await api(`/api/music/playlists/${need(S.muPl, "The playlist").id}`, { method: "DELETE" });
      location.hash = "#/music?tab=playlists";
    }),
    plMove: (el) => guard(async () => {
      const ids = S.muList.map((x) => x.id), i = Number(el.dataset.i), j = i + Number(el.dataset.d);
      if (j < 0 || j >= ids.length) return;
      [ids[i], ids[j]] = [ids[j], ids[i]];
      await api(`/api/music/playlists/${need(S.muPl, "The playlist").id}`, { method: "PUT", body: { ids } });
      render();
    }),
    plRemove: (el) => guard(async () => {
      const ids = S.muList.map((x) => x.id).filter((_, k) => k !== Number(el.dataset.i));
      await api(`/api/music/playlists/${need(S.muPl, "The playlist").id}`, { method: "PUT", body: { ids } });
      render();
    }),
    muPrev: () => {
      const p = S.player;
      if (!p) return;
      const au = $maybe("#player audio");
      if (au && au.currentTime > 3) au.currentTime = 0;
      else if (p.i > 0) playQueue(p.queue, p.i - 1);
    },
    muClose: () => {
      const b = $maybe("#player");
      if (b) {
        b.querySelector("audio")?.pause();
        b.remove();
      }
      document.body.classList.remove("hasplayer");
      S.player = null;
    },
    muOrganize: () => guard(async () => {
      const r = await api("/api/music/organize", { method: "POST" });
      toast(r.suggested ? `${r.suggested.toLocaleString()} suggestion${r.suggested === 1 ? "" : "s"} waiting in Review. Nothing moves until you approve.` : "Your audio files are already where they belong.", 5e3);
      if (r.suggested) refreshPending();
    })
  };

  // src/deadlines.ts
  var dlRow = (r) => {
    const act = r.id ? `data-act="open" data-id="${r.id}"` : r.source === "lease" ? `data-act="goto" data-to="#/properties/${r.property_id}"` : `data-act="goto" data-to="#/inventory"`;
    const tn = r.id ? thumbHTML(r) : `<span class="tnicon">${icon(r.source === "lease" ? "house" : "box")}</span>`;
    return `<div class="it" ${act}><div class="tn">${tn}</div>
  <div class="grow"><div class="name">${esc(r.title || r.name)}</div>
  <div class="path">${[r.label, r.correspondent, r.amount != null ? money(r.amount) : ""].filter(Boolean).map(esc).join(" · ")}</div>
  <div class="chips" style="margin-top:6px">${dueChip(r.expires)}<span class="chip lock">${fmtDate(r.expires + "T00:00:00")}</span>${(r.warn_days ?? 0) > 7 && (r.days_left ?? 0) > 0 ? `<span class="chip">reminds you ${r.warn_days} days ahead</span>` : ""}</div></div></div>`;
  };
  function calendarHTML(events) {
    const now = /* @__PURE__ */ new Date(), c = S.cal || (S.cal = { y: now.getFullYear(), m: now.getMonth() });
    const first = new Date(c.y, c.m, 1), start = new Date(c.y, c.m, 1 - first.getDay());
    const key = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const today = key(now), by = {};
    events.forEach((r) => {
      if (r.expires) (by[r.expires] = by[r.expires] || []).push(r);
    });
    const weeks = Math.ceil((first.getDay() + new Date(c.y, c.m + 1, 0).getDate()) / 7);
    const cells = Array.from({ length: weeks * 7 }, (_, i) => {
      const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i), k = key(d), ev = by[k] || [];
      return `<div class="calday ${d.getMonth() !== c.m ? "out" : ""} ${k === today ? "today" : ""} ${ev.length ? "has" : ""}">
      <span class="caln" ${k === today ? 'aria-current="date"' : ""}>${d.getDate()}</span>
      ${ev.slice(0, 2).map((r) => `<a href="javascript:void 0" class="calev ${(r.days_left ?? 0) < 0 ? "past" : (r.days_left ?? 0) <= 30 ? "soon" : ""}" data-act="open" data-id="${r.id}" title="${esc(r.title || r.name)}">${esc(r.title || r.name)}</a>`).join("")}
      ${ev.length > 2 ? `<span class="calmore">+${ev.length - 2} more</span>` : ""}</div>`;
    }).join("");
    const wd = Array.from({ length: 7 }, (_, i) => new Date(2026, 1, i + 1).toLocaleDateString(void 0, { weekday: "short" }));
    const inMonth = events.filter((r) => (r.expires ?? "").startsWith(`${c.y}-${String(c.m + 1).padStart(2, "0")}`)).length;
    return `<div class="cal"><div class="calbar"><b>${first.toLocaleDateString(void 0, { month: "long", year: "numeric" })}</b>
      <span class="muted small">${inMonth ? `${inMonth} date${inMonth === 1 ? "" : "s"}` : "Nothing this month"}</span>
      <span class="right row"><button class="sm" data-act="calNav" data-d="0">Today</button>
      <button class="sm" data-act="calNav" data-d="-1" aria-label="Previous month">‹</button><button class="sm" data-act="calNav" data-d="1" aria-label="Next month">›</button></span></div>
    <div class="calgrid">${wd.map((w) => `<div class="calwd">${w}</div>`).join("")}${cells}</div></div>`;
  }
  async function viewDeadlines(params) {
    const days = Number(params.days || 120);
    const [rows, cal] = await Promise.all([api("/api/deadlines?days=" + days), api("/api/deadlines?days=730&past=365")]);
    rows.forEach((r) => r.id && S.byId.set(r.id, r));
    cal.forEach((r) => r.id && S.byId.set(r.id, r));
    S.calEvents = cal;
    const left = (r) => r.days_left ?? 0;
    const groups = [
      ["Ended or overdue", (r) => left(r) < 0],
      ["Next 30 days", (r) => left(r) >= 0 && left(r) <= 30],
      ["31–90 days", (r) => left(r) > 30 && left(r) <= 90],
      ["Later", (r) => left(r) > 90]
    ];
    view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Coming up</h2>
      <select data-act="ddays" aria-label="Range">${[60, 120, 365].map((d) => `<option value="${d}" ${d === days ? "selected" : ""}>Next ${d === 365 ? "year" : d + " days"}</option>`).join("")}</select>
      <button class="sm right" data-act="calSub">${icon("cal")} Add to my calendar</button></div>
    <p class="muted small">Passports, licenses, registrations, policies, warranties, leases and bills: dates from your documents, your home inventory and your leases. Each kind reminds you in time for it (a passport 6 months ahead, a warranty a month). Fix a document's date in its preview.</p>
    <div id="calbox">${calendarHTML(cal)}</div>
    ${rows.length ? groups.map(([label, f]) => {
      const g = rows.filter(f);
      return g.length ? `<h3>${label}</h3><div class="list">${g.map(dlRow).join("")}</div>` : "";
    }).join("") : `<div class="empty small">Nothing in this range yet. Dates appear as the AI reads your documents; on the Status page you can queue older documents for key details.</div>`}`;
  }
  var actions18 = {
    calNav: (el) => {
      const d = Number(el.dataset.d), now = /* @__PURE__ */ new Date(), c = S.cal || { y: now.getFullYear(), m: now.getMonth() };
      const t = d ? new Date(c.y, c.m + d, 1) : now;
      S.cal = { y: t.getFullYear(), m: t.getMonth() };
      $("#calbox").innerHTML = calendarHTML(S.calEvents || []);
    }
  };

  // src/properties.ts
  async function viewProperties(params, rest) {
    if (rest) return viewProperty(Number(rest), params);
    const list = await api("/api/properties");
    view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Properties</h2><button class="sm primary right" data-act="propNew">Add a property</button></div>
    <p class="muted small">A rental, your home or a vacation place: its leases, rent, repairs, insurance and taxes in one page, totals by year, and a zip of a year's documents for your accountant. Files stay where they are.</p>
    <div id="propform"></div>
    ${list.length ? `<div class="propgrid">${list.map((p) => `<a class="card propcard" href="#/properties/${p.id}"><div class="row">${icon("house")}<b class="grow">${esc(p.name)}</b></div>
        ${p.address ? `<div class="muted small">${esc(p.address)}</div>` : ""}
        <div class="propstats"><span><b>${(p.n ?? 0).toLocaleString()}</b> documents</span><span><b>${money(p.year_total)}</b> in ${p.year}</span>${p.next_date ? `<span>next date <b>${fmtDate(p.next_date + "T00:00:00")}</b></span>` : ""}</div></a>`).join("")}</div>` : `<div class="empty">No properties yet. Add one and point it at the folder its documents are in, or a word they all mention, like the street address.</div>`}`;
    if (params.add) A.propNew();
  }
  function propFormHTML(p = {}) {
    return `<form class="card propedit" data-id="${p.id || ""}"><h3 style="margin-top:0">${p.id ? "Edit property" : "Add a property"}</h3>
    <div class="grid2"><div class="field"><label>Name</label><input name="name" required maxlength="80" value="${esc(p.name || "")}" placeholder="Gastonia duplex"></div>
      <div class="field"><label>Address</label><input name="address" maxlength="200" value="${esc(p.address || "")}" placeholder="412 Oak St, Gastonia, NC"></div></div>
    <div class="field"><label>Folders its documents are in (comma separated)</label><input name="folders" list="folderlist" value="${esc((p.folders || []).join(", "))}" placeholder="Properties/Gastonia"></div>
    <div class="field"><label>Words its documents mention, from anywhere on the NAS (comma separated)</label><input name="keywords" value="${esc((p.keywords || []).join(", "))}" placeholder="412 Oak St, Unit B">
      <div class="small muted" style="margin-top:4px">Leave it empty and the street part of the address is used.</div></div>
    <div class="row"><button class="primary" type="submit">${p.id ? "Save" : "Add property"}</button><button type="button" data-act="propCancel">Cancel</button>
      ${p.id ? `<button type="button" class="ghost right" data-act="propDel" data-id="${p.id}">Delete property</button>` : ""}</div></form>`;
  }
  document.addEventListener("submit", (e) => {
    const f = e.target.closest(".propedit");
    if (!f) return;
    e.preventDefault();
    const body = Object.fromEntries(new FormData(f)), id = f.dataset.id;
    guard(async () => {
      const p = await api(id ? `/api/properties/${id}` : "/api/properties", { method: id ? "PUT" : "POST", body });
      toast(id ? "Saved" : "Property added");
      go("properties", {}, String(p.id));
    });
  });
  async function viewProperty(id, params) {
    const year = params.year ? Number(params.year) : null;
    const d = await api(`/api/properties/${id}${year ? `?year=${year}` : ""}`), p = d.property;
    d.buckets.forEach((b) => b.items.forEach((r) => S.byId.set(r.id, r)));
    const yrs = d.years, cur = d.year || yrs[0] && yrs[0].year;
    const keys = [...new Set(yrs.flatMap((y) => Object.keys(y.by)))];
    const rep = cur ? await api(`/api/properties/${id}/report?year=${cur}`).catch(() => null) : null;
    S.propId = id;
    S.unitYear = cur || (/* @__PURE__ */ new Date()).getFullYear();
    setTimeout(() => unitsLoad(), 0);
    view().innerHTML = `<div class="toolbar"><a href="#/properties" class="small">‹ Properties</a></div>
    <div class="toolbar"><h2 style="margin:0">${esc(p.name)}</h2>${p.address ? `<span class="muted">${esc(p.address)}</span>` : ""}
      <span class="right row"><button class="sm" data-act="propEdit">Edit</button>
      ${cur ? `<a class="btn sm primary" href="/api/properties/${id}/export?year=${cur}" download>Export ${cur} for taxes</a>` : ""}</span></div>
    <div id="propform"></div>
    <p class="muted small">${d.total.toLocaleString()} documents, from ${[...(p.folders || []).map((f) => `<code>${esc(f)}</code>`), ...(p.keywords || []).map((k) => `"${esc(k)}"`)].join(", ")}. The export is a zip with a folder for each kind and a summary.csv of dates and amounts.</p>
    ${yrs.length ? `<div class="card proptot"><h3 style="margin-top:0">Amounts found on documents, by year</h3><div class="tablewrap"><table class="small"><tr><th>Year</th>${keys.map((k) => `<th class="num">${esc(d.labels[k])}</th>`).join("")}<th class="num">All</th><th></th></tr>
      ${yrs.map((y) => `<tr class="${y.year === d.year ? "on" : ""}"><td><a href="#/properties/${id}?year=${y.year}">${y.year}</a></td>${keys.map((k) => `<td class="num">${y.by[k] ? money(y.by[k]) : ""}</td>`).join("")}<td class="num"><b>${money(y.total)}</b></td><td class="muted">${y.n} doc${y.n === 1 ? "" : "s"}</td></tr>`).join("")}</table></div>
      <div class="small muted" style="margin-top:6px">These add up every amount the AI read off a document, income and spending alike, so check them before you rely on them.</div></div>` : ""}
    <div id="unitbox"></div>
    ${rep ? repHTML(rep, id) : ""}
    ${d.upcoming.length ? `<h3>Coming up</h3><div class="list">${d.upcoming.map(dlRow).join("")}</div>` : ""}
    <div class="toolbar" style="margin-top:18px"><h3 style="margin:0">${d.year ? `Documents from ${d.year}` : "All documents"}</h3>
      <select data-act="propYear" data-id="${id}" aria-label="Year"><option value="">All years</option>${yrs.map((y) => `<option value="${y.year}" ${y.year === d.year ? "selected" : ""}>${y.year}</option>`).join("")}</select></div>
    ${d.buckets.length ? d.buckets.map((b) => `<details class="card propb" ${d.buckets.length <= 3 ? "open" : ""}><summary><b>${esc(b.label)}</b><span class="muted small">${b.n.toLocaleString()} · ${money(b.total)}</span></summary>
        <div class="list">${b.items.map((r) => `<div class="it" data-act="open" data-id="${r.id}"><div class="tn">${thumbHTML(r)}</div><div class="grow"><div class="name">${esc(r.title || r.name)}</div>
          <div class="path">${[r.doc_date && fmtDate(r.doc_date + "T00:00:00"), r.correspondent, r.doc_type, r.amount != null && money(r.amount)].filter(Boolean).map(esc).join(" · ")}</div></div></div>`).join("")}
        ${b.n > b.items.length ? `<div class="muted small">…and ${b.n - b.items.length} more</div>` : ""}</div></details>`).join("") : `<div class="empty">No documents found yet. Check the folders and words in Edit.</div>`}`;
    S.prop = p;
  }
  async function unitsLoad() {
    const box = $("#unitbox");
    if (!box) return;
    const d = await api(`/api/properties/${S.propId}/units?year=${S.unitYear}`);
    S.units = d;
    const M = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], roll = d.rent_roll;
    const row = (label, arr) => `<tr><td>${esc(label)}</td>${arr.map((v) => `<td class="num ${v ? "" : "muted"}">${v ? money(v).replace(".00", "") : "–"}</td>`).join("")}<td class="num"><b>${money(arr.reduce((a, b) => a + b, 0)).replace(".00", "")}</b></td></tr>`;
    box.innerHTML = `<div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Units and leases</h3>
      ${canManage() ? `<button class="sm" data-act="unitFind">Find leases</button><button class="sm primary" data-act="unitNew">${icon("plus")} Add unit</button>` : ""}</div>
    ${d.units.length ? `<div class="list" style="margin-top:10px">${d.units.map((u) => `<div class="it" ${canManage() ? `data-act="unitEdit" data-id="${u.id}"` : ""}><div class="grow"><div class="name">${esc(u.name)}${u.tenant ? ` <span class="muted">· ${esc(u.tenant)}</span>` : ""}</div>
      <div class="path">${[u.rent != null ? money(u.rent) + "/month" : "", u.lease_start && u.lease_end ? `${fmtDate(u.lease_start + "T00:00:00")} to ${fmtDate(u.lease_end + "T00:00:00")}` : u.lease_end ? `until ${fmtDate(u.lease_end + "T00:00:00")}` : "no lease dates", u.deposit != null ? `deposit ${money(u.deposit)}` : ""].filter(Boolean).join(" · ")}</div>
      ${u.ending ? `<div class="chips" style="margin-top:4px"><span class="chip due ${(u.days_left ?? 0) <= 30 ? "over" : ""}">lease ends in ${u.days_left} days</span></div>` : u.days_left != null && u.days_left < 0 ? `<div class="chips" style="margin-top:4px"><span class="chip">lease ended; month to month?</span></div>` : ""}</div>
      ${u.lease_item_id ? `<a class="small" href="javascript:void 0" data-act="open" data-id="${u.lease_item_id}">Lease</a>` : ""}</div>`).join("")}</div>
      <div class="small muted" style="margin:6px 0">Rent due each month: <b>${money(d.monthly_rent)}</b>. Leases ending within 60 days show in Coming up and send an alert.</div>` : `<p class="small muted">Add each unit with its tenant, rent and lease dates, or let OneNAS find the leases in this property's folders.</p>`}
    <div id="unitform"></div>
    ${roll.total ? `<h4 style="margin:14px 0 6px">Rent received in ${roll.year}</h4><div class="tablewrap"><table class="small rentroll"><tr class="muted"><td></td>${M.map((m) => `<td class="num">${m}</td>`).join("")}<td class="num">Year</td></tr>
      ${d.units.map((u) => row(u.name, roll.units[u.id] || Array(12).fill(0))).join("")}${roll.other.some((v) => v) ? row(d.units.length ? "Not matched to a unit" : "Rent", roll.other) : ""}</table></div>
      <div class="small muted">From documents sorted as rent received. A document counts for a unit when its title or name has the unit's name or the tenant's.</div>` : ""}</div>`;
  }
  function unitForm(unit, fromLease = false) {
    const f = $maybe("#unitform");
    if (!f) return;
    const u = unit || {};
    const v = (k) => esc(u[k] ?? "");
    f.innerHTML = `<div class="card" style="padding:14px;margin-top:10px"><div class="grid2"><div class="field"><label>Unit</label><input id="unName" value="${v("name")}" placeholder="Unit A, Upstairs, 412 Oak St"></div>
      <div class="field"><label>Tenant(s)</label><input id="unTenant" value="${v("tenant")}"></div></div>
    <div class="grid2"><div class="field"><label>Rent per month</label><input id="unRent" inputmode="decimal" value="${v("rent")}"></div><div class="field"><label>Deposit</label><input id="unDep" inputmode="decimal" value="${v("deposit")}"></div></div>
    <div class="grid2"><div class="field"><label>Lease starts</label><input id="unStart" type="date" value="${v("lease_start")}"></div><div class="field"><label>Lease ends</label><input id="unEnd" type="date" value="${v("lease_end")}"></div></div>
    <div class="field"><label>Notes</label><input id="unNotes" value="${v("notes")}"></div>${fromLease ? `<div class="small muted">From ${esc(u.document || "the lease")}: check each field against it.</div>` : ""}
    <div class="row" style="margin-top:10px">${u.id ? `<button class="sm" data-act="unitDelete" data-id="${u.id}">Delete</button>` : ""}<span class="right row"><button class="sm" data-act="unitCancel">Cancel</button>
      <button class="primary sm" data-act="unitSave" data-id="${u.id || ""}" data-lease="${u.lease_item_id || ""}">Save</button></span></div></div>`;
    $("#unName").focus();
  }
  function repHTML(r, id) {
    const inc = r.lines.filter((L2) => L2.kind === "income"), exp = r.lines.filter((L2) => L2.kind === "expense");
    const row = (L2) => `<details class="repl"><summary><span class="muted num">${L2.line}</span><span class="grow">${esc(L2.label)}</span><span class="num">${money(L2.total)}</span><span class="muted small">${L2.items.length} doc${L2.items.length === 1 ? "" : "s"}</span></summary>
    <div class="list">${L2.items.map((x) => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${esc(x.title || x.name)}</div><div class="path">${[x.doc_date, x.correspondent, money(x.amount)].filter(Boolean).map(esc).join(" · ")}</div></div></div>`).join("")}</div></details>`;
    return `<div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Income and expenses for ${r.year}</h3>
      <a class="btn sm" href="/api/properties/${id}/report?year=${r.year}&format=csv" download>${icon("download")} Spreadsheet (CSV)</a></div>
    <p class="small muted">Sorted by the lines of Schedule E from the amounts read off each document. A starting point for you or your accountant: open each line to check what went into it.</p>
    ${r.lines.length ? `${inc.map(row).join("")}<div class="repsum"><span>Income</span><b>${money(r.income)}</b></div>
      ${exp.map(row).join("")}<div class="repsum"><span>Expenses</span><b>${money(r.expenses)}</b></div>
      <div class="repsum net"><span>Net</span><b>${money(r.net)}</b></div>` : `<div class="muted small">No amounts found on this year's documents yet.</div>`}
    ${r.unsorted.length || r.no_amount.length ? `<div class="small muted" style="margin-top:8px">${[r.unsorted.length && `${r.unsorted.length} with an amount but no clear line (in the spreadsheet as "Not sorted")`, r.no_amount.length && `${r.no_amount.length} bills or receipts with no amount read`].filter(Boolean).join("; ")}.</div>` : ""}</div>`;
  }
  var actions19 = {
    unitNew: () => unitForm(null),
    unitEdit: (el) => unitForm(S.units?.units.find((u) => u.id === Number(el.dataset.id))),
    unitCancel: () => {
      $("#unitform").innerHTML = "";
    },
    unitSave: (el) => guard(async () => {
      const body = {
        name: $("#unName").value,
        tenant: $("#unTenant").value,
        rent: $("#unRent").value,
        deposit: $("#unDep").value,
        lease_start: $("#unStart").value || null,
        lease_end: $("#unEnd").value || null,
        notes: $("#unNotes").value,
        ...el.dataset.lease ? { lease_item_id: Number(el.dataset.lease) } : {}
      };
      if (el.dataset.id) await api(`/api/units/${el.dataset.id}`, { method: "PUT", body });
      else await api(`/api/properties/${S.propId}/units`, { method: "POST", body });
      toast("Saved");
      unitsLoad();
    }),
    unitDelete: (el) => guard(async () => {
      if (!confirm("Delete this unit? The lease and rent documents stay where they are.")) return;
      await api(`/api/units/${el.dataset.id}`, { method: "DELETE" });
      unitsLoad();
    }),
    unitFind: (el) => guard(async () => {
      el.disabled = true;
      el.textContent = "Reading leases…";
      try {
        const r = await api(`/api/properties/${S.propId}/units/find`, { method: "POST" });
        S.unitSug = r.suggestions;
        $("#unitform").innerHTML = r.suggestions.length ? `<div class="card" style="padding:12px;margin-top:10px"><b class="small">Found ${r.suggestions.length} lease${r.suggestions.length === 1 ? "" : "s"}${r.used_ai ? "" : " (set up the AI to read tenants and rent off them too)"}</b>
        <div class="list">${r.suggestions.map((x, i) => `<div class="it"><div class="grow"><div class="name">${esc(x.name)}${x.tenant ? ` · ${esc(x.tenant)}` : ""}</div><div class="path">${esc(x.document)}${x.lease_end ? ` · ends ${x.lease_end}` : ""}${x.rent ? ` · ${money(x.rent)}` : ""}</div></div>
        <button class="sm" data-act="unitUse" data-i="${i}">Check and add</button></div>`).join("")}</div></div>` : `<div class="small muted" style="margin-top:8px">No new leases found in this property's folders.</div>`;
      } finally {
        el.disabled = false;
        el.textContent = "Find leases";
      }
    }),
    unitUse: (el) => unitForm({ ...S.unitSug[Number(el.dataset.i)], id: void 0 }, true),
    propNew: () => {
      $("#propform").innerHTML = propFormHTML();
      ensureFolderList();
      $("#propform input").focus();
    },
    propEdit: () => {
      $("#propform").innerHTML = propFormHTML(S.prop);
      ensureFolderList();
    },
    propCancel: () => {
      $("#propform").innerHTML = "";
    },
    propDel: (el) => guard(async () => {
      if (!confirm("Delete this property? Its documents stay exactly where they are.")) return;
      await api(`/api/properties/${el.dataset.id}`, { method: "DELETE" });
      toast("Deleted");
      go("properties");
    })
  };

  // src/rename.ts
  var RENAME_PRESETS = ["{date} {from} {type}", "{date} {title}", "{year}-{month} {name}", "{folder} {n:3}"];
  function openRename(ids) {
    if (!ids.length) return;
    const bg = document.createElement("div");
    bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal rnm" style="max-width:820px"><h3 style="margin-top:0">Rename ${ids.length.toLocaleString()} file${ids.length === 1 ? "" : "s"}</h3>
    <div class="field"><label>New name</label><input id="rnpat" value="${esc(ls("renamePattern") || RENAME_PRESETS[0])}" autocomplete="off" spellcheck="false">
      <div class="small muted" style="margin-top:4px">Files stay in their folders and keep their extension. Click to add:</div>
      <div class="chips" id="rntok" style="margin-top:6px"></div>
      <div class="small muted" style="margin-top:8px">Or start from: ${RENAME_PRESETS.map((p) => `<a href="javascript:void 0" data-p="${esc(p)}" class="rnpre">${esc(p)}</a>`).join(" · ")}</div></div>
    <div id="rnprev" class="rnprev"><div class="muted small">Working out the new names…</div></div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button data-act="closeModal">Cancel</button><button class="primary" id="rngo" disabled>Rename</button></div></div>`;
    bg.onclick = (e) => {
      if (e.target === bg) bg.remove();
    };
    document.body.appendChild(bg);
    const pat = $("#rnpat");
    let t, last = "";
    const refresh = () => {
      clearTimeout(t);
      t = setTimeout(async () => {
        const p = pat.value;
        last = p;
        try {
          const r = await api("/api/rename/preview", { method: "POST", body: { ids, pattern: p } });
          if (p !== last) return;
          $("#rntok").innerHTML = Object.entries(r.tokens).map(([k, d]) => `<button class="chip" data-tok="${k}" title="${esc(d)}">{${k}}</button>`).join("");
          $("#rnprev").innerHTML = `<div class="small" style="margin-bottom:6px"><b>${r.changes.toLocaleString()}</b> of ${r.rows.length.toLocaleString()} will change${r.rows.some((x) => x.error) ? `, ${r.rows.filter((x) => x.error).length} skipped` : ""}. You can undo the whole rename in History.</div>
        <div class="tablewrap"><table class="small"><tr><th>Now</th><th>Becomes</th></tr>${r.rows.slice(0, 200).map((x) => `<tr><td>${esc(x.from.split("/").pop())}</td><td>${x.error ? `<span class="muted">skipped: ${esc(x.error)}</span>` : x.same ? '<span class="muted">no change</span>' : `<b>${esc((x.to ?? "").split("/").pop())}</b>`}</td></tr>`).join("")}</table></div>
        ${r.rows.length > 200 ? `<div class="muted small">…and ${r.rows.length - 200} more</div>` : ""}`;
          $("#rngo").disabled = !r.changes;
          $("#rngo").textContent = r.changes ? `Rename ${r.changes.toLocaleString()}` : "Rename";
        } catch (e) {
          $("#rnprev").innerHTML = `<div class="err small">${esc(errText(e))}</div>`;
          $("#rngo").disabled = true;
        }
      }, 200);
    };
    pat.oninput = refresh;
    bg.addEventListener("click", (e) => {
      const tok = tgtEl(e).closest("[data-tok]"), pre = tgtEl(e).closest(".rnpre");
      if (tok) {
        const i = pat.selectionStart ?? pat.value.length;
        pat.value = pat.value.slice(0, i) + `{${tok.dataset.tok}}` + pat.value.slice(pat.selectionEnd ?? i);
        pat.focus();
        refresh();
      }
      if (pre) {
        pat.value = pre.dataset.p ?? "";
        refresh();
      }
    });
    $("#rngo").onclick = () => guard(async () => {
      const r = await api("/api/rename/apply", { method: "POST", body: { ids, pattern: pat.value } });
      ls("renamePattern", pat.value);
      bg.remove();
      toast(`Renamed ${r.done.toLocaleString()}${r.skipped.length ? `, ${r.skipped.length} skipped` : ""}. Undo it in History.`, 5e3);
      S.sel.clear();
      updateBulk();
      render();
    });
    refresh();
    pat.focus();
    pat.select();
  }
  var actions20 = {
    bulkRename: () => openRename([...S.sel])
  };

  // src/palette.ts
  var ACTIONS = [
    ["Back up OneNAS now", "bolt", () => A.backupNow()],
    ["Check for updates", "bolt", () => guard(async () => {
      const u = await api("/api/updates/check", { method: "POST" });
      S.cfg = await api("/api/config");
      refreshUpdatePill();
      toast(u.available ? `OneNAS ${u.latest} is available: Settings → Updates` : u.check && !u.check.ok ? u.check.message ?? "Couldn't check for updates" : "OneNAS is up to date", 4e3);
    })],
    ["Look for new files now", "bolt", () => A.scan()],
    ["Switch to dark mode", "bolt", () => {
      ls("mode", "dark");
      refreshAppearance();
    }, () => document.documentElement.dataset.mode !== "dark"],
    ["Switch to light mode", "bolt", () => {
      ls("mode", "light");
      refreshAppearance();
    }, () => document.documentElement.dataset.mode === "dark"],
    ["Add a property", "house", () => go("properties", { add: 1 })],
    ["Rename files in bulk (select files in Search or Browse first)", "bolt", () => S.sel.size ? openRename([...S.sel]) : go("browse")],
    ["Review history (undo)", "history", () => {
      S.rv = { ...S.rv, tab: "history" };
      go("review");
    }]
  ];
  function paletteItems(q) {
    const t = q.trim().toLowerCase(), has = (x) => !t || x.toLowerCase().includes(t);
    const out = [];
    navItems().forEach(([r, l, ic]) => has(l) && out.push({ label: l, hint: "Go to", ic, run: () => go(r) }));
    SET_GROUPS.forEach(([g, gl, parts]) => {
      if (has(`settings ${gl}`)) out.push({ label: `Settings › ${gl}`, hint: "Go to", ic: "gear", run: () => go("settings", {}, g) });
      if (parts.length > 1) parts.forEach((p) => has(`settings ${STEP_LABEL[p]}`) && !has(`settings ${gl}`) && out.push({ label: `Settings › ${gl} › ${STEP_LABEL[p]}`, hint: "Go to", ic: "gear", run: () => go("settings", {}, p) }));
    });
    ACTIONS.forEach(([l, ic, run, when]) => (!when || when()) && has(l) && out.push({ label: l, hint: "Action", ic, run }));
    if (t) {
      out.push({ label: `Search files for “${q.trim()}”`, hint: "Search", ic: "search", run: () => go("search", { q: q.trim() }) });
      out.push({ label: `Ask: ${q.trim()}`, hint: "Ask", ic: "ask", run: () => {
        go("ask");
        setTimeout(() => sendAsk(q.trim()), 50);
      } });
    }
    return out.slice(0, 40);
  }
  function openPalette() {
    const bg = document.createElement("div");
    bg.className = "modal-bg palette";
    bg.innerHTML = `<div class="pal" role="dialog" aria-label="Jump to or run"><div class="palq">${icon("search")}<input id="palq" placeholder="Go to a page, run an action, or find a file…" autocomplete="off" aria-label="Command"></div>
    <div class="pallist" id="pallist" role="listbox"></div><div class="palfoot muted small"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>↵</kbd> open</span><span><kbd>esc</kbd> close</span></div></div>`;
    bg.onclick = (e) => {
      if (e.target === bg) closePalette();
    };
    document.body.appendChild(bg);
    const pal = S.pal = { i: 0, items: [], files: [], q: "" };
    const inp = $("#palq");
    inp.oninput = () => {
      pal.q = inp.value;
      pal.i = 0;
      drawPalette();
      clearTimeout(pal.t);
      pal.t = setTimeout(async () => {
        const q = inp.value.trim();
        if (q.length < 2) {
          pal.files = [];
          return drawPalette();
        }
        const r = await api(`/api/search?q=${encodeURIComponent(q)}&limit=6`).catch(() => ({ results: [] }));
        if (inp.value.trim() === q) {
          pal.files = r.results || [];
          r.results.forEach((x) => S.byId.set(x.id, x));
          drawPalette();
        }
      }, 180);
    };
    drawPalette();
    inp.focus();
  }
  function drawPalette() {
    const p = S.pal;
    if (!p) return;
    const files = p.files.map((f) => ({ label: f.title || f.name, sub: f.path, hint: "File", ic: "folder", run: () => openPreview(f.id) }));
    p.items = [...paletteItems(p.q).slice(0, p.q ? 8 : 40), ...files];
    if (p.q) p.items.push(...paletteItems(p.q).slice(8));
    p.i = Math.min(p.i, Math.max(0, p.items.length - 1));
    $("#pallist").innerHTML = p.items.length ? p.items.map((x, i) => `<div class="palit ${i === p.i ? "on" : ""}" role="option" aria-selected="${i === p.i}" data-i="${i}">${icon(x.ic)}<span class="grow">${esc(x.label)}${x.sub ? `<span class="muted small"> ${esc(x.sub)}</span>` : ""}</span><span class="muted small">${x.hint}</span></div>`).join("") : `<div class="muted small" style="padding:14px">Nothing matches.</div>`;
    $$("#pallist .palit").forEach((el) => {
      el.onmousemove = () => {
        const i = Number(el.dataset.i);
        if (p.i !== i) {
          p.i = i;
          drawPalette();
        }
      };
      el.onclick = () => runPalette(Number(el.dataset.i));
    });
    $("#pallist .palit.on")?.scrollIntoView({ block: "nearest" });
  }
  function runPalette(i) {
    const x = S.pal?.items[i];
    closePalette();
    if (x) x.run();
  }
  function closePalette() {
    $(".palette")?.remove();
    S.pal = null;
  }
  function paletteKey(e) {
    const p = S.pal;
    if (!p) return;
    if (e.key === "Escape") {
      e.preventDefault();
      closePalette();
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const n = p.items.length;
      if (n) {
        p.i = (p.i + (e.key === "ArrowDown" ? 1 : n - 1)) % n;
        drawPalette();
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      runPalette(p.i);
    }
  }

  // src/events.ts
  function rerenderItems() {
    const r = $("#results");
    if (!r) return;
    const { route } = parseHash();
    if (route === "search" || route === "browse") {
      if (S.results.length) r.innerHTML = itemsHTML(S.results);
    }
    $$(".toolbar .right").forEach((el) => {
      const keep = [...el.children].filter((c) => !["layout", "selecting"].includes(c.dataset.act ?? ""));
      el.innerHTML = layoutButtons();
      keep.forEach((c) => el.appendChild(c));
    });
  }
  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-act]");
    if (!el || el.tagName === "SELECT" || el.tagName === "INPUT" && el.dataset.act !== "pick") return;
    const fn = A[el.dataset.act ?? ""];
    if (!fn) return;
    if (el.tagName === "A" && el.getAttribute("href") === "javascript:void 0") e.preventDefault();
    if (el.dataset.act === "open" && S.selecting && el.classList.contains("it")) {
      const ck = $(".ck", el);
      ck.checked = !ck.checked;
      return A.pick(ck, e);
    }
    fn(el, e);
  });
  document.addEventListener("input", (e) => {
    const el = tgt(e);
    if (el.dataset.act === "ptile") {
      ls("ptile", el.value);
      applyTileSize();
    }
    if (el.dataset.act === "accentPick" && HEX.test(el.value)) {
      ls("accent", el.value.toLowerCase());
      applyTheme();
      const c = $maybe(".appear-chips span:first-child");
      if (c) c.innerHTML = `<i style="background:${el.value}"></i>You picked ${el.value.toUpperCase()}`;
    }
  });
  document.addEventListener("change", (e) => {
    var _a, _b;
    const el = tgt(e), act = el.dataset.act;
    if (act === "sort") setParams({ sort: el.value === "relevance" ? "" : el.value });
    if (act === "mode") setParams({ mode: el.value === "hybrid" ? "" : el.value });
    if (act === "fin" && el.dataset.k) setParams({ [el.dataset.k]: el.value.trim() });
    if (act === "ddays") go("deadlines", { days: el.value });
    if (act === "rvBy") {
      S.rv = { ...S.rv, by: el.value, key: null };
      viewReview();
    }
    if (act === "accentPick") refreshAppearance();
    if (act === "rvhStatus" && S.rvh) {
      S.rvh.status = el.value;
      S.rvh.offset = 0;
      viewReviewHistory();
    }
    if (act === "rvhQ" && S.rvh) {
      S.rvh.q = el.value.trim();
      S.rvh.offset = 0;
      viewReviewHistory();
    }
    if (act === "rvhPick" && S.rvh) {
      const sel = (_a = S.rvh).sel ?? (_a.sel = /* @__PURE__ */ new Set()), id = Number(el.dataset.id);
      el.checked ? sel.add(id) : sel.delete(id);
      rvhBar();
    }
    if (act === "rvhAll" && S.rvh) {
      const sel = (_b = S.rvh).sel ?? (_b.sel = /* @__PURE__ */ new Set());
      S.rvh.rows.filter((r) => r.can_undo).forEach((r) => el.checked ? sel.add(r.id) : sel.delete(r.id));
      $$(".rvck[data-id]").forEach((ck) => {
        ck.checked = el.checked;
      });
      rvhBar();
    }
    if (act === "muQ") {
      const p = parseHash().params;
      go("music", { tab: p.tab || "albums", q: el.value.trim() });
    }
    if ((el.id === "scanCam" || el.id === "scanPick") && el.files?.length) {
      const fs = [...el.files];
      el.value = "";
      guard(() => scanUpload(fs));
    }
    if (el.id === "scanName" && S.scan) S.scan.name = el.value;
    if (el.id === "scanColor" && S.scan) S.scan.color = el.value === "1";
    if (act === "taxYear") go("taxes", { year: el.value });
    if (act === "offKind" && S.st) {
      S.st.values.offsite_kind = el.value;
      const b = $maybe("#offbox");
      if (b) b.outerHTML = offsiteHTML();
    }
    if (el.id === "cfgSecrets") {
      $("#cfgPhrase").hidden = !el.checked;
      if (el.checked) $("#cfgP1").focus();
    }
    const file = el.id === "cfgFile" ? el.files?.[0] : void 0;
    if (file) {
      const f = file;
      el.value = "";
      if (f.size > 5e6) {
        toast("That file is too big to be a OneNAS settings file");
        return;
      }
      f.text().then((text) => {
        S.cfgFile = { text, name: f.name, replace: false };
        cfgPreview();
      });
    }
    if (el.name === "cfgMode" && S.cfgFile) {
      S.cfgFile.replace = el.value === "replace";
      cfgPreview();
    }
    if (act === "actKind" || act === "actQ") {
      S.act[act === "actKind" ? "kind" : "q"] = el.value.trim();
      S.act.offset = 0;
      guard(() => actReload());
    }
    if (act === "propYear") go("properties", el.value ? { year: el.value } : {}, el.dataset.id ?? "");
    if (act === "rvSure") {
      const [a, b] = el.value.split("-").map(Number);
      S.rv.min = a;
      S.rv.max = b;
      S.rv.key = null;
      viewReview();
    }
    if (act === "rvKind") {
      S.rv.kind = el.value;
      S.rv.key = null;
      viewReview();
    }
    if (act === "rvSrc" || act === "rvQ") {
      S.rv[act === "rvSrc" ? "src" : "q"] = el.value.trim();
      S.rv.key = null;
      viewReview();
    }
    if (act === "bsort") {
      const { rest } = parseHash();
      go("browse", { sort: el.value }, rest);
    }
  });
  $("#qform").addEventListener("submit", (e) => {
    e.preventDefault();
    $("#q").blur();
    const q = $("#q").value.trim();
    const { route } = parseHash();
    route === "search" ? setParams({ q, sort: "", exact: "" }) : go("search", q ? { q } : {});
  });
  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
      e.preventDefault();
      $maybe(".palette") ? closePalette() : openPalette();
      return;
    }
    if ($maybe(".palette")) return paletteKey(e);
    if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName ?? "")) {
      e.preventDefault();
      $("#q").focus();
    }
    if (e.key === "Escape") {
      const pop = $maybe(".themepop");
      if (pop) {
        pop.remove();
        return;
      }
    }
    if (e.key === "Escape") {
      const m = $maybe(".modal-bg");
      if (m) m.remove();
      else if ($("#pv").classList.contains("open")) closePreview();
      else closeFacets();
    }
  });
  var A = {
    ...actions,
    ...actions3,
    ...actions21,
    ...actions4,
    ...actions12,
    ...actions13,
    ...actions2,
    ...actions11,
    ...actions14,
    ...actions7,
    ...actions22,
    ...actions23,
    ...actions15,
    ...actions10,
    ...actions16,
    ...actions17,
    ...actions19,
    ...actions18,
    ...actions9,
    ...actions6,
    ...actions8,
    ...actions5,
    ...actions20,
    ...actions24,
    closePv: () => closePreview(),
    // data-v carries the text itself; data-t names the element that holds it (a box or a <pre>)
    copyText: (el) => {
      if (el.dataset.v !== void 0) {
        const v2 = el.dataset.v;
        navigator.clipboard.writeText(v2).then(() => toast("Copied"), () => prompt("Copy this:", v2));
        return;
      }
      const t = $maybe("#" + (el.dataset.t ?? ""));
      if (!t) return;
      const v = t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement ? t.value : t.textContent ?? "";
      navigator.clipboard?.writeText(v).then(() => toast("Copied"), () => {
        if (t instanceof HTMLInputElement) t.select();
        toast("Press Cmd/Ctrl+C to copy");
      });
    },
    closeModal: (el) => el.closest(".modal-bg")?.remove(),
    goto: (el) => {
      location.hash = el.dataset.to ?? "";
    },
    scan: () => guard(async () => {
      await api("/api/scan", { method: "POST" });
      toast("Scan queued; the worker picks it up within a minute.");
    }),
    moreMenu: () => {
      const bg = document.createElement("div");
      bg.className = "modal-bg";
      bg.innerHTML = `<div class="modal"><div class="nav">${navItems().filter(([r]) => MORE.includes(r)).map(([r, l, ic]) => `<a href="#/${r}">${icon(ic)}${l}</a>`).join("")}</div>
      <h3>Saved searches</h3><div class="saved">${S.saved.map((s) => `<a href="javascript:void 0" data-act="runSaved" data-id="${s.id}">${icon("star")}${esc(s.name)}</a>`).join("") || '<div class="muted small">None yet.</div>'}</div></div>`;
      bg.onclick = (e) => {
        if (e.target === bg || tgtEl(e).closest("a[href]")) bg.remove();
      };
      document.body.appendChild(bg);
    }
  };

  // src/browse.ts
  async function viewBrowse(params, rest) {
    const path = rest || "";
    const sort = params.sort || "name";
    if (path && (S.locked || []).some((f) => path === f || path.startsWith(f + "/"))) return viewLocked(path);
    const d = await api(`/api/browse?path=${encodeURIComponent(path)}&sort=${sort}`);
    S.results = d.files;
    S.browsePath = path;
    const parts = path ? path.split("/") : [];
    const crumbs = [`<a href="#/browse">Home</a>`].concat(parts.map((p, i) => `<span class="muted">/</span><a href="#/browse/${parts.slice(0, i + 1).map(encodeURIComponent).join("/")}">${esc(p)}</a>`)).join("");
    view().innerHTML = `
    <div class="crumbs">${icon("folder")}${crumbs}</div>
    <div class="toolbar"><span class="muted">${d.folders.length} folders · ${d.files.length} files</span>
      <select data-act="bsort" aria-label="Sort">${["name", "newest", "oldest", "largest"].map((k) => `<option value="${k}" ${sort === k ? "selected" : ""}>${SORT_LABEL[k]}</option>`).join("")}</select>
      <span class="right row">${layoutButtons()}${path ? `<button class="sm" data-act="searchHere" data-path="${esc(path)}">${icon("search")}<span class="hide-sm">Search here</span></button>` : ""}${path && meRole() !== "limited" ? `<button class="sm" data-act="askHere" data-path="${esc(path)}">${icon("ask")}<span class="hide-sm">Ask</span></button>` : ""}${path && canShare() ? `<button class="sm" data-act="shareFolder" data-path="${esc(path)}">${icon("link")}<span class="hide-sm">Share</span></button>` : ""}${canManage() ? `<button class="sm" data-act="fsNewFolder">${icon("plus")}<span class="hide-sm">New folder</span></button><button class="sm" data-act="fsUpload">${icon("upload")}<span class="hide-sm">Upload</span></button>` : ""}</span></div>
    ${d.folders.length ? `<div class="folders">${d.folders.map((f) => {
      const fp = (path ? path + "/" : "") + f.name;
      return `<div class="folder ${f.locked ? "locked" : ""}" data-act="cd" data-path="${esc(fp)}">${icon(f.locked ? "lock" : "folder")}<div class="grow"><div>${esc(f.name)}</div><div class="meta">${f.locked ? "Locked" : `${f.files.toLocaleString()} files · ${fmtBytes(f.bytes)}`}</div></div>
        ${canManage() ? `<button class="x fmenu" data-act="folderMenu" data-path="${esc(fp)}" data-locked="${f.locked ? 1 : ""}" aria-label="More for ${esc(f.name)}">⋯</button>` : ""}</div>`;
    }).join("")}</div>` : ""}
    <div id="results">${d.files.length ? itemsHTML(d.files) : d.folders.length ? "" : `<div class="empty">${canManage() ? "Nothing here yet. Drop files on this page to upload them." : "Nothing indexed here yet."}</div>`}</div>
    <input type="file" id="fsFiles" multiple hidden>`;
    if (canManage()) dropUpload(view(), () => S.browsePath || "");
  }
  function dropUpload(el, where2) {
    el.ondragover = (e) => {
      if ([...e.dataTransfer?.types ?? []].includes("Files")) {
        e.preventDefault();
        el.classList.add("dropping");
      }
    };
    el.ondragleave = (e) => {
      if (e.target === el) el.classList.remove("dropping");
    };
    el.ondrop = (e) => {
      e.preventDefault();
      el.classList.remove("dropping");
      if (e.dataTransfer?.files.length) uploadFiles([...e.dataTransfer?.files ?? []], where2());
    };
  }
  async function uploadFiles(fs, path) {
    let done = 0;
    const failed = [];
    const t = document.createElement("div");
    t.className = "toast";
    document.body.appendChild(t);
    for (const f of fs) {
      t.textContent = `Uploading ${done + 1} of ${fs.length}: ${f.name}`;
      const r = await fetch(`/api/fs/upload?path=${encodeURIComponent(path)}&name=${encodeURIComponent(f.name)}`, { method: "POST", body: f, headers: { "Content-Type": "application/octet-stream" } });
      if (r.ok) done++;
      else {
        let m = r.statusText;
        try {
          m = (await r.json()).detail || m;
        } catch {
        }
        failed.push(`${f.name}: ${m}`);
      }
    }
    t.remove();
    toast(failed.length ? `Uploaded ${done}; couldn't upload ${failed.length} (${failed[0]})` : `Uploaded ${done} file${done === 1 ? "" : "s"}. They'll show up here once OneNAS reads them.`, 5e3);
    setTimeout(render, 2500);
  }
  var canManage = () => ["owner", "editor"].includes(meRole());
  async function pickFolder(title, start = "") {
    const all = await api("/api/folders?depth=4");
    const list = (Array.isArray(all) ? all : all.folders) || [];
    const names = list.map((f) => typeof f === "string" ? f : f.path || f.name || "").filter(Boolean);
    return new Promise((resolve) => {
      const bg = document.createElement("div");
      bg.className = "modal-bg";
      bg.innerHTML = `<div class="modal" style="max-width:480px"><h3 style="margin-top:0">${esc(title)}</h3>
      <input id="pfq" placeholder="Type to find a folder" value="${esc(start)}" autocomplete="off"><div class="list pflist" id="pfl"></div>
      <div class="row" style="justify-content:flex-end;margin-top:10px"><button id="pfx">Cancel</button></div></div>`;
      document.body.appendChild(bg);
      const draw = () => {
        const q = $("#pfq").value.trim().toLowerCase();
        const hits = ["", ...names].filter((n) => !q || n.toLowerCase().includes(q)).slice(0, 60);
        $("#pfl").innerHTML = hits.map((n) => `<a class="it" href="javascript:void 0" data-p="${esc(n)}">${icon("folder")}<span class="grow">${esc(n || "Top of the NAS")}</span></a>`).join("");
      };
      draw();
      $("#pfq").oninput = draw;
      $("#pfq").focus();
      $("#pfl").onclick = (e) => {
        const a = e.target.closest("[data-p]");
        if (!a) return;
        bg.remove();
        resolve(a.dataset.p ?? "");
      };
      $("#pfx").onclick = () => {
        bg.remove();
        resolve(null);
      };
    });
  }
  async function viewLocked(path) {
    let d;
    try {
      d = await api(`/api/locked/list?path=${encodeURIComponent(path)}`);
    } catch (e) {
      view().innerHTML = `<div class="lockgate">${icon("lock")}<h2>${esc(path.split("/").pop())} is locked</h2>
      <p class="muted">Enter your password to open locked folders in this browser for 10 minutes. What's inside isn't indexed, searched or shared.</p>
      <form id="lkf" class="row" style="justify-content:center"><input type="password" id="lkpw" autocomplete="current-password" placeholder="Password" style="max-width:260px"><button class="primary">Open</button></form></div>`;
      $("#lkpw").focus();
      $("#lkf").onsubmit = (ev) => {
        ev.preventDefault();
        guard(async () => {
          await api("/api/locked/open", { method: "POST", body: { password: $("#lkpw").value } });
          viewLocked(path);
        });
      };
      return;
    }
    const parts = path.split("/");
    const crumbs = [`<a href="#/browse">Home</a>`].concat(parts.map((p, i) => `<span class="muted">/</span><a href="#/browse/${parts.slice(0, i + 1).map(encodeURIComponent).join("/")}">${esc(p)}</a>`)).join("");
    const url = (f) => `/api/locked/file?path=${encodeURIComponent(f.path)}`;
    view().innerHTML = `<div class="crumbs">${icon("lock")}${crumbs}</div>
    <div class="toolbar"><span class="muted">${d.folders.length} folders · ${d.files.length} files · open for 10 minutes</span><span class="right"><button class="sm" data-act="lockClose">Lock now</button></span></div>
    ${d.folders.length ? `<div class="folders">${d.folders.map((f) => `<div class="folder" data-act="cd" data-path="${esc(path + "/" + f.name)}">${icon("folder")}<div class="grow">${esc(f.name)}</div></div>`).join("")}</div>` : ""}
    <div class="list">${d.files.map((f) => `<div class="it"><div class="grow"><a class="name" href="${url(f)}" target="_blank" rel="noopener">${esc(f.name)}</a><div class="path">${fmtBytes(f.size)} · ${new Date(f.mtime * 1e3).toLocaleDateString()}</div></div>
      <a class="small" href="${url(f)}&download=true">Download</a></div>`).join("") || `<div class="empty">Nothing here.</div>`}</div>`;
  }
  var actions21 = {
    layout: (el) => {
      S.layout = el.dataset.v || "list";
      ls("layout", S.layout);
      rerenderItems();
    },
    cd: (el) => {
      closePreview();
      go("browse", {}, el.dataset.path);
    },
    searchHere: (el) => go("search", { folder: el.dataset.path }),
    fsNewFolder: () => guard(async () => {
      const n = prompt("Name the new folder");
      if (!n || !n.trim()) return;
      await api("/api/fs/folder", { method: "POST", body: { path: S.browsePath || "", name: n.trim() } });
      render();
    }),
    fsUpload: () => {
      const i = $("#fsFiles");
      i.onchange = () => {
        const fs = [...i.files ?? []];
        i.value = "";
        if (fs.length) uploadFiles(fs, S.browsePath || "");
      };
      i.click();
    },
    fsRenameItem: (el) => guard(async () => {
      const n = prompt("Rename to", el.dataset.name);
      if (!n || n.trim() === el.dataset.name) return;
      await api("/api/fs/rename", { method: "POST", body: { item_id: Number(el.dataset.id), name: n.trim() } });
      toast("Renamed. Undo it from History.");
      closePreview();
      render();
    }),
    fsRenameFolder: (el) => guard(async () => {
      const old = (el.dataset.path ?? "").split("/").pop(), n = prompt("Rename the folder to", old);
      if (!n || n.trim() === old) return;
      await api("/api/fs/rename", { method: "POST", body: { path: el.dataset.path, name: n.trim() } });
      render();
    }),
    fsMoveFolder: (el) => guard(async () => {
      const to = await pickFolder(`Move ${(el.dataset.path ?? "").split("/").pop()} to…`);
      if (to === null) return;
      const r = await api("/api/fs/move", { method: "POST", body: { folders: [el.dataset.path], to } });
      toast(r.errors.length ? r.errors[0] : "Moved");
      render();
    }),
    fsMoveSel: () => guard(async () => {
      const to = await pickFolder(`Move ${S.sel.size} file${S.sel.size === 1 ? "" : "s"} to…`, S.browsePath || "");
      if (to === null) return;
      const r = await api("/api/fs/move", { method: "POST", body: { item_ids: [...S.sel], to } });
      toast(`Moved ${r.moved}${r.errors.length ? `; ${r.errors.length} couldn't move` : ""}. Undo it from History.`, 4e3);
      S.sel.clear();
      updateBulk();
      render();
    }),
    fsTrashItem: (el) => guard(async () => {
      if (!confirm("Move this file to the Trash? You can put it back from the Trash.")) return;
      await api("/api/fs/trash", { method: "POST", body: { item_ids: [Number(el.dataset.id)] } });
      toast("In the Trash");
      closePreview();
      render();
    }),
    fsTrashSel: () => guard(async () => {
      if (!confirm(`Move ${S.sel.size} file${S.sel.size === 1 ? "" : "s"} to the Trash? You can put them back from the Trash.`)) return;
      const r = await api("/api/fs/trash", { method: "POST", body: { item_ids: [...S.sel] } });
      toast(`${r.trashed} in the Trash`);
      S.sel.clear();
      updateBulk();
      render();
    }),
    fsTrashFolder: (el) => guard(async () => {
      if (!confirm(`Move the folder ${el.dataset.path} and everything in it to the Trash? You can put it back from the Trash.`)) return;
      const r = await api("/api/fs/trash", { method: "POST", body: { folders: [el.dataset.path] } });
      toast(r.errors.length ? r.errors[0] : "In the Trash");
      render();
    }),
    lockFolder: (el) => guard(async () => {
      if (!confirm(`Lock ${el.dataset.path}?

OneNAS will forget everything it indexed inside it (it won't be in search, Ask, Home or alerts), turn off its share links, and ask for your password to open it. The files themselves don't change.`)) return;
      const r = await api("/api/locked", { method: "POST", body: { path: el.dataset.path } });
      S.locked = r.folders;
      toast(`Locked. OneNAS forgot ${r.forgot} indexed file${r.forgot === 1 ? "" : "s"} inside.`, 4500);
      render();
    }),
    unlockFolder: (el) => guard(async () => {
      const pw = askPassword(`Stop locking ${el.dataset.path}? OneNAS will index it again.`);
      if (!pw) return;
      const r = await api("/api/locked/remove", { method: "POST", body: { path: el.dataset.path, password: pw } });
      S.locked = r.folders;
      render();
    }),
    lockClose: () => guard(async () => {
      await api("/api/locked/close", { method: "POST" });
      render();
    })
  };

  // src/ask.ts
  S.chat = [];
  var EXAMPLES = ["When does my car insurance renew?", "How much did I pay for electricity last year?", "Which warranties expire in the next 3 months?", "Find the manual for the dishwasher"];
  async function viewAsk(params = {}) {
    if (params.folder !== void 0 && params.folder !== S.askFolder) {
      S.askFolder = params.folder || "";
      S.chat = [];
    }
    const f0 = S.askFolder || "";
    view().innerHTML = `<div class="chat"><div class="askscope">${f0 ? `<span class="chip">${icon("folder")} Only in <b>${esc(f0)}</b> <a href="javascript:void 0" data-act="askAll" aria-label="Ask about everything">✕</a></span>` : `<a href="javascript:void 0" class="small muted" data-act="askPick">${icon("folder")} Ask about one folder…</a>`}</div><div id="chatlog" class="chatlog"></div>
    <form id="askform" class="askbar"><textarea id="askq" rows="1" placeholder="${f0 ? `Ask about ${esc(f0.split("/").pop())}…` : "Ask about your files…"}" enterkeyhint="send"></textarea><button class="primary">Ask</button></form></div>`;
    renderChat();
    const f = $("#askform"), q = $("#askq");
    q.onkeydown = (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        f.requestSubmit();
      }
    };
    f.onsubmit = (e) => {
      e.preventDefault();
      const t = q.value.trim();
      if (!t || S.asking) return;
      q.value = "";
      sendAsk(t);
    };
    if (!isPhone()) q.focus();
  }
  function fmtAnswer(m) {
    if (m.pending && !m.content && !m.error) return '<span class="muted">Searching your files…</span>';
    let h = esc(m.content || "").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>").replace(/\[(\d+)\]/g, (x, n) => {
      const s = (m.sources || []).find((s2) => s2.n === Number(n));
      return s ? `<a href="javascript:void 0" class="cite" data-act="open" data-id="${s.id}">[${n}]</a>` : x;
    });
    if (m.error) h += `<div class="err small">${esc(m.error)}</div>`;
    return h;
  }
  function totalsHTML(t) {
    if (!t.n) return `<div class="asktot muted small">No documents with an amount mention ${esc(t.words.join(" and "))}${t.years.length ? ` in ${t.years.join(", ")}` : ""}.</div>`;
    const yrs = Object.entries(t.by_year);
    return `<details class="asktot"><summary><b>${money(t.sum)}</b> across ${t.n.toLocaleString()} document${t.n === 1 ? "" : "s"} mentioning ${esc(t.words.join(" and "))}${t.years.length ? ` in ${t.years.join(", ")}` : ""}${t.capped ? " (first 500)" : ""}
      ${yrs.length > 1 ? `<span class="muted small"> · ${yrs.map(([y, v]) => `${y === "null" ? "no date" : y}: ${money(v)}`).join(" · ")}</span>` : ""}</summary>
    <table class="small">${t.items.map((i) => `<tr><td>${i.date ? fmtDate(i.date + "T00:00:00") : ""}</td><td><a href="javascript:void 0" data-act="open" data-id="${i.id}">${esc(i.title)}</a></td><td class="num">${money(i.amount)}</td></tr>`).join("")}
    ${t.n > t.items.length ? `<tr><td colspan="3" class="muted">…and ${t.n - t.items.length} more</td></tr>` : ""}</table></details>`;
  }
  function renderChat() {
    const log = $("#chatlog");
    if (!log) return;
    if (!S.chat.length) {
      log.innerHTML = `<div class="empty"><h2>Ask your files</h2><p>Answers come only from your own indexed files, with links to the sources.</p>
      <div class="chips" style="justify-content:center;margin-top:12px">${EXAMPLES.map((x) => `<button class="sm" data-act="askEx">${esc(x)}</button>`).join("")}</div></div>`;
      return;
    }
    log.innerHTML = S.chat.map((m) => m.role === "user" ? `<div class="msg me">${esc(m.content)}</div>` : `<div class="msg ai">${fmtAnswer(m)}${m.totals ? totalsHTML(m.totals) : ""}${m.sources && m.sources.length ? `<div class="srcs">${m.sources.map((s) => `<a href="javascript:void 0" class="src" data-act="open" data-id="${s.id}"><b>${s.n}</b> ${esc(s.title)}</a>`).join("")}</div>` : ""}</div>`).join("") + `<div class="row" style="justify-content:center"><button class="sm ghost" data-act="askClear">New conversation</button></div>`;
    window.scrollTo(0, document.body.scrollHeight);
  }
  async function sendAsk(text) {
    S.chat.push({ role: "user", content: text });
    const a = { role: "assistant", content: "", sources: [], pending: true };
    const history = S.chat.filter((m) => !m.error).map(({ role, content }) => ({ role, content }));
    S.chat.push(a);
    S.asking = true;
    renderChat();
    try {
      const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages: history, folder: S.askFolder || void 0 }) });
      if (r.status === 401) {
        location.href = "/login";
        return;
      }
      if (!r.ok) a.error = (await r.json().catch(() => ({}))).detail || r.statusText;
      else {
        const rd = need(r.body, "The answer").getReader(), dec = new TextDecoder();
        let buf = "";
        for (; ; ) {
          const { value, done } = await rd.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let i;
          while ((i = buf.indexOf("\n")) >= 0) {
            const line = buf.slice(0, i);
            buf = buf.slice(i + 1);
            if (!line.trim()) continue;
            const d = JSON.parse(line);
            if (d.sources) a.sources = d.sources;
            if (d.totals) a.totals = d.totals;
            if (d.t) a.content += d.t;
            if (d.error) a.error = d.error;
            if (parseHash().route === "ask") renderChat();
          }
        }
      }
    } catch (e) {
      a.error = errText(e);
    }
    a.pending = false;
    S.asking = false;
    if (parseHash().route === "ask") renderChat();
  }
  var actions23 = {
    askEx: (el) => sendAsk(el.textContent),
    askClear: () => {
      S.chat = [];
      renderChat();
    },
    askAll: () => {
      S.askFolder = "";
      S.chat = [];
      go("ask");
    },
    askPick: () => guard(async () => {
      const f = await pickFolder("Ask about which folder?");
      if (f === null) return;
      go("ask", { folder: f });
    }),
    askHere: (el) => go("ask", { folder: el.dataset.path })
  };

  // src/taxes.ts
  async function viewTaxes(params) {
    const y = Number(params.year) || (/* @__PURE__ */ new Date()).getFullYear() - ((/* @__PURE__ */ new Date()).getMonth() < 9 ? 1 : 0);
    const d = await api(`/api/taxes/${y}`);
    view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Taxes</h2><select data-act="taxYear" aria-label="Tax year">${Array.from({ length: 8 }, (_, i) => (/* @__PURE__ */ new Date()).getFullYear() - i).map((v) => `<option ${v === y ? "selected" : ""}>${v}</option>`).join("")}</select>
      <span class="right"><a class="btn primary sm" href="/api/taxes/${y}/zip" download>${icon("download")} Download tax pack</a></span></div>
    <p class="muted small">Your ${y} tax documents in one place: forms (which usually arrive early the next year), property tax, donations and more, plus each rental's income and expenses. The download is a zip for your accountant with a README. It's a starting point, not tax advice: check it before using it.</p>
    ${d.missing.length ? `<div class="card note" style="margin-bottom:14px"><b>Not found yet for ${y}</b> <span class="muted small">(they came for ${y - 1})</span>
      <ul class="small" style="margin:8px 0 0 18px;padding:0">${d.missing.map((m) => `<li>${esc(m.label.split(" (")[0])}${m.from ? ` from <b>${esc(m.from)}</b>` : ""} <a href="javascript:void 0" data-act="open" data-id="${m.last_year}">last year's</a></li>`).join("")}</ul></div>` : ""}
    ${d.rentals.length ? `<h3>Rental properties</h3><div class="list">${d.rentals.map((p) => `<a class="it" href="#/properties/${p.id}"><div class="tn"><span class="tnicon">${icon("house")}</span></div><div class="grow"><div class="name">${esc(p.name)}</div>
      <div class="path">Income ${money(p.income)} · expenses ${money(p.expenses)} · net ${money(p.net)}</div></div></a>`).join("")}</div>` : ""}
    ${d.groups.length ? d.groups.map((g) => `<h3>${esc(g.label)} <span class="muted small">${g.docs.length}</span></h3><div class="list">${g.docs.map((x) => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${esc(x.title || x.name)}</div>
      <div class="path">${[x.correspondent, x.doc_date, x.amount != null ? money(x.amount) : ""].filter(Boolean).map(esc).join(" · ")}</div></div></div>`).join("")}</div>`).join("") : `<div class="empty">No ${y} tax documents found yet. W-2s, 1099s and 1098s show up here once OneNAS has read them.</div>`}`;
  }

  // src/router.ts
  var NAV = [
    ["home", "Home", "home"],
    ["search", "Search", "search"],
    ["ask", "Ask", "ask"],
    ["browse", "Browse", "folder"],
    ["scan", "Scan", "camera"],
    ["photos", "Photos", "photo"],
    ["deadlines", "Coming up", "cal"],
    ["properties", "Properties", "house"],
    ["taxes", "Taxes", "taxes"],
    ["inventory", "Inventory", "box"],
    ["review", "Review", "review"],
    ["dupes", "Duplicates", "dupes"],
    ["similar", "Similar photos", "similar"],
    ["rules", "Rules", "rules"],
    ["history", "History", "history"],
    ["trash", "Trash", "trash"],
    ["analytics", "Analytics", "chart"],
    ["status", "Status", "status"]
  ];
  var MORE = ["home", "photos", "videos", "map", "music", "deadlines", "properties", "taxes", "inventory", "dupes", "similar", "rules", "history", "trash", "analytics", "status"];
  var ROLE_NAV = {
    owner: [],
    limited: ["search", "browse"],
    viewer: ["home", "search", "ask", "browse", "photos", "videos", "map", "music", "deadlines", "properties", "taxes", "inventory"],
    editor: ["home", "search", "ask", "browse", "scan", "photos", "videos", "map", "music", "deadlines", "properties", "taxes", "inventory", "review", "dupes", "similar", "history", "trash"]
  };
  var meRole = () => {
    const m = S.cfg && S.cfg.me;
    return !m || m.owner ? "owner" : m.folders.length ? "limited" : m.role;
  };
  function navItems() {
    const role = meRole();
    return navAll().filter(([r]) => role === "owner" || ROLE_NAV[role].includes(r));
  }
  function navAll() {
    const out = [];
    for (const n of NAV) {
      out.push(n);
      if (n[0] === "photos") {
        if (S.cfg.media_tabs !== "together") out.push(["videos", "Videos", "video"]);
        out.push(["map", "Map", "map"]);
        if (S.cfg.music_menu !== false) out.push(["music", "Music", "music"]);
      }
    }
    return out;
  }
  function parseHash() {
    const h = location.hash.replace(/^#\/?/, "");
    const [path, qs2] = h.split("?");
    const parts = (path || "home").split("/");
    return { route: parts[0] || "home", rest: decodeURIComponent(parts.slice(1).join("/")), params: Object.fromEntries(new URLSearchParams(qs2 || "")) };
  }
  function go(route, params = {}, rest = "") {
    const qs2 = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null).map(([k, v]) => [k, String(v)])).toString();
    const h = `#/${route}${rest ? "/" + rest.split("/").map(encodeURIComponent).join("/") : ""}${qs2 ? "?" + qs2 : ""}`;
    if (location.hash === h) render();
    else location.hash = h;
  }
  function setParams(patch) {
    go("search", { ...S.params, ...patch });
  }
  async function renderSideFoot() {
    const el = $("#sidefoot");
    if (!el) return;
    if (meRole() !== "owner") {
      el.innerHTML = `<div class="sfstat"><span class="dot"></span>${esc(S.cfg.me?.name)}<a class="right small" href="javascript:void 0" data-act="signOut">Sign out</a></div>`;
      return;
    }
    const d = await api("/api/sidebar").catch(() => null);
    if (!d) {
      el.innerHTML = `<div class="sfstat"><span class="dot off"></span>Can't reach OneNAS</div>`;
      return;
    }
    const b = d.backup, bad = b.state === "off" || b.state === "failed";
    const ago2 = b.day ? (() => {
      const h = (Date.now() - (/* @__PURE__ */ new Date(`${b.day}T${b.time}`)).getTime()) / 36e5;
      return h < 1 ? "just now" : h < 24 ? `${Math.round(h)}h ago` : `${Math.round(h / 24)}d ago`;
    })() : "";
    const stale = b.day && (Date.now() - (/* @__PURE__ */ new Date(`${b.day}T${b.time}`)).getTime()) / 864e5 > 2;
    const pct2 = d.disk ? Math.min(100, d.disk.used / d.disk.total * 100) : 0;
    el.innerHTML = `${d.disk || b ? `<div class="sfcard">
      ${d.disk ? `<a class="sfdisk" href="#/analytics"><b>Storage space</b><span>${fmtBytes(d.disk.used)} of ${fmtBytes(d.disk.total)} used</span>
        <span class="sfbar ${pct2 > 90 ? "full" : ""}"><i style="width:${pct2.toFixed(1)}%"></i></span></a>` : ""}
      <a class="sfbk ${bad || stale ? "warn" : ""}" href="#/status">${icon(bad || stale ? "cloudoff" : "cloud")}<span>${esc(b.label)}${ago2 ? ` <span class="muted">${ago2}</span>` : ""}</span>${bad ? '<span class="sfgo">Set up ›</span>' : ""}</a>
    </div>` : ""}
    <div class="sfstat"><span class="dot ${d.ai_ok ? "" : "warn"}"></span>${d.ai_ok ? "Online" : "Online · AI offline"}<span class="right muted">v${esc(d.version)}</span></div>`;
  }
  function renderNav(route) {
    $("#nav").innerHTML = navItems().map(([r, label, ic]) => `<a href="#/${r}" class="${r === route || r === "settings" && route === "setup" ? "on" : ""}">${icon(ic)}${label}${r === "review" && S.pending ? `<span class="badge">${S.pending}</span>` : ""}${r === "deadlines" && S.due ? `<span class="badge">${S.due}</span>` : ""}</a>`).join("");
    const tabs = [["search", "Search", "search"], ["ask", "Ask", "ask"], ["browse", "Browse", "folder"], ["review", "Review", "review"], ["more", "More", "more"]];
    $("#tabbar").innerHTML = tabs.map(([r, label, ic]) => {
      const on = r === route || r === "more" && MORE.includes(route);
      return `<a href="${r === "more" ? "javascript:void 0" : "#/" + r}" ${r === "more" ? 'data-act="moreMenu"' : ""} class="${on ? "on" : ""}">${icon(ic)}${label}${r === "review" && S.pending ? `<span class="badge">${S.pending}</span>` : ""}</a>`;
    }).join("");
    $("#filterBtn").innerHTML = icon("filter");
    $("#themeBtn").innerHTML = icon("palette");
    $("#setBtn").innerHTML = icon("gear");
    $("#setBtn").classList.toggle("on", route === "settings" || route === "setup" || route === "me");
    $("#setBtn").setAttribute("href", meRole() === "owner" ? "#/settings" : "#/me");
    $("#setBtn").setAttribute("title", meRole() === "owner" ? "Settings" : "Your account");
    refreshUpdatePill();
    $("#filterBtn").classList.toggle("hidden", route !== "search");
  }
  function renderSaved() {
    $("#saved").innerHTML = S.saved.length ? S.saved.map((s) => `<a href="javascript:void 0" data-act="runSaved" data-id="${s.id}">${icon("star")}<span class="grow">${esc(s.name)}</span><button class="x bell ${s.watch ? "on" : ""}" data-act="watchSaved" data-id="${s.id}" aria-pressed="${s.watch ? "true" : "false"}" aria-label="${s.watch ? "Stop alerts for new matches" : "Alert me when something new matches"}" title="${s.watch ? "Alerts on for new matches" : "Alert me when something new matches"}">${icon("bell")}</button><button class="x" data-act="delSaved" data-id="${s.id}" aria-label="Delete">${icon("x")}</button></a>`).join("") : `<div class="muted small" style="padding:0 10px">Save a search to pin it here.</div>`;
  }
  async function render() {
    const { route, rest, params } = parseHash();
    closeFacets();
    $(".popmenu")?.remove();
    if (route !== "search") $("#q").value = "";
    renderNav(route);
    S.sel.clear();
    S.selecting = false;
    updateBulk();
    window.scrollTo(0, 0);
    if (meRole() !== "owner" && !["me", "search"].includes(route) && !ROLE_NAV[meRole()].includes(route)) {
      location.hash = meRole() === "limited" ? "#/browse" : "#/home";
      return;
    }
    const pages = { me: viewMe, scan: viewScan, trash: viewTrash, taxes: viewTaxes, inventory: viewInventory, similar: viewSimilar, home: viewHome, music: viewMusic, properties: viewProperties, search: viewSearch, ask: viewAsk, browse: viewBrowse, photos: (p) => viewPhotos({ ...p, kind: S.cfg.media_tabs === "together" ? p.kind || "" : "photos" }), videos: (p) => viewPhotos({ ...p, kind: "videos" }), map: viewMap, analytics: viewAnalytics, deadlines: viewDeadlines, review: viewReview, dupes: viewDupes, rules: viewRules, history: viewHistory, status: viewStatus, settings: viewSettings, setup: viewSettings };
    const fn = pages[route] ?? viewSearch;
    await guard(() => fn(params, rest));
  }

  // src/analytics.ts
  var GROUP_SLOT = { "Your files": 1, "Photo library": 2, "Backups": 3, "Apps (Docker)": 4, "Recycle bin": 5, "System & other": 6 };
  var ago = (t) => {
    if (!t) return "never";
    const s = (Date.now() - (typeof t === "number" ? t * 1e3 : new Date(t).getTime())) / 1e3;
    return s < 3600 ? `${Math.max(1, Math.round(s / 60))} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : Math.round(s / 86400) === 1 ? "1 day ago" : `${Math.round(s / 86400)} days ago`;
  };
  var pct = (a, b) => b ? a / b * 100 : 0;
  function vizCard(title, sub, body, tableRows, cols = []) {
    const id = "t" + Math.random().toString(36).slice(2, 8);
    return `<div class="card viz"><div class="viz-head"><div><b>${title}</b>${sub ? `<div class="small muted">${sub}</div>` : ""}</div>
    ${tableRows ? `<button class="sm ghost" data-act="vizTable" data-t="${id}">Table</button>` : ""}</div>${body}
    ${tableRows ? `<div class="viz-table hidden" id="${id}"><table><tr>${cols.map((c) => `<th>${c}</th>`).join("")}</tr>${tableRows.map((r) => `<tr>${r.map((v, i) => `<td class="${i ? "num" : ""}">${v}</td>`).join("")}</tr>`).join("")}</table></div>` : ""}</div>`;
  }
  function hbars(rows) {
    const max = Math.max(1, ...rows.map((r) => Number(r.value)));
    return `<div class="hbars">${rows.map((r) => `<div class="hb" tabindex="0" data-tip="${esc(r.tip || "")}">
      <div class="hb-l" title="${esc(r.label)}">${r.href ? `<a href="${r.href}">${esc(r.label)}</a>` : esc(r.label)}</div>
      <div class="hb-t"><i style="width:${Math.max(0.6, Number(r.value) / max * 100)}%"></i><span>${esc(r.text)}</span></div></div>`).join("")}</div>`;
  }
  function segbar(groups, total) {
    const parts = groups.filter((g) => g.bytes > 0);
    const free = Math.max(0, total - parts.reduce((t, g) => t + g.bytes, 0));
    const all = [...parts, ...free ? [{ name: "Free", bytes: free, free: true }] : []];
    return `<div class="segbar">${all.map((g) => {
      const p = pct(g.bytes, total);
      return `<i class="${g.free ? "free" : "s" + GROUP_SLOT[g.name]}" style="flex-grow:${g.bytes}" tabindex="0" data-tip="${esc(`${g.name}: ${fmtBytes(g.bytes)} (${p.toFixed(1)}%)`)}">${p >= 9 ? `<span>${Math.round(p)}%</span>` : ""}</i>`;
    }).join("")}</div>
    <div class="seglegend">${all.map((g) => `<span><b class="sw ${g.free ? "free" : "s" + GROUP_SLOT[g.name]}"></b>${esc(g.name)} <span class="muted">${fmtBytes(g.bytes)}</span></span>`).join("")}</div>`;
  }
  function columns(rows) {
    const max = Math.max(1, ...rows.map((r) => r.value));
    const every = Math.ceil(rows.length / 12);
    return `<div class="cols">${rows.map((r, i) => `<div class="col" tabindex="0" data-tip="${esc(r.tip)}"><div class="col-t"><i style="height:${Math.max(1, r.value / max * 100)}%"></i></div>
    <div class="col-l">${i % every === 0 || i === rows.length - 1 ? esc(r.label) : ""}</div></div>`).join("")}</div>`;
  }
  function lineChart(points) {
    const W = 600, H = 180, P = { l: 52, r: 12, t: 10, b: 22 };
    const xs = points.map((p) => +p.x), ys = points.map((p) => p.y);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y1 = Math.max(...ys) * 1.05, y0 = 0;
    const X = (v) => P.l + (v - x0) / Math.max(1, x1 - x0) * (W - P.l - P.r), Y = (v) => H - P.b - (v - y0) / Math.max(1, y1 - y0) * (H - P.t - P.b);
    const d = points.map((p, i) => `${i ? "L" : "M"}${X(+p.x).toFixed(1)},${Y(p.y).toFixed(1)}`).join("");
    const ticks = [0, 0.5, 1].map((f) => y0 + f * (y1 - y0));
    return `<svg class="line" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" data-pts='${JSON.stringify(points.map((p) => [X(+p.x), Y(p.y), p.x.toLocaleDateString(), fmtBytes(p.y)]))}'>
    ${ticks.map((t) => `<line class="grid" x1="${P.l}" x2="${W - P.r}" y1="${Y(t)}" y2="${Y(t)}"/><text class="ax" x="${P.l - 6}" y="${Y(t) + 4}" text-anchor="end">${fmtBytes(t)}</text>`).join("")}
    <path class="area" d="${d}L${X(x1)},${Y(0)}L${X(x0)},${Y(0)}Z"/><path class="ln" d="${d}"/>
    <text class="ax" x="${P.l}" y="${H - 4}">${points[0].x.toLocaleDateString()}</text><text class="ax" x="${W - P.r}" y="${H - 4}" text-anchor="end">${points[points.length - 1].x.toLocaleDateString()}</text>
    <line class="xh hidden" y1="${P.t}" y2="${H - P.b}"/><circle class="dot hidden" r="4.5"/></svg>`;
  }
  function statusChip(b) {
    if (!b.status) return `<span class="small muted">changed ${ago(b.last)}</span>`;
    const [ic, word] = { good: ["✓", "Up to date"], warning: ["!", "Getting old"], serious: ["✕", "Overdue"] }[b.status];
    return `<span class="chipst ${b.status}"><b>${ic}</b>${word} · last ${ago(b.last)}</span>`;
  }
  var BACKUP_ICON = { "Time Machine": "🕘", "Windows File History": "🪟", "Windows system image": "🪟", "iPhone / iPad": "📱", "Carbon Copy Cloner": "🧬", "Folder backup": "🗂️" };
  async function viewAnalytics() {
    renderNav("analytics");
    view().innerHTML = `<div class="empty">Crunching numbers…</div>`;
    const a = await api("/api/analytics");
    const ix = a.index, v = a.volume, t = ix.totals;
    const disk = v && v.disk;
    const hero = disk ? (() => {
      const used = pct(disk.used, disk.total);
      return `<div class="card viz hero"><div class="row wrap" style="justify-content:space-between;align-items:flex-end;gap:12px">
        <div><div class="muted small">Used on this NAS</div><div class="hero-n">${fmtBytes(disk.used)}</div>
          <div class="muted">of ${fmtBytes(disk.total)} · <b>${fmtBytes(disk.free)}</b> free</div></div>
        <div class="small muted" style="text-align:right">${a.running ? "Measuring now…" : `Measured ${ago(v.at)}${v.seconds ? ` in ${Math.round(v.seconds / 60) || "<1"} min` : ""}`}<br>
          <button class="sm" data-act="anScan" ${a.running ? "disabled" : ""}>Measure again</button></div></div>
        <div class="meter ${used > 90 ? "serious" : used > 80 ? "warning" : ""}" tabindex="0" data-tip="${used.toFixed(1)}% used"><i style="width:${used}%"></i></div>
        ${used > 80 ? `<div class="small" style="margin-top:6px"><span class="chipst ${used > 90 ? "serious" : "warning"}"><b>!</b>${used > 90 ? "Almost full" : "Getting full"}</span></div>` : ""}
        <h3 style="margin:18px 0 8px">What's using the space</h3>${segbar(v.groups, disk.total)}
        ${!v.whole_volume ? `<div class="small muted" style="margin-top:8px">Only your OneNAS folder is measured. Update OneNAS (it adds a read-only view of the whole volume) to include Immich, apps and backups stored elsewhere.</div>` : ""}
        ${v.truncated ? `<div class="small muted" style="margin-top:8px">The volume is very large, so this measurement stopped early; numbers are a lower bound.</div>` : ""}</div>`;
    })() : `<div class="card viz hero"><b>Measuring your NAS…</b><div class="small muted" style="margin-top:4px">The first full measurement runs in the background and can take a while on a big NAS. Indexed files are shown below in the meantime.</div>
        <button class="sm" style="margin-top:8px" data-act="anScan" ${a.running ? "disabled" : ""}>${a.running ? "Measuring…" : "Measure now"}</button></div>`;
    const c = ix.cleanup;
    const tiles = [
      ["Indexed files", Number(t.files).toLocaleString(), fmtBytes(t.bytes)],
      ["Duplicates", fmtBytes(c.duplicates.bytes), `${Number(c.duplicates.files).toLocaleString()} extra copies`, "#/dupes"],
      ["Recycle bin", v ? fmtBytes(v.recycle) : "–", "deleted, not yet emptied"],
      ["Backups", v ? String(v.backups.length) : "–", v && v.backups.length ? fmtBytes(v.backups.reduce((s, b) => s + b.bytes, 0)) : "none found"]
    ].map(([k, val, sub, href]) => `<div class="card stat"><div class="muted">${k}</div><div class="v">${val}</div><div class="muted small">${href ? `<a href="${href}">${sub}</a>` : sub}</div></div>`).join("");
    const backups = v && v.backups.length ? `<div class="card viz"><div class="viz-head"><div><b>Backups</b><div class="small muted">Found on the NAS. Scheduled backups older than ${a.backup_warn_days} days are flagged.</div></div></div>
      ${v.backups.map((b) => `<div class="bk"><div class="bk-i">${BACKUP_ICON[b.kind] || "🗂️"}</div><div class="grow" style="min-width:0"><b>${esc(b.name)}</b> <span class="muted small">${esc(b.kind)}${b.snapshots ? ` · ${b.snapshots} backups kept` : ""}</span>
        <div class="small muted ellip" title="${esc(b.path)}">${esc(b.path)}</div></div><div style="text-align:right"><div><b>${fmtBytes(b.bytes)}</b></div>${statusChip(b)}</div></div>`).join("")}</div>` : v ? `<div class="card viz"><b>Backups</b><div class="small muted" style="margin-top:4px">No backups found on this NAS. Mac Time Machine, Windows File History, iPhone backups and folders named "Backup" show up here automatically. To back up a Mac: on the NAS, turn on Time Machine for a shared folder; on the Mac, System Settings → General → Time Machine → Add Backup Disk.</div></div>` : "";
    const cleanup = [
      [c.duplicates.bytes, "Duplicate files", `${Number(c.duplicates.files).toLocaleString()} extra copies of files you already have`, "#/dupes", "Review duplicates"],
      [v ? v.recycle : 0, "Recycle bin", "Files deleted over the network but still taking space", "", ""],
      [c.installers.bytes, "Installers and disk images", `${Number(c.installers.files).toLocaleString()} .dmg, .exe, .iso and similar files`, "#/search?ext=" + encodeURIComponent(".dmg,.pkg,.exe,.msi,.iso"), "Show them"],
      [c.big_videos.bytes, "Large videos (over 1 GB)", `${Number(c.big_videos.files).toLocaleString()} videos`, "#/search?kind=video&sort=size", "Show them"],
      [c.old.bytes, "Not changed in 5+ years", `${Number(c.old.files).toLocaleString()} files: good candidates for an archive drive`, "", ""],
      [v ? v.thumb_cache : 0, "Thumbnail caches", "Made by the NAS's own apps; safe, rebuilt if removed", "", ""]
    ].map(([b, ...rest]) => [Number(b), ...rest]).filter((r) => r[0] > 0).sort((x, y) => y[0] - x[0]);
    const cleanupCard = cleanup.length ? `<div class="card viz"><div class="viz-head"><div><b>Where you could free space</b><div class="small muted">Nothing is deleted from here; this just points the way.</div></div></div>
    ${cleanup.map(([b, title, sub, href, cta]) => `<div class="bk"><div class="grow" style="min-width:0"><b>${title}</b><div class="small muted">${sub}</div></div><div style="text-align:right"><b>${fmtBytes(b)}</b>${href ? `<div class="small"><a href="${href}">${cta}</a></div>` : ""}</div></div>`).join("")}</div>` : "";
    const kinds = ix.kinds.filter((k) => Number(k.bytes) > 0).map((k) => ({ label: KIND_LABEL[k.kind] || k.kind, value: Number(k.bytes), text: fmtBytes(k.bytes), tip: `${KIND_LABEL[k.kind] || k.kind}: ${fmtBytes(k.bytes)} in ${Number(k.files).toLocaleString()} files`, href: `#/search?kind=${encodeURIComponent(k.kind)}` }));
    const exts = ix.exts.map((e) => ({ label: e.ext, value: Number(e.bytes), text: fmtBytes(e.bytes), tip: `${e.ext}: ${fmtBytes(e.bytes)} in ${Number(e.files).toLocaleString()} files` }));
    const volFolders = v ? v.folders.slice(0, 15) : null;
    const folders = (volFolders || ix.subfolders).map((f) => ({ label: f.path, value: Number(f.bytes), text: fmtBytes(f.bytes), tip: `${f.path}: ${fmtBytes(f.bytes)} · ${Number(f.files).toLocaleString()} files` }));
    const years = ix.years.map((y) => ({ label: String(y.year), value: Number(y.bytes), tip: `${y.year}: ${fmtBytes(y.bytes)} in ${Number(y.files).toLocaleString()} files` }));
    const cams = ix.cameras.map((k) => ({ label: k.camera || "Unknown", value: Number(k.files), text: Number(k.files).toLocaleString(), tip: `${k.camera}: ${Number(k.files).toLocaleString()} photos${Number(k.raw) ? ` (${Number(k.raw).toLocaleString()} RAW)` : ""}, ${fmtBytes(k.bytes)}` }));
    const hist = ix.history.map((h) => ({ x: new Date(h.day), y: Number(h.used) }));
    view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Analytics</h2></div>
    ${hero}<div class="stats">${tiles}</div>
    <div class="vgrid">${backups}${cleanupCard}
      ${vizCard("By file type", "Space used by each kind of file OneNAS has indexed", hbars(kinds), kinds.map((k) => [esc(k.label), k.text]), ["Type", "Size"])}
      ${vizCard("Biggest folders", volFolders ? "Across the whole NAS" : "In your OneNAS folder", hbars(folders), folders.map((f) => [esc(f.label), f.text]), ["Folder", "Size"])}
      ${vizCard("By file extension", "Top 15 by size", hbars(exts), exts.map((e) => [esc(e.label), e.text]), ["Extension", "Size"])}
      ${years.length ? vizCard("By age", "Size of files by the year they were last changed", columns(years), years.map((y) => [y.label, fmtBytes(y.value)]), ["Year", "Size"]) : ""}
      ${vizCard(
      "Used space over time",
      hist.length < 2 ? "Builds up as OneNAS measures once a day" : `${hist[0].x.toLocaleDateString()} to today`,
      hist.length >= 2 ? lineChart(hist) : `<div class="small muted" style="padding:20px 0">Check back tomorrow: the line starts once there are two days of measurements.</div>`,
      hist.length ? hist.map((h) => [h.x.toLocaleDateString(), fmtBytes(h.y)]) : null,
      ["Day", "Used"]
    )}
      ${cams.length ? vizCard("Cameras", "Photos with camera details, by camera", hbars(cams), cams.map((k) => [esc(k.label), k.text]), ["Camera", "Photos"]) : ""}
      ${vizCard("Largest files", "", `<div class="lf">${ix.largest.map((f) => `<a href="javascript:void 0" data-act="open" data-id="${f.id}" class="lf-r"><span class="ellip" title="${esc(f.path)}">${esc(f.name)}<span class="muted small"> · ${esc(dirOf(f.path) || "/")}</span></span><b>${fmtBytes(f.size)}</b></a>`).join("")}</div>`)}
    </div>`;
    wireViz();
    if (a.running) {
      clearTimeout(S.anPoll);
      S.anPoll = setTimeout(() => parseHash().route === "analytics" && viewAnalytics(), 15e3);
    }
  }
  function wireViz() {
    let tip = $maybe("#vtip");
    if (!tip) {
      tip = document.createElement("div");
      tip.id = "vtip";
      tip.className = "vtip hidden";
      document.body.appendChild(tip);
    }
    const show = (el, x, y) => {
      const t = el.dataset.tip;
      if (!t) return;
      tip.textContent = t;
      tip.classList.remove("hidden");
      const r = tip.getBoundingClientRect();
      tip.style.left = Math.min(innerWidth - r.width - 8, x + 12) + "px";
      tip.style.top = Math.max(8, y - r.height - 12) + "px";
    };
    view().querySelectorAll("[data-tip]").forEach((el) => {
      el.onmousemove = (e) => show(el, e.clientX, e.clientY);
      el.onmouseleave = el.onblur = () => tip.classList.add("hidden");
      el.onfocus = () => {
        const r = el.getBoundingClientRect();
        show(el, r.left + r.width / 2, r.top);
      };
    });
    view().querySelectorAll("svg.line").forEach((svg) => {
      const pts = JSON.parse(svg.dataset.pts ?? "[]");
      const xh = svg.querySelector(".xh"), dot = svg.querySelector(".dot");
      if (!xh || !dot || !pts.length) return;
      svg.onmousemove = (e) => {
        const b = svg.getBoundingClientRect(), x = (e.clientX - b.left) / b.width * 600;
        const p = pts.reduce((m, q) => Math.abs(q[0] - x) < Math.abs(m[0] - x) ? q : m);
        xh.setAttribute("x1", String(p[0]));
        xh.setAttribute("x2", String(p[0]));
        dot.setAttribute("cx", String(p[0]));
        dot.setAttribute("cy", String(p[1]));
        xh.classList.remove("hidden");
        dot.classList.remove("hidden");
        tip.textContent = `${p[2]}: ${p[3]} used`;
        tip.classList.remove("hidden");
        tip.style.left = Math.min(innerWidth - 180, e.clientX + 12) + "px";
        tip.style.top = e.clientY - 40 + "px";
      };
      svg.onmouseleave = () => {
        xh.classList.add("hidden");
        dot.classList.add("hidden");
        tip.classList.add("hidden");
      };
    });
  }
  var actions22 = {
    anScan: () => guard(async () => {
      await api("/api/analytics/scan", { method: "POST" });
      toast("Measuring the NAS in the background. This page updates when it's done.");
      viewAnalytics();
    }),
    vizTable: (el) => {
      const t = $("#" + el.dataset.t);
      t.classList.toggle("hidden");
      el.classList.toggle("on", !t.classList.contains("hidden"));
    }
  };

  // src/main.ts
  async function loadSaved() {
    S.saved = await api("/api/saved").catch(() => []);
    renderSaved();
  }
  async function refreshPending() {
    const s = await api("/api/stats").catch(() => null);
    if (s) {
      S.pending = s.pending;
      S.due = s.due_30;
      renderNav(parseHash().route);
    }
  }
  window.addEventListener("hashchange", () => {
    if ($(".themepop")) {
      $(".themepop").remove();
      $("#themeBtn").classList.remove("on");
    }
    if (S.cleanup) {
      S.cleanup();
      S.cleanup = null;
    }
    closePreview();
    render();
  });
  (async () => {
    applyTheme();
    S.cfg = await api("/api/config").catch(() => S.cfg);
    if (meRole() === "owner") S.locked = await api("/api/locked").then((v) => v.folders).catch(() => []);
    loadSaved();
    refreshPending();
    renderSideFoot();
    if (S.cfg.setup_done === false && !location.hash.startsWith("#/setup")) location.hash = "#/setup";
    else render();
    setInterval(refreshPending, 6e4);
    setInterval(renderSideFoot, 12e4);
  })();
  var actions24 = {
    saveSearch: async () => {
      const name = prompt("Name this search:", S.params.q || "");
      if (!name) return;
      await guard(async () => {
        await api("/api/saved", { method: "POST", body: { name, params: S.params } });
        await loadSaved();
        toast("Saved");
      });
    },
    watchSaved: async (el, e) => {
      e.stopPropagation();
      const s = S.saved.find((x) => x.id === Number(el.dataset.id));
      if (!s) return;
      await guard(async () => {
        await api(`/api/saved/${s.id}/watch`, { method: "PUT", body: { on: !s.watch } });
        await loadSaved();
        toast(!s.watch ? `You'll get an alert when something new matches “${s.name}”${S.cfg && S.cfg.alerts === false ? ". Turn on Alerts in Settings → Connections to get it" : ""}` : "Alerts off for this search", 3600);
      });
    },
    delSaved: async (el, e) => {
      e.stopPropagation();
      if (!confirm("Delete this saved search?")) return;
      await guard(() => api("/api/saved/" + el.dataset.id, { method: "DELETE" }));
      loadSaved();
    },
    ruleApply: (el) => guard(async () => {
      const r = await api(`/api/rules/${el.dataset.id}/apply`, { method: "POST" });
      toast(`Matched ${r.matched} · tagged ${r.updated} · ${r.suggested} moves sent to Review`, 4e3);
      refreshPending();
    })
  };
})();
//# sourceMappingURL=app.js.map
