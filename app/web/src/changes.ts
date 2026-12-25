// What changed: files added, changed, gone and moved, by day and by folder
import type { Actions, Changes, Params } from "./types";
import { api, esc, fmtBytes, fmtDateTime, guard, icon, toast } from "./dom";
import { go, meRole, render } from "./router";
import { S, onPage, view } from "./state";
import { pathText } from "./trash";

const KINDS: [string, string][] = [["", "Everything"], ["added", "Added"], ["changed", "Changed"], ["deleted", "Gone"], ["moved", "Moved"]];
const WORD: Record<string, string> = { added: "added", changed: "changed", deleted: "gone", moved: "moved" };

/** Off-site copies and clean-ups are on hold: why, and the way on. (By "main", the main folder came up empty: nobody's computer did that.) */
export const holdHTML = (h: Changes["hold"]) => !h ? "" : `<div class="card note bad" style="margin-bottom:12px"><b>${icon("shield")} Off-site copies and clean-ups are on hold.</b> ${esc(h.text)}
    ${h.by === "move" ? `<div style="margin-top:8px"><a class="btn sm" href="#/settings/move">Finish the move</a></div>` : `<div class="small" style="margin:6px 0">${h.by === "main" ? "So good copies aren't cleared out for an empty folder." : "So good copies aren't replaced by damaged ones. If these changes were yours, carry on. If not, turn off the computer that made them first."}</div>
      <div class="row wrap"><button class="primary sm" data-act="chFine">${h.by === "main" ? "I took them out" : "These changes were mine"}: carry on</button><a class="btn sm" href="#/changes?days=1">See what changed</a></div>`}</div>`;

export async function viewChanges(params: Params) {
  const days = Number(params.days) || 7, kind = params.kind || "", folder = params.folder || "";
  const here = onPage("changes");
  const d = await api<Changes>(`/api/changes?days=${days}&kind=${kind}&folder=${encodeURIComponent(folder)}`);
  if (!here()) return;
  const n = (x: { added: number; changed: number; deleted: number; moved: number }) => (["added", "changed", "deleted", "moved"] as const).filter(k => x[k]).map(k => `<span class="chip ${k === "deleted" ? "due" : ""}">${x[k].toLocaleString()} ${WORD[k]}</span>`).join("");
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">What changed</h2>
      <select data-act="chDays" aria-label="Period">${[1, 7, 30, 90].map(v => `<option value="${v}" ${v === days ? "selected" : ""}>${v === 1 ? "Today" : `Last ${v} days`}</option>`).join("")}</select>
      <select data-act="chKind" aria-label="Kind">${KINDS.map(([v, l]) => `<option value="${v}" ${v === kind ? "selected" : ""}>${l}</option>`).join("")}</select>
      ${folder ? `<span class="chip">${icon("folder")} ${esc(pathText(folder))} <a href="javascript:void 0" data-act="chFolder" data-v="">✕</a></span>` : ""}
      <span class="right">${!d.hold && meRole() === "owner" ? `<button class="sm" data-act="chHold" title="Stop the off-site copy and clean-ups until you say">Put on hold</button> ` : ""}<a class="btn sm" href="#/history">Moves and approvals</a></span></div>
    ${holdHTML(d.hold)}
    ${d.alert && !d.hold ? `<div class="card note bad" style="margin-bottom:12px"><b>${icon("shield")} Lots changed at once.</b> ${esc(d.alert)}</div>` : ""}
    <p class="muted small">Files added, changed, gone or moved on the NAS, as OneNAS saw them on its scans (every few minutes). A burst of changes you didn't make can be ransomware or a sync gone wrong: OneNAS alerts you when it sees one.</p>
    ${d.total ? `<div class="grid2 chgrid"><div class="card"><h3 style="margin-top:0">By day</h3>${d.days.map(x => `<div class="row chrow"><span class="grow">${new Date(x.day + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}</span>${n(x)}</div>`).join("")}</div>
      <div class="card"><h3 style="margin-top:0">By folder</h3>${d.folders.map(x => `<a href="javascript:void 0" class="row chrow" data-act="chFolder" data-v="${esc(x.folder === "(top level)" ? "" : x.folder)}"><span class="grow">${esc(pathText(x.folder))}</span>${n(x)}</a>`).join("")}</div></div>
      <h3>Latest</h3><div class="list">${d.events.map(e => `<div class="it"><div class="grow"><div class="name"><span class="chip ${e.kind === "deleted" ? "due" : ""}">${WORD[e.kind]}</span> ${esc(e.path.split("/").pop() || e.path)}</div>
        <div class="path">${esc(pathText(e.path))}${e.to_path ? ` → ${esc(pathText(e.to_path))}` : ""}${e.size != null ? ` · ${fmtBytes(e.size)}` : ""} · ${fmtDateTime(e.at)}</div></div></div>`).join("")}
        ${d.total > d.events.length ? `<div class="muted small">…and ${(d.total - d.events.length).toLocaleString()} more</div>` : ""}</div>`
      : `<div class="empty">Nothing changed in this period${folder ? " in this folder" : ""}.</div>`}`;
}

const at = () => new URLSearchParams(location.hash.split("?")[1] || "");
export const change = {
  chDays: (el: HTMLInputElement) => { const p = Object.fromEntries(at()); go("changes", { ...p, days: el.value }); },
  chKind: (el: HTMLInputElement) => { const p = Object.fromEntries(at()); go("changes", { ...p, kind: el.value }); },
};
export const actions = {
  chFine: () => guard(async () => { if (!confirm("Let the off-site copy and clean-ups carry on? Files changed or deleted here will change there too.")) return; await api("/api/changes/hold", { method: "POST", body: { on: false } }); S.cfg.hold = false; toast("Carrying on"); render(); }),
  chHold: () => guard(async () => { await api("/api/changes/hold", { method: "POST", body: { on: true } }); S.cfg.hold = true; render(); }),
  chFolder: el => { const p = Object.fromEntries(at()); go("changes", { ...p, folder: el.dataset.v ?? "" }); },
} satisfies Actions;
