/* OneNAS extra "subscriptions": built from plugins/subscriptions/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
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

  // core:state
  var require_state = __commonJS({
    "core:state"(exports, module) {
      module.exports = window.OneNAS.mods["state"];
    }
  });

  // ../../plugins/subscriptions/web/index.ts
  var import_extras = __toESM(require_extras());

  // ../../plugins/subscriptions/web/subscriptions.ts
  var import_dom = __toESM(require_dom());
  var import_home = __toESM(require_home());
  var import_items = __toESM(require_items());
  var import_state = __toESM(require_state());
  var S = null;
  var d = (s) => s ? (0, import_dom.fmtDate)(s + "T00:00:00") : "";
  var STATUS = { "": "", keep: "keeping", cancel: "to cancel", cancelled: "cancelled" };
  var EVERY = { weekly: "a week", monthly: "a month", quarterly: "every 3 months", yearly: "a year" };
  async function viewSubscriptions() {
    S = await (0, import_dom.api)("/api/subscriptions");
    const s = S, on = s.subscriptions.filter((x) => x.active), old = s.subscriptions.filter((x) => !x.active);
    const row = (x) => `<div class="it subrow ${x.status === "cancel" ? "cancel" : ""}"><div class="grow"><div class="name">${(0, import_dom.esc)(x.name)} ${x.status ? `<span class="chip">${STATUS[x.status]}</span>` : ""}${x.price_rise ? `<span class="chip due">up from ${(0, import_items.money)(x.price_rise.from)}</span>` : ""}</div>
      <div class="path">${(0, import_items.money)(x.amount)} ${EVERY[x.cadence]} · ${x.times} charges since ${d(x.since)} · last ${d(x.last)}${x.active ? ` · next about ${d(x.next)}` : ""} · from ${x.source === "bank" ? "the bank" : "receipts"}${x.name !== x.found_as ? ` (“${(0, import_dom.esc)(x.found_as)}”)` : ""}</div></div>
    <div style="text-align:right"><b>${(0, import_items.money)(x.per_year)}</b><div class="small muted">a year</div></div>
    <select class="sm" data-act="subMark" data-k="${(0, import_dom.esc)(x.key)}" aria-label="Mark ${(0, import_dom.esc)(x.name)}"><option value="">Mark…</option><option value="keep">Keeping it</option><option value="cancel">To cancel</option><option value="cancelled">Cancelled</option><option value="not">Not a subscription</option><option value="rename">Rename…</option></select></div>`;
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Subscriptions</h2><span class="muted"><b>${(0, import_items.money)(s.per_month)}</b> a month · <b>${(0, import_items.money)(s.per_year)}</b> a year</span></div>
    <p class="muted small">Found in receipts and bills OneNAS has read${on.some((x) => x.source === "bank") ? " and in your bank exports" : " (and bank exports, with the Rentals add-on)"}: the same company charging a similar amount every week, month, quarter or year. Mark what you mean to cancel to see what you'd save.</p>
    ${s.to_cancel ? `<div class="card note" style="margin-bottom:12px">Cancelling what you marked saves <b>${(0, import_items.money)(s.to_cancel)}</b> a year.</div>` : ""}
    ${s.trials.length ? `<div class="card note" style="margin-bottom:12px"><b>Free trials ending</b>${s.trials.map((t) => `<div class="row small" style="padding:3px 0"><span class="grow">${t.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${t.item_id}">${(0, import_dom.esc)(t.name)}</a>` : (0, import_dom.esc)(t.name)}</span><b>${d(t.ends)}</b></div>`).join("")}</div>` : ""}
    ${s.price_rises.length ? `<div class="card note" style="margin-bottom:12px"><b>Prices that went up</b>${s.price_rises.map((x) => `<div class="row small" style="padding:3px 0"><span class="grow">${(0, import_dom.esc)(x.name)}</span>${(0, import_items.money)(x.price_rise?.from ?? 0)} → <b>${(0, import_items.money)(x.price_rise?.to ?? 0)}</b> on ${d(x.price_rise?.on ?? null)}</div>`).join("")}</div>` : ""}
    ${on.length ? `<div class="list">${on.map(row).join("")}</div>` : `<div class="empty">${(0, import_dom.icon)("repeat")} No subscriptions found yet. They show up once three or more of the same charge (two for yearly ones) are among your receipts or bank exports.</div>`}
    ${old.length ? `<h3>Stopped</h3><div class="list muted">${old.map(row).join("")}</div>` : ""}
    ${s.ignored.length ? `<details style="margin-top:14px"><summary class="small muted">Marked “not a subscription” (${s.ignored.length})</summary><div class="list">${s.ignored.map(row).join("")}</div></details>` : ""}
    <div class="row" style="margin-top:14px"><button class="sm" data-act="subTrial">${(0, import_dom.icon)("plus")} A free trial to remember</button></div><div id="subform"></div>`;
  }
  async function mark(key, patch) {
    const x = [...S?.subscriptions ?? [], ...S?.ignored ?? []].find((s) => s.key === key);
    await (0, import_dom.api)(`/api/subscriptions/${encodeURIComponent(key)}`, { method: "PUT", body: { name: x && x.name !== x.found_as ? x.name : "", status: x?.status ?? "", trial_ends: x?.trial_ends ?? null, note: x?.note ?? "", ...patch } });
  }
  var change = {
    subMark: (el) => (0, import_dom.guard)(async () => {
      const key = el.dataset.k ?? "", v = el.value;
      el.value = "";
      if (v === "rename") {
        const n = prompt("Call it:");
        if (n === null) return;
        await mark(key, { name: n.trim() });
      } else await mark(key, { status: v });
      (0, import_dom.toast)("Saved");
      viewSubscriptions();
    })
  };
  var actions = {
    subTrial: () => {
      (0, import_dom.$)("#subform").innerHTML = `<div class="grid2" style="margin-top:8px"><div class="field"><label>What</label><input id="trName" placeholder="Streaming trial"></div><div class="field"><label>Trial ends</label><input id="trEnds" type="date"></div></div><button class="primary sm" data-act="subTrialSave">Remind me</button>`;
    },
    subTrialSave: () => (0, import_dom.guard)(async () => {
      const n = (0, import_dom.$)("#trName").value.trim(), e = (0, import_dom.$)("#trEnds").value;
      if (!n || !e) return (0, import_dom.toast)("A name and an end date, please");
      await (0, import_dom.api)(`/api/subscriptions/${encodeURIComponent("trial " + n.toLowerCase())}`, { method: "PUT", body: { name: n, status: "", trial_ends: e } });
      (0, import_dom.toast)("It'll be in Coming up");
      viewSubscriptions();
    })
  };
  async function subscriptionsHome() {
    const s = await (0, import_dom.api)("/api/subscriptions").catch(() => null);
    if (!s || !s.subscriptions.some((x) => x.active)) return "";
    return (0, import_home.homeCard)("Subscriptions", "#/subscriptions", `<div class="hbig">${(0, import_items.money)(s.per_month)}<span>a month · ${(0, import_items.money)(s.per_year)} a year</span></div>${s.trials.length ? `<div class="small">${s.trials.length} free trial${s.trials.length === 1 ? "" : "s"} ending soon</div>` : ""}`);
  }

  // ../../plugins/subscriptions/web/index.ts
  (0, import_extras.register)({
    id: "subscriptions",
    nav: [["subscriptions", "Subscriptions", "repeat"]],
    pages: { subscriptions: viewSubscriptions },
    actions,
    change,
    home: subscriptionsHome
  });
})();
