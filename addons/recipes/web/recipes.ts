// Recipes: search by name or ingredient, a recipe's page, the week's meal plan and its shopping list
import type { Actions, Params } from "@core/types";
import type { MealPlan, Recipe, RecipeList } from "./types";
import { canManage } from "@core/browse";
import { $, $maybe, api, esc, guard, icon, localDay, toast } from "@core/dom";
import { go } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";

let all: Recipe[] = [];
const v = (id: string) => ($maybe<HTMLInputElement>("#" + id)?.value ?? "").trim();
const mins = (m: number | null) => m ? (m >= 60 ? `${Math.floor(m / 60)} h ${m % 60 ? `${m % 60} min` : ""}` : `${m} min`) : "";
const monday = (dt = new Date()) => { const x = new Date(dt); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return localDay(x); };

export async function viewRecipes(params: Params, rest?: string) {
  if (rest === "plan") return viewPlan(params);
  if (rest) return viewRecipe(Number(rest));
  const q = params.q || "", tag = params.tag || "";
  const here = onPage("recipes"), d = await api<RecipeList>(`/api/recipes?q=${encodeURIComponent(q)}&tag=${encodeURIComponent(tag)}`);
  if (!here()) return;
  all = d.recipes;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Recipes</h2><input type="search" id="rcQ" placeholder="Search by name or ingredient" value="${esc(q)}" maxlength="100" style="max-width:280px">
      <span class="right row"><a class="btn sm primary" href="#/recipes/plan">${icon("cal")} Meal plan</a>${canManage() ? `<button class="sm" data-act="rcNew">${icon("plus")} Add</button><button class="sm" data-act="rcScan">Look again</button>` : ""}</span></div>
    <p class="muted small">Recipes OneNAS found among your documents and photos (anything with an ingredients list and steps)${d.still_looking ? `, still looking through ${d.still_looking.toLocaleString()} more files` : ""}. Photographed recipe cards are read too.</p>
    ${d.tags.length ? `<div class="chips" style="margin-bottom:10px">${d.tags.map(t => `<a class="chip ${t.tag === tag ? "on" : ""}" href="#/recipes${t.tag === tag ? "" : `?tag=${encodeURIComponent(t.tag)}`}">${esc(t.tag)} <span class="muted">${t.n}</span></a>`).join("")}</div>` : ""}
    <div id="rcform"></div>
    ${d.recipes.length ? `<div class="list">${d.recipes.map(r => `<a class="it" href="#/recipes/${r.id}"><div class="tn"><span class="tnicon">${icon("chef")}</span></div><div class="grow"><div class="name">${esc(r.title)}</div>
        <div class="path">${[mins(r.minutes), r.servings ? `serves ${r.servings}` : "", `${r.ingredients.length} ingredients`, ...r.tags].filter(Boolean).map(esc).join(" · ")}</div></div></a>`).join("")}</div>`
      : `<div class="empty">${q || tag ? "No recipes match." : "No recipes found yet. Recipes are found by their “Ingredients” and “Directions” (or “Instructions”, “Method”) headings" + (canManage() ? "; add any others by hand." : ".")}</div>`}`;
  const box = $<HTMLInputElement>("#rcQ"); box.onchange = () => go("recipes", box.value.trim() ? { q: box.value.trim() } : {});
}

async function viewRecipe(id: number) {
  const here = onPage("recipes"), r = await api<Recipe>(`/api/recipes/${id}`);
  if (!here()) return;
  view().innerHTML = `<div class="toolbar"><a href="#/recipes" class="small">‹ Recipes</a></div>
    <div class="toolbar"><h2 style="margin:0">${esc(r.title)}</h2><span class="muted">${[mins(r.minutes), r.servings ? `serves ${r.servings}` : ""].filter(Boolean).join(" · ")}</span>
      <span class="right row">${r.item_id ? `<button class="sm" data-act="open" data-id="${r.item_id}">The original</button>` : ""}${canManage() ? `<button class="sm" data-act="rcEdit" data-id="${r.id}">Edit</button><button class="sm ghost" data-act="rcDel" data-id="${r.id}">${r.item_id ? "Not a recipe" : "Delete"}</button>` : ""}</span></div>
    <div id="rcform"></div>
    <div class="grid2"><div class="card proprep"><h3 style="margin-top:0">Ingredients</h3><ul class="rcing">${r.ingredients.map(i => `<li>${esc(i)}</li>`).join("")}</ul></div>
      <div class="card proprep"><h3 style="margin-top:0">Steps</h3><div style="white-space:pre-wrap">${esc(r.steps ?? "")}</div></div></div>
    ${r.notes ? `<div class="card note" style="white-space:pre-wrap">${esc(r.notes)}</div>` : ""}`;
  all = [r];
}

function form(r: Partial<Recipe> = {}) {
  $("#rcform").innerHTML = `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2"><div class="field"><label>Name</label><input id="rfTitle" value="${esc(r.title ?? "")}"></div>
      <div class="field"><label>Tags (comma separated)</label><input id="rfTags" value="${esc((r.tags ?? []).join(", "))}"></div><div class="field"><label>Minutes</label><input id="rfMin" type="number" value="${r.minutes ?? ""}"></div><div class="field"><label>Serves</label><input id="rfServ" type="number" value="${r.servings ?? ""}"></div></div>
    <div class="grid2"><div class="field"><label>Ingredients (one per line)</label><textarea id="rfIng" rows="8">${esc((r.ingredients ?? []).join("\n"))}</textarea></div><div class="field"><label>Steps</label><textarea id="rfSteps" rows="8">${esc(r.steps ?? "")}</textarea></div></div>
    <div class="row"><button class="primary sm" data-act="rcSave" data-id="${r.id ?? ""}">Save</button><button class="sm" data-act="rcCancel">Cancel</button></div></div>`;
}

// Meals picked one after another: the plan is drawn once the NAS has taken the last of them, and only what was asked for last is
// drawn. Each one's answer drew it, and one asked for before the next pick put that one's old meal back, which stayed.
const saving: Record<string, number> = {};         // how many are on their way, by the address they were picked at
let asked = 0;

async function viewPlan(params: Params) {
  const start = params.start || monday(), mine = ++asked;
  const here = onPage("recipes"), [p, list] = await Promise.all([api<MealPlan>(`/api/meal-plan?start=${start}`), api<RecipeList>("/api/recipes")]);
  if (!here()) return;
  if (mine !== asked) return;
  all = list.recipes; const can = canManage();
  const opts = (sel: number | undefined) => `<option value="">–</option>${all.map(r => `<option value="${r.id}" ${r.id === sel ? "selected" : ""}>${esc(r.title)}</option>`).join("")}`;
  const shift = (n: number) => { const x = new Date(start + "T12:00:00"); x.setDate(x.getDate() + n); return localDay(x); };
  view().innerHTML = `<div class="toolbar"><a href="#/recipes" class="small">‹ Recipes</a></div>
    <div class="toolbar"><h2 style="margin:0">Meal plan</h2><a class="btn sm" href="#/recipes/plan?start=${shift(-7)}">‹</a><span>${new Date(start + "T12:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" })} – ${new Date(shift(6) + "T12:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" })}</span><a class="btn sm" href="#/recipes/plan?start=${shift(7)}">›</a></div>
    <div class="tablewrap"><table class="small mealgrid"><tr class="muted"><td></td>${p.days.map(x => `<td>${new Date(x.day + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric" })}</td>`).join("")}</tr>
      ${p.slots.map(sl => `<tr><td class="muted">${sl}</td>${p.days.map(x => `<td>${can ? `<select data-act="mpSet" data-day="${x.day}" data-slot="${sl}" aria-label="${sl} on ${x.day}">${opts(x.meals[sl]?.id)}</select>` : esc(x.meals[sl]?.title ?? "–")}</td>`).join("")}</tr>`).join("")}</table></div>
    <h3>Shopping list</h3>${p.shopping.length ? `<div class="card proprep"><ul class="rcing">${p.shopping.map(s => `<li><label><input type="checkbox"> <b>${esc(s.item)}</b> <span class="muted">${s.lines.length > 1 ? esc(s.lines.join(" + ")) : esc(s.lines[0] ?? "")} · ${s.recipes.map(esc).join(", ")}</span></label></li>`).join("")}</ul></div>`
      : `<p class="muted small">${can ? "Pick meals above and their ingredients add up here." : "No meals are picked for this week."}</p>`}`;
}

export const change = {
  mpSet: async (el: HTMLInputElement) => {
    // Picked on the week before, which is still on the screen while the next one loads, it doesn't hold that one back: only a pick
    // on the week that's open has the plan wait for it
    const here = sameAddress(), at = location.hash, open = here(); if (open) { asked++; saving[at] = (saving[at] ?? 0) + 1; }
    await guard(() => api("/api/meal-plan", { method: "PUT", body: { day: el.dataset.day, slot: el.dataset.slot, recipe_id: el.value ? Number(el.value) : null } }));
    if (open && --saving[at]) return;
    if (here()) guard(() => viewPlan(Object.fromEntries(new URLSearchParams(location.hash.split("?")[1] || ""))));       // (one that wasn't taken shows the meal that's kept)
  },
};

export const actions = {
  rcNew: () => form(),
  rcEdit: () => form(all[0]),
  rcCancel: () => { $("#rcform").innerHTML = ""; },
  rcSave: el => guard(async () => {
    const body = { title: v("rfTitle"), tags: v("rfTags"), minutes: v("rfMin"), servings: v("rfServ"), ingredients: ($("#rfIng") as HTMLTextAreaElement).value, steps: ($("#rfSteps") as HTMLTextAreaElement).value };
    const here = sameAddress(), r = await api<Recipe>(el.dataset.id ? `/api/recipes/${el.dataset.id}` : "/api/recipes", { method: el.dataset.id ? "PUT" : "POST", body });
    toast("Saved"); if (here()) go("recipes", {}, String(r.id));
  }),
  // back at the list before the NAS has answered: only its line goes there, and what's being typed stays
  rcDel: el => guard(async () => { if (!confirm("Remove this recipe? The file stays where it is.")) return; const here = sameAddress(); await api(`/api/recipes/${el.dataset.id}`, { method: "DELETE" }); if (here()) go("recipes"); else $maybe(`a.it[href="#/recipes/${el.dataset.id}"]`)?.remove(); }),
  rcScan: el => guard(async () => { el.disabled = true; el.textContent = "Looking…"; const here = sameAddress(); let r: { looked_at: number };
    try { r = await api<{ looked_at: number }>("/api/recipes/scan", { method: "POST" }); } finally { el.disabled = false; el.textContent = "Look again"; }
    toast(`Looked through ${r.looked_at.toLocaleString()} files`); if (here()) go("recipes"); }),
} satisfies Actions;
