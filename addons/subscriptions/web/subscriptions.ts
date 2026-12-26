// Subscriptions: what charges you again and again, what it costs a year, and what to cancel
import type { Actions } from "@core/types";
import type { Sub, Subs } from "./types";
import { $, api, esc, fmtDate, guard, icon, toast } from "@core/dom";
import { homeCard } from "@core/home";
import { money } from "@core/items";
import { onPage, sameAddress, view } from "@core/state";

let asked = 0;
const d = (s: string | null) => s ? fmtDate(s + "T00:00:00") : "";
const STATUS: Record<string, string> = { "": "", keep: "keeping", cancel: "to cancel", cancelled: "cancelled" };
const EVERY: Record<string, string> = { weekly: "a week", monthly: "a month", quarterly: "every 3 months", yearly: "a year" };

export async function viewSubscriptions() {
  const here = onPage("subscriptions"), mine = ++asked, s = await api<Subs>("/api/subscriptions");
  if (!here()) return;
  if (mine !== asked) return;                  // of two marks made one after another, what was asked for last is drawn, not what comes last
  const on = s.subscriptions.filter(x => x.active), old = s.subscriptions.filter(x => !x.active);
  const row = (x: Sub) => `<div class="it subrow ${x.status === "cancel" ? "cancel" : ""}"><div class="grow"><div class="name">${esc(x.name)} ${STATUS[x.status] ? `<span class="chip">${STATUS[x.status]}</span>` : ""}${x.price_rise ? `<span class="chip due">up from ${money(x.price_rise.from)}</span>` : ""}</div>
      <div class="path">${money(x.amount)} ${EVERY[x.cadence]} · ${x.times} charges since ${d(x.since)} · last ${d(x.last)}${x.active ? ` · next about ${d(x.next)}` : ""} · from ${x.source === "bank" ? "the bank" : "receipts"}${x.name !== x.found_as ? ` (“${esc(x.found_as)}”)` : ""}</div></div>
    <div style="text-align:right"><b>${money(x.per_year)}</b><div class="small muted">a year</div></div>
    <select class="sm" data-act="subMark" data-k="${esc(x.key)}" aria-label="Mark ${esc(x.name)}"><option value="">Mark…</option><option value="keep">Keeping it</option><option value="cancel">To cancel</option><option value="cancelled">Cancelled</option><option value="not">Not a subscription</option><option value="rename">Rename…</option></select></div>`;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Subscriptions</h2><span class="muted"><b>${money(s.per_month)}</b> a month · <b>${money(s.per_year)}</b> a year</span></div>
    <p class="muted small">Found in receipts and bills OneNAS has read${on.some(x => x.source === "bank") ? " and in your bank exports" : " (and bank exports, with the Rentals add-on)"}: the same company charging a similar amount every week, month, quarter or year. Mark what you mean to cancel to see what you'd save.</p>
    ${s.to_cancel ? `<div class="card note" style="margin-bottom:12px">Cancelling what you marked saves <b>${money(s.to_cancel)}</b> a year.</div>` : ""}
    ${s.trials.length ? `<div class="card note" style="margin-bottom:12px"><b>Free trials ending</b>${s.trials.map(t => `<div class="row small" style="padding:3px 0"><span class="grow">${t.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${t.item_id}">${esc(t.name)}</a>` : esc(t.name)}</span><b>${d(t.ends)}</b></div>`).join("")}</div>` : ""}
    ${s.price_rises.length ? `<div class="card note" style="margin-bottom:12px"><b>Prices that went up</b>${s.price_rises.map(x => `<div class="row small" style="padding:3px 0"><span class="grow">${esc(x.name)}</span>${money(x.price_rise?.from ?? 0)} → <b>${money(x.price_rise?.to ?? 0)}</b> on ${d(x.price_rise?.on ?? null)}</div>`).join("")}</div>` : ""}
    ${on.length ? `<div class="list">${on.map(row).join("")}</div>` : `<div class="empty">${icon("repeat")} No subscriptions found yet. They show up once three or more of the same charge (two for yearly ones) are among your receipts or bank exports.</div>`}
    ${old.length ? `<h3>Stopped</h3><div class="list muted">${old.map(row).join("")}</div>` : ""}
    ${s.ignored.length ? `<details style="margin-top:14px"><summary class="small muted">Marked “not a subscription” (${s.ignored.length})</summary><div class="list">${s.ignored.map(row).join("")}</div></details>` : ""}
    <div class="row" style="margin-top:14px"><button class="sm" data-act="subTrial">${icon("plus")} A free trial to remember</button></div><div id="subform"></div>`;
}

// Only what was picked is sent, and the rest stays as the NAS has it. With all of it, by what the page knew, a mark made before the
// page was drawn again took the one before it away
const mark = (key: string, picked: Partial<Pick<Sub, "name" | "status">>) => api(`/api/subscriptions/${encodeURIComponent(key)}`, { method: "PUT", body: picked });

export const change = {
  subMark: (el: HTMLInputElement) => guard(async () => {
    const here = sameAddress(), key = el.dataset.k ?? "", v = el.value; el.value = "";
    if (v === "rename") { const n = prompt("Call it:"); if (n === null) return; await mark(key, { name: n.trim() }); }
    else await mark(key, { status: v as Sub["status"] });
    toast("Saved"); if (here()) viewSubscriptions();
  }),
};

export const actions = {
  subTrial: () => { $("#subform").innerHTML = `<div class="grid2" style="margin-top:8px"><div class="field"><label>What</label><input id="trName" placeholder="Streaming trial"></div><div class="field"><label>Trial ends</label><input id="trEnds" type="date"></div></div><button class="primary sm" data-act="subTrialSave">Remind me</button>`; },
  subTrialSave: () => guard(async () => {
    const n = ($("#trName") as HTMLInputElement).value.trim(), e = ($("#trEnds") as HTMLInputElement).value;
    if (!n || !e) return toast("A name and an end date, please");
    const here = sameAddress(); await api(`/api/subscriptions/${encodeURIComponent("trial " + n.toLowerCase())}`, { method: "PUT", body: { name: n, status: "", trial_ends: e } });
    toast("It'll be in Coming up"); if (here()) viewSubscriptions();
  }),
} satisfies Actions;

export async function subscriptionsHome(): Promise<string> {
  const s = await api<Subs>("/api/subscriptions").catch(() => null);
  if (!s || !s.subscriptions.some(x => x.active)) return "";
  return homeCard("Subscriptions", "#/subscriptions", `<div class="hbig">${money(s.per_month)}<span>a month · ${money(s.per_year)} a year</span></div>${s.trials.length ? `<div class="small">${s.trials.length} free trial${s.trials.length === 1 ? "" : "s"} ending soon</div>` : ""}`);
}
