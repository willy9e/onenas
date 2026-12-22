/* OneNAS extra "family": built from plugins/family/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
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

  // ../../plugins/family/web/index.ts
  var import_extras = __toESM(require_extras());

  // ../../plugins/family/web/family.ts
  var import_dom = __toESM(require_dom());
  var import_router = __toESM(require_router());
  var import_state = __toESM(require_state());
  var F = { sug: [] };
  var d = (s) => s ? (0, import_dom.fmtDate)(s + "T00:00:00") : "";
  var v = (id) => ((0, import_dom.$maybe)("#" + id)?.value ?? "").trim();
  async function viewFamily(params, rest) {
    if (rest) return viewPerson(Number(rest), params);
    const list = await (0, import_dom.api)("/api/family");
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Family & pets</h2><span class="right row"><button class="sm primary" data-act="fmNew">${(0, import_dom.icon)("plus")} Add a person</button><button class="sm" data-act="fmNewPet">${(0, import_dom.icon)("paw")} Add a pet</button></span></div>
    <p class="muted small">IDs, medical papers, vaccines, school and insurance documents for each person, and vaccines, vet visits and medicines for each pet, where they already are on the NAS. IDs that end and vaccines due show in Coming up. Each has a page to print, for a new doctor, a school, a trip or a pet sitter.</p>
    <div id="fmform"></div>
    ${list.length ? `<div class="propgrid">${list.map((p) => `<a class="card propcard" href="#/family/${p.id}"><div class="row">${(0, import_dom.icon)(p.kind === "pet" ? "paw" : "people")}<b class="grow">${(0, import_dom.esc)(p.name)}</b>${p.species ? `<span class="muted small">${(0, import_dom.esc)(p.species)}</span>` : ""}</div>
        <div class="propstats"><span><b>${p.records ?? 0}</b> records</span>${p.birthday ? `<span>born ${d(p.birthday)}</span>` : ""}${p.next_expiry ? `<span>next end <b>${d(p.next_expiry)}</b></span>` : ""}</div></a>`).join("")}</div>` : `<div class="empty">No one yet. Add each person (and pet) and OneNAS suggests the documents that mention them.</div>`}`;
  }
  function personForm(p = {}) {
    const pet = p.kind === "pet";
    return `<div class="card" style="padding:16px;margin-bottom:14px"><input type="hidden" id="fpKind" value="${pet ? "pet" : "person"}"><div class="grid2"><div class="field"><label>Name</label><input id="fpName" value="${(0, import_dom.esc)(p.name ?? "")}"></div><div class="field"><label>${pet ? "Born (or adopted)" : "Birthday"}</label><input id="fpBday" type="date" value="${p.birthday ?? ""}"></div>
      ${pet ? `<div class="field"><label>What kind (dog, cat…)</label><input id="fpSpecies" value="${(0, import_dom.esc)(p.species ?? "")}"></div><div class="field"><label>Microchip number</label><input id="fpChip" value="${(0, import_dom.esc)(p.chip ?? "")}"></div>
      <div class="field"><label>Vet (name and phone)</label><input id="fpVet" value="${(0, import_dom.esc)(p.vet ?? "")}"></div>` : ""}
      <div class="field"><label>Other names their documents use (comma separated)</label><input id="fpKw" value="${(0, import_dom.esc)((p.keywords ?? []).join(", "))}"></div></div>
    <div class="field"><label>${pet ? "Notes for the summary (food, medicines, allergies, habits, the sitter's instructions)" : "Notes for the summary (allergies, blood type, doctors, medicines)"}</label><textarea id="fpNotes" rows="3">${(0, import_dom.esc)(p.notes ?? "")}</textarea></div>
    <div class="row"><button class="primary sm" data-act="fmSave" data-id="${p.id ?? ""}">Save</button><button class="sm" data-act="fmCancel">Cancel</button>${p.id ? `<button class="sm ghost right" data-act="fmDel" data-id="${p.id}">Remove</button>` : ""}</div></div>`;
  }
  async function viewPerson(id, params) {
    const p = F.page = await (0, import_dom.api)(`/api/family/${id}`), pr = p.person;
    const print = params.print === "1";
    (0, import_state.view)().innerHTML = `<div class="toolbar noprint"><a href="#/family" class="small">‹ Family & pets</a></div>
    <div class="toolbar"><h2 style="margin:0">${(0, import_dom.esc)(pr.name)}</h2><span class="muted">${[pr.species, pr.birthday && `born ${d(pr.birthday)}${p.age != null ? ` (${p.age})` : ""}`].filter(Boolean).map((x) => (0, import_dom.esc)(x)).join(" · ")}</span>
      <span class="right row noprint"><button class="sm" data-act="fmEdit">Edit</button><button class="sm" data-act="fmPrint">${(0, import_dom.icon)("download")} Print summary</button></span></div>
    <div id="fmform" class="noprint"></div>
    ${pr.kind === "pet" && (pr.chip || pr.vet) ? `<div class="small" style="margin-bottom:8px">${pr.chip ? `Microchip <b>${(0, import_dom.esc)(pr.chip)}</b>` : ""}${pr.chip && pr.vet ? " · " : ""}${pr.vet ? `Vet: ${(0, import_dom.esc)(pr.vet)}` : ""}</div>` : ""}
    ${pr.notes ? `<div class="card note" style="white-space:pre-wrap;margin-bottom:12px">${(0, import_dom.esc)(pr.notes)}</div>` : ""}
    ${p.groups.map((g) => `<h3>${(0, import_dom.esc)(g.label)}</h3><div class="tablewrap"><table class="small fmtable"><tr class="muted"><td>What</td><td>Date</td><td>Ends</td><td class="noprint"></td></tr>
      ${g.records.map((r) => `<tr><td>${r.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${r.item_id}">${(0, import_dom.esc)(r.title)}</a>` : (0, import_dom.esc)(r.title)}${r.notes ? `<div class="muted">${(0, import_dom.esc)(r.notes)}</div>` : ""}</td><td>${d(r.on_date)}</td><td>${d(r.expires)}</td>
        <td class="noprint"><select class="sm" data-act="fmKind" data-id="${r.id}" aria-label="Kind">${p.kinds.map((k) => `<option value="${k.kind}" ${k.kind === r.kind ? "selected" : ""}>${(0, import_dom.esc)(k.label)}</option>`).join("")}</select> <a href="javascript:void 0" data-act="fmRecDel" data-id="${r.id}" aria-label="Remove">✕</a></td></tr>`).join("")}</table></div>`).join("") || `<p class="muted">No records yet.</p>`}
    <div class="noprint" style="margin-top:16px"><div class="row"><button class="sm primary" data-act="fmFind">Find their documents</button><button class="sm" data-act="fmRecNew">${(0, import_dom.icon)("plus")} Add a record without a document</button></div><div id="fmsug"></div></div>
    <p class="small muted onlyprint">From OneNAS, ${(/* @__PURE__ */ new Date()).toLocaleDateString()}.</p>`;
    if (print) setTimeout(() => window.print(), 300);
  }
  var reload = () => F.page && viewPerson(F.page.person.id, {});
  var change = {
    fmKind: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/family-records/${el.dataset.id}`, { method: "PUT", body: { kind: el.value } });
      (0, import_dom.toast)("Moved");
      reload();
    })
  };
  var actions = {
    fmNew: () => {
      (0, import_dom.$)("#fmform").innerHTML = personForm();
      (0, import_dom.$)("#fpName").focus();
    },
    fmNewPet: () => {
      (0, import_dom.$)("#fmform").innerHTML = personForm({ kind: "pet" });
      (0, import_dom.$)("#fpName").focus();
    },
    fmEdit: () => {
      if (F.page) (0, import_dom.$)("#fmform").innerHTML = personForm(F.page.person);
    },
    fmCancel: () => {
      (0, import_dom.$)("#fmform").innerHTML = "";
    },
    fmSave: (el) => (0, import_dom.guard)(async () => {
      const body = {
        name: v("fpName"),
        birthday: v("fpBday") || null,
        keywords: v("fpKw"),
        notes: (0, import_dom.$)("#fpNotes").value,
        kind: v("fpKind") || "person",
        species: v("fpSpecies"),
        chip: v("fpChip"),
        vet: v("fpVet")
      };
      const p = await (0, import_dom.api)(el.dataset.id ? `/api/family/${el.dataset.id}` : "/api/family", { method: el.dataset.id ? "PUT" : "POST", body });
      (0, import_dom.toast)("Saved");
      (0, import_router.go)("family", {}, String(p.id));
    }),
    fmDel: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Remove this person and their records? The documents stay where they are.")) return;
      await (0, import_dom.api)(`/api/family/${el.dataset.id}`, { method: "DELETE" });
      (0, import_router.go)("family");
    }),
    fmPrint: () => window.print(),
    fmFind: (el) => (0, import_dom.guard)(async () => {
      if (!F.page) return;
      el.disabled = true;
      F.sug = await (0, import_dom.api)(`/api/family/${F.page.person.id}/find`);
      el.disabled = false;
      const kinds = F.page.kinds;
      (0, import_dom.$)("#fmsug").innerHTML = F.sug.length ? `<div class="list small" style="margin-top:10px">${F.sug.map((s, i) => `<div class="it"><div class="grow"><div class="name">${(0, import_dom.esc)(s.title)}</div><div class="path">${(0, import_dom.esc)(s.path)}${s.on_date ? ` · ${d(s.on_date)}` : ""}${s.expires ? ` · ends ${d(s.expires)}` : ""}</div></div>
        <select class="sm" id="fmk${i}" aria-label="Kind">${kinds.map((k) => `<option value="${k.kind}" ${k.kind === s.kind ? "selected" : ""}>${(0, import_dom.esc)(k.label)}</option>`).join("")}</select><button class="sm" data-act="fmUse" data-i="${i}">Add</button></div>`).join("")}</div>` : `<p class="small muted">No documents mention ${(0, import_dom.esc)(F.page.person.name)} that aren't already here. Add other names their documents use in Edit.</p>`;
    }),
    fmUse: (el) => (0, import_dom.guard)(async () => {
      if (!F.page) return;
      const i = Number(el.dataset.i), s = F.sug[i];
      await (0, import_dom.api)(`/api/family/${F.page.person.id}/records`, { method: "POST", body: { item_id: s.item_id, kind: v(`fmk${i}`) } });
      el.closest(".it")?.remove();
      (0, import_dom.toast)("Added");
    }),
    fmRecNew: () => {
      if (!F.page) return;
      (0, import_dom.$)("#fmsug").innerHTML = `<div class="grid2" style="margin-top:10px"><div class="field"><label>What</label><input id="frTitle" placeholder="${F.page.person.kind === "pet" ? "Rabies vaccine" : "Flu shot"}"></div><div class="field"><label>Kind</label><select id="frKind">${F.page.kinds.map((k) => `<option value="${k.kind}">${(0, import_dom.esc)(k.label)}</option>`).join("")}</select></div>
      <div class="field"><label>Date</label><input id="frDate" type="date"></div><div class="field"><label>Ends, or due again</label><input id="frEnds" type="date"></div></div><button class="primary sm" data-act="fmRecSave">Add</button>`;
    },
    fmRecSave: () => (0, import_dom.guard)(async () => {
      if (!F.page) return;
      await (0, import_dom.api)(`/api/family/${F.page.person.id}/records`, { method: "POST", body: { title: v("frTitle"), kind: v("frKind"), on_date: v("frDate") || null, expires: v("frEnds") || null } });
      reload();
    }),
    fmRecDel: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/family-records/${el.dataset.id}`, { method: "DELETE" });
      reload();
    })
  };

  // ../../plugins/family/web/index.ts
  (0, import_extras.register)({
    id: "family",
    nav: [["family", "Family & pets", "people"]],
    icons: { paw: '<circle cx="7" cy="9" r="1.8"/><circle cx="11" cy="5.5" r="1.8"/><circle cx="16" cy="6" r="1.8"/><circle cx="19" cy="10.5" r="1.8"/><path d="M12.5 11c-3 0-6 4.5-6 7a2.5 2.5 0 0 0 3 2.4c1-.2 2-.6 3-.6s2 .4 3 .6a2.5 2.5 0 0 0 3-2.4c0-2.5-3-7-6-7z"/>' },
    pages: { family: viewFamily },
    actions,
    change
  });
})();
