import type { Actions, SimilarGroup } from "./types";
import { api, esc, fmtBytes, guard, need, toast } from "./dom";
import { pref } from "./prefs";
import { S, view } from "./state";

// A sensitive photo is blurred for an account that blurs them, as in Photos: the first tap shows it, the next picks it
const shot = (p: SimilarGroup["photos"][number]) => {
  const img = `<img src="/api/thumb/${p.id}?size=large" alt="" loading="lazy">`;
  return p.sensitive && pref("photos.sensitive") === "blur" ? `<span class="sens" style="display:flex;border-radius:8px">${img}</span>` : img;
};

export async function viewSimilar() {
  const d = await api<{ groups: SimilarGroup[]; total: number; still_checking: number }>("/api/similar?limit=60"); S.sim = d.groups;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Similar photos</h2><span class="muted small">${d.total} group${d.total === 1 ? "" : "s"}${d.still_checking ? ` · still looking at ${d.still_checking.toLocaleString()} photos` : ""}</span></div>
    <p class="muted small">Bursts and near-copies (not just identical files). The sharpest is marked; keeping it moves the others to the Trash, where you can put them back. Nothing happens unless you choose.${S.cfg.immich ? " Immich drops moved photos on its next scan." : ""}</p>
    ${d.groups.length ? d.groups.map((g, gi) => `<div class="card simg" style="padding:12px;margin-bottom:12px"><div class="row"><b class="small">${g.photos.length} photos</b><span class="muted small">· frees ${fmtBytes(g.bytes_saved)}</span>
        <span class="right row"><button class="sm" data-act="simSkip" data-g="${gi}">Leave them</button><button class="primary sm" data-act="simKeep" data-g="${gi}">Keep the marked one</button></span></div>
      <div class="simrow">${g.photos.map(p => `<label class="simph ${p.id === g.best ? "best" : ""}"><input type="radio" name="sim${gi}" value="${p.id}" ${p.id === g.best ? "checked" : ""} data-act="simPick" data-g="${gi}">
        ${shot(p)}<span class="small">${p.id === g.best ? "★ Best · " : ""}${p.px ? Math.round(p.px / 1e5) / 10 + " MP · " : ""}${fmtBytes(p.size)}</span>
        <a class="small" href="javascript:void 0" data-act="open" data-id="${p.id}">${esc(p.name)}</a></label>`).join("")}</div></div>`).join("")
      : `<div class="empty">${d.still_checking ? "Still looking at your photos. Check back in a while." : "No similar photos found."}</div>`}`;
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  simPick: el => { const g = need(S.sim?.[Number(el.dataset.g)]); g.best = Number(el.value); el.closest(".simrow")?.querySelectorAll(".simph").forEach(x => x.classList.toggle("best", !!x.querySelector("input")?.checked)); },
  simKeep: el => guard(async () => { const g = need(S.sim?.[Number(el.dataset.g)]), rm = g.photos.map(p => p.id).filter(i => i !== g.best);
    const r = await api<{ trashed: number }>("/api/similar/keep", { method: "POST", body: { keep: g.best, remove: rm } }); toast(`Kept one; ${r.trashed} in the Trash`); el.closest(".simg")?.remove(); }),
  simSkip: el => { el.closest(".simg")?.remove(); },
} satisfies Actions;
