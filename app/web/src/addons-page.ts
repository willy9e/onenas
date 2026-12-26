// Add-ons (in the menu, and a setup step): features only some people need, added or removed here.
import type { Actions, Addons } from "./types";
import { api, esc, guard, icon, toast } from "./dom";
import { S, onPage, view } from "./state";

export async function viewAddons() {
  const here = onPage("addons");
  await loadAddonsList();
  if (!here()) return;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Add-ons</h2></div><div id="xbox" style="max-width:820px">${addonsHTML()}</div>`;
}

export async function loadAddonsList(fresh = false) {
  S.xs = await api<Addons>(`/api/addons${fresh ? "?fresh=1" : ""}`).catch(() => null);
}

export function addonsHTML() {
  const d = S.xs, owner = !S.cfg.me || S.cfg.me.owner;
  if (!d) return `<p class="muted small">Couldn't load the list of add-ons.</p>`;
  return `<p class="small muted">OneNAS keeps to what everyone needs: files, photos, music, search and backups. Add-ons add pages for particular jobs. They come from the same place as OneNAS's updates and update with it. Removing one keeps its data unless you say otherwise.</p>
    ${d.error ? `<div class="card note small" style="margin-bottom:10px">${esc(d.error)} <a href="javascript:void 0" data-act="xRetry">Try again</a></div>` : ""}
    ${d.pending.length ? `<div class="card note small" style="margin-bottom:10px">This NAS has data for ${d.pending.map(p => `<b>${esc(p)}</b>`).join(", ")}, but OneNAS couldn't download ${d.pending.length === 1 ? "that add-on" : "those add-ons"} yet. Add ${d.pending.length === 1 ? "it" : "them"} below to see that data again.</div>` : ""}
    <div class="xlist">${d.addons.map(x => `<div class="card xcard ${x.installed ? "on" : ""}"><div class="row"><span class="xic">${icon(x.icon || "box")}</span><div class="grow"><b>${esc(x.name)}</b>${x.installed ? ` <span class="chip">${x.running ? "added" : "added, not running"}</span>` : ""}
        <div class="small">${esc(x.summary)}</div></div>
        ${owner ? x.installed ? `<button class="sm" data-act="xRemove" data-id="${esc(x.id)}" data-name="${esc(x.name)}">Remove</button>` : `<button class="sm primary" data-act="xAdd" data-id="${esc(x.id)}">${icon("plus")} Add</button>` : ""}</div>
      <p class="small muted" style="margin:8px 0 0">${esc(x.description)}</p>
      ${x.problem ? `<p class="small warnt" style="margin:6px 0 0">${esc(x.problem)}</p>` : ""}</div>`).join("") || `<div class="muted small">No add-ons listed.</div>`}</div>`;
}

const redraw = () => { const box = document.getElementById("xbox"); if (box) box.innerHTML = addonsHTML(); };

export const actions = {
  xAdd: el => guard(async () => {
    const add = el.innerHTML; el.disabled = true; el.textContent = "Adding…";
    try { S.xs = await api<Addons>(`/api/addons/${el.dataset.id}`, { method: "POST" }); }
    catch (e) { el.innerHTML = add; throw e; }             // it isn't being added any more
    finally { el.disabled = false; }
    toast("Added. Reloading to show it…"); setTimeout(() => location.reload(), 700);
  }),
  xRemove: el => guard(async () => {
    if (!confirm(`Remove ${el.dataset.name}? Its pages go away; what you entered stays, in case you add it back.`)) return;
    const wipe = confirm(`Also delete everything you entered in ${el.dataset.name}? This can't be undone. (Your files on the NAS aren't touched either way.)\n\nOK deletes it. Cancel keeps it.`);
    S.xs = await api<Addons>(`/api/addons/${el.dataset.id}`, { method: "DELETE", body: { delete_data: wipe } });
    toast("Removed. Reloading…"); setTimeout(() => location.reload(), 700);
  }),
  xRetry: () => guard(async () => { await loadAddonsList(true); redraw(); }),
} satisfies Actions;
