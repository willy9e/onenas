/* OneNAS extra "recipes": built from plugins/recipes/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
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

  // ../../plugins/recipes/web/index.ts
  var import_extras = __toESM(require_extras());

  // ../../plugins/recipes/web/recipes.ts
  var import_dom = __toESM(require_dom());
  var import_router = __toESM(require_router());
  var import_state = __toESM(require_state());
  var all = [];
  var v = (id) => ((0, import_dom.$maybe)("#" + id)?.value ?? "").trim();
  var mins = (m) => m ? m >= 60 ? `${Math.floor(m / 60)} h ${m % 60 ? `${m % 60} min` : ""}` : `${m} min` : "";
  var monday = (dt = /* @__PURE__ */ new Date()) => {
    const x = new Date(dt);
    x.setDate(x.getDate() - (x.getDay() + 6) % 7);
    return x.toISOString().slice(0, 10);
  };
  async function viewRecipes(params, rest) {
    if (rest === "plan") return viewPlan(params);
    if (rest) return viewRecipe(Number(rest));
    const q = params.q || "", tag = params.tag || "";
    const d = await (0, import_dom.api)(`/api/recipes?q=${encodeURIComponent(q)}&tag=${encodeURIComponent(tag)}`);
    all = d.recipes;
    (0, import_state.view)().innerHTML = `<div class="toolbar"><h2 style="margin:0">Recipes</h2><input id="rcQ" placeholder="Search by name or ingredient" value="${(0, import_dom.esc)(q)}" style="max-width:280px">
      <span class="right row"><a class="btn sm primary" href="#/recipes/plan">${(0, import_dom.icon)("cal")} Meal plan</a><button class="sm" data-act="rcNew">${(0, import_dom.icon)("plus")} Add</button><button class="sm" data-act="rcScan">Look again</button></span></div>
    <p class="muted small">Recipes OneNAS found among your documents and photos (anything with an ingredients list and steps)${d.still_looking ? `, still looking through ${d.still_looking.toLocaleString()} more files` : ""}. Photographed recipe cards are read too.</p>
    ${d.tags.length ? `<div class="chips" style="margin-bottom:10px">${d.tags.map((t) => `<a class="chip ${t.tag === tag ? "on" : ""}" href="#/recipes${t.tag === tag ? "" : `?tag=${encodeURIComponent(t.tag)}`}">${(0, import_dom.esc)(t.tag)} <span class="muted">${t.n}</span></a>`).join("")}</div>` : ""}
    <div id="rcform"></div>
    ${d.recipes.length ? `<div class="list">${d.recipes.map((r) => `<a class="it" href="#/recipes/${r.id}"><div class="tn"><span class="tnicon">${(0, import_dom.icon)("chef")}</span></div><div class="grow"><div class="name">${(0, import_dom.esc)(r.title)}</div>
        <div class="path">${[mins(r.minutes), r.servings ? `serves ${r.servings}` : "", `${r.ingredients.length} ingredients`, ...r.tags].filter(Boolean).map(import_dom.esc).join(" · ")}</div></div></a>`).join("")}</div>` : `<div class="empty">${q || tag ? "No recipes match." : "No recipes found yet. Recipes are found by their “Ingredients” and “Directions” (or “Instructions”, “Method”) headings; add any others by hand."}</div>`}`;
    const box = (0, import_dom.$)("#rcQ");
    box.onchange = () => (0, import_router.go)("recipes", box.value.trim() ? { q: box.value.trim() } : {});
  }
  async function viewRecipe(id) {
    const r = await (0, import_dom.api)(`/api/recipes/${id}`);
    (0, import_state.view)().innerHTML = `<div class="toolbar"><a href="#/recipes" class="small">‹ Recipes</a></div>
    <div class="toolbar"><h2 style="margin:0">${(0, import_dom.esc)(r.title)}</h2><span class="muted">${[mins(r.minutes), r.servings ? `serves ${r.servings}` : ""].filter(Boolean).join(" · ")}</span>
      <span class="right row">${r.item_id ? `<button class="sm" data-act="open" data-id="${r.item_id}">The original</button>` : ""}<button class="sm" data-act="rcEdit" data-id="${r.id}">Edit</button><button class="sm ghost" data-act="rcDel" data-id="${r.id}">${r.item_id ? "Not a recipe" : "Delete"}</button></span></div>
    <div id="rcform"></div>
    <div class="grid2"><div class="card proprep"><h3 style="margin-top:0">Ingredients</h3><ul class="rcing">${r.ingredients.map((i) => `<li>${(0, import_dom.esc)(i)}</li>`).join("")}</ul></div>
      <div class="card proprep"><h3 style="margin-top:0">Steps</h3><div style="white-space:pre-wrap">${(0, import_dom.esc)(r.steps ?? "")}</div></div></div>
    ${r.notes ? `<div class="card note" style="white-space:pre-wrap">${(0, import_dom.esc)(r.notes)}</div>` : ""}`;
    all = [r];
  }
  function form(r = {}) {
    (0, import_dom.$)("#rcform").innerHTML = `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2"><div class="field"><label>Name</label><input id="rfTitle" value="${(0, import_dom.esc)(r.title ?? "")}"></div>
      <div class="field"><label>Tags (comma separated)</label><input id="rfTags" value="${(0, import_dom.esc)((r.tags ?? []).join(", "))}"></div><div class="field"><label>Minutes</label><input id="rfMin" type="number" value="${r.minutes ?? ""}"></div><div class="field"><label>Serves</label><input id="rfServ" type="number" value="${r.servings ?? ""}"></div></div>
    <div class="grid2"><div class="field"><label>Ingredients (one per line)</label><textarea id="rfIng" rows="8">${(0, import_dom.esc)((r.ingredients ?? []).join("\n"))}</textarea></div><div class="field"><label>Steps</label><textarea id="rfSteps" rows="8">${(0, import_dom.esc)(r.steps ?? "")}</textarea></div></div>
    <div class="row"><button class="primary sm" data-act="rcSave" data-id="${r.id ?? ""}">Save</button><button class="sm" data-act="rcCancel">Cancel</button></div></div>`;
  }
  async function viewPlan(params) {
    const start = params.start || monday();
    const [p, list] = await Promise.all([(0, import_dom.api)(`/api/meal-plan?start=${start}`), (0, import_dom.api)("/api/recipes")]);
    all = list.recipes;
    const opts = (sel) => `<option value="">–</option>${all.map((r) => `<option value="${r.id}" ${r.id === sel ? "selected" : ""}>${(0, import_dom.esc)(r.title)}</option>`).join("")}`;
    const shift = (n) => {
      const x = /* @__PURE__ */ new Date(start + "T12:00:00");
      x.setDate(x.getDate() + n);
      return x.toISOString().slice(0, 10);
    };
    (0, import_state.view)().innerHTML = `<div class="toolbar"><a href="#/recipes" class="small">‹ Recipes</a></div>
    <div class="toolbar"><h2 style="margin:0">Meal plan</h2><a class="btn sm" href="#/recipes/plan?start=${shift(-7)}">‹</a><span>${(/* @__PURE__ */ new Date(start + "T12:00:00")).toLocaleDateString(void 0, { month: "short", day: "numeric" })} – ${(/* @__PURE__ */ new Date(shift(6) + "T12:00:00")).toLocaleDateString(void 0, { month: "short", day: "numeric" })}</span><a class="btn sm" href="#/recipes/plan?start=${shift(7)}">›</a></div>
    <div class="tablewrap"><table class="small mealgrid"><tr class="muted"><td></td>${p.days.map((x) => `<td>${(/* @__PURE__ */ new Date(x.day + "T12:00:00")).toLocaleDateString(void 0, { weekday: "short", day: "numeric" })}</td>`).join("")}</tr>
      ${p.slots.map((sl) => `<tr><td class="muted">${sl}</td>${p.days.map((x) => `<td><select data-act="mpSet" data-day="${x.day}" data-slot="${sl}" aria-label="${sl} on ${x.day}">${opts(x.meals[sl]?.id)}</select></td>`).join("")}</tr>`).join("")}</table></div>
    <h3>Shopping list</h3>${p.shopping.length ? `<div class="card proprep"><ul class="rcing">${p.shopping.map((s) => `<li><label><input type="checkbox"> <b>${(0, import_dom.esc)(s.item)}</b> <span class="muted">${s.lines.length > 1 ? (0, import_dom.esc)(s.lines.join(" + ")) : (0, import_dom.esc)(s.lines[0] ?? "")} · ${s.recipes.map(import_dom.esc).join(", ")}</span></label></li>`).join("")}</ul></div>` : `<p class="muted small">Pick meals above and their ingredients add up here.</p>`}`;
  }
  var change = {
    mpSet: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)("/api/meal-plan", { method: "PUT", body: { day: el.dataset.day, slot: el.dataset.slot, recipe_id: el.value ? Number(el.value) : null } });
      const p = new URLSearchParams(location.hash.split("?")[1] || "");
      viewPlan(Object.fromEntries(p));
    })
  };
  var actions = {
    rcNew: () => form(),
    rcEdit: () => form(all[0]),
    rcCancel: () => {
      (0, import_dom.$)("#rcform").innerHTML = "";
    },
    rcSave: (el) => (0, import_dom.guard)(async () => {
      const body = { title: v("rfTitle"), tags: v("rfTags"), minutes: v("rfMin"), servings: v("rfServ"), ingredients: (0, import_dom.$)("#rfIng").value, steps: (0, import_dom.$)("#rfSteps").value };
      const r = await (0, import_dom.api)(el.dataset.id ? `/api/recipes/${el.dataset.id}` : "/api/recipes", { method: el.dataset.id ? "PUT" : "POST", body });
      (0, import_dom.toast)("Saved");
      (0, import_router.go)("recipes", {}, String(r.id));
    }),
    rcDel: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Remove this recipe? The file stays where it is.")) return;
      await (0, import_dom.api)(`/api/recipes/${el.dataset.id}`, { method: "DELETE" });
      (0, import_router.go)("recipes");
    }),
    rcScan: (el) => (0, import_dom.guard)(async () => {
      el.disabled = true;
      el.textContent = "Looking…";
      const r = await (0, import_dom.api)("/api/recipes/scan", { method: "POST" });
      (0, import_dom.toast)(`Looked through ${r.looked_at.toLocaleString()} files`);
      (0, import_router.go)("recipes");
    })
  };

  // ../../plugins/recipes/web/index.ts
  (0, import_extras.register)({
    id: "recipes",
    nav: [["recipes", "Recipes", "chef"]],
    roles: { viewer: ["recipes"], editor: ["recipes"] },
    pages: { recipes: viewRecipes },
    actions,
    change
  });
})();
