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
  var import_dom2 = __toESM(require_dom());
  var import_items2 = __toESM(require_items());
  var import_preview = __toESM(require_preview());
  var import_router = __toESM(require_router());
  var import_state2 = __toESM(require_state());

  // ../../plugins/inventory/web/upkeep.ts
  var import_dom = __toESM(require_dom());
  var import_items = __toESM(require_items());
  var import_state = __toESM(require_state());
  var U = {};
  var d = (s) => s ? (0, import_dom.fmtDate)(s + "T00:00:00") : "";
  var val = (id) => ((0, import_dom.$maybe)("#" + id)?.value ?? "").trim();
  var every = (m) => m === 1 ? "every month" : m % 12 === 0 ? m === 12 ? "every year" : `every ${m / 12} years` : `every ${m} months`;
  var homeTabs = (on) => `<div class="segl noprint" style="margin-bottom:10px">
  <a href="#/inventory" class="${on === "inventory" ? "on" : ""}">Inventory</a><a href="#/upkeep" class="${on === "upkeep" ? "on" : ""}">Upkeep</a></div>`;
  async function viewUpkeep() {
    const s = U.d = await (0, import_dom.api)("/api/upkeep");
    const days = (t) => t.next_due ? Math.round(((/* @__PURE__ */ new Date(t.next_due + "T00:00:00")).getTime() - Date.now()) / 864e5) : null;
    (0, import_state.view)().innerHTML = `${homeTabs("upkeep")}<div class="toolbar"><h2 style="margin:0">Upkeep</h2><span class="muted small">${s.tasks.length} job${s.tasks.length === 1 ? "" : "s"}${s.spent_year ? ` · ${(0, import_items.money)(s.spent_year)} in the last year` : ""}</span>
      <button class="primary sm right" data-act="upNew">${(0, import_dom.icon)("plus")} Add a job</button></div>
    <p class="muted small">Jobs that come round again, how often, and each time's cost and who did it. The next time for each shows in Coming up.</p>
    <div id="upform"></div>
    ${s.tasks.length ? `<div class="list">${s.tasks.map((t) => {
      const n = days(t);
      return `<div class="it"><div class="tn"><span class="tnicon">${(0, import_dom.icon)("house")}</span></div><div class="grow">
        <div class="name">${(0, import_dom.esc)(t.name)}${t.place ? ` <span class="muted small">${(0, import_dom.esc)(t.place)}</span>` : ""}</div>
        <div class="path">${[every(t.every_months), t.item_name && `for the ${t.item_name}`, t.last_done ? `last done ${d(t.last_done)}` : "never done here yet", t.times > 1 && `${t.times} times`, t.spent && `${(0, import_items.money)(t.spent)} spent`].filter(Boolean).map((x) => (0, import_dom.esc)(x)).join(" · ")}</div>
        ${t.next_due ? `<div class="chips" style="margin-top:4px"><span class="chip ${t.overdue ? "due over" : n !== null && n <= 14 ? "due soon" : ""}">${t.overdue ? `overdue since ${d(t.next_due)}` : `next ${d(t.next_due)}`}</span></div>` : ""}
        <div id="uplog${t.id}"></div></div>
        <div class="row"><button class="sm primary" data-act="upDone" data-id="${t.id}">Done</button><button class="sm" data-act="upHist" data-id="${t.id}">History</button><button class="sm" data-act="upEdit" data-id="${t.id}">Edit</button></div></div>`;
    }).join("")}</div>` : `<div class="empty">No jobs yet. Pick some to start with below, or add your own.</div>`}
    ${s.starters.length ? `<h3>Common jobs</h3><div class="chips">${s.starters.map((x) => `<button class="chip" data-act="upStarter" data-name="${(0, import_dom.esc)(x.name)}" data-every="${x.every_months}">+ ${(0, import_dom.esc)(x.name)} <span class="muted">(${every(x.every_months)})</span></button>`).join("")}</div>` : ""}`;
  }
  function taskForm(t = {}) {
    const s = U.d;
    return `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2">
    <div class="field"><label>Job</label><input id="upName" value="${(0, import_dom.esc)(t.name ?? "")}" placeholder="Replace the furnace filter"></div>
    <div class="field"><label>Every (months)</label><input id="upEvery" type="number" min="1" max="240" value="${t.every_months ?? 12}"></div>
    <div class="field"><label>Last done</label><input id="upLast" type="date" value="${t.last_done ?? ""}"></div>
    <div class="field"><label>For (from the inventory)</label><select id="upItem"><option value="">Nothing in particular</option>${(s?.items ?? []).map((i) => `<option value="${i.id}" ${i.id === t.inventory_id ? "selected" : ""}>${(0, import_dom.esc)(i.name)}</option>`).join("")}</select></div>
    ${s?.places.length ? `<div class="field"><label>Which house</label><select id="upPlace"><option value="">Home</option>${s.places.map((p) => `<option ${p === t.place ? "selected" : ""}>${(0, import_dom.esc)(p)}</option>`).join("")}</select></div>` : ""}
    <div class="field"><label>Notes (filter size, who to call)</label><input id="upNotes" value="${(0, import_dom.esc)(t.notes ?? "")}"></div></div>
    <div class="row"><button class="primary sm" data-act="upSave" data-id="${t.id ?? ""}">Save</button><button class="sm" data-act="upCancel">Cancel</button>${t.id ? `<button class="sm ghost right" data-act="upDel" data-id="${t.id}">Delete</button>` : ""}</div></div>`;
  }
  var actions = {
    upNew: () => {
      (0, import_dom.$)("#upform").innerHTML = taskForm();
      (0, import_dom.$)("#upName").focus();
    },
    upStarter: (el) => {
      (0, import_dom.$)("#upform").innerHTML = taskForm({ name: el.dataset.name, every_months: Number(el.dataset.every) });
      (0, import_dom.$)("#upform").scrollIntoView({ block: "start" });
    },
    upEdit: (el) => {
      const t = U.d?.tasks.find((x) => x.id === Number(el.dataset.id));
      (0, import_dom.$)("#upform").innerHTML = taskForm(t);
      (0, import_dom.$)("#upform").scrollIntoView({ block: "start" });
    },
    upCancel: () => {
      (0, import_dom.$)("#upform").innerHTML = "";
    },
    upSave: (el) => (0, import_dom.guard)(async () => {
      const body = {
        name: val("upName"),
        every_months: Number(val("upEvery")) || 12,
        last_done: val("upLast") || null,
        inventory_id: val("upItem") || null,
        place: val("upPlace"),
        notes: val("upNotes")
      };
      await (0, import_dom.api)(el.dataset.id ? `/api/upkeep/${el.dataset.id}` : "/api/upkeep", { method: el.dataset.id ? "PUT" : "POST", body });
      (0, import_dom.toast)("Saved");
      viewUpkeep();
    }),
    upDel: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Delete this job and its history?")) return;
      await (0, import_dom.api)(`/api/upkeep/${el.dataset.id}`, { method: "DELETE" });
      viewUpkeep();
    }),
    upDone: (el) => {
      const id = el.dataset.id ?? "";
      (0, import_dom.$)(`#uplog${id}`).innerHTML = `<div class="grid2" style="margin-top:8px">
      <div class="field"><label>Done on</label><input id="udOn${id}" type="date" value="${(/* @__PURE__ */ new Date()).toISOString().slice(0, 10)}"></div>
      <div class="field"><label>Who did it</label><input id="udWho${id}" placeholder="Me, or the company"></div>
      <div class="field"><label>Cost</label><input id="udCost${id}" inputmode="decimal"></div><div class="field"><label>Notes</label><input id="udNotes${id}"></div></div>
      <button class="primary sm" data-act="upDoneSave" data-id="${id}">Save</button>`;
    },
    upDoneSave: (el) => (0, import_dom.guard)(async () => {
      const id = el.dataset.id ?? "";
      await (0, import_dom.api)(`/api/upkeep/${id}/done`, { method: "POST", body: { done_on: val(`udOn${id}`) || null, who: val(`udWho${id}`), cost: val(`udCost${id}`) || null, notes: val(`udNotes${id}`) } });
      (0, import_dom.toast)("Done. The next time moved on.");
      viewUpkeep();
    }),
    upHist: (el) => (0, import_dom.guard)(async () => {
      const id = el.dataset.id ?? "";
      const log = await (0, import_dom.api)(`/api/upkeep/${id}/log`);
      (0, import_dom.$)(`#uplog${id}`).innerHTML = log.length ? `<table class="small" style="margin-top:8px">${log.map((l) => `<tr><td>${d(l.done_on)}</td><td>${(0, import_dom.esc)(l.who)}</td><td>${l.cost != null ? (0, import_items.money)(l.cost) : ""}</td><td>${(0, import_dom.esc)(l.notes)}</td>
        <td>${l.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${l.item_id}">${(0, import_dom.esc)(l.file_name ?? "receipt")}</a>` : ""}</td><td><a href="javascript:void 0" data-act="upLogDel" data-id="${l.id}" aria-label="Remove">✕</a></td></tr>`).join("")}</table>` : `<p class="small muted">Not done yet.</p>`;
    }),
    upLogDel: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/upkeep-log/${el.dataset.id}`, { method: "DELETE" });
      viewUpkeep();
    })
  };

  // ../../plugins/inventory/web/inventory.ts
  var S = { ivFiles: [] };
  async function viewInventory() {
    const d2 = await (0, import_dom2.api)("/api/inventory");
    S.inv = d2;
    const byCat = {};
    d2.items.forEach((i) => {
      var _a;
      return (byCat[_a = i.category || "Other"] || (byCat[_a] = [])).push(i);
    });
    (0, import_state2.view)().innerHTML = `${homeTabs("inventory")}<div class="toolbar"><h2 style="margin:0">Inventory</h2><span class="muted small">${d2.items.length} item${d2.items.length === 1 ? "" : "s"} · ${(0, import_items2.money)(d2.total)}</span>
      <span class="right row"><button class="primary sm" data-act="invNew">${(0, import_dom2.icon)("plus")} Add</button>${d2.items.length ? `<a class="btn sm" href="/api/inventory/export.csv" download>Spreadsheet</a><a class="btn sm" href="/api/inventory/claim.zip" download>${(0, import_dom2.icon)("download")} Claim pack</a>` : ""}</span></div>
    <p class="muted small">What you'd claim after a theft, fire or flood, with receipts, photos and serial numbers. The claim pack is a spreadsheet plus every linked file. Open a receipt and choose “Add to inventory” to fill one in from it.${d2.missing_receipts ? ` <b>${d2.missing_receipts} without a receipt or photo.</b>` : ""}</p>
    <div id="invform"></div>
    ${d2.items.length ? Object.entries(byCat).map(([c, items]) => `<h3>${(0, import_dom2.esc)(c)} <span class="muted small">${(0, import_items2.money)(items.reduce((a, i) => a + Number(i.price || 0), 0))}</span></h3>
      <div class="list">${items.map((i) => `<div class="it" data-act="invEdit" data-id="${i.id}"><div class="tn">${i.file_rows[0] ? (0, import_items2.thumbHTML)(i.file_rows[0]) : `<span class="tnicon">${(0, import_dom2.icon)("box")}</span>`}</div>
        <div class="grow"><div class="name">${(0, import_dom2.esc)(i.name)}</div><div class="path">${[i.brand, i.model, i.serial && "S/N " + i.serial, i.room, i.purchased, i.price != null ? (0, import_items2.money)(i.price) : ""].filter(Boolean).map(import_dom2.esc).join(" · ")}</div>
        <div class="chips" style="margin-top:4px">${i.warranty_until ? `<span class="chip">warranty to ${(0, import_dom2.fmtDate)(i.warranty_until + "T00:00:00")}</span>` : ""}${i.file_rows.length ? `<span class="chip">${i.file_rows.length} file${i.file_rows.length === 1 ? "" : "s"}</span>` : `<span class="chip due over">no receipt</span>`}</div></div></div>`).join("")}</div>`).join("") : `<div class="empty">Nothing yet. Add your most valuable things first: the car, electronics, appliances, jewelry, tools.</div>`}`;
    if (S.invDraft) {
      invForm(S.invDraft);
      S.invDraft = null;
    }
  }
  function invForm(item) {
    const f = (0, import_dom2.$maybe)("#invform");
    if (!f) return;
    const it = item || {};
    const v = (k) => (0, import_dom2.esc)(it[k] ?? "");
    f.innerHTML = `<div class="card" style="padding:16px;margin-bottom:14px"><h4 style="margin-top:0">${it.id ? `Edit ${(0, import_dom2.esc)(it.name)}` : "Add to the inventory"}</h4>
    <div class="grid2"><div class="field"><label>What it is</label><input id="ivName" value="${v("name")}" maxlength="200"></div>
      <div class="field"><label>Category</label><select id="ivCat">${(S.inv?.categories ?? []).map((c) => `<option ${it.category === c ? "selected" : ""}>${c}</option>`).join("")}</select></div></div>
    <div class="grid2"><div class="field"><label>Brand or store</label><input id="ivBrand" value="${v("brand")}"></div><div class="field"><label>Model</label><input id="ivModel" value="${v("model")}"></div></div>
    <div class="grid2"><div class="field"><label>Serial number</label><input id="ivSerial" value="${v("serial")}"></div><div class="field"><label>Room</label><input id="ivRoom" value="${v("room")}" placeholder="Garage, office…"></div></div>
    <div class="grid2"><div class="field"><label>Bought</label><input id="ivBought" type="date" value="${v("purchased")}"></div><div class="field"><label>Price</label><input id="ivPrice" inputmode="decimal" value="${v("price")}"></div></div>
    <div class="grid2"><div class="field"><label>Warranty until</label><input id="ivWarr" type="date" value="${v("warranty_until")}"></div><div class="field"><label>Notes</label><input id="ivNotes" value="${v("notes")}"></div></div>
    <div class="field"><label>Receipts, photos, manuals</label><div id="ivFiles" class="chips">${(it.file_rows || (it.files || []).map((id) => ({ id, name: `file ${id}` }))).map((x) => `<span class="chip">${(0, import_dom2.esc)(x.title || x.name)} <a href="javascript:void 0" data-act="ivUnlink" data-id="${x.id}" aria-label="Remove">✕</a></span>`).join("")}</div>
      <div class="row" style="margin-top:6px"><input id="ivFind" placeholder="Search for a receipt or photo to link"><button class="sm" data-act="ivFindGo">Find</button></div><div id="ivHits" class="list"></div></div>
    <div class="row" style="margin-top:12px">${it.id ? `<button class="sm" data-act="invDelete" data-id="${it.id}">Delete</button>` : ""}<span class="right row"><button class="sm" data-act="invCancel">Cancel</button><button class="primary sm" data-act="invSave" data-id="${it.id || ""}">Save</button></span></div></div>`;
    S.ivFiles = [...it.files || []];
    f.scrollIntoView({ behavior: "smooth", block: "start" });
    (0, import_dom2.$)("#ivName").focus();
  }
  var actions2 = {
    invNew: () => invForm(null),
    invEdit: (el) => invForm(S.inv?.items.find((i) => i.id === Number(el.dataset.id))),
    invCancel: () => {
      (0, import_dom2.$)("#invform").innerHTML = "";
    },
    ivUnlink: (el) => {
      S.ivFiles = S.ivFiles.filter((i) => i !== Number(el.dataset.id));
      el.closest(".chip")?.remove();
    },
    ivFindGo: () => (0, import_dom2.guard)(async () => {
      const q = (0, import_dom2.$)("#ivFind").value.trim();
      if (!q) return;
      const r = await (0, import_dom2.api)(`/api/search?q=${encodeURIComponent(q)}&limit=8`);
      (0, import_dom2.$)("#ivHits").innerHTML = r.results.map((x) => `<a class="it" href="javascript:void 0" data-act="ivLink" data-id="${x.id}" data-name="${(0, import_dom2.esc)(x.title || x.name)}"><div class="grow"><div class="name">${(0, import_dom2.esc)(x.title || x.name)}</div><div class="path">${(0, import_dom2.esc)(x.path)}</div></div><span class="small">Link</span></a>`).join("") || `<div class="muted small">Nothing found.</div>`;
    }),
    ivLink: (el) => {
      const id = Number(el.dataset.id);
      if (!S.ivFiles.includes(id)) {
        S.ivFiles.push(id);
        (0, import_dom2.$)("#ivFiles").insertAdjacentHTML("beforeend", `<span class="chip">${(0, import_dom2.esc)(el.dataset.name)} <a href="javascript:void 0" data-act="ivUnlink" data-id="${id}">✕</a></span>`);
      }
      el.remove();
    },
    invSave: (el) => (0, import_dom2.guard)(async () => {
      const body = {
        name: (0, import_dom2.$)("#ivName").value,
        category: (0, import_dom2.$)("#ivCat").value,
        brand: (0, import_dom2.$)("#ivBrand").value,
        model: (0, import_dom2.$)("#ivModel").value,
        serial: (0, import_dom2.$)("#ivSerial").value,
        room: (0, import_dom2.$)("#ivRoom").value,
        purchased: (0, import_dom2.$)("#ivBought").value || null,
        price: (0, import_dom2.$)("#ivPrice").value,
        warranty_until: (0, import_dom2.$)("#ivWarr").value || null,
        notes: (0, import_dom2.$)("#ivNotes").value,
        files: S.ivFiles
      };
      if (el.dataset.id) await (0, import_dom2.api)(`/api/inventory/${el.dataset.id}`, { method: "PUT", body });
      else await (0, import_dom2.api)("/api/inventory", { method: "POST", body });
      (0, import_dom2.toast)("Saved");
      viewInventory();
    }),
    invDelete: (el) => (0, import_dom2.guard)(async () => {
      if (!confirm("Remove this from the inventory? Its files stay where they are.")) return;
      await (0, import_dom2.api)(`/api/inventory/${el.dataset.id}`, { method: "DELETE" });
      viewInventory();
    }),
    invFrom: (el) => (0, import_dom2.guard)(async () => {
      const pre = await (0, import_dom2.api)(`/api/inventory/from/${el.dataset.id}`);
      (0, import_preview.closePreview)();
      S.invDraft = pre;
      (0, import_router.go)("inventory");
    })
  };
  var drawerButton = (it) => (0, import_browse.canManage)() && (it.amount || /receipt|invoice|order/i.test(`${it.doc_type || ""} ${it.title || ""}`)) ? `<button data-act="invFrom" data-id="${it.id}">${(0, import_dom2.icon)("box")} Add to inventory</button>` : "";

  // ../../plugins/inventory/web/index.ts
  (0, import_extras.register)({
    id: "inventory",
    nav: [["inventory", "Household", "house"]],
    roles: { viewer: ["inventory", "upkeep"], editor: ["inventory", "upkeep"] },
    pages: { inventory: viewInventory, upkeep: viewUpkeep },
    actions: { ...actions2, ...actions },
    drawer: drawerButton
  });
})();
