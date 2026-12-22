/* OneNAS extra "vehicles": built from plugins/vehicles/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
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

  // core:state
  var require_state = __commonJS({
    "core:state"(exports, module) {
      module.exports = window.OneNAS.mods["state"];
    }
  });

  // ../../plugins/vehicles/web/index.ts
  var import_extras = __toESM(require_extras());
  var import_router2 = __toESM(require_router());

  // ../../plugins/vehicles/web/vehicles.ts
  var import_browse = __toESM(require_browse());
  var import_dom = __toESM(require_dom());
  var import_home = __toESM(require_home());
  var import_items = __toESM(require_items());
  var import_router = __toESM(require_router());
  var import_state = __toESM(require_state());
  var V = { found: [] };
  var d = (s) => s ? (0, import_dom.fmtDate)(s + "T00:00:00") : "";
  var soon = (s) => {
    if (!s) return "";
    const n = Math.round(((/* @__PURE__ */ new Date(s + "T00:00:00")).getTime() - Date.now()) / 864e5);
    return n < 0 ? `<span class="chip due over">${-n} days ago</span>` : n <= 30 ? `<span class="chip due">in ${n} days</span>` : "";
  };
  var mi = (n) => n == null ? "" : `${Math.round(n).toLocaleString()} mi`;
  async function viewVehicles(params, rest) {
    if (rest) return viewVehicle(Number(rest));
    const list = await (0, import_dom.api)("/api/vehicles");
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Vehicles</h2>${(0, import_browse.canManage)() ? `<button class="sm primary right" data-act="vhNew">${(0, import_dom.icon)("plus")} Add a vehicle</button>` : ""}</div>
    <p class="muted small">Registration, insurance and inspection dates (they show in Coming up), the service log, mileage, and reminders like an oil change every 5,000 miles or 6 months.</p>
    <div id="vhform"></div>
    ${list.length ? `<div class="propgrid">${list.map((v) => `<a class="card propcard" href="#/vehicles/${v.id}"><div class="row">${(0, import_dom.icon)("car")}<b class="grow">${(0, import_dom.esc)(v.name)}</b>${v.overdue ? `<span class="chip due over">${v.overdue} due</span>` : ""}</div>
        <div class="muted small">${[v.year, v.make, v.model].filter(Boolean).map(String).map(import_dom.esc).join(" ")}${v.plate ? ` · ${(0, import_dom.esc)(v.plate)}` : ""}</div>
        <div class="propstats">${v.miles_now != null ? `<span><b>${mi(v.miles_now)}</b></span>` : ""}${v.next ? `<span>${(0, import_dom.esc)(v.next.what)} <b>${d(v.next.due_on)}</b></span>` : ""}<span><b>${(0, import_items.money)(v.spent_this_year)}</b> this year</span></div></a>`).join("")}</div>` : `<div class="empty">No vehicles yet. Add one with its plate or VIN, and OneNAS finds its receipts and papers.</div>`}`;
    if (params.add) actions.vhNew();
  }
  function formHTML(v = {}) {
    const f = (k, label, type = "text", ph = "") => `<div class="field"><label>${label}</label><input name="${k}" type="${type}" value="${(0, import_dom.esc)(String(v[k] ?? ""))}" placeholder="${ph}"></div>`;
    return `<form class="card propedit vhedit" data-id="${v.id || ""}" style="padding:16px;margin-bottom:14px"><h3 style="margin-top:0">${v.id ? "Edit vehicle" : "Add a vehicle"}</h3>
    <div class="grid2">${f("name", "Name", "text", "Family SUV")}${f("year", "Year", "number", "2022")}${f("make", "Make", "text", "Toyota")}${f("model", "Model", "text", "RAV4")}
      ${f("plate", "Plate")}${f("vin", "VIN")}${f("mileage", "Mileage now", "number")}${f("keywords", "Other words its papers use (comma separated)")}
      ${f("reg_expires", "Registration ends", "date")}${f("insurance_expires", "Insurance ends", "date")}${f("inspection_expires", "Inspection due", "date")}</div>
    <div class="row"><button class="primary" type="submit">${v.id ? "Save" : "Add vehicle"}</button><button type="button" data-act="vhCancel">Cancel</button>
      ${v.id ? `<button type="button" class="ghost right" data-act="vhDel" data-id="${v.id}">Delete vehicle</button>` : ""}</div></form>`;
  }
  document.addEventListener("submit", (e) => {
    const f = e.target.closest(".vhedit");
    if (!f) return;
    e.preventDefault();
    const body = Object.fromEntries(new FormData(f)), id = f.dataset.id;
    (0, import_dom.guard)(async () => {
      const v = await (0, import_dom.api)(id ? `/api/vehicles/${id}` : "/api/vehicles", { method: id ? "PUT" : "POST", body });
      (0, import_dom.toast)(id ? "Saved" : "Vehicle added");
      (0, import_router.go)("vehicles", {}, String(v.id));
    });
  });
  async function viewVehicle(id) {
    const p = V.page = await (0, import_dom.api)(`/api/vehicles/${id}`), v = p.vehicle, can = (0, import_browse.canManage)();
    const dates = [["Registration ends", v.reg_expires], ["Insurance ends", v.insurance_expires], ["Inspection due", v.inspection_expires]];
    (0, import_state.view)().innerHTML = `<div class="toolbar"><a href="#/vehicles" class="small">‹ Vehicles</a></div>
    <div class="toolbar"><h2 style="margin:0">${(0, import_dom.esc)(v.name)}</h2><span class="muted">${[v.year, v.make, v.model].filter(Boolean).map(String).map(import_dom.esc).join(" ")}${v.plate ? ` · ${(0, import_dom.esc)(v.plate)}` : ""}${v.vin ? ` · VIN ${(0, import_dom.esc)(v.vin)}` : ""}</span>
      ${can ? `<span class="right row"><button class="sm" data-act="vhEdit">Edit</button></span>` : ""}</div>
    <div id="vhform"></div>
    <div class="grid2"><div class="card proprep"><h3 style="margin-top:0">Dates</h3>${dates.map(([l, x]) => `<div class="row" style="padding:4px 0"><span class="grow">${l}</span>${x ? `<b>${d(x)}</b> ${soon(x)}` : `<span class="muted">not set</span>`}</div>`).join("")}
        <div class="row" style="padding:4px 0"><span class="grow">Miles now</span><b>${mi(v.miles_now) || "–"}</b>${p.pace ? `<span class="muted small">&nbsp;about ${Math.round(p.pace * 365).toLocaleString()} a year</span>` : ""}</div></div>
      <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Reminders</h3>${can ? `<button class="sm" data-act="vhRemNew">${(0, import_dom.icon)("plus")} Add</button>` : ""}</div>
        ${p.reminders.map((r) => `<div class="row" style="padding:6px 0;border-bottom:1px solid var(--line)"><div class="grow"><b>${(0, import_dom.esc)(r.what)}</b> <span class="muted small">every ${[r.every_miles && `${r.every_miles.toLocaleString()} mi`, r.every_months && `${r.every_months} months`].filter(Boolean).join(" or ")}</span>
          <div class="small muted">${r.last_on ? `Last ${d(r.last_on)}${r.last_miles != null ? ` at ${mi(r.last_miles)}` : ""}` : "Not in the log yet"}${r.due_on ? ` · next by ${d(r.due_on)}` : ""}${r.miles_left != null ? ` · ${r.miles_left > 0 ? `${r.miles_left.toLocaleString()} mi to go` : "miles reached"}` : ""}</div></div>
          ${r.overdue ? `<span class="chip due over">due</span>` : ""}${can ? `<a href="javascript:void 0" class="small" data-act="vhRemDel" data-id="${r.id}" aria-label="Remove">✕</a>` : ""}</div>`).join("") || `<p class="small muted">None yet.</p>`}
        <div id="vhremform"></div></div></div>
    <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Service log</h3>${can ? `<button class="sm" data-act="vhFind">Find receipts</button><button class="sm primary" data-act="vhSvcNew">${(0, import_dom.icon)("plus")} Add</button>` : ""}</div>
      <div id="vhsvcform"></div>
      ${p.service.length ? `<div class="tablewrap"><table class="small" style="margin-top:8px"><tr class="muted"><td>Date</td><td>What</td><td class="num">Miles</td><td>Where</td><td class="num">Cost</td><td></td></tr>
        ${p.service.map((s) => `<tr><td>${d(s.done_on)}</td><td>${(0, import_dom.esc)(s.what)}${s.item_id ? ` <a href="javascript:void 0" data-act="open" data-id="${s.item_id}">receipt</a>` : ""}</td><td class="num">${s.mileage != null ? s.mileage.toLocaleString() : ""}</td><td>${(0, import_dom.esc)(s.shop)}</td><td class="num">${s.cost != null ? (0, import_items.money)(s.cost) : ""}</td>
          <td>${can ? `<a href="javascript:void 0" class="small" data-act="vhSvcDel" data-id="${s.id}" aria-label="Delete">✕</a>` : ""}</td></tr>`).join("")}</table></div>
        <div class="small muted" style="margin-top:6px">${p.by_year.map((y) => `${y.year}: <b>${(0, import_items.money)(y.total)}</b>`).join(" · ")}</div>` : `<p class="small muted">Nothing logged yet. “Find receipts” looks for receipts that mention this vehicle.</p>`}</div>
    ${p.documents.length ? `<h3>Documents that mention it</h3><div class="list">${p.documents.slice(0, 30).map((x) => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${(0, import_dom.esc)(x.title || x.name)}</div><div class="path">${[x.doc_date && d(x.doc_date), x.correspondent, x.amount != null && (0, import_items.money)(x.amount)].filter(Boolean).map(String).map(import_dom.esc).join(" · ")}</div></div></div>`).join("")}</div>` : ""}`;
  }
  var val = (id) => ((0, import_dom.$maybe)("#" + id)?.value ?? "").trim();
  var reload = () => V.page && viewVehicle(V.page.vehicle.id);
  var actions = {
    vhNew: () => {
      (0, import_dom.$)("#vhform").innerHTML = formHTML();
      (0, import_dom.$)("#vhform input").focus();
    },
    vhEdit: () => {
      if (V.page) (0, import_dom.$)("#vhform").innerHTML = formHTML({ ...V.page.vehicle, keywords: V.page.vehicle.keywords.join(", ") });
    },
    vhCancel: () => {
      (0, import_dom.$)("#vhform").innerHTML = "";
    },
    vhDel: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Delete this vehicle and its log? Its documents stay where they are.")) return;
      await (0, import_dom.api)(`/api/vehicles/${el.dataset.id}`, { method: "DELETE" });
      (0, import_router.go)("vehicles");
    }),
    vhSvcNew: () => {
      (0, import_dom.$)("#vhsvcform").innerHTML = `<div class="grid2" style="margin-top:10px"><div class="field"><label>Date</label><input id="svDay" type="date" value="${(/* @__PURE__ */ new Date()).toISOString().slice(0, 10)}"></div><div class="field"><label>What was done</label><input id="svWhat" placeholder="Oil change"></div>
      <div class="field"><label>Miles</label><input id="svMiles" type="number"></div><div class="field"><label>Cost</label><input id="svCost" inputmode="decimal"></div><div class="field"><label>Where</label><input id="svShop"></div></div>
      <div class="row"><button class="primary sm" data-act="vhSvcSave">Save</button><button class="sm" data-act="vhSvcCancel">Cancel</button></div>`;
    },
    vhSvcCancel: () => {
      (0, import_dom.$)("#vhsvcform").innerHTML = "";
    },
    vhSvcSave: () => (0, import_dom.guard)(async () => {
      if (!V.page) return;
      await (0, import_dom.api)(`/api/vehicles/${V.page.vehicle.id}/service`, { method: "POST", body: { done_on: val("svDay"), what: val("svWhat"), mileage: val("svMiles"), cost: val("svCost"), shop: val("svShop") } });
      (0, import_dom.toast)("Logged");
      reload();
    }),
    vhSvcDel: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Delete this entry?")) return;
      await (0, import_dom.api)(`/api/vehicle-service/${el.dataset.id}`, { method: "DELETE" });
      reload();
    }),
    vhFind: (el) => (0, import_dom.guard)(async () => {
      if (!V.page) return;
      el.disabled = true;
      V.found = await (0, import_dom.api)(`/api/vehicles/${V.page.vehicle.id}/find`);
      el.disabled = false;
      (0, import_dom.$)("#vhsvcform").innerHTML = V.found.length ? `<div class="list small" style="margin-top:10px">${V.found.map((f, i) => `<div class="it"><div class="grow"><div class="name">${(0, import_dom.esc)(f.what)}</div><div class="path">${d(f.done_on)} · ${(0, import_dom.esc)(f.shop)} · ${(0, import_items.money)(f.cost)} · ${(0, import_dom.esc)(f.path)}</div></div><button class="sm" data-act="vhUse" data-i="${i}">Add to log</button></div>`).join("")}</div>` : `<p class="small muted">No receipts mentioning it that aren't in the log. Receipts are matched by the plate, VIN, make and model, and the other words you gave.</p>`;
    }),
    vhUse: (el) => (0, import_dom.guard)(async () => {
      if (!V.page) return;
      const f = V.found[Number(el.dataset.i)];
      await (0, import_dom.api)(`/api/vehicles/${V.page.vehicle.id}/service`, { method: "POST", body: { done_on: f.done_on, what: f.what, cost: f.cost, shop: f.shop, item_id: f.item_id } });
      (0, import_dom.toast)("Added. Add the miles if you know them.");
      reload();
    }),
    vhRemNew: () => {
      (0, import_dom.$)("#vhremform").innerHTML = `<div class="grid2" style="margin-top:8px"><div class="field"><label>What</label><input id="rmWhat" placeholder="Oil change"></div><div class="field"><label>Every (miles)</label><input id="rmMiles" type="number" placeholder="5000"></div><div class="field"><label>or every (months)</label><input id="rmMonths" type="number" placeholder="6"></div></div><button class="primary sm" data-act="vhRemSave">Add reminder</button>`;
    },
    vhRemSave: () => (0, import_dom.guard)(async () => {
      if (!V.page) return;
      await (0, import_dom.api)(`/api/vehicles/${V.page.vehicle.id}/reminders`, { method: "POST", body: { what: val("rmWhat"), every_miles: val("rmMiles"), every_months: val("rmMonths") } });
      reload();
    }),
    vhRemDel: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/vehicle-reminders/${el.dataset.id}`, { method: "DELETE" });
      reload();
    })
  };
  async function vehiclesHome() {
    const list = await (0, import_dom.api)("/api/vehicles").catch(() => []);
    return list.length ? (0, import_home.homeCard)("Vehicles", "#/vehicles", `<div class="hlist">${list.slice(0, 4).map((v) => `<a href="#/vehicles/${v.id}"><span class="grow">${(0, import_dom.esc)(v.name)}</span><span class="muted small">${v.overdue ? `${v.overdue} due` : v.next ? `${(0, import_dom.esc)(v.next.what)} ${d(v.next.due_on)}` : mi(v.miles_now)}</span></a>`).join("")}</div>`) : "";
  }

  // ../../plugins/vehicles/web/index.ts
  (0, import_extras.register)({
    id: "vehicles",
    nav: [["vehicles", "Vehicles", "car"]],
    roles: { viewer: ["vehicles"], editor: ["vehicles"] },
    pages: { vehicles: viewVehicles },
    actions,
    home: vehiclesHome,
    palette: [["Add a vehicle", "car", () => (0, import_router2.go)("vehicles", { add: 1 })]]
  });
})();
