/* OneNAS extra "binder": built from plugins/binder/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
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

  // ../../plugins/binder/web/index.ts
  var import_extras = __toESM(require_extras());

  // ../../plugins/binder/web/binder.ts
  var import_dom = __toESM(require_dom());
  var import_items = __toESM(require_items());
  var import_state = __toESM(require_state());
  var B = { link: null };
  var val = (id) => ((0, import_dom.$maybe)("#" + id)?.value ?? "").trim();
  var day = (s) => s ? (0, import_dom.fmtDate)(s + "T00:00:00") : "";
  async function viewBinder() {
    const d = B.d = await (0, import_dom.api)("/api/binder");
    const filled = d.sections.reduce((n, s) => n + s.entries.length, 0);
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Emergency binder</h2>
      <span class="right row"><a class="btn sm" href="/api/binder/print" target="_blank" rel="noopener">${(0, import_dom.icon)("download")} Print</a><button class="sm primary" data-act="bdSave">Save to the NAS</button></span></div>
    <p class="muted small">What someone you trust would need if something happened to you. For accounts, say where the sign-in is kept (a password manager, the safe), never the password: the binder is printed and shared.
      ${d.saved ? `Last saved into the <a href="#/browse/Emergency%20binder">Emergency binder</a> folder on ${day(d.saved)}. <a href="javascript:void 0" data-act="shareFolder" data-path="Emergency binder">Share that folder</a>.` : "Save to the NAS writes it, with copies of its documents, into an Emergency binder folder you can share with a share link."}</p>
    ${!filled ? `<div class="card small">Start with <b>Who to call</b> and <b>Where things are</b>: those help most in the first days.</div>` : ""}
    ${d.sections.map((s) => `<div class="card"><div class="row"><b class="grow">${(0, import_dom.esc)(s.label)}</b><button class="sm" data-act="bdNew" data-sec="${s.key}">${(0, import_dom.icon)("plus")} Add</button></div>
      ${s.hint ? `<div class="small muted">${(0, import_dom.esc)(s.hint)}</div>` : ""}<div id="bdform-${s.key}"></div>
      ${s.entries.map((e) => `<div class="it" data-act="bdEdit" data-id="${e.id}"><div class="grow"><div class="name">${(0, import_dom.esc)(e.title)}</div>${e.body ? `<div class="small" style="white-space:pre-wrap">${(0, import_dom.esc)(e.body)}</div>` : ""}
        ${e.item_id ? `<div class="small muted">${(0, import_dom.icon)("file")} ${(0, import_dom.esc)(e.file_title || e.file_name || "document")}</div>` : ""}</div></div>`).join("")}</div>`).join("")}
    ${d.family.length ? `<div class="card"><b>Family and pets</b> <span class="small muted">from Family & pets</span>${d.family.map((p) => `<div class="small" style="margin-top:6px"><b>${(0, import_dom.esc)(p.name)}</b>${p.species ? ` · ${(0, import_dom.esc)(p.species)}` : ""}${p.birthday ? ` · born ${day(p.birthday)}` : ""}${p.ids.length ? `<div class="muted">Has: ${p.ids.map((i) => (0, import_dom.esc)(i.title) + (i.expires ? ` (ends ${day(i.expires)})` : "")).join(", ")}</div>` : ""}</div>`).join("")}</div>` : ""}
    ${d.home && d.home.items ? `<div class="card"><b>What you own</b> <span class="small muted">from Household</span><div class="small">${d.home.items} things, ${(0, import_items.money)(d.home.total)} in all. ${d.home.top.slice(0, 5).map((t) => (0, import_dom.esc)(t.name)).join(", ")}…</div></div>` : ""}
    ${d.suggested.length ? `<div class="card"><b>Key documents on the NAS</b> <span class="small muted">wills, policies, deeds, titles, IDs: add the ones that matter</span>
      <div class="list small" style="margin-top:6px">${d.suggested.map((s) => `<div class="it"><div class="grow"><div class="name">${(0, import_dom.esc)(s.title || s.name)}</div><div class="path">${(0, import_dom.esc)(s.path)}</div></div><button class="sm" data-act="bdUseDoc" data-id="${s.id}" data-name="${(0, import_dom.esc)(s.title || s.name)}">Add</button></div>`).join("")}</div></div>` : ""}`;
  }
  function form(sec, e = {}) {
    B.link = e.item_id ?? null;
    const secs = B.d?.sections ?? [];
    return `<div class="card" style="padding:14px;margin:8px 0"><div class="grid2"><div class="field"><label>Title</label><input id="bdTitle" value="${(0, import_dom.esc)(e.title ?? "")}" placeholder="${sec === "accounts" ? "Chase checking" : sec === "contacts" ? "Our lawyer, Jane Smith" : ""}"></div>
      <div class="field"><label>Section</label><select id="bdSec">${secs.map((s) => `<option value="${s.key}" ${s.key === sec ? "selected" : ""}>${(0, import_dom.esc)(s.label)}</option>`).join("")}</select></div></div>
    <div class="field"><label>Details</label><textarea id="bdBody" rows="3" placeholder="${sec === "accounts" ? "Sign-in is in 1Password under Family. Statements go to my email." : ""}">${(0, import_dom.esc)(e.body ?? "")}</textarea></div>
    <div class="field"><label>Document</label><div id="bdDoc" class="small">${e.item_id ? `${(0, import_dom.esc)(e.file_title || e.file_name || "linked")} <a href="javascript:void 0" data-act="bdUnlink">✕</a>` : '<span class="muted">None</span>'}</div>
      <div class="row" style="margin-top:6px"><input id="bdFind" placeholder="Search for a document to link"><button class="sm" data-act="bdFindGo">Find</button></div><div id="bdHits" class="list small"></div></div>
    <div class="row"><button class="primary sm" data-act="bdSaveEntry" data-id="${e.id ?? ""}">Save</button><button class="sm" data-act="bdCancel">Cancel</button>${e.id ? `<button class="sm ghost right" data-act="bdDel" data-id="${e.id}">Delete</button>` : ""}</div></div>`;
  }
  var clearForms = () => document.querySelectorAll("[id^=bdform-]").forEach((x) => {
    x.innerHTML = "";
  });
  var actions = {
    bdNew: (el) => {
      clearForms();
      const s = el.dataset.sec ?? "other";
      (0, import_dom.$)(`#bdform-${s}`).innerHTML = form(s);
      (0, import_dom.$)("#bdTitle").focus();
    },
    bdEdit: (el) => {
      const e = B.d?.sections.flatMap((s) => s.entries).find((x) => x.id === Number(el.dataset.id));
      if (!e) return;
      clearForms();
      (0, import_dom.$)(`#bdform-${e.section}`).innerHTML = form(e.section, e);
    },
    bdCancel: () => clearForms(),
    bdUnlink: () => {
      B.link = null;
      (0, import_dom.$)("#bdDoc").innerHTML = '<span class="muted">None</span>';
    },
    bdFindGo: () => (0, import_dom.guard)(async () => {
      const q = val("bdFind");
      if (!q) return;
      const r = await (0, import_dom.api)(`/api/search?q=${encodeURIComponent(q)}&limit=8`);
      (0, import_dom.$)("#bdHits").innerHTML = r.results.map((x) => `<a class="it" href="javascript:void 0" data-act="bdPick" data-id="${x.id}" data-name="${(0, import_dom.esc)(x.title || x.name)}"><div class="grow"><div class="name">${(0, import_dom.esc)(x.title || x.name)}</div><div class="path">${(0, import_dom.esc)(x.path)}</div></div><span>Link</span></a>`).join("") || '<div class="muted">Nothing found.</div>';
    }),
    bdPick: (el) => {
      B.link = Number(el.dataset.id);
      (0, import_dom.$)("#bdDoc").innerHTML = `${(0, import_dom.esc)(el.dataset.name)} <a href="javascript:void 0" data-act="bdUnlink">✕</a>`;
      (0, import_dom.$)("#bdHits").innerHTML = "";
    },
    bdSaveEntry: (el) => (0, import_dom.guard)(async () => {
      const body = { section: val("bdSec"), title: val("bdTitle"), body: (0, import_dom.$)("#bdBody").value, item_id: B.link };
      await (0, import_dom.api)(el.dataset.id ? `/api/binder/${el.dataset.id}` : "/api/binder", { method: el.dataset.id ? "PUT" : "POST", body });
      (0, import_dom.toast)("Saved");
      viewBinder();
    }),
    bdDel: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Delete this entry?")) return;
      await (0, import_dom.api)(`/api/binder/${el.dataset.id}`, { method: "DELETE" });
      viewBinder();
    }),
    bdUseDoc: (el) => (0, import_dom.guard)(async () => {
      const name = el.dataset.name ?? "Document";
      const sec = /insur|policy/i.test(name) ? "insurance" : /will|trust|directive|attorney/i.test(name) ? "wishes" : "places";
      await (0, import_dom.api)("/api/binder", { method: "POST", body: { section: sec, title: name, item_id: Number(el.dataset.id) } });
      (0, import_dom.toast)("Added");
      viewBinder();
    }),
    bdSave: () => (0, import_dom.guard)(async () => {
      const r = await (0, import_dom.api)("/api/binder/save", { method: "POST" });
      (0, import_dom.toast)(`Saved into the Emergency binder folder, with ${r.documents} document${r.documents === 1 ? "" : "s"}`, 4e3);
      viewBinder();
    })
  };

  // ../../plugins/binder/web/index.ts
  (0, import_extras.register)({
    id: "binder",
    nav: [["binder", "Emergency binder", "shield"]],
    pages: { binder: viewBinder },
    actions
  });
})();
