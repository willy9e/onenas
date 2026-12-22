/* OneNAS extra "business": built from plugins/business/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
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

  // core:dom
  var require_dom = __commonJS({
    "core:dom"(exports, module) {
      module.exports = window.OneNAS.mods["dom"];
    }
  });

  // core:home
  var require_home = __commonJS({
    "core:home"(exports, module) {
      module.exports = window.OneNAS.mods["home"];
    }
  });

  // core:items
  var require_items = __commonJS({
    "core:items"(exports, module) {
      module.exports = window.OneNAS.mods["items"];
    }
  });

  // core:router
  var require_router = __commonJS({
    "core:router"(exports, module) {
      module.exports = window.OneNAS.mods["router"];
    }
  });

  // core:state
  var require_state = __commonJS({
    "core:state"(exports, module) {
      module.exports = window.OneNAS.mods["state"];
    }
  });

  // ../../plugins/business/web/index.ts
  var import_extras = __toESM(require_extras());

  // ../../plugins/business/web/business.ts
  var import_dom = __toESM(require_dom());
  var import_home = __toESM(require_home());
  var import_items = __toESM(require_items());
  var import_router = __toESM(require_router());
  var import_state = __toESM(require_state());
  var B = null;
  var d = (s) => s ? (0, import_dom.fmtDate)(s + "T00:00:00") : "";
  var v = (id) => ((0, import_dom.$maybe)("#" + id)?.value ?? "").trim();
  var today = () => (/* @__PURE__ */ new Date()).toISOString().slice(0, 10);
  async function viewBusiness(params) {
    const year = Number(params.year) || (/* @__PURE__ */ new Date()).getFullYear();
    const b = B = await (0, import_dom.api)(`/api/business?year=${year}`);
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">${(0, import_dom.esc)(b.settings.name || "Business")}</h2>
      <select data-act="bizYear" aria-label="Year">${Array.from({ length: 6 }, (_, i) => (/* @__PURE__ */ new Date()).getFullYear() - i).map((y) => `<option ${y === year ? "selected" : ""}>${y}</option>`).join("")}</select>
      <span class="right row"><a class="btn sm" href="/api/business/report.csv?year=${year}" download>${(0, import_dom.icon)("download")} Spreadsheet</a><button class="sm" data-act="bizSet">Settings</button></span></div>
    <div id="bizform"></div>
    <div class="grid4 bizsum">${[["Income (paid)", b.income], ["Expenses", b.expenses], ["Net", b.net], ["Owed to you", b.owed]].map(([l, x]) => `<div class="card"><div class="muted small">${l}</div><b class="big">${(0, import_items.money)(Number(x))}</b>${l === "Owed to you" && b.overdue ? `<div class="small warnt">${(0, import_items.money)(b.overdue)} overdue</div>` : ""}</div>`).join("")}</div>
    <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Invoices</h3><button class="sm primary" data-act="bizInvNew">${(0, import_dom.icon)("plus")} New invoice</button></div><div id="bizinv"></div>
      ${b.unpaid.length ? `<h4 style="margin:12px 0 4px">Not paid yet</h4>${invTable(b.unpaid, true)}` : ""}
      <h4 style="margin:12px 0 4px">${year}</h4>${b.invoices.length ? invTable(b.invoices, false) : `<p class="small muted">None this year.</p>`}</div>
    <div class="card proprep"><h3 style="margin-top:0">Expenses by Schedule C line</h3>
      ${b.settings.folders.length || b.settings.tag ? `<p class="small muted">Documents with an amount in ${[...b.settings.folders.map((f) => `<code>${(0, import_dom.esc)(f)}</code>`), b.settings.tag ? `tagged “${(0, import_dom.esc)(b.settings.tag)}”` : ""].filter(Boolean).join(" or ")}.</p>` : ""}
      ${b.lines.map((L) => `<details class="repl"><summary><span class="muted num">${L.line}</span><span class="grow">${(0, import_dom.esc)(L.label)}${L.line === "9" && b.mileage_deduction ? ` <span class="muted small">(not counted: you use the mileage rate)</span>` : ""}</span><span class="num">${(0, import_items.money)(L.total)}</span><span class="muted small">${L.items.length}</span></summary>
        <div class="list">${L.items.map((x) => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${(0, import_dom.esc)(x.title || x.name)}</div><div class="path">${[d(x.d), x.correspondent, (0, import_items.money)(x.amount)].filter(Boolean).map(String).map(import_dom.esc).join(" · ")}</div></div></div>`).join("")}</div></details>`).join("") || `<p class="small muted">No expenses found. In Settings here, say which folders or which tag hold the business's receipts.</p>`}
      <div class="repsum"><span>Mileage: ${b.miles.toLocaleString()} miles at ${(0, import_items.money)(b.settings.rate)}</span><b>${(0, import_items.money)(b.mileage_deduction)}</b></div></div>
    <div class="grid2"><div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Mileage</h3><button class="sm" data-act="bizTripNew">${(0, import_dom.icon)("plus")} Trip</button></div><div id="biztrip"></div>
        ${b.trips.slice(0, 50).map((t) => `<div class="row small" style="padding:4px 0;border-bottom:1px solid var(--line)"><span>${d(t.day)}</span><span class="grow">&nbsp;${(0, import_dom.esc)(t.purpose)}${t.route ? ` <span class="muted">${(0, import_dom.esc)(t.route)}</span>` : ""}</span><b>${t.miles}</b>&nbsp;mi&nbsp;<a href="javascript:void 0" data-act="bizTripDel" data-id="${t.id}">✕</a></div>`).join("") || `<p class="small muted">No trips this year.</p>`}</div>
      <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Clients</h3><button class="sm" data-act="bizClientNew">${(0, import_dom.icon)("plus")} Client</button></div><div id="bizclient"></div>
        ${b.clients.map((c) => `<div class="row small" style="padding:4px 0;border-bottom:1px solid var(--line)"><b class="grow">${(0, import_dom.esc)(c.name)}</b><span class="muted">${c.invoices} invoice${c.invoices === 1 ? "" : "s"} · paid ${(0, import_items.money)(c.paid)}${c.owed ? ` · <b>owes ${(0, import_items.money)(c.owed)}</b>` : ""}</span></div>`).join("") || `<p class="small muted">No clients yet.</p>`}</div></div>
    <p class="small muted">A starting point for you or your accountant, not tax advice: check each line. Mileage uses the rate in Settings; look up the IRS standard mileage rate for the year.</p>`;
    if (params.invoice_from) invoiceFrom(Number(params.invoice_from));
  }
  function invTable(rows, unpaid) {
    return `<div class="tablewrap"><table class="small"><tr class="muted"><td>Number</td><td>Client</td><td>Issued</td><td>Due</td><td class="num">Amount</td><td></td></tr>
    ${rows.map((i) => `<tr><td>${i.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${i.item_id}">${(0, import_dom.esc)(i.number)}</a>` : (0, import_dom.esc)(i.number)}</td><td>${(0, import_dom.esc)(i.client ?? "")}</td><td>${d(i.issued)}</td>
      <td>${d(i.due)}${unpaid && i.overdue ? ` <span class="chip due over">overdue</span>` : ""}</td><td class="num">${(0, import_items.money)(i.amount)}</td>
      <td>${i.paid_on ? `<span class="muted">paid ${d(i.paid_on)}</span>` : `<button class="sm" data-act="bizPaid" data-id="${i.id}">Paid</button>`} <a href="javascript:void 0" data-act="bizInvDel" data-id="${i.id}" aria-label="Delete">✕</a></td></tr>`).join("")}</table></div>`;
  }
  var reload = () => B && viewBusiness({ year: String(B.year) });
  var clientOpts = (sel = "") => `<option value="">No client</option>${(B?.clients ?? []).map((c) => `<option value="${c.id}" ${c.name === sel ? "selected" : ""}>${(0, import_dom.esc)(c.name)}</option>`).join("")}`;
  function invForm(pre = {}) {
    (0, import_dom.$)("#bizinv").innerHTML = `<div class="grid2" style="margin-top:10px"><div class="field"><label>Number</label><input id="ivNum" value="${(0, import_dom.esc)(pre.number || B?.next_number || "")}"></div><div class="field"><label>Client</label><select id="ivClient">${clientOpts(pre.client)}</select></div>
    <div class="field"><label>Amount</label><input id="ivAmt" inputmode="decimal" value="${pre.amount ?? ""}"></div><div class="field"><label>Issued</label><input id="ivIssued" type="date" value="${pre.issued || today()}"></div>
    <div class="field"><label>Due</label><input id="ivDue" type="date" value="${pre.due || ""}"></div></div>${pre.item_id ? `<input type="hidden" id="ivItem" value="${pre.item_id}"><p class="small muted">Linked to the document it came from.</p>` : ""}
    <div class="row"><button class="primary sm" data-act="bizInvSave">Save</button><button class="sm" data-act="bizCancel" data-t="bizinv">Cancel</button></div>`;
  }
  var change = { bizYear: (el) => (0, import_router.go)("business", { year: el.value }) };
  var actions = {
    bizCancel: (el) => {
      (0, import_dom.$)("#" + (el.dataset.t ?? "")).innerHTML = "";
    },
    bizInvNew: () => invForm(),
    bizInvSave: () => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)("/api/business/invoices", { method: "POST", body: { number: v("ivNum"), client_id: v("ivClient") || null, amount: v("ivAmt"), issued: v("ivIssued"), due: v("ivDue") || null, item_id: v("ivItem") || null } });
      (0, import_dom.toast)("Invoice added");
      reload();
    }),
    bizPaid: (el) => (0, import_dom.guard)(async () => {
      const on = prompt("Paid on (YYYY-MM-DD):", today());
      if (!on) return;
      await (0, import_dom.api)(`/api/business/invoices/${el.dataset.id}`, { method: "PUT", body: { paid_on: on } });
      reload();
    }),
    bizInvDel: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Delete this invoice? The document stays where it is.")) return;
      await (0, import_dom.api)(`/api/business/invoices/${el.dataset.id}`, { method: "DELETE" });
      reload();
    }),
    bizTripNew: () => {
      (0, import_dom.$)("#biztrip").innerHTML = `<div class="grid2" style="margin-top:8px"><div class="field"><label>Date</label><input id="tpDay" type="date" value="${today()}"></div><div class="field"><label>Miles</label><input id="tpMiles" inputmode="decimal"></div>
      <div class="field"><label>Why</label><input id="tpWhy" placeholder="Client meeting"></div><div class="field"><label>From → to</label><input id="tpRoute"></div></div><button class="primary sm" data-act="bizTripSave">Add trip</button>`;
    },
    bizTripSave: () => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)("/api/business/mileage", { method: "POST", body: { day: v("tpDay"), miles: v("tpMiles"), purpose: v("tpWhy"), route: v("tpRoute") } });
      reload();
    }),
    bizTripDel: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/business/mileage/${el.dataset.id}`, { method: "DELETE" });
      reload();
    }),
    bizClientNew: () => {
      (0, import_dom.$)("#bizclient").innerHTML = `<div class="grid2" style="margin-top:8px"><div class="field"><label>Name</label><input id="clName"></div><div class="field"><label>Email</label><input id="clEmail" type="email"></div></div><button class="primary sm" data-act="bizClientSave">Add client</button>`;
    },
    bizClientSave: () => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)("/api/business/clients", { method: "POST", body: { name: v("clName"), email: v("clEmail") } });
      reload();
    }),
    bizSet: () => {
      const s = B?.settings;
      (0, import_dom.$)("#bizform").innerHTML = `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2"><div class="field"><label>Business name</label><input id="bsName" value="${(0, import_dom.esc)(s?.name ?? "")}"></div>
      <div class="field"><label>Rate per mile</label><input id="bsRate" inputmode="decimal" value="${s?.rate ?? 0.7}"></div>
      <div class="field"><label>Folders with the business's receipts (one per line)</label><textarea id="bsFolders" rows="3">${(0, import_dom.esc)((s?.folders ?? []).join("\n"))}</textarea></div>
      <div class="field"><label>Or documents tagged</label><input id="bsTag" value="${(0, import_dom.esc)(s?.tag ?? "business")}"></div></div>
      <div class="row"><button class="primary sm" data-act="bizSetSave">Save</button><button class="sm" data-act="bizCancel" data-t="bizform">Cancel</button></div></div>`;
    },
    bizSetSave: () => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)("/api/business/settings", { method: "PUT", body: { name: v("bsName"), rate: v("bsRate"), tag: v("bsTag"), folders: (0, import_dom.$)("#bsFolders").value.split("\n").map((x) => x.trim()).filter(Boolean) } });
      (0, import_dom.toast)("Saved");
      reload();
    })
  };
  var invoiceFrom = (id) => (0, import_dom.guard)(async () => {
    invForm(await (0, import_dom.api)(`/api/business/invoices/from/${id}`));
  });
  async function businessHome() {
    const b = await (0, import_dom.api)("/api/business").catch(() => null);
    if (!b || !b.invoices.length && !b.unpaid.length) return "";
    return (0, import_home.homeCard)((0, import_dom.esc)(b.settings.name || "Business"), "#/business", `<div class="hbig">${(0, import_items.money)(b.owed)}<span>owed to you${b.overdue ? `, ${(0, import_items.money)(b.overdue)} overdue` : ""}</span></div><div class="small muted">${(0, import_items.money)(b.income)} paid in ${b.year}</div>`);
  }
  var drawerButton = (it) => it.amount && /invoice/i.test(it.doc_type ?? "") ? `<button data-act="goto" data-to="#/business?invoice_from=${it.id}">${(0, import_dom.icon)("briefcase")} Add as an invoice I sent</button>` : "";

  // ../../plugins/business/web/index.ts
  (0, import_extras.register)({
    id: "business",
    nav: [["business", "Business", "briefcase"]],
    pages: { business: viewBusiness },
    actions,
    change,
    home: businessHome,
    drawer: drawerButton
  });
})();
