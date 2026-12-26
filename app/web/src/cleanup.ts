// Clean-up: what could go to free space, ticked and sent to the Trash in one go
import type { Actions, CleanupPlan } from "./types";
import { $, $$, api, esc, fmtBytes, fmtDate, guard, toast } from "./dom";
import { comparing } from "./review";
import { onPage, view } from "./state";

let plan: CleanupPlan | null = null;
const picked = new Set<number>();

export async function viewCleanup() {
  const here = onPage("cleanup"), now = await api<CleanupPlan>("/api/cleanup");
  if (!here()) return;
  plan = now; picked.clear();
  draw();
}

function draw() {
  const p = plan; if (!p) return;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Clean-up</h2><span class="muted">${fmtBytes(p.bytes)} could be freed</span>
      <span class="right row"><a class="btn sm" href="#/analytics">Analytics</a><a class="btn sm" href="#/trash">Trash (${fmtBytes(p.trash.bytes)})</a></span></div>
    <p class="muted small">Tick what to clear. It goes to the Trash, not deleted: you can put it back for ${p.trash_days ? `${p.trash_days} days` : "as long as you keep it there"}. Nothing here is chosen for you.</p>
    ${p.groups.length ? p.groups.map(g => `<details class="card cleang" ${p.groups.length <= 2 ? "open" : ""}><summary class="row"><input type="checkbox" data-act="cuGroup" data-k="${g.key}" aria-label="All of ${esc(g.label)}">
        <b class="grow">${esc(g.label)}</b><span class="muted small">${g.files.toLocaleString()} file${g.files === 1 ? "" : "s"} · ${fmtBytes(g.bytes)}</span></summary>
      <p class="small muted" style="margin:6px 0">${esc(g.why)}${g.files > g.items.length ? ` Showing the ${g.items.length} largest.` : ""}</p>
      <div class="list">${g.items.map(x => `<label class="it cuit"><input type="checkbox" data-act="cuPick" data-id="${x.id}" data-k="${g.key}"><div class="grow"><div class="name">${esc(x.name)}</div>
        <div class="path">${esc(x.path)} · ${fmtBytes(x.size ?? 0)}${x.mtime ? ` · ${fmtDate(x.mtime)}` : ""}</div></div><a href="javascript:void 0" class="small" data-act="open" data-id="${x.id}">Look</a></label>`).join("")}</div></details>`).join("")
    : `<div class="empty">Nothing obvious to clear. Duplicates, similar photos, old installers and big old videos show here when there are some.</div>`}
    <div class="cubar card" id="cubar" hidden><span id="cusum" class="grow"></span><button class="primary sm" data-act="cuTrash">Move to Trash</button></div>`;
}

function sum() {
  const bar = $("#cubar"), all = plan?.groups.flatMap(g => g.items) ?? [];
  const bytes = all.filter(x => picked.has(x.id)).reduce((a, x) => a + (x.size ?? 0), 0);
  bar.hidden = !picked.size; $("#cusum").textContent = `${picked.size.toLocaleString()} file${picked.size === 1 ? "" : "s"} · ${fmtBytes(bytes)}`;
}

document.addEventListener("change", e => {
  const el = e.target as HTMLInputElement;
  if (el.dataset?.act === "cuPick") { el.checked ? picked.add(Number(el.dataset.id)) : picked.delete(Number(el.dataset.id)); sum(); }
  if (el.dataset?.act === "cuGroup") {
    $$<HTMLInputElement>(`[data-act=cuPick][data-k="${el.dataset.k}"]`).forEach(ck => { ck.checked = el.checked; el.checked ? picked.add(Number(ck.dataset.id)) : picked.delete(Number(ck.dataset.id)); }); sum();
  }
});

export const actions = {
  cuTrash: el => guard(async () => {
    if (!picked.size || !confirm(`Move ${picked.size} file${picked.size === 1 ? "" : "s"} to the Trash?`)) return;
    // Which of them are the lesser of similar photos: one whose exact copy is damaged goes for the better shot, but not when it was ticked as that copy's twin
    const similar = (plan?.groups.find(g => g.key === "similar")?.items ?? []).map(x => x.id).filter(id => picked.has(id));
    const r = await comparing(el, () => api<{ trashed: number; bytes: number; errors: string[] }>("/api/cleanup/trash", { method: "POST", body: { ids: [...picked], similar } }));
    toast(`Moved ${r.trashed} to the Trash · ${fmtBytes(r.bytes)} freed when it's emptied${r.errors.length ? ` · ${r.errors.length} couldn't move: ${r.errors[0]}${r.errors.length > 1 ? ", and more" : ""}` : ""}`, r.errors.length ? 9000 : 4500);
    if (el.isConnected) await viewCleanup();            // not over another page, opened meanwhile
  }),
} satisfies Actions;
