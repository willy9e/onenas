/* OneNAS extra "taxes": built from plugins/taxes/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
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

  // ../../plugins/taxes/web/index.ts
  var import_extras2 = __toESM(require_extras());
  var import_router = __toESM(require_router());

  // ../../plugins/taxes/web/taxes.ts
  var import_dom = __toESM(require_dom());
  var import_extras = __toESM(require_extras());
  var import_items = __toESM(require_items());
  var import_state = __toESM(require_state());
  async function viewTaxes(params) {
    const y = Number(params.year) || (/* @__PURE__ */ new Date()).getFullYear() - ((/* @__PURE__ */ new Date()).getMonth() < 9 ? 1 : 0);
    const d = await (0, import_dom.api)(`/api/taxes/${y}`);
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Taxes</h2><select data-act="taxYear" aria-label="Tax year">${Array.from({ length: 8 }, (_, i) => (/* @__PURE__ */ new Date()).getFullYear() - i).map((v) => `<option ${v === y ? "selected" : ""}>${v}</option>`).join("")}</select>
      <span class="right"><a class="btn primary sm" href="/api/taxes/${y}/zip" download>${(0, import_dom.icon)("download")} Download tax pack</a></span></div>
    <p class="muted small">Your ${y} tax documents in one place: forms (which usually arrive early the next year), property tax, donations and more${(0, import_extras.hasExtra)("rentals") ? ", plus each rental's income and expenses" : ""}. The download is a zip for your accountant with a README. It's a starting point, not tax advice: check it before using it.</p>
    ${d.missing.length ? `<div class="card note" style="margin-bottom:14px"><b>Not found yet for ${y}</b> <span class="muted small">(they came for ${y - 1})</span>
      <ul class="small" style="margin:8px 0 0 18px;padding:0">${d.missing.map((m) => `<li>${(0, import_dom.esc)(m.label.split(" (")[0])}${m.from ? ` from <b>${(0, import_dom.esc)(m.from)}</b>` : ""} <a href="javascript:void 0" data-act="open" data-id="${m.last_year}">last year's</a></li>`).join("")}</ul></div>` : ""}
    ${d.rentals.length ? `<h3>Rental properties</h3><div class="list">${d.rentals.map((p) => `<a class="it" href="#/properties/${p.id}"><div class="tn"><span class="tnicon">${(0, import_dom.icon)("house")}</span></div><div class="grow"><div class="name">${(0, import_dom.esc)(p.name)}</div>
      <div class="path">Income ${(0, import_items.money)(p.income)} · expenses ${(0, import_items.money)(p.expenses)} · net ${(0, import_items.money)(p.net)}</div></div></a>`).join("")}</div>` : ""}
    ${d.groups.length ? d.groups.map((g) => `<h3>${(0, import_dom.esc)(g.label)} <span class="muted small">${g.docs.length}</span></h3><div class="list">${g.docs.map((x) => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${(0, import_dom.esc)(x.title || x.name)}</div>
      <div class="path">${[x.correspondent, x.doc_date, x.amount != null ? (0, import_items.money)(x.amount) : ""].filter(Boolean).map(import_dom.esc).join(" · ")}</div></div></div>`).join("")}</div>`).join("") : `<div class="empty">No ${y} tax documents found yet. W-2s, 1099s and 1098s show up here once OneNAS has read them.</div>`}`;
  }

  // ../../plugins/taxes/web/index.ts
  (0, import_extras2.register)({
    id: "taxes",
    nav: [["taxes", "Taxes", "taxes"]],
    roles: { viewer: ["taxes"], editor: ["taxes"] },
    pages: { taxes: viewTaxes },
    change: { taxYear: (el) => (0, import_router.go)("taxes", { year: el.value }) }
  });
})();
