// Small business: invoices and who owes what, mileage, expenses by Schedule C line, and the year
import type { Actions, Params } from "@core/types";
import type { Business } from "./types";
import { $, $maybe, api, esc, fmtDate, guard, icon, localDay, toast } from "@core/dom";
import { hasAddon } from "@core/addons";
import { homeCard } from "@core/home";
import { money } from "@core/items";
import { go, parseHash } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";

let B: Business | null = null;
const d = (s: string | null) => s ? fmtDate(s + "T00:00:00") : "";
const v = (id: string) => ($maybe<HTMLInputElement>("#" + id)?.value ?? "").trim();

export async function viewBusiness(params: Params) {
  const year = Number(params.year) || new Date().getFullYear();
  const here = onPage("business"), b = await api<Business>(`/api/business?year=${year}`);
  if (!here()) return;
  B = b;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">${esc(b.settings.name || "Business")}</h2>
      <select data-act="bizYear" aria-label="Year">${Array.from({ length: 6 }, (_, i) => new Date().getFullYear() - i).map(y => `<option ${y === year ? "selected" : ""}>${y}</option>`).join("")}</select>
      <span class="right row"><a class="btn sm" href="/api/business/report.csv?year=${year}" download>${icon("download")} Spreadsheet</a><button class="sm" data-act="bizSet">Settings</button></span></div>
    <div id="bizform"></div>
    <div class="grid4 bizsum">${[["Income (paid)", b.income], ["Expenses", b.expenses], ["Net", b.net], ["Owed to you", b.owed]].map(([l, x]) => `<div class="card"><div class="muted small">${l}</div><b class="big">${money(Number(x))}</b>${l === "Owed to you" && b.overdue ? `<div class="small warnt">${money(b.overdue)} overdue</div>` : ""}</div>`).join("")}</div>
    <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Invoices</h3><button class="sm primary" data-act="bizInvNew">${icon("plus")} New invoice</button></div><div id="bizinv"></div>
      ${b.unpaid.length ? `<h4 style="margin:12px 0 4px">Not paid yet</h4>${invTable(b.unpaid, true)}` : ""}
      <h4 style="margin:12px 0 4px">${year}</h4>${b.invoices.length ? invTable(b.invoices, false) : `<p class="small muted">None this year.</p>`}</div>
    <div class="card proprep"><h3 style="margin-top:0">Expenses by Schedule C line</h3>
      ${b.settings.folders.length || b.settings.tag ? `<p class="small muted">Documents with an amount in ${[...b.settings.folders.map(f => `<code>${esc(f)}</code>`), b.settings.tag ? `tagged “${esc(b.settings.tag)}”` : ""].filter(Boolean).join(" or ")}.</p>` : ""}
      ${b.lines.map(L => `<details class="repl"><summary><span class="muted num">${L.line}</span><span class="grow">${esc(L.label)}${L.line === "9" && b.mileage_deduction ? ` <span class="muted small">(not counted: you use the mileage rate)</span>` : ""}</span><span class="num">${money(L.total)}</span><span class="muted small">${L.items.length}</span></summary>
        <div class="list">${L.items.map(x => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${esc(x.title || x.name)}</div><div class="path">${[d(x.d), x.correspondent, money(x.amount)].filter(Boolean).map(String).map(esc).join(" · ")}</div></div></div>`).join("")}</div></details>`).join("") || `<p class="small muted">No expenses found. In Settings here, say which folders or which tag hold the business's receipts.</p>`}
      <div class="repsum"><span>Mileage: ${b.miles.toLocaleString()} miles at ${money(b.settings.rate)}</span><b>${money(b.mileage_deduction)}</b></div></div>
    <div class="grid2"><div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Mileage</h3><button class="sm" data-act="bizTripNew">${icon("plus")} Trip</button></div><div id="biztrip"></div>
        ${b.trips.slice(0, 50).map(t => `<div class="row small" style="padding:4px 0;border-bottom:1px solid var(--line)"><span>${d(t.day)}</span><span class="grow">&nbsp;${esc(t.purpose)}${t.route ? ` <span class="muted">${esc(t.route)}</span>` : ""}</span><b>${t.miles}</b>&nbsp;mi&nbsp;<a href="javascript:void 0" data-act="bizTripDel" data-id="${t.id}">✕</a></div>`).join("") || `<p class="small muted">No trips this year.</p>`}</div>
      <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Clients</h3><button class="sm" data-act="bizClientNew">${icon("plus")} Client</button></div><div id="bizclient"></div>
        ${b.clients.map(c => `<div class="row small" style="padding:4px 0;border-bottom:1px solid var(--line)"><b class="grow">${esc(c.name)}</b><span class="muted">${c.invoices} invoice${c.invoices === 1 ? "" : "s"} · paid ${money(c.paid)}${c.owed ? ` · <b>owes ${money(c.owed)}</b>` : ""}</span></div>`).join("") || `<p class="small muted">No clients yet.</p>`}</div></div>
    ${b.packages.all ? `<div class="card proprep row"><div class="grow"><b>Shipping</b><div class="small muted">${b.packages.all} package${b.packages.all === 1 ? "" : "s"} in ${year}: ${b.packages.sent} sent, ${b.packages.received} received</div></div><a class="btn sm" href="${hasAddon("shipping") ? `#/shipping?year=${year}` : "#/addons"}">${hasAddon("shipping") ? "See them" : "Add the Shipping add-on"}</a></div>` : ""}
    <p class="small muted">A starting point for you or your accountant, not tax advice: check each line. Mileage uses the rate in Settings; look up the IRS standard mileage rate for the year.</p>`;
  if (params.invoice_from) invoiceFrom(Number(params.invoice_from));
}

function invTable(rows: Business["invoices"], unpaid: boolean) {
  return `<div class="tablewrap"><table class="small"><tr class="muted"><td>Number</td><td>Client</td><td>Issued</td><td>Due</td><td class="num">Amount</td><td></td></tr>
    ${rows.map(i => `<tr><td>${i.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${i.item_id}">${esc(i.number)}</a>` : esc(i.number)}</td><td>${esc(i.client ?? "")}</td><td>${d(i.issued)}</td>
      <td>${d(i.due)}${unpaid && i.overdue ? ` <span class="chip due over">overdue</span>` : ""}</td><td class="num">${money(i.amount)}</td>
      <td>${i.paid_on ? `<span class="muted">paid ${d(i.paid_on)}</span>` : `<button class="sm" data-act="bizPaid" data-id="${i.id}">Paid</button>`} <a href="javascript:void 0" data-act="bizInvDel" data-id="${i.id}" aria-label="Delete">✕</a></td></tr>`).join("")}</table></div>`;
}

// What a button does once the NAS has answered, it does only when the page is still the open one (sameAddress, noted as the
// button is pressed): the answer may come after another page was opened. The year drawn again is the one in the address,
// without its invoice_from, which was for the one time.
const reload = () => { const { year } = parseHash().params; viewBusiness(year ? { year } : {}); };
const clientOpts = (sel = "") => `<option value="">No client</option>${(B?.clients ?? []).map(c => `<option value="${c.id}" ${c.name === sel ? "selected" : ""}>${esc(c.name)}</option>`).join("")}`;

function invForm(pre: { number?: string; amount?: number | null; issued?: string | null; due?: string | null; client?: string; item_id?: number } = {}) {
  $("#bizinv").innerHTML = `<div class="grid2" style="margin-top:10px"><div class="field"><label>Number</label><input id="ivNum" value="${esc(pre.number || B?.next_number || "")}"></div><div class="field"><label>Client</label><select id="ivClient">${clientOpts(pre.client)}</select></div>
    <div class="field"><label>Amount</label><input id="ivAmt" inputmode="decimal" value="${pre.amount ?? ""}"></div><div class="field"><label>Issued</label><input id="ivIssued" type="date" value="${pre.issued || localDay()}"></div>
    <div class="field"><label>Due</label><input id="ivDue" type="date" value="${pre.due || ""}"></div></div>${pre.item_id ? `<input type="hidden" id="ivItem" value="${pre.item_id}"><p class="small muted">Linked to the document it came from.</p>` : ""}
    <div class="row"><button class="primary sm" data-act="bizInvSave">Save</button><button class="sm" data-act="bizCancel" data-t="bizinv">Cancel</button></div>`;
}

export const change = { bizYear: (el: HTMLInputElement) => go("business", { year: el.value }) };

export const actions = {
  bizCancel: el => { $("#" + (el.dataset.t ?? "")).innerHTML = ""; },
  bizInvNew: () => invForm(),
  bizInvSave: () => guard(async () => {
    const here = sameAddress();
    await api("/api/business/invoices", { method: "POST", body: { number: v("ivNum"), client_id: v("ivClient") || null, amount: v("ivAmt"), issued: v("ivIssued"), due: v("ivDue") || null, item_id: v("ivItem") || null } });
    toast("Invoice added"); if (here()) reload();
  }),
  bizPaid: el => guard(async () => { const on = prompt("Paid on (YYYY-MM-DD):", localDay()); if (!on) return; const here = sameAddress(); await api(`/api/business/invoices/${el.dataset.id}`, { method: "PUT", body: { paid_on: on } }); if (here()) reload(); }),
  bizInvDel: el => guard(async () => { if (!confirm("Delete this invoice? The document stays where it is.")) return; const here = sameAddress(); await api(`/api/business/invoices/${el.dataset.id}`, { method: "DELETE" }); if (here()) reload(); }),
  bizTripNew: () => { $("#biztrip").innerHTML = `<div class="grid2" style="margin-top:8px"><div class="field"><label>Date</label><input id="tpDay" type="date" value="${localDay()}"></div><div class="field"><label>Miles</label><input id="tpMiles" inputmode="decimal"></div>
      <div class="field"><label>Why</label><input id="tpWhy" placeholder="Client meeting"></div><div class="field"><label>From → to</label><input id="tpRoute"></div></div><button class="primary sm" data-act="bizTripSave">Add trip</button>`; },
  bizTripSave: () => guard(async () => { const here = sameAddress(); await api("/api/business/mileage", { method: "POST", body: { day: v("tpDay"), miles: v("tpMiles"), purpose: v("tpWhy"), route: v("tpRoute") } }); if (here()) reload(); }),
  bizTripDel: el => guard(async () => { const here = sameAddress(); await api(`/api/business/mileage/${el.dataset.id}`, { method: "DELETE" }); if (here()) reload(); }),
  bizClientNew: () => { $("#bizclient").innerHTML = `<div class="grid2" style="margin-top:8px"><div class="field"><label>Name</label><input id="clName"></div><div class="field"><label>Email</label><input id="clEmail" type="email"></div></div><button class="primary sm" data-act="bizClientSave">Add client</button>`; },
  bizClientSave: () => guard(async () => { const here = sameAddress(); await api("/api/business/clients", { method: "POST", body: { name: v("clName"), email: v("clEmail") } }); if (here()) reload(); }),
  bizSet: () => { const s = B?.settings; $("#bizform").innerHTML = `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2"><div class="field"><label>Business name</label><input id="bsName" value="${esc(s?.name ?? "")}"></div>
      <div class="field"><label>Rate per mile</label><input id="bsRate" inputmode="decimal" value="${s?.rate ?? 0.7}"></div>
      <div class="field"><label>Folders with the business's receipts (one per line)</label><textarea id="bsFolders" rows="3">${esc((s?.folders ?? []).join("\n"))}</textarea></div>
      <div class="field"><label>Or documents tagged</label><input id="bsTag" value="${esc(s?.tag ?? "business")}"></div></div>
      <div class="row"><button class="primary sm" data-act="bizSetSave">Save</button><button class="sm" data-act="bizCancel" data-t="bizform">Cancel</button></div></div>`; },
  bizSetSave: () => guard(async () => {
    const here = sameAddress();
    // a folder goes as it's written, a space at its end too (the NAS knows which folders there are): only empty lines are left out
    await api("/api/business/settings", { method: "PUT", body: { name: v("bsName"), rate: v("bsRate"), tag: v("bsTag"), folders: ($("#bsFolders") as HTMLTextAreaElement).value.split("\n").map(x => x.trim() ? x : "").filter(Boolean) } });
    toast("Saved"); if (here()) reload();
  }),
} satisfies Actions;

/** A new invoice filled in from a document you sent */
const invoiceFrom = (id: number) => guard(async () => { const here = sameAddress(), pre = await api<Parameters<typeof invForm>[0]>(`/api/business/invoices/from/${id}`); if (here()) invForm(pre); });

export async function businessHome(): Promise<string> {
  const b = await api<Business>("/api/business").catch(() => null);
  if (!b || (!b.invoices.length && !b.unpaid.length)) return "";
  return homeCard(esc(b.settings.name || "Business"), "#/business", `<div class="hbig">${money(b.owed)}<span>owed to you${b.overdue ? `, ${money(b.overdue)} overdue` : ""}</span></div><div class="small muted">${money(b.income)} paid in ${b.year}</div>`);
}

/** "Make an invoice" on a document you sent */
export const drawerButton = (it: { id: number; doc_type?: string | null; amount?: number | null }) =>
  it.amount && /invoice/i.test(it.doc_type ?? "") ? `<button data-act="goto" data-to="#/business?invoice_from=${it.id}">${icon("briefcase")} Add as an invoice I sent</button>` : "";
