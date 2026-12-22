/* OneNAS extra "travel": built from plugins/travel/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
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

  // ../../plugins/travel/web/index.ts
  var import_extras = __toESM(require_extras());

  // ../../plugins/travel/web/travel.ts
  var import_dom = __toESM(require_dom());
  var import_router = __toESM(require_router());
  var import_state = __toESM(require_state());
  var T = { found: [] };
  var d = (s) => s ? (0, import_dom.fmtDate)(s + "T00:00:00") : "";
  var v = (id) => ((0, import_dom.$maybe)("#" + id)?.value ?? "").trim();
  var when = (t) => t.starts ? `${d(t.starts)}${t.ends && t.ends !== t.starts ? ` – ${d(t.ends)}` : ""}` : "Dates not set";
  async function viewTrips(params, rest) {
    if (rest) return viewTrip(Number(rest));
    const list = await (0, import_dom.api)("/api/trips");
    const card = (t) => `<a class="card propcard" href="#/trips/${t.id}"><div class="row">${(0, import_dom.icon)("plane")}<b class="grow">${(0, import_dom.esc)(t.name)}</b></div>
      <div class="propstats"><span>${when(t)}</span><span><b>${t.bookings ?? 0}</b> bookings</span>${t.passport_problems ? `<span class="err">${t.passport_problems} passport problem${t.passport_problems === 1 ? "" : "s"}</span>` : ""}</div></a>`;
    const up = list.filter((t) => !t.past), past = list.filter((t) => t.past);
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Travel</h2><button class="sm primary right" data-act="trNew">${(0, import_dom.icon)("plus")} Add a trip</button></div>
    <p class="muted small">Each trip's confirmations, tickets and itineraries, found among what's on the NAS, and whether everyone's passport is good for it.</p>
    <div id="trform"></div>
    ${up.length ? `<div class="propgrid">${up.map(card).join("")}</div>` : `<div class="empty">No trips coming up. Add one and OneNAS finds its bookings.</div>`}
    ${past.length ? `<h3>Past trips</h3><div class="propgrid">${past.map(card).join("")}</div>` : ""}`;
  }
  function tripForm(t = {}) {
    return `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2">
    <div class="field"><label>Trip</label><input id="ttName" value="${(0, import_dom.esc)(t.name ?? "")}" placeholder="Lisbon in May"></div>
    <div class="field"><label>Where (cities or countries, for finding bookings)</label><input id="ttDest" value="${(0, import_dom.esc)(t.destination ?? "")}" placeholder="Lisbon, Porto"></div>
    <div class="field"><label>Leaves</label><input id="ttStart" type="date" value="${t.starts ?? ""}"></div><div class="field"><label>Back</label><input id="ttEnd" type="date" value="${t.ends ?? ""}"></div>
    <div class="field"><label>Who's going (comma separated)</label><input id="ttWho" value="${(0, import_dom.esc)((t.travelers ?? []).join(", "))}"></div>
    <div class="field"><label>Passports</label><select id="ttAbroad"><option value="1" ${t.abroad !== false ? "selected" : ""}>Needed (abroad)</option><option value="" ${t.abroad === false ? "selected" : ""}>Not needed</option></select></div></div>
    <div class="field"><label>Notes</label><textarea id="ttNotes" rows="2">${(0, import_dom.esc)(t.notes ?? "")}</textarea></div>
    <div class="row"><button class="primary sm" data-act="trSave" data-id="${t.id ?? ""}">Save</button><button class="sm" data-act="trCancel">Cancel</button>${t.id ? `<button class="sm ghost right" data-act="trDel" data-id="${t.id}">Delete the trip</button>` : ""}</div></div>`;
  }
  var PP = { ok: ["Good", ""], short: ["Ends too soon", "due over"], expired: ["Expired", "due over"], unknown: ["Not found", "due soon"] };
  async function viewTrip(id) {
    const p = T.page = await (0, import_dom.api)(`/api/trips/${id}`), t = p.trip;
    (0, import_state.view)().innerHTML = `<div class="toolbar"><a href="#/trips" class="small">‹ Travel</a></div>
    <div class="toolbar"><h2 style="margin:0">${(0, import_dom.esc)(t.name)}</h2><span class="muted">${when(t)}${t.destination ? ` · ${(0, import_dom.esc)(t.destination)}` : ""}</span>
      <span class="right row"><button class="sm" data-act="trEdit">Edit</button></span></div>
    <div id="trform"></div>
    ${t.notes ? `<div class="card note" style="white-space:pre-wrap">${(0, import_dom.esc)(t.notes)}</div>` : ""}
    ${t.abroad ? `<div class="card"><b>Passports</b> <span class="small muted">${p.passports[0]?.needed_until ? `should be valid until at least ${d(p.passports[0].needed_until)}, 6 months after you're back` : "valid for 6 months after the trip"}</span>
      ${p.passports.length ? `<table class="small" style="margin-top:6px">${p.passports.map((x) => `<tr><td><b>${(0, import_dom.esc)(x.traveler)}</b></td><td><span class="chip ${PP[x.state][1]}">${PP[x.state][0]}</span></td>
          <td>${x.expires ? `ends ${d(x.expires)}` : ""}</td><td class="muted">${x.link ? `<a href="${(0, import_dom.esc)(x.link)}">${(0, import_dom.esc)(x.source)}</a>` : (0, import_dom.esc)(x.source ?? (p.family ? "Add the passport to their page in Family & pets" : "No passport document on the NAS mentions them"))}</td></tr>`).join("")}</table>` : `<div class="small muted">Add who's going to check their passports.</div>`}</div>` : ""}
    ${p.groups.map((g) => `<h3>${(0, import_dom.esc)(g.label)}</h3><div class="list">${g.bookings.map((b) => `<div class="it"><div class="grow"><div class="name">${b.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${b.item_id}">${(0, import_dom.esc)(b.title)}</a>` : (0, import_dom.esc)(b.title)}</div>
        <div class="path">${[d(b.on_date), b.confirmation && `confirmation ${b.confirmation}`, b.notes].filter(Boolean).map((x) => (0, import_dom.esc)(x)).join(" · ")}</div></div>
        <select class="sm" data-act="trKind" data-id="${b.id}" aria-label="Kind">${p.kinds.map((k) => `<option value="${k.kind}" ${k.kind === b.kind ? "selected" : ""}>${(0, import_dom.esc)(k.label)}</option>`).join("")}</select>
        <a href="javascript:void 0" data-act="trBkDel" data-id="${b.id}" aria-label="Remove">✕</a></div>`).join("")}</div>`).join("") || `<p class="muted">No bookings yet.</p>`}
    <div style="margin-top:16px"><div class="row"><button class="sm primary" data-act="trFind">Find its bookings</button><button class="sm" data-act="trBkNew">${(0, import_dom.icon)("plus")} Add one by hand</button></div><div id="trfound"></div></div>`;
  }
  var reload = () => T.page && viewTrip(T.page.trip.id);
  var change = {
    trKind: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/trip-bookings/${el.dataset.id}`, { method: "PUT", body: { kind: el.value } });
      (0, import_dom.toast)("Moved");
      reload();
    })
  };
  var actions = {
    trNew: () => {
      (0, import_dom.$)("#trform").innerHTML = tripForm();
      (0, import_dom.$)("#ttName").focus();
    },
    trEdit: () => {
      if (T.page) (0, import_dom.$)("#trform").innerHTML = tripForm(T.page.trip);
    },
    trCancel: () => {
      (0, import_dom.$)("#trform").innerHTML = "";
    },
    trSave: (el) => (0, import_dom.guard)(async () => {
      const body = { name: v("ttName"), destination: v("ttDest"), starts: v("ttStart") || null, ends: v("ttEnd") || null, travelers: v("ttWho"), abroad: !!v("ttAbroad"), notes: (0, import_dom.$)("#ttNotes").value };
      const t = await (0, import_dom.api)(el.dataset.id ? `/api/trips/${el.dataset.id}` : "/api/trips", { method: el.dataset.id ? "PUT" : "POST", body });
      (0, import_dom.toast)("Saved");
      (0, import_router.go)("trips", {}, String(t.id));
    }),
    trDel: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Delete this trip? Its documents stay where they are.")) return;
      await (0, import_dom.api)(`/api/trips/${el.dataset.id}`, { method: "DELETE" });
      (0, import_router.go)("trips");
    }),
    trFind: (el) => (0, import_dom.guard)(async () => {
      if (!T.page) return;
      el.disabled = true;
      T.found = await (0, import_dom.api)(`/api/trips/${T.page.trip.id}/find`);
      el.disabled = false;
      const kinds = T.page.kinds;
      (0, import_dom.$)("#trfound").innerHTML = T.found.length ? `<div class="list small" style="margin-top:10px">${T.found.map((f, i) => `<div class="it"><div class="grow"><div class="name">${(0, import_dom.esc)(f.title)}</div><div class="path">${(0, import_dom.esc)(f.path)}${f.on_date ? ` · ${d(f.on_date)}` : ""}</div></div>
        <select class="sm" id="trk${i}" aria-label="Kind">${kinds.map((k) => `<option value="${k.kind}" ${k.kind === f.kind ? "selected" : ""}>${(0, import_dom.esc)(k.label)}</option>`).join("")}</select><button class="sm" data-act="trUse" data-i="${i}">Add</button></div>`).join("")}</div>` : `<p class="small muted">No bookings found. Confirmations that arrive by email land here once the inbox imports them; or add one by hand.</p>`;
    }),
    trUse: (el) => (0, import_dom.guard)(async () => {
      if (!T.page) return;
      const i = Number(el.dataset.i), f = T.found[i];
      await (0, import_dom.api)(`/api/trips/${T.page.trip.id}/bookings`, { method: "POST", body: { item_id: f.item_id, kind: v(`trk${i}`) } });
      el.closest(".it")?.remove();
      (0, import_dom.toast)("Added");
    }),
    trBkNew: () => {
      if (!T.page) return;
      (0, import_dom.$)("#trfound").innerHTML = `<div class="grid2" style="margin-top:10px"><div class="field"><label>What</label><input id="tbTitle" placeholder="Flight to Lisbon"></div>
      <div class="field"><label>Kind</label><select id="tbKind">${T.page.kinds.map((k) => `<option value="${k.kind}">${(0, import_dom.esc)(k.label)}</option>`).join("")}</select></div>
      <div class="field"><label>Date</label><input id="tbDate" type="date"></div><div class="field"><label>Confirmation number</label><input id="tbConf"></div></div><button class="primary sm" data-act="trBkSave">Add</button>`;
    },
    trBkSave: () => (0, import_dom.guard)(async () => {
      if (!T.page) return;
      await (0, import_dom.api)(`/api/trips/${T.page.trip.id}/bookings`, { method: "POST", body: { title: v("tbTitle"), kind: v("tbKind"), on_date: v("tbDate") || null, confirmation: v("tbConf") } });
      reload();
    }),
    trBkDel: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/trip-bookings/${el.dataset.id}`, { method: "DELETE" });
      reload();
    })
  };

  // ../../plugins/travel/web/index.ts
  (0, import_extras.register)({
    id: "travel",
    nav: [["trips", "Travel", "plane"]],
    roles: { viewer: ["trips"], editor: ["trips"] },
    pages: { trips: viewTrips },
    actions,
    change,
    icons: { plane: '<path d="M10.5 3.5c0-.8.7-1.5 1.5-1.5s1.5.7 1.5 1.5V9l7.5 4.5V16l-7.5-2.3V18l2 1.5V21L12 20l-3.5 1v-1.5l2-1.5v-4.3L3 16v-2.5L10.5 9z"/>' }
  });
})();
