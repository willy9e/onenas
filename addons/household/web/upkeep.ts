// Household → Upkeep: the jobs around the house that come round again
import type { Actions } from "@core/types";
import type { UpkeepLog, UpkeepState, UpkeepTask } from "./types";
import { canManage } from "@core/browse";
import { $, $maybe, api, esc, fmtDate, guard, icon, localDay, toast } from "@core/dom";
import { money } from "@core/items";
import { onPage, sameAddress, view } from "@core/state";

const U: { d?: UpkeepState } = {};
const d = (s: string | null | undefined) => s ? fmtDate(s + "T00:00:00") : "";
const val = (id: string) => ($maybe<HTMLInputElement>("#" + id)?.value ?? "").trim();
const every = (m: number) => m === 1 ? "every month" : m % 12 === 0 ? (m === 12 ? "every year" : `every ${m / 12} years`) : `every ${m} months`;

/** The Inventory | Upkeep tabs at the top of both pages */
export const homeTabs = (on: "inventory" | "upkeep") => `<div class="segl noprint" style="margin-bottom:10px">
  <a href="#/inventory" class="${on === "inventory" ? "on" : ""}">Inventory</a><a href="#/upkeep" class="${on === "upkeep" ? "on" : ""}">Upkeep</a></div>`;

export async function viewUpkeep() {
  const here = onPage("upkeep"), s = await api<UpkeepState>("/api/upkeep");
  if (!here()) return;
  U.d = s; const can = canManage();
  const days = (t: UpkeepTask) => t.next_due ? Math.round((new Date(t.next_due + "T00:00:00").getTime() - new Date(localDay() + "T00:00:00").getTime()) / 864e5) : null;
  view().innerHTML = `${homeTabs("upkeep")}<div class="toolbar"><h2 style="margin:0">Upkeep</h2><span class="muted small">${s.tasks.length} job${s.tasks.length === 1 ? "" : "s"}${s.spent_year ? ` · ${money(s.spent_year)} in the last year` : ""}</span>
      ${can ? `<button class="primary sm right" data-act="upNew">${icon("plus")} Add a job</button>` : ""}</div>
    <p class="muted small">Jobs that come round again, how often, and each time's cost and who did it. The next time for each shows in Coming up.</p>
    <div id="upform"></div>
    ${s.tasks.length ? `<div class="list">${s.tasks.map(t => { const n = days(t); return `<div class="it"><div class="tn"><span class="tnicon">${icon("house")}</span></div><div class="grow">
        <div class="name">${esc(t.name)}${t.place ? ` <span class="muted small">${esc(t.place)}</span>` : ""}</div>
        <div class="path">${[every(t.every_months), t.item_name && `for the ${t.item_name}`, t.last_done ? `last done ${d(t.last_done)}` : "never done here yet", t.times > 1 && `${t.times} times`, t.spent && `${money(t.spent)} spent`].filter(Boolean).map(x => esc(x)).join(" · ")}</div>
        ${t.next_due ? `<div class="chips" style="margin-top:4px"><span class="chip ${t.overdue ? "due over" : n !== null && n <= 14 ? "due soon" : ""}">${t.overdue ? `overdue since ${d(t.next_due)}` : `next ${d(t.next_due)}`}</span></div>` : ""}
        <div id="uplog${t.id}"></div></div>
        <div class="row">${can ? `<button class="sm primary" data-act="upDone" data-id="${t.id}">Done</button>` : ""}<button class="sm" data-act="upHist" data-id="${t.id}">History</button>${can ? `<button class="sm" data-act="upEdit" data-id="${t.id}">Edit</button>` : ""}</div></div>`; }).join("")}</div>`
      : `<div class="empty">No jobs yet.${can ? " Pick some to start with below, or add your own." : ""}</div>`}
    ${can && s.starters.length ? `<h3>Common jobs</h3><div class="chips">${s.starters.map(x => `<button class="chip" data-act="upStarter" data-name="${esc(x.name)}" data-every="${x.every_months}">+ ${esc(x.name)} <span class="muted">(${every(x.every_months)})</span></button>`).join("")}</div>` : ""}`;
}

function taskForm(t: Partial<UpkeepTask> = {}) {
  const s = U.d, places = [...(s?.places ?? [])];
  // the house that's set stays on offer when it isn't on the list: a property that has another name since, or is gone. The box said
  // Home for it, and the next Save made it that
  if (t.place && !places.includes(t.place)) places.unshift(t.place);
  return `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2">
    <div class="field"><label>Job</label><input id="upName" value="${esc(t.name ?? "")}" placeholder="Replace the furnace filter"></div>
    <div class="field"><label>Every (months)</label><input id="upEvery" type="number" min="1" max="240" value="${t.every_months ?? 12}"></div>
    <div class="field"><label>Last done</label><input id="upLast" type="date" value="${t.last_done ?? ""}"></div>
    <div class="field"><label>For (from the inventory)</label><select id="upItem"><option value="">Nothing in particular</option>${(s?.items ?? []).map(i => `<option value="${i.id}" ${i.id === t.inventory_id ? "selected" : ""}>${esc(i.name)}</option>`).join("")}</select></div>
    ${places.length ? `<div class="field"><label>Which house</label><select id="upPlace"><option value="">Home</option>${places.map(p => `<option value="${esc(p)}" ${p === t.place ? "selected" : ""}>${esc(p)}</option>`).join("")}</select></div>` : ""}
    <div class="field"><label>Notes (filter size, who to call)</label><input id="upNotes" value="${esc(t.notes ?? "")}"></div></div>
    <div class="row"><button class="primary sm" data-act="upSave" data-id="${t.id ?? ""}">Save</button><button class="sm" data-act="upCancel">Cancel</button>${t.id ? `<button class="sm ghost right" data-act="upDel" data-id="${t.id}">Delete</button>` : ""}</div></div>`;
}

export const actions = {
  upNew: () => { $("#upform").innerHTML = taskForm(); $("#upName").focus(); },
  upStarter: el => { $("#upform").innerHTML = taskForm({ name: el.dataset.name, every_months: Number(el.dataset.every) }); $("#upform").scrollIntoView({ block: "start" }); },
  upEdit: el => { const t = U.d?.tasks.find(x => x.id === Number(el.dataset.id)); $("#upform").innerHTML = taskForm(t); $("#upform").scrollIntoView({ block: "start" }); },
  upCancel: () => { $("#upform").innerHTML = ""; },
  upSave: el => guard(async () => {
    const body = { name: val("upName"), every_months: Number(val("upEvery")) || 12, last_done: val("upLast") || null, inventory_id: val("upItem") || null,
      place: val("upPlace"), notes: val("upNotes") };
    const here = sameAddress(); await api(el.dataset.id ? `/api/upkeep/${el.dataset.id}` : "/api/upkeep", { method: el.dataset.id ? "PUT" : "POST", body });
    toast("Saved"); if (here()) viewUpkeep();
  }),
  upDel: el => guard(async () => { if (!confirm("Delete this job and its history?")) return; const here = sameAddress(); await api(`/api/upkeep/${el.dataset.id}`, { method: "DELETE" }); if (here()) viewUpkeep(); }),
  upDone: el => { const id = el.dataset.id ?? ""; $(`#uplog${id}`).innerHTML = `<div class="grid2" style="margin-top:8px">
      <div class="field"><label>Done on</label><input id="udOn${id}" type="date" value="${localDay()}"></div>
      <div class="field"><label>Who did it</label><input id="udWho${id}" placeholder="Me, or the company"></div>
      <div class="field"><label>Cost</label><input id="udCost${id}" inputmode="decimal"></div><div class="field"><label>Notes</label><input id="udNotes${id}"></div></div>
      <button class="primary sm" data-act="upDoneSave" data-id="${id}">Save</button>`; },
  upDoneSave: el => guard(async () => { const id = el.dataset.id ?? "", here = sameAddress();
    await api(`/api/upkeep/${id}/done`, { method: "POST", body: { done_on: val(`udOn${id}`) || null, who: val(`udWho${id}`), cost: val(`udCost${id}`) || null, notes: val(`udNotes${id}`) } });
    toast("Done. The next time moved on."); if (here()) viewUpkeep(); }),
  upHist: el => guard(async () => { const id = el.dataset.id ?? "", box = $(`#uplog${id}`); const log = await api<UpkeepLog[]>(`/api/upkeep/${id}/log`);
    if (!box.isConnected) return;               // another page by now
    box.innerHTML = log.length ? `<table class="small" style="margin-top:8px">${log.map(l => `<tr><td>${d(l.done_on)}</td><td>${esc(l.who)}</td><td>${l.cost != null ? money(l.cost) : ""}</td><td>${esc(l.notes)}</td>
        <td>${l.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${l.item_id}">${esc(l.file_name ?? "receipt")}</a>` : ""}</td><td>${canManage() ? `<a href="javascript:void 0" data-act="upLogDel" data-id="${l.id}" aria-label="Remove">✕</a>` : ""}</td></tr>`).join("")}</table>`
      : `<p class="small muted">Not done yet.</p>`; }),
  upLogDel: el => guard(async () => { const here = sameAddress(); await api(`/api/upkeep-log/${el.dataset.id}`, { method: "DELETE" }); if (here()) viewUpkeep(); }),
} satisfies Actions;
