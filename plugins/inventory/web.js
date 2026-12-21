/* OneNAS extra "inventory": built from plugins/inventory/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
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

  // core:browse
  var require_browse = __commonJS({
    "core:browse"(exports, module) {
      module.exports = window.OneNAS.mods["browse"];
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

  // core:preview
  var require_preview = __commonJS({
    "core:preview"(exports, module) {
      module.exports = window.OneNAS.mods["preview"];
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

  // ../../plugins/inventory/web/index.ts
  var import_extras = __toESM(require_extras());

  // ../../plugins/inventory/web/inventory.ts
  var import_browse = __toESM(require_browse());
  var import_dom = __toESM(require_dom());
  var import_items = __toESM(require_items());
  var import_preview = __toESM(require_preview());
  var import_router = __toESM(require_router());
  var import_state = __toESM(require_state());
  var S = { ivFiles: [] };
  async function viewInventory() {
    const d = await (0, import_dom.api)("/api/inventory");
    S.inv = d;
    const byCat = {};
    d.items.forEach((i) => {
      var _a;
      return (byCat[_a = i.category || "Other"] || (byCat[_a] = [])).push(i);
    });
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Home inventory</h2><span class="muted small">${d.items.length} item${d.items.length === 1 ? "" : "s"} · ${(0, import_items.money)(d.total)}</span>
      <span class="right row"><button class="primary sm" data-act="invNew">${(0, import_dom.icon)("plus")} Add</button>${d.items.length ? `<a class="btn sm" href="/api/inventory/export.csv" download>Spreadsheet</a><a class="btn sm" href="/api/inventory/claim.zip" download>${(0, import_dom.icon)("download")} Claim pack</a>` : ""}</span></div>
    <p class="muted small">What you'd claim after a theft, fire or flood, with receipts, photos and serial numbers. The claim pack is a spreadsheet plus every linked file. Open a receipt and choose “Add to inventory” to fill one in from it.${d.missing_receipts ? ` <b>${d.missing_receipts} without a receipt or photo.</b>` : ""}</p>
    <div id="invform"></div>
    ${d.items.length ? Object.entries(byCat).map(([c, items]) => `<h3>${(0, import_dom.esc)(c)} <span class="muted small">${(0, import_items.money)(items.reduce((a, i) => a + Number(i.price || 0), 0))}</span></h3>
      <div class="list">${items.map((i) => `<div class="it" data-act="invEdit" data-id="${i.id}"><div class="tn">${i.file_rows[0] ? (0, import_items.thumbHTML)(i.file_rows[0]) : `<span class="tnicon">${(0, import_dom.icon)("box")}</span>`}</div>
        <div class="grow"><div class="name">${(0, import_dom.esc)(i.name)}</div><div class="path">${[i.brand, i.model, i.serial && "S/N " + i.serial, i.room, i.purchased, i.price != null ? (0, import_items.money)(i.price) : ""].filter(Boolean).map(import_dom.esc).join(" · ")}</div>
        <div class="chips" style="margin-top:4px">${i.warranty_until ? `<span class="chip">warranty to ${(0, import_dom.fmtDate)(i.warranty_until + "T00:00:00")}</span>` : ""}${i.file_rows.length ? `<span class="chip">${i.file_rows.length} file${i.file_rows.length === 1 ? "" : "s"}</span>` : `<span class="chip due over">no receipt</span>`}</div></div></div>`).join("")}</div>`).join("") : `<div class="empty">Nothing yet. Add your most valuable things first: the car, electronics, appliances, jewelry, tools.</div>`}`;
    if (S.invDraft) {
      invForm(S.invDraft);
      S.invDraft = null;
    }
  }
  function invForm(item) {
    const f = (0, import_dom.$maybe)("#invform");
    if (!f) return;
    const it = item || {};
    const v = (k) => (0, import_dom.esc)(it[k] ?? "");
    f.innerHTML = `<div class="card" style="padding:16px;margin-bottom:14px"><h4 style="margin-top:0">${it.id ? `Edit ${(0, import_dom.esc)(it.name)}` : "Add to the inventory"}</h4>
    <div class="grid2"><div class="field"><label>What it is</label><input id="ivName" value="${v("name")}" maxlength="200"></div>
      <div class="field"><label>Category</label><select id="ivCat">${(S.inv?.categories ?? []).map((c) => `<option ${it.category === c ? "selected" : ""}>${c}</option>`).join("")}</select></div></div>
    <div class="grid2"><div class="field"><label>Brand or store</label><input id="ivBrand" value="${v("brand")}"></div><div class="field"><label>Model</label><input id="ivModel" value="${v("model")}"></div></div>
    <div class="grid2"><div class="field"><label>Serial number</label><input id="ivSerial" value="${v("serial")}"></div><div class="field"><label>Room</label><input id="ivRoom" value="${v("room")}" placeholder="Garage, office…"></div></div>
    <div class="grid2"><div class="field"><label>Bought</label><input id="ivBought" type="date" value="${v("purchased")}"></div><div class="field"><label>Price</label><input id="ivPrice" inputmode="decimal" value="${v("price")}"></div></div>
    <div class="grid2"><div class="field"><label>Warranty until</label><input id="ivWarr" type="date" value="${v("warranty_until")}"></div><div class="field"><label>Notes</label><input id="ivNotes" value="${v("notes")}"></div></div>
    <div class="field"><label>Receipts, photos, manuals</label><div id="ivFiles" class="chips">${(it.file_rows || (it.files || []).map((id) => ({ id, name: `file ${id}` }))).map((x) => `<span class="chip">${(0, import_dom.esc)(x.title || x.name)} <a href="javascript:void 0" data-act="ivUnlink" data-id="${x.id}" aria-label="Remove">✕</a></span>`).join("")}</div>
      <div class="row" style="margin-top:6px"><input id="ivFind" placeholder="Search for a receipt or photo to link"><button class="sm" data-act="ivFindGo">Find</button></div><div id="ivHits" class="list"></div></div>
    <div class="row" style="margin-top:12px">${it.id ? `<button class="sm" data-act="invDelete" data-id="${it.id}">Delete</button>` : ""}<span class="right row"><button class="sm" data-act="invCancel">Cancel</button><button class="primary sm" data-act="invSave" data-id="${it.id || ""}">Save</button></span></div></div>`;
    S.ivFiles = [...it.files || []];
    f.scrollIntoView({ behavior: "smooth", block: "start" });
    (0, import_dom.$)("#ivName").focus();
  }
  var actions = {
    invNew: () => invForm(null),
    invEdit: (el) => invForm(S.inv?.items.find((i) => i.id === Number(el.dataset.id))),
    invCancel: () => {
      (0, import_dom.$)("#invform").innerHTML = "";
    },
    ivUnlink: (el) => {
      S.ivFiles = S.ivFiles.filter((i) => i !== Number(el.dataset.id));
      el.closest(".chip")?.remove();
    },
    ivFindGo: () => (0, import_dom.guard)(async () => {
      const q = (0, import_dom.$)("#ivFind").value.trim();
      if (!q) return;
      const r = await (0, import_dom.api)(`/api/search?q=${encodeURIComponent(q)}&limit=8`);
      (0, import_dom.$)("#ivHits").innerHTML = r.results.map((x) => `<a class="it" href="javascript:void 0" data-act="ivLink" data-id="${x.id}" data-name="${(0, import_dom.esc)(x.title || x.name)}"><div class="grow"><div class="name">${(0, import_dom.esc)(x.title || x.name)}</div><div class="path">${(0, import_dom.esc)(x.path)}</div></div><span class="small">Link</span></a>`).join("") || `<div class="muted small">Nothing found.</div>`;
    }),
    ivLink: (el) => {
      const id = Number(el.dataset.id);
      if (!S.ivFiles.includes(id)) {
        S.ivFiles.push(id);
        (0, import_dom.$)("#ivFiles").insertAdjacentHTML("beforeend", `<span class="chip">${(0, import_dom.esc)(el.dataset.name)} <a href="javascript:void 0" data-act="ivUnlink" data-id="${id}">✕</a></span>`);
      }
      el.remove();
    },
    invSave: (el) => (0, import_dom.guard)(async () => {
      const body = {
        name: (0, import_dom.$)("#ivName").value,
        category: (0, import_dom.$)("#ivCat").value,
        brand: (0, import_dom.$)("#ivBrand").value,
        model: (0, import_dom.$)("#ivModel").value,
        serial: (0, import_dom.$)("#ivSerial").value,
        room: (0, import_dom.$)("#ivRoom").value,
        purchased: (0, import_dom.$)("#ivBought").value || null,
        price: (0, import_dom.$)("#ivPrice").value,
        warranty_until: (0, import_dom.$)("#ivWarr").value || null,
        notes: (0, import_dom.$)("#ivNotes").value,
        files: S.ivFiles
      };
      if (el.dataset.id) await (0, import_dom.api)(`/api/inventory/${el.dataset.id}`, { method: "PUT", body });
      else await (0, import_dom.api)("/api/inventory", { method: "POST", body });
      (0, import_dom.toast)("Saved");
      viewInventory();
    }),
    invDelete: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Remove this from the inventory? Its files stay where they are.")) return;
      await (0, import_dom.api)(`/api/inventory/${el.dataset.id}`, { method: "DELETE" });
      viewInventory();
    }),
    invFrom: (el) => (0, import_dom.guard)(async () => {
      const pre = await (0, import_dom.api)(`/api/inventory/from/${el.dataset.id}`);
      (0, import_preview.closePreview)();
      S.invDraft = pre;
      (0, import_router.go)("inventory");
    })
  };
  var drawerButton = (it) => (0, import_browse.canManage)() && (it.amount || /receipt|invoice|order/i.test(`${it.doc_type || ""} ${it.title || ""}`)) ? `<button data-act="invFrom" data-id="${it.id}">${(0, import_dom.icon)("box")} Add to inventory</button>` : "";

  // ../../plugins/inventory/web/index.ts
  (0, import_extras.register)({
    id: "inventory",
    nav: [["inventory", "Inventory", "box"]],
    roles: { viewer: ["inventory"], editor: ["inventory"] },
    pages: { inventory: viewInventory },
    actions,
    drawer: drawerButton
  });
})();
