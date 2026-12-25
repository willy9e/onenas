import type { ActEl, Actions, SimilarGroup } from "./types";
import { api, esc, fmtBytes, guard, need, toast } from "./dom";
import { pref } from "./prefs";
import { S, onPage, view } from "./state";

// A sensitive photo is blurred for an account that blurs them, as in Photos: the first tap shows it, the next picks it.
// A Live Photo says so and plays its few seconds, as there: they can be what tells two takes apart.
const shot = (p: SimilarGroup["photos"][number]) => {
  const img = `<img src="/api/thumb/${p.id}?size=large" alt="" loading="lazy">`;
  const pic = p.sensitive && pref("photos.sensitive") === "blur" ? `<span class="sens" style="display:flex;border-radius:8px">${img}</span>` : img;
  return p.live_id && pref("photos.live") ? `<span class="islive" data-live-src="/api/file/${p.live_id}" style="position:relative;display:flex;border-radius:8px;overflow:hidden">${pic}<span class="livebadge">LIVE</span></span>` : pic;
};

/** What a card's button frees: every photo that's on it by now, but the one that's kept */
const frees = (g: SimilarGroup) => `· frees ${fmtBytes(g.photos.reduce((n, p) => n + (p.id === g.best ? 0 : p.size ?? 0), 0))}`;
const sayFrees = (el: ActEl, g: SimilarGroup) => { const s = el.closest(".simg")?.querySelector(".simfree"); if (s) s.textContent = frees(g); };

export async function viewSimilar() {
  const here = onPage("similar"), d = await api<{ groups: SimilarGroup[]; total: number; still_checking: number }>("/api/similar?limit=60");
  if (!here()) return;
  S.sim = d.groups;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Similar photos</h2><span class="muted small">${d.total} group${d.total === 1 ? "" : "s"}${d.still_checking ? ` · still looking at ${d.still_checking.toLocaleString()} photos` : ""}</span></div>
    <p class="muted small">Bursts and near-copies (not just identical files). The sharpest is marked; keeping it moves the others to the Trash, where you can put them back. Nothing happens unless you choose.${S.cfg.immich ? " Immich drops moved photos on its next scan." : ""}</p>
    ${d.groups.length ? d.groups.map((g, gi) => `<div class="card simg" style="padding:12px;margin-bottom:12px"><div class="row"><b class="small">${g.photos.length} photos</b><span class="muted small simfree">${frees(g)}</span>
        <span class="right row"><button class="sm" data-act="simSkip" data-g="${gi}">Leave them</button><button class="primary sm" data-act="simKeep" data-g="${gi}">Keep the marked one</button></span></div>
      <div class="simrow">${g.photos.map(p => `<label class="simph ${p.id === g.best ? "best" : ""}"><input type="radio" name="sim${gi}" value="${p.id}" ${p.id === g.best ? "checked" : ""} data-act="simPick" data-g="${gi}">
        ${shot(p)}<span class="small">${p.id === g.best ? "★ Best · " : ""}${p.px ? Math.round(p.px / 1e5) / 10 + " MP · " : ""}${fmtBytes(p.size)}</span>
        <a class="small" href="javascript:void 0" data-act="open" data-id="${p.id}">${esc(p.name)}</a></label>`).join("")}</div></div>`).join("")
      : `<div class="empty">${d.still_checking ? "Still looking at your photos. Check back in a while." : "No similar photos found."}</div>`}`;
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  simPick: el => { const g = need(S.sim?.[Number(el.dataset.g)]); g.best = Number(el.value); el.closest(".simrow")?.querySelectorAll(".simph").forEach(x => x.classList.toggle("best", !!x.querySelector("input")?.checked)); sayFrees(el, g); },
  simKeep: el => guard(async () => { const g = need(S.sim?.[Number(el.dataset.g)]), rm = g.photos.map(p => p.id).filter(i => i !== g.best);
    const r = await api<{ trashed: number; failed?: { id: number; error: string }[]; gone?: number }>("/api/similar/keep", { method: "POST", body: { keep: g.best, remove: rm } });
    const stuck = r.failed ?? [], card = el.closest(".simg");
    // One that was cleared or moved away since this list was made isn't there to move: it's said, and no more
    const done = `Kept one; ${r.trashed} in the Trash${r.gone ? ` · ${r.gone} ${r.gone === 1 ? "was" : "were"} already gone` : ""}`;
    if (!stuck.length) { toast(done); card?.remove(); return; }
    // Some couldn't be moved: they stay on the card beside the one that's kept, and the toast says why
    g.photos = g.photos.filter(p => p.id === g.best || stuck.some(f => f.id === p.id));
    card?.querySelectorAll<HTMLInputElement>(".simph input").forEach(i => { if (!g.photos.some(p => p.id === Number(i.value))) i.closest(".simph")?.remove(); });
    const head = card?.querySelector("b"); if (head) head.textContent = `${g.photos.length} photos`;
    sayFrees(el, g);
    toast(`${done} · ${stuck.length} couldn't be moved: ${stuck[0]?.error}`, 9000); }),
  simSkip: el => { el.closest(".simg")?.remove(); },
} satisfies Actions;
