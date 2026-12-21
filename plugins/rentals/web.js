/* OneNAS extra "rentals": built from plugins/rentals/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
(() => {
  var __create = Object.create;
  var __defProp = Object.defineProperty;
  var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
  var __getOwnPropNames = Object.getOwnPropertyNames;
  var __getProtoOf = Object.getPrototypeOf;
  var __hasOwnProp = Object.prototype.hasOwnProperty;
  var __commonJS = (cb, mod) => function __require() {
    return mod || (0, cb[__getOwnPropNames(cb)[0]])((mod = { exports: {} }).exports, mod), mod.exports;
  };
  var __copyProps = (to, from, except, desc) => {
    if (from && typeof from === "object" || typeof from === "function") {
      for (let key of __getOwnPropNames(from))
        if (!__hasOwnProp.call(to, key) && key !== except)
          __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
    }
    return to;
  };
  var __toESM = (mod, isNodeMode, target) => (target = mod != null ? __create(__getProtoOf(mod)) : {}, __copyProps(
    // If the importer is in node compatibility mode or this is not an ESM
    // file that has been converted to a CommonJS file using a Babel-
    // compatible transform (i.e. "__esModule" has not been set), then set
    // "default" to the CommonJS "module.exports" for node compatibility.
    isNodeMode || !mod || !mod.__esModule ? __defProp(target, "default", { value: mod, enumerable: true }) : target,
    mod
  ));

  // core:extras
  var require_extras = __commonJS({
    "core:extras"(exports, module) {
      module.exports = window.OneNAS.mods["extras"];
    }
  });

  // core:router
  var require_router = __commonJS({
    "core:router"(exports, module) {
      module.exports = window.OneNAS.mods["router"];
    }
  });

  // core:dom
  var require_dom = __commonJS({
    "core:dom"(exports, module) {
      module.exports = window.OneNAS.mods["dom"];
    }
  });

  // core:items
  var require_items = __commonJS({
    "core:items"(exports, module) {
      module.exports = window.OneNAS.mods["items"];
    }
  });

  // core:state
  var require_state = __commonJS({
    "core:state"(exports, module) {
      module.exports = window.OneNAS.mods["state"];
    }
  });

  // core:browse
  var require_browse = __commonJS({
    "core:browse"(exports, module) {
      module.exports = window.OneNAS.mods["browse"];
    }
  });

  // core:deadlines
  var require_deadlines = __commonJS({
    "core:deadlines"(exports, module) {
      module.exports = window.OneNAS.mods["deadlines"];
    }
  });

  // core:home
  var require_home = __commonJS({
    "core:home"(exports, module) {
      module.exports = window.OneNAS.mods["home"];
    }
  });

  // core:search
  var require_search = __commonJS({
    "core:search"(exports, module) {
      module.exports = window.OneNAS.mods["search"];
    }
  });

  // ../../plugins/rentals/web/index.ts
  var import_extras = __toESM(require_extras());
  var import_router3 = __toESM(require_router());

  // ../../plugins/rentals/web/bank.ts
  var import_dom = __toESM(require_dom());
  var import_items = __toESM(require_items());
  var import_router = __toESM(require_router());
  var import_state = __toESM(require_state());
  var SHOW = [["all", "All"], ["untagged", "Needs a property or line"], ["receipt", "No receipt"]];
  var bv = null;
  var props = [];
  var list = null;
  var filtersOf = (p) => ({
    show: p.show || "all",
    property_id: Number(p.property_id || 0),
    account: p.account || "",
    q: p.q || "",
    year: Number(p.year || 0),
    rows: [],
    total: 0
  });
  async function viewBank(params) {
    const v = bv = filtersOf(params);
    const [d, ps] = await Promise.all([
      (0, import_dom.api)(`/api/bank?${(0, import_dom.qs)({ show: v.show, property_id: v.property_id || null, account: v.account || null, q: v.q || null, year: v.year || null })}`),
      (0, import_dom.api)("/api/properties")
    ]);
    list = d;
    props = ps;
    v.rows = d.rows;
    v.total = d.total;
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Bank</h2>
      <span class="muted small">${d.counts.all.toLocaleString()} transaction${d.counts.all === 1 ? "" : "s"} from ${d.files} export${d.files === 1 ? "" : "s"}</span>
      <span class="right row"><button class="sm" data-act="bkReread" title="Read every bank export on the NAS again">Read exports again</button></span></div>
    <p class="muted small">Put your bank's exports anywhere on the NAS (OFX, QFX, QBO, or the bank's CSV download) and their transactions show up here.
      OneNAS tags what it can: a payee you tagged before, an account that's all one property's, or a property's street address in the payee or memo, and pairs payments with a receipt of the same amount a few days before.
      Tagging a payee once tags its other payments too.</p>
    ${d.counts.all ? `<div class="rvtabs" role="tablist">${SHOW.map(([k, l]) => `<a href="#/bank?${(0, import_dom.qs)({ ...filterParams(v), show: k === "all" ? null : k })}" class="${v.show === k ? "on" : ""}">${l}
        <span class="badge">${(d.counts[k] ?? 0).toLocaleString()}</span></a>`).join("")}</div>
      <div class="toolbar wrap">
        <select data-act="bkFilter" data-k="property_id" aria-label="Property"><option value="">All properties</option>${props.map((p) => `<option value="${p.id}" ${p.id === v.property_id ? "selected" : ""}>${(0, import_dom.esc)(p.name)}</option>`).join("")}<option value="-1" ${v.property_id === -1 ? "selected" : ""}>Not a property's</option></select>
        <select data-act="bkFilter" data-k="account" aria-label="Account"><option value="">All accounts</option>${d.accounts.map((a) => `<option value="${(0, import_dom.esc)(a.account)}" ${a.account === v.account ? "selected" : ""}>${(0, import_dom.esc)(a.account)}</option>`).join("")}</select>
        <select data-act="bkFilter" data-k="year" aria-label="Year"><option value="">Any year</option>${years().map((y) => `<option ${y === v.year ? "selected" : ""}>${y}</option>`).join("")}</select>
        <input type="search" data-act="bkFilter" data-k="q" placeholder="Payee or memo" value="${(0, import_dom.esc)(v.q)}" style="max-width:220px"></div>
      ${accountsHTML(d)}
      <div class="card tablewrap"><table class="banktab"><tr><th>Date</th><th>Payee</th><th class="num">Amount</th><th>Property</th><th>Schedule E line</th><th>Receipt</th></tr>
        <tbody id="bkrows">${v.rows.map(rowHTML).join("")}</tbody></table></div>
      ${v.total > v.rows.length ? `<div class="toolbar"><button class="sm" data-act="bkMore">Show more (${(v.total - v.rows.length).toLocaleString()})</button></div>` : ""}
      ${v.rows.length ? "" : `<div class="empty small">Nothing here${v.show === "receipt" ? ": every payment for a property has its receipt" : ""}.</div>`}` : `<div class="empty">No bank transactions yet. In your bank's website, look for “Download” or “Export” on an account's activity, choose Quicken (QFX), OFX or CSV, and save the file onto the NAS.</div>`}`;
  }
  var years = () => {
    const out = [];
    const last = list?.accounts.reduce((m, a) => Math.max(m, Number(a.last.slice(0, 4))), 0) || (/* @__PURE__ */ new Date()).getFullYear();
    const first = list?.accounts.reduce((m, a) => Math.min(m, Number(a.first.slice(0, 4))), last) || last;
    for (let y = last; y >= first; y--) out.push(y);
    return out;
  };
  var filterParams = (v) => ({ show: v.show === "all" ? null : v.show, property_id: v.property_id || null, account: v.account || null, q: v.q || null, year: v.year || null });
  function accountsHTML(d) {
    if (!d.accounts.length) return "";
    return `<details class="card bkaccts"><summary class="small"><b>Accounts</b> <span class="muted">${d.accounts.length} · set one that's all one property's</span></summary>
    <div class="list" style="margin-top:8px">${d.accounts.map((a) => `<div class="it"><div class="grow"><div class="name">${(0, import_dom.esc)(a.account)}</div>
      <div class="path">${a.n.toLocaleString()} transactions · ${(0, import_dom.fmtDate)(a.first + "T00:00:00")} to ${(0, import_dom.fmtDate)(a.last + "T00:00:00")}</div></div>
      <label class="small muted">All for <select data-act="bkAcct" data-account="${(0, import_dom.esc)(a.account)}"><option value="">(mixed)</option>${props.map((p) => `<option value="${p.id}" ${p.id === a.property_id ? "selected" : ""}>${(0, import_dom.esc)(p.name)}</option>`).join("")}</select></label></div>`).join("")}</div></details>`;
  }
  var lineOptions = (cur, amount) => {
    const lines = (list?.lines ?? []).filter((L) => L.kind === "skip" || (amount >= 0 ? L.kind === "income" : L.kind === "expense") || L.line === cur);
    return `<option value="">(choose)</option>${lines.map((L) => `<option value="${L.line}" ${L.line === cur ? "selected" : ""}>${L.kind === "skip" ? "" : `${L.line} · `}${(0, import_dom.esc)(L.label)}</option>`).join("")}`;
  };
  function receiptHTML(t) {
    if (t.receipt_id) return `<a href="javascript:void 0" data-act="open" data-id="${t.receipt_id}">${(0, import_dom.icon)("file")}${(0, import_dom.esc)(t.receipt || "Receipt")}</a>${t.receipt_by === "auto" ? ' <span class="chip lock" title="Paired by OneNAS">auto</span>' : ""}
    <a href="javascript:void 0" class="small" data-act="bkUnpair" data-id="${t.id}" title="Not this receipt">✕</a>`;
    if (t.amount >= 0 || t.line === "personal" || t.line === "transfer") return `<span class="muted small">–</span>`;
    if (t.no_receipt) return `<span class="muted small">Not needed</span> <a href="javascript:void 0" class="small" data-act="bkNone" data-id="${t.id}" data-v="0">undo</a>`;
    return `${t.needs_receipt ? '<span class="chip due over">missing</span> ' : ""}<button class="sm" data-act="bkFind" data-id="${t.id}">Find</button>
    <a href="javascript:void 0" class="small muted" data-act="bkNone" data-id="${t.id}" data-v="1">none needed</a><div class="bkfind" id="bkf-${t.id}"></div>`;
  }
  function rowHTML(t) {
    return `<tr data-tid="${t.id}" class="${t.needs_receipt ? "bkneed" : ""}"><td class="nowrap small">${(0, import_dom.fmtDate)(t.posted + "T00:00:00")}</td>
    <td><b>${(0, import_dom.esc)(t.payee || "(no payee)")}</b>${t.memo ? `<div class="muted small">${(0, import_dom.esc)(t.memo)}</div>` : ""}<div class="muted small">${(0, import_dom.esc)(t.account)}</div></td>
    <td class="num nowrap ${t.amount < 0 ? "" : "pos"}">${(0, import_items.money)(t.amount)}</td>
    <td><select data-act="bkSet" data-id="${t.id}" data-k="property_id" aria-label="Property"><option value="">(none)</option>${props.map((p) => `<option value="${p.id}" ${p.id === t.property_id ? "selected" : ""}>${(0, import_dom.esc)(p.name)}</option>`).join("")}</select></td>
    <td><select data-act="bkSet" data-id="${t.id}" data-k="line" aria-label="Schedule E line">${lineOptions(t.line, t.amount)}</select>${t.tagged_by === "auto" && (t.property_id || t.line) ? ' <span class="chip lock" title="Tagged by OneNAS">auto</span>' : ""}</td>
    <td class="bkrec">${receiptHTML(t)}</td></tr>`;
  }
  function redraw(t) {
    const tr = (0, import_dom.$maybe)(`tr[data-tid="${t.id}"]`);
    if (!tr) return;
    tr.outerHTML = rowHTML(t);
    if (bv) bv.rows = bv.rows.map((r) => r.id === t.id ? t : r);
  }
  async function setTxn(id, body) {
    const r = await (0, import_dom.api)(`/api/bank/${id}`, { method: "POST", body });
    redraw(r.txn);
    return r;
  }
  document.addEventListener("change", (e) => {
    const el = (0, import_dom.tgt)(e), act = el.dataset.act;
    if (act === "bkFilter" && bv) {
      const k = el.dataset.k;
      (0, import_router.go)("bank", { ...filterParams(bv), [k]: el.value.trim() || null });
    }
    if (act === "bkSet") (0, import_dom.guard)(async () => {
      const k = el.dataset.k ?? "", id = Number(el.dataset.id);
      const body = k === "property_id" ? { property_id: el.value ? Number(el.value) : null } : { line: el.value || null };
      const r = await setTxn(id, body);
      if (r.also) {
        (0, import_dom.toast)(`Also tagged ${r.also} other payment${r.also === 1 ? "" : "s"} to ${r.txn.payee || "this payee"}`, 3500);
        setTimeout(() => viewBank((0, import_router.parseHash)().params), 1200);
      }
    });
    if (act === "bkAcct") (0, import_dom.guard)(async () => {
      const r = await (0, import_dom.api)("/api/bank/accounts", { method: "PUT", body: { account: el.dataset.account, property_id: el.value ? Number(el.value) : null } });
      (0, import_dom.toast)(el.value ? `Tagged ${r.also} transaction${r.also === 1 ? "" : "s"} from this account` : "The account is mixed again; tagged transactions stay as they are", 3500);
      viewBank((0, import_router.parseHash)().params);
    });
  });
  var actions = {
    bkReread: () => (0, import_dom.guard)(async () => {
      const r = await (0, import_dom.api)("/api/bank/reread", { method: "POST" });
      (0, import_dom.toast)(`Reading ${r.queued} export${r.queued === 1 ? "" : "s"} again. New transactions show up in a minute; your tags stay.`, 4500);
    }),
    bkMore: () => (0, import_dom.guard)(async () => {
      const v = bv;
      if (!v) return;
      const d = await (0, import_dom.api)(`/api/bank?${(0, import_dom.qs)({ ...filterParams(v), limit: 200, offset: v.rows.length })}`);
      v.rows = v.rows.concat(d.rows);
      (0, import_dom.$)("#bkrows").insertAdjacentHTML("beforeend", d.rows.map(rowHTML).join(""));
      if (v.rows.length >= v.total) (0, import_dom.$maybe)('[data-act="bkMore"]')?.remove();
    }),
    bkFind: (el) => (0, import_dom.guard)(async () => {
      const id = Number(el.dataset.id), box = (0, import_dom.$)(`#bkf-${id}`);
      const c = await (0, import_dom.api)(`/api/bank/${id}/receipts`);
      box.innerHTML = c.length ? `<div class="list">${c.map((x) => `<a class="it" href="javascript:void 0" data-act="bkPick" data-id="${id}" data-r="${x.id}"><div class="grow">
        <div class="name small">${(0, import_dom.esc)(x.title || x.name)}</div><div class="path">${[x.correspondent, (0, import_dom.fmtDate)(x.doc_date + "T00:00:00"), (0, import_items.money)(x.amount)].filter(Boolean).map(import_dom.esc).join(" · ")}</div></div></a>`).join("")}</div>` : `<div class="small muted">No document with this amount from around then. Scan or save the receipt, and OneNAS pairs it once it's read.</div>`;
    }),
    bkPick: (el) => (0, import_dom.guard)(async () => {
      await setTxn(Number(el.dataset.id), { receipt_id: Number(el.dataset.r) });
      (0, import_dom.toast)("Paired");
    }),
    bkUnpair: (el) => (0, import_dom.guard)(() => setTxn(Number(el.dataset.id), { receipt_id: null })),
    bkNone: (el) => (0, import_dom.guard)(() => setTxn(Number(el.dataset.id), { no_receipt: el.dataset.v === "1" }))
  };
  async function bankCardHTML(pid, year) {
    const r = await (0, import_dom.api)(`/api/bank/report?property_id=${pid}&year=${year}`).catch(() => null);
    if (!r || !r.txns) return "";
    const row = (label, v, cls = "") => `<div class="repsum ${cls}"><span>${label}</span><b>${(0, import_items.money)(v)}</b></div>`;
    return `<div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">From the bank, ${year}</h3>
      <a class="btn sm" href="/api/bank/report?property_id=${pid}&year=${year}&format=csv" download>${(0, import_dom.icon)("download")} Spreadsheet (CSV)</a></div>
    <p class="small muted">${r.txns} transaction${r.txns === 1 ? "" : "s"} tagged to this property. Compare with the documents above: what the bank shows is what actually moved.</p>
    ${r.lines.map((L) => `<div class="repsum"><span>${(0, import_dom.esc)(L.line)} · ${(0, import_dom.esc)(L.label)} <span class="muted small">(${L.txns.length})</span></span><b>${(0, import_items.money)(L.total)}</b></div>`).join("")}
    ${row("Income", r.income)}${row("Expenses", r.expenses)}${row("Net", r.net, "net")}
    ${r.missing_receipts.length || r.untagged.length ? `<div class="small" style="margin-top:8px">${[
      r.missing_receipts.length && `<a href="#/bank?show=receipt&property_id=${pid}&year=${year}">${r.missing_receipts.length} payment${r.missing_receipts.length === 1 ? "" : "s"} without a receipt</a>`,
      r.untagged.length && `<a href="#/bank?property_id=${pid}&year=${year}">${r.untagged.length} without a Schedule E line</a>`
    ].filter(Boolean).join(" · ")}</div>` : ""}</div>`;
  }

  // ../../plugins/rentals/web/properties.ts
  var import_browse = __toESM(require_browse());
  var import_deadlines = __toESM(require_deadlines());
  var import_dom2 = __toESM(require_dom());
  var import_home = __toESM(require_home());
  var import_items2 = __toESM(require_items());
  var import_router2 = __toESM(require_router());
  var import_search = __toESM(require_search());
  var import_state2 = __toESM(require_state());
  var R = { unitSug: [] };
  async function viewProperties(params, rest) {
    if (rest) return viewProperty(Number(rest), params);
    const list2 = await (0, import_dom2.api)("/api/properties");
    (0, import_state2.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Properties</h2><button class="sm primary right" data-act="propNew">Add a property</button></div>
    <p class="muted small">A rental, your home or a vacation place: its leases, rent, repairs, insurance and taxes in one page, totals by year, and a zip of a year's documents for your accountant. Files stay where they are.</p>
    <div id="propform"></div>
    ${list2.length ? `<div class="propgrid">${list2.map((p) => `<a class="card propcard" href="#/properties/${p.id}"><div class="row">${(0, import_dom2.icon)("house")}<b class="grow">${(0, import_dom2.esc)(p.name)}</b></div>
        ${p.address ? `<div class="muted small">${(0, import_dom2.esc)(p.address)}</div>` : ""}
        <div class="propstats"><span><b>${(p.n ?? 0).toLocaleString()}</b> documents</span><span><b>${(0, import_items2.money)(p.year_total)}</b> in ${p.year}</span>${p.next_date ? `<span>next date <b>${(0, import_dom2.fmtDate)(p.next_date + "T00:00:00")}</b></span>` : ""}</div></a>`).join("")}</div>` : `<div class="empty">No properties yet. Add one and point it at the folder its documents are in, or a word they all mention, like the street address.</div>`}`;
    if (params.add) actions2.propNew();
  }
  function propFormHTML(p = {}) {
    return `<form class="card propedit" data-id="${p.id || ""}"><h3 style="margin-top:0">${p.id ? "Edit property" : "Add a property"}</h3>
    <div class="grid2"><div class="field"><label>Name</label><input name="name" required maxlength="80" value="${(0, import_dom2.esc)(p.name || "")}" placeholder="Gastonia duplex"></div>
      <div class="field"><label>Address</label><input name="address" maxlength="200" value="${(0, import_dom2.esc)(p.address || "")}" placeholder="412 Oak St, Gastonia, NC"></div></div>
    <div class="field"><label>Folders its documents are in (comma separated)</label><input name="folders" list="folderlist" value="${(0, import_dom2.esc)((p.folders || []).join(", "))}" placeholder="Properties/Gastonia"></div>
    <div class="field"><label>Words its documents mention, from anywhere on the NAS (comma separated)</label><input name="keywords" value="${(0, import_dom2.esc)((p.keywords || []).join(", "))}" placeholder="412 Oak St, Unit B">
      <div class="small muted" style="margin-top:4px">Leave it empty and the street part of the address is used.</div></div>
    <div class="row"><button class="primary" type="submit">${p.id ? "Save" : "Add property"}</button><button type="button" data-act="propCancel">Cancel</button>
      ${p.id ? `<button type="button" class="ghost right" data-act="propDel" data-id="${p.id}">Delete property</button>` : ""}</div></form>`;
  }
  document.addEventListener("submit", (e) => {
    const f = e.target.closest(".propedit");
    if (!f) return;
    e.preventDefault();
    const body = Object.fromEntries(new FormData(f)), id = f.dataset.id;
    (0, import_dom2.guard)(async () => {
      const p = await (0, import_dom2.api)(id ? `/api/properties/${id}` : "/api/properties", { method: id ? "PUT" : "POST", body });
      (0, import_dom2.toast)(id ? "Saved" : "Property added");
      (0, import_router2.go)("properties", {}, String(p.id));
    });
  });
  async function viewProperty(id, params) {
    const year = params.year ? Number(params.year) : null;
    const d = await (0, import_dom2.api)(`/api/properties/${id}${year ? `?year=${year}` : ""}`), p = d.property;
    d.buckets.forEach((b) => b.items.forEach((r) => import_state2.S.byId.set(r.id, r)));
    const yrs = d.years, cur = d.year || yrs[0] && yrs[0].year;
    const keys = [...new Set(yrs.flatMap((y) => Object.keys(y.by)))];
    const rep = cur ? await (0, import_dom2.api)(`/api/properties/${id}/report?year=${cur}`).catch(() => null) : null;
    const bankCard = await bankCardHTML(id, cur || (/* @__PURE__ */ new Date()).getFullYear());
    R.propId = id;
    R.unitYear = cur || (/* @__PURE__ */ new Date()).getFullYear();
    setTimeout(() => unitsLoad(), 0);
    (0, import_state2.view)().innerHTML = `<div class="toolbar"><a href="#/properties" class="small">‹ Properties</a></div>
    <div class="toolbar"><h2 style="margin:0">${(0, import_dom2.esc)(p.name)}</h2>${p.address ? `<span class="muted">${(0, import_dom2.esc)(p.address)}</span>` : ""}
      <span class="right row"><button class="sm" data-act="propEdit">Edit</button>
      ${cur ? `<a class="btn sm primary" href="/api/properties/${id}/export?year=${cur}" download>Export ${cur} for taxes</a>` : ""}</span></div>
    <div id="propform"></div>
    <p class="muted small">${d.total.toLocaleString()} documents, from ${[...(p.folders || []).map((f) => `<code>${(0, import_dom2.esc)(f)}</code>`), ...(p.keywords || []).map((k) => `"${(0, import_dom2.esc)(k)}"`)].join(", ")}. The export is a zip with a folder for each kind and a summary.csv of dates and amounts.</p>
    ${yrs.length ? `<div class="card proptot"><h3 style="margin-top:0">Amounts found on documents, by year</h3><div class="tablewrap"><table class="small"><tr><th>Year</th>${keys.map((k) => `<th class="num">${(0, import_dom2.esc)(d.labels[k])}</th>`).join("")}<th class="num">All</th><th></th></tr>
      ${yrs.map((y) => `<tr class="${y.year === d.year ? "on" : ""}"><td><a href="#/properties/${id}?year=${y.year}">${y.year}</a></td>${keys.map((k) => `<td class="num">${y.by[k] ? (0, import_items2.money)(y.by[k]) : ""}</td>`).join("")}<td class="num"><b>${(0, import_items2.money)(y.total)}</b></td><td class="muted">${y.n} doc${y.n === 1 ? "" : "s"}</td></tr>`).join("")}</table></div>
      <div class="small muted" style="margin-top:6px">These add up every amount the AI read off a document, income and spending alike, so check them before you rely on them.</div></div>` : ""}
    <div id="unitbox"></div>
    ${rep ? repHTML(rep, id) : ""}
    ${bankCard}
    ${d.upcoming.length ? `<h3>Coming up</h3><div class="list">${d.upcoming.map(import_deadlines.dlRow).join("")}</div>` : ""}
    <div class="toolbar" style="margin-top:18px"><h3 style="margin:0">${d.year ? `Documents from ${d.year}` : "All documents"}</h3>
      <select data-act="propYear" data-id="${id}" aria-label="Year"><option value="">All years</option>${yrs.map((y) => `<option value="${y.year}" ${y.year === d.year ? "selected" : ""}>${y.year}</option>`).join("")}</select></div>
    ${d.buckets.length ? d.buckets.map((b) => `<details class="card propb" ${d.buckets.length <= 3 ? "open" : ""}><summary><b>${(0, import_dom2.esc)(b.label)}</b><span class="muted small">${b.n.toLocaleString()} · ${(0, import_items2.money)(b.total)}</span></summary>
        <div class="list">${b.items.map((r) => `<div class="it" data-act="open" data-id="${r.id}"><div class="tn">${(0, import_items2.thumbHTML)(r)}</div><div class="grow"><div class="name">${(0, import_dom2.esc)(r.title || r.name)}</div>
          <div class="path">${[r.doc_date && (0, import_dom2.fmtDate)(r.doc_date + "T00:00:00"), r.correspondent, r.doc_type, r.amount != null && (0, import_items2.money)(r.amount)].filter(Boolean).map(import_dom2.esc).join(" · ")}</div></div></div>`).join("")}
        ${b.n > b.items.length ? `<div class="muted small">…and ${b.n - b.items.length} more</div>` : ""}</div></details>`).join("") : `<div class="empty">No documents found yet. Check the folders and words in Edit.</div>`}`;
    R.prop = p;
  }
  async function unitsLoad() {
    const box = (0, import_dom2.$)("#unitbox");
    if (!box) return;
    const d = await (0, import_dom2.api)(`/api/properties/${R.propId}/units?year=${R.unitYear}`);
    R.units = d;
    const M = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], roll = d.rent_roll;
    const row = (label, arr) => `<tr><td>${(0, import_dom2.esc)(label)}</td>${arr.map((v) => `<td class="num ${v ? "" : "muted"}">${v ? (0, import_items2.money)(v).replace(".00", "") : "–"}</td>`).join("")}<td class="num"><b>${(0, import_items2.money)(arr.reduce((a, b) => a + b, 0)).replace(".00", "")}</b></td></tr>`;
    box.innerHTML = `<div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Units and leases</h3>
      ${(0, import_browse.canManage)() ? `<button class="sm" data-act="unitFind">Find leases</button><button class="sm primary" data-act="unitNew">${(0, import_dom2.icon)("plus")} Add unit</button>` : ""}</div>
    ${d.units.length ? `<div class="list" style="margin-top:10px">${d.units.map((u) => `<div class="it" ${(0, import_browse.canManage)() ? `data-act="unitEdit" data-id="${u.id}"` : ""}><div class="grow"><div class="name">${(0, import_dom2.esc)(u.name)}${u.tenant ? ` <span class="muted">· ${(0, import_dom2.esc)(u.tenant)}</span>` : ""}</div>
      <div class="path">${[u.rent != null ? (0, import_items2.money)(u.rent) + "/month" : "", u.lease_start && u.lease_end ? `${(0, import_dom2.fmtDate)(u.lease_start + "T00:00:00")} to ${(0, import_dom2.fmtDate)(u.lease_end + "T00:00:00")}` : u.lease_end ? `until ${(0, import_dom2.fmtDate)(u.lease_end + "T00:00:00")}` : "no lease dates", u.deposit != null ? `deposit ${(0, import_items2.money)(u.deposit)}` : ""].filter(Boolean).join(" · ")}</div>
      ${u.ending ? `<div class="chips" style="margin-top:4px"><span class="chip due ${(u.days_left ?? 0) <= 30 ? "over" : ""}">lease ends in ${u.days_left} days</span></div>` : u.days_left != null && u.days_left < 0 ? `<div class="chips" style="margin-top:4px"><span class="chip">lease ended; month to month?</span></div>` : ""}</div>
      ${u.lease_item_id ? `<a class="small" href="javascript:void 0" data-act="open" data-id="${u.lease_item_id}">Lease</a>` : ""}</div>`).join("")}</div>
      <div class="small muted" style="margin:6px 0">Rent due each month: <b>${(0, import_items2.money)(d.monthly_rent)}</b>. Leases ending within 60 days show in Coming up and send an alert.</div>` : `<p class="small muted">Add each unit with its tenant, rent and lease dates, or let OneNAS find the leases in this property's folders.</p>`}
    <div id="unitform"></div>
    ${roll.total ? `<h4 style="margin:14px 0 6px">Rent received in ${roll.year}</h4><div class="tablewrap"><table class="small rentroll"><tr class="muted"><td></td>${M.map((m) => `<td class="num">${m}</td>`).join("")}<td class="num">Year</td></tr>
      ${d.units.map((u) => row(u.name, roll.units[u.id] || Array(12).fill(0))).join("")}${roll.other.some((v) => v) ? row(d.units.length ? "Not matched to a unit" : "Rent", roll.other) : ""}</table></div>
      <div class="small muted">From documents sorted as rent received. A document counts for a unit when its title or name has the unit's name or the tenant's.</div>` : ""}</div>`;
  }
  function unitForm(unit, fromLease = false) {
    const f = (0, import_dom2.$maybe)("#unitform");
    if (!f) return;
    const u = unit || {};
    const v = (k) => (0, import_dom2.esc)(u[k] ?? "");
    f.innerHTML = `<div class="card" style="padding:14px;margin-top:10px"><div class="grid2"><div class="field"><label>Unit</label><input id="unName" value="${v("name")}" placeholder="Unit A, Upstairs, 412 Oak St"></div>
      <div class="field"><label>Tenant(s)</label><input id="unTenant" value="${v("tenant")}"></div></div>
    <div class="grid2"><div class="field"><label>Rent per month</label><input id="unRent" inputmode="decimal" value="${v("rent")}"></div><div class="field"><label>Deposit</label><input id="unDep" inputmode="decimal" value="${v("deposit")}"></div></div>
    <div class="grid2"><div class="field"><label>Lease starts</label><input id="unStart" type="date" value="${v("lease_start")}"></div><div class="field"><label>Lease ends</label><input id="unEnd" type="date" value="${v("lease_end")}"></div></div>
    <div class="field"><label>Notes</label><input id="unNotes" value="${v("notes")}"></div>${fromLease ? `<div class="small muted">From ${(0, import_dom2.esc)(u.document || "the lease")}: check each field against it.</div>` : ""}
    <div class="row" style="margin-top:10px">${u.id ? `<button class="sm" data-act="unitDelete" data-id="${u.id}">Delete</button>` : ""}<span class="right row"><button class="sm" data-act="unitCancel">Cancel</button>
      <button class="primary sm" data-act="unitSave" data-id="${u.id || ""}" data-lease="${u.lease_item_id || ""}">Save</button></span></div></div>`;
    (0, import_dom2.$)("#unName").focus();
  }
  function repHTML(r, id) {
    const inc = r.lines.filter((L) => L.kind === "income"), exp = r.lines.filter((L) => L.kind === "expense");
    const row = (L) => `<details class="repl"><summary><span class="muted num">${L.line}</span><span class="grow">${(0, import_dom2.esc)(L.label)}</span><span class="num">${(0, import_items2.money)(L.total)}</span><span class="muted small">${L.items.length} doc${L.items.length === 1 ? "" : "s"}</span></summary>
    <div class="list">${L.items.map((x) => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${(0, import_dom2.esc)(x.title || x.name)}</div><div class="path">${[x.doc_date, x.correspondent, (0, import_items2.money)(x.amount)].filter(Boolean).map(import_dom2.esc).join(" · ")}</div></div></div>`).join("")}</div></details>`;
    return `<div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Income and expenses for ${r.year}</h3>
      <a class="btn sm" href="/api/properties/${id}/report?year=${r.year}&format=csv" download>${(0, import_dom2.icon)("download")} Spreadsheet (CSV)</a></div>
    <p class="small muted">Sorted by the lines of Schedule E from the amounts read off each document. A starting point for you or your accountant: open each line to check what went into it.</p>
    ${r.lines.length ? `${inc.map(row).join("")}<div class="repsum"><span>Income</span><b>${(0, import_items2.money)(r.income)}</b></div>
      ${exp.map(row).join("")}<div class="repsum"><span>Expenses</span><b>${(0, import_items2.money)(r.expenses)}</b></div>
      <div class="repsum net"><span>Net</span><b>${(0, import_items2.money)(r.net)}</b></div>` : `<div class="muted small">No amounts found on this year's documents yet.</div>`}
    ${r.unsorted.length || r.no_amount.length ? `<div class="small muted" style="margin-top:8px">${[r.unsorted.length && `${r.unsorted.length} with an amount but no clear line (in the spreadsheet as "Not sorted")`, r.no_amount.length && `${r.no_amount.length} bills or receipts with no amount read`].filter(Boolean).join("; ")}.</div>` : ""}</div>`;
  }
  var actions2 = {
    unitNew: () => unitForm(null),
    unitEdit: (el) => unitForm(R.units?.units.find((u) => u.id === Number(el.dataset.id))),
    unitCancel: () => {
      (0, import_dom2.$)("#unitform").innerHTML = "";
    },
    unitSave: (el) => (0, import_dom2.guard)(async () => {
      const body = {
        name: (0, import_dom2.$)("#unName").value,
        tenant: (0, import_dom2.$)("#unTenant").value,
        rent: (0, import_dom2.$)("#unRent").value,
        deposit: (0, import_dom2.$)("#unDep").value,
        lease_start: (0, import_dom2.$)("#unStart").value || null,
        lease_end: (0, import_dom2.$)("#unEnd").value || null,
        notes: (0, import_dom2.$)("#unNotes").value,
        ...el.dataset.lease ? { lease_item_id: Number(el.dataset.lease) } : {}
      };
      if (el.dataset.id) await (0, import_dom2.api)(`/api/units/${el.dataset.id}`, { method: "PUT", body });
      else await (0, import_dom2.api)(`/api/properties/${R.propId}/units`, { method: "POST", body });
      (0, import_dom2.toast)("Saved");
      unitsLoad();
    }),
    unitDelete: (el) => (0, import_dom2.guard)(async () => {
      if (!confirm("Delete this unit? The lease and rent documents stay where they are.")) return;
      await (0, import_dom2.api)(`/api/units/${el.dataset.id}`, { method: "DELETE" });
      unitsLoad();
    }),
    unitFind: (el) => (0, import_dom2.guard)(async () => {
      el.disabled = true;
      el.textContent = "Reading leases…";
      try {
        const r = await (0, import_dom2.api)(`/api/properties/${R.propId}/units/find`, { method: "POST" });
        R.unitSug = r.suggestions;
        (0, import_dom2.$)("#unitform").innerHTML = r.suggestions.length ? `<div class="card" style="padding:12px;margin-top:10px"><b class="small">Found ${r.suggestions.length} lease${r.suggestions.length === 1 ? "" : "s"}${r.used_ai ? "" : " (set up the AI to read tenants and rent off them too)"}</b>
        <div class="list">${r.suggestions.map((x, i) => `<div class="it"><div class="grow"><div class="name">${(0, import_dom2.esc)(x.name)}${x.tenant ? ` · ${(0, import_dom2.esc)(x.tenant)}` : ""}</div><div class="path">${(0, import_dom2.esc)(x.document)}${x.lease_end ? ` · ends ${x.lease_end}` : ""}${x.rent ? ` · ${(0, import_items2.money)(x.rent)}` : ""}</div></div>
        <button class="sm" data-act="unitUse" data-i="${i}">Check and add</button></div>`).join("")}</div></div>` : `<div class="small muted" style="margin-top:8px">No new leases found in this property's folders.</div>`;
      } finally {
        el.disabled = false;
        el.textContent = "Find leases";
      }
    }),
    unitUse: (el) => unitForm({ ...R.unitSug[Number(el.dataset.i)], id: void 0 }, true),
    propNew: () => {
      (0, import_dom2.$)("#propform").innerHTML = propFormHTML();
      (0, import_search.ensureFolderList)();
      (0, import_dom2.$)("#propform input").focus();
    },
    propEdit: () => {
      (0, import_dom2.$)("#propform").innerHTML = propFormHTML(R.prop);
      (0, import_search.ensureFolderList)();
    },
    propCancel: () => {
      (0, import_dom2.$)("#propform").innerHTML = "";
    },
    propDel: (el) => (0, import_dom2.guard)(async () => {
      if (!confirm("Delete this property? Its documents stay exactly where they are.")) return;
      await (0, import_dom2.api)(`/api/properties/${el.dataset.id}`, { method: "DELETE" });
      (0, import_dom2.toast)("Deleted");
      (0, import_router2.go)("properties");
    })
  };
  async function propertiesHome() {
    const props2 = await (0, import_dom2.api)("/api/properties").catch(() => []);
    return props2.length ? (0, import_home.homeCard)("Properties", "#/properties", `<div class="hlist">${props2.slice(0, 4).map((p) => `<a href="#/properties/${p.id}"><span class="grow">${(0, import_dom2.esc)(p.name)}</span><span class="muted small">${(p.n ?? 0).toLocaleString()} docs${p.year_total ? ` · ${(0, import_items2.money)(p.year_total)} in ${p.year}` : ""}</span></a>`).join("")}</div>`) : "";
  }

  // ../../plugins/rentals/web/index.ts
  (0, import_extras.register)({
    id: "rentals",
    nav: [["properties", "Properties", "house"], ["bank", "Bank", "bank"]],
    roles: { viewer: ["properties"], editor: ["properties"] },
    // Bank is the owner's
    pages: { properties: viewProperties, bank: viewBank },
    actions: { ...actions2, ...actions },
    change: { propYear: (el) => (0, import_router3.go)("properties", el.value ? { year: el.value } : {}, el.dataset.id ?? "") },
    home: propertiesHome,
    palette: [["Add a property", "house", () => (0, import_router3.go)("properties", { add: 1 })]]
  });
})();
