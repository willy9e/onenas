// Bank: transactions read from bank exports on the NAS, tagged to properties and paired with receipts
import type { Actions, Params } from "@core/types";
import type { BankList, BankReport, BankTxn, BankUpdate, Property, ReceiptCandidate } from "./api-types";
import { $, $maybe, api, esc, fmtDate, guard, icon, qs, tgt, toast } from "@core/dom";
import { money } from "@core/items";
import { go, parseHash } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";

const SHOW: [string, string][] = [["all", "All"], ["untagged", "Needs a property or line"], ["receipt", "No receipt"]];

interface BankView { show: string; property_id: number; account: string; q: string; year: number; rows: BankTxn[]; total: number }
let bv: BankView | null = null;
let props: Property[] = [];
let list: BankList | null = null;

const filtersOf = (p: Params): BankView => ({ show: p.show || "all", property_id: Number(p.property_id || 0), account: p.account || "",
  q: p.q || "", year: Number(p.year || 0), rows: [], total: 0 });

export async function viewBank(params: Params) {
  const here = onPage("bank"), v = bv = filtersOf(params);
  const [d, ps] = await Promise.all([api<BankList>(`/api/bank?${qs({ show: v.show, property_id: v.property_id || null, account: v.account || null, q: v.q || null, year: v.year || null })}`),
    api<Property[]>("/api/properties")]);
  if (!here()) return;
  list = d; props = ps; v.rows = d.rows; v.total = d.total;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Bank</h2>
      <span class="muted small">${d.counts.all.toLocaleString()} transaction${d.counts.all === 1 ? "" : "s"} from ${d.files} export${d.files === 1 ? "" : "s"}</span>
      <span class="right row"><button class="sm" data-act="bkReread" title="Read every bank export on the NAS again">Read exports again</button></span></div>
    <p class="muted small">Put your bank's exports anywhere on the NAS (OFX, QFX, QBO, or the bank's CSV download) and their transactions show up here.
      OneNAS tags what it can: a payee you tagged before, an account that's all one property's, or a property's street address in the payee or memo, and pairs payments with a receipt of the same amount a few days before.
      Tagging a payee once tags its other payments too.</p>
    ${d.counts.all ? `<div class="rvtabs" role="tablist">${SHOW.map(([k, l]) => `<a href="#/bank?${qs({ ...filterParams(v), show: k === "all" ? null : k })}" class="${v.show === k ? "on" : ""}">${l}
        <span class="badge">${(d.counts[k as keyof BankList["counts"]] ?? 0).toLocaleString()}</span></a>`).join("")}</div>
      <div class="toolbar wrap">
        <select data-act="bkFilter" data-k="property_id" aria-label="Property"><option value="">All properties</option>${props.map(p => `<option value="${p.id}" ${p.id === v.property_id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}<option value="-1" ${v.property_id === -1 ? "selected" : ""}>Not a property's</option></select>
        <select data-act="bkFilter" data-k="account" aria-label="Account"><option value="">All accounts</option>${d.accounts.map(a => `<option value="${esc(a.account)}" ${a.account === v.account ? "selected" : ""}>${esc(a.account)}</option>`).join("")}</select>
        <select data-act="bkFilter" data-k="year" aria-label="Year"><option value="">Any year</option>${years().map(y => `<option ${y === v.year ? "selected" : ""}>${y}</option>`).join("")}</select>
        <input type="search" data-act="bkFilter" data-k="q" placeholder="Payee or memo" value="${esc(v.q)}" style="max-width:220px"></div>
      ${accountsHTML(d)}
      <div class="card tablewrap"><table class="banktab"><tr><th>Date</th><th>Payee</th><th class="num">Amount</th><th>Property</th><th>Schedule E line</th><th>Receipt</th></tr>
        <tbody id="bkrows">${v.rows.map(rowHTML).join("")}</tbody></table></div>
      ${v.total > v.rows.length ? `<div class="toolbar"><button class="sm" data-act="bkMore">Show more (${(v.total - v.rows.length).toLocaleString()})</button></div>` : ""}
      ${v.rows.length ? "" : `<div class="empty small">Nothing here${v.show === "receipt" ? ": every payment for a property has its receipt" : ""}.</div>`}`
    : `<div class="empty">No bank transactions yet. In your bank's website, look for “Download” or “Export” on an account's activity, choose Quicken (QFX), OFX or CSV, and save the file onto the NAS.</div>`}`;
}

const years = () => { const out: number[] = []; const last = list?.accounts.reduce((m, a) => Math.max(m, Number(a.last.slice(0, 4))), 0) || new Date().getFullYear();
  const first = list?.accounts.reduce((m, a) => Math.min(m, Number(a.first.slice(0, 4))), last) || last;
  for (let y = last; y >= first; y--) out.push(y); return out; };

const filterParams = (v: BankView) => ({ show: v.show === "all" ? null : v.show, property_id: v.property_id || null, account: v.account || null, q: v.q || null, year: v.year || null });

function accountsHTML(d: BankList) {
  if (!d.accounts.length) return "";
  return `<details class="card bkaccts"><summary class="small"><b>Accounts</b> <span class="muted">${d.accounts.length} · set one that's all one property's</span></summary>
    <div class="list" style="margin-top:8px">${d.accounts.map(a => `<div class="it"><div class="grow"><div class="name">${esc(a.account)}</div>
      <div class="path">${a.n.toLocaleString()} transactions · ${fmtDate(a.first + "T00:00:00")} to ${fmtDate(a.last + "T00:00:00")}</div></div>
      <label class="small muted">All for <select data-act="bkAcct" data-account="${esc(a.account)}"><option value="">(mixed)</option>${props.map(p => `<option value="${p.id}" ${p.id === a.property_id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label></div>`).join("")}</div></details>`;
}

const lineOptions = (cur: string | null, amount: number) => {
  const lines = (list?.lines ?? []).filter(L => L.kind === "skip" || (amount >= 0 ? L.kind === "income" : L.kind === "expense") || L.line === cur);
  return `<option value="">(choose)</option>${lines.map(L => `<option value="${L.line}" ${L.line === cur ? "selected" : ""}>${L.kind === "skip" ? "" : `${L.line} · `}${esc(L.label)}</option>`).join("")}`;
};

function receiptHTML(t: BankTxn) {
  if (t.receipt_id) return `<a href="javascript:void 0" data-act="open" data-id="${t.receipt_id}">${icon("file")}${esc(t.receipt || "Receipt")}</a>${t.receipt_by === "auto" ? ' <span class="chip lock" title="Paired by OneNAS">auto</span>' : ""}
    <a href="javascript:void 0" class="small" data-act="bkUnpair" data-id="${t.id}" title="Not this receipt">✕</a>`;
  if (t.amount >= 0 || t.line === "personal" || t.line === "transfer") return `<span class="muted small">–</span>`;
  if (t.no_receipt) return `<span class="muted small">Not needed</span> <a href="javascript:void 0" class="small" data-act="bkNone" data-id="${t.id}" data-v="0">undo</a>`;
  return `${t.needs_receipt ? '<span class="chip due over">missing</span> ' : ""}<button class="sm" data-act="bkFind" data-id="${t.id}">Find</button>
    <a href="javascript:void 0" class="small muted" data-act="bkNone" data-id="${t.id}" data-v="1">none needed</a><div class="bkfind" id="bkf-${t.id}"></div>`;
}

function rowHTML(t: BankTxn) {
  return `<tr data-tid="${t.id}" class="${t.needs_receipt ? "bkneed" : ""}"><td class="nowrap small">${fmtDate(t.posted + "T00:00:00")}</td>
    <td><b>${esc(t.payee || "(no payee)")}</b>${t.memo ? `<div class="muted small">${esc(t.memo)}</div>` : ""}<div class="muted small">${esc(t.account)}</div></td>
    <td class="num nowrap ${t.amount < 0 ? "" : "pos"}">${money(t.amount)}</td>
    <td><select data-act="bkSet" data-id="${t.id}" data-k="property_id" aria-label="Property"><option value="">(none)</option>${props.map(p => `<option value="${p.id}" ${p.id === t.property_id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></td>
    <td><select data-act="bkSet" data-id="${t.id}" data-k="line" aria-label="Schedule E line">${lineOptions(t.line, t.amount)}</select>${t.tagged_by === "auto" && (t.property_id || t.line) ? ' <span class="chip lock" title="Tagged by OneNAS">auto</span>' : ""}</td>
    <td class="bkrec">${receiptHTML(t)}</td></tr>`;
}

function redraw(t: BankTxn) {
  const tr = $maybe(`tr[data-tid="${t.id}"]`); if (!tr) return;
  tr.outerHTML = rowHTML(t);
  if (bv) bv.rows = bv.rows.map(r => r.id === t.id ? t : r);
}

async function setTxn(id: number, body: Record<string, unknown>) {
  const r = await api<BankUpdate>(`/api/bank/${id}`, { method: "POST", body });
  redraw(r.txn);
  return r;
}

// Selects and the search box report on "change"
document.addEventListener("change", e => {
  const el = tgt(e), act = el.dataset.act;
  if (act === "bkFilter" && bv) {
    const k = el.dataset.k as "property_id" | "account" | "q" | "year";
    go("bank", { ...filterParams(bv), [k]: el.value.trim() || null });
  }
  if (act === "bkSet") guard(async () => {
    const k = el.dataset.k ?? "", id = Number(el.dataset.id), here = sameAddress();
    const body = k === "property_id" ? { property_id: el.value ? Number(el.value) : null } : { line: el.value || null };
    const r = await setTxn(id, body);
    if (r.also) { toast(`Also tagged ${r.also} other payment${r.also === 1 ? "" : "s"} to ${r.txn.payee || "this payee"}`, 3500); setTimeout(() => { if (here()) viewBank(parseHash().params); }, 1200); }
  });
  if (act === "bkAcct") guard(async () => {
    const here = sameAddress(), r = await api<{ also: number }>("/api/bank/accounts", { method: "PUT", body: { account: el.dataset.account, property_id: el.value ? Number(el.value) : null } });
    toast(el.value ? `Tagged ${r.also} transaction${r.also === 1 ? "" : "s"} from this account` : "The account is mixed again; tagged transactions stay as they are", 3500);
    if (here()) viewBank(parseHash().params);
  });
});

// What this page's buttons and links do (see events.ts)
export const actions = {
  bkReread: () => guard(async () => { const r = await api<{ queued: number }>("/api/bank/reread", { method: "POST" });
    toast(`Reading ${r.queued} export${r.queued === 1 ? "" : "s"} again. New transactions show up in a minute; your tags stay.`, 4500); }),
  bkMore: () => guard(async () => {
    const v = bv; if (!v) return;
    const rows = $("#bkrows"), d = await api<BankList>(`/api/bank?${qs({ ...filterParams(v), limit: 200, offset: v.rows.length })}`);
    if (!rows.isConnected) return;              // another page by now, or the list drawn anew
    v.rows = v.rows.concat(d.rows);
    rows.insertAdjacentHTML("beforeend", d.rows.map(rowHTML).join(""));
    if (v.rows.length >= v.total) $maybe('[data-act="bkMore"]')?.remove();
  }),
  bkFind: el => guard(async () => {
    const id = Number(el.dataset.id), box = $(`#bkf-${id}`);
    const c = await api<ReceiptCandidate[]>(`/api/bank/${id}/receipts`);
    box.innerHTML = c.length ? `<div class="list">${c.map(x => `<a class="it" href="javascript:void 0" data-act="bkPick" data-id="${id}" data-r="${x.id}"><div class="grow">
        <div class="name small">${esc(x.title || x.name)}</div><div class="path">${[x.correspondent, fmtDate(x.doc_date + "T00:00:00"), money(x.amount)].filter(Boolean).map(esc).join(" · ")}</div></div></a>`).join("")}</div>`
      : `<div class="small muted">No document with this amount from around then. Scan or save the receipt, and OneNAS pairs it once it's read.</div>`;
  }),
  bkPick: el => guard(async () => { await setTxn(Number(el.dataset.id), { receipt_id: Number(el.dataset.r) }); toast("Paired"); }),
  bkUnpair: el => guard(() => setTxn(Number(el.dataset.id), { receipt_id: null })),
  bkNone: el => guard(() => setTxn(Number(el.dataset.id), { no_receipt: el.dataset.v === "1" })),
} satisfies Actions;

/** A property's year from the bank, for its page (nothing when no transaction is tagged to it) */
export async function bankCardHTML(pid: number, year: number) {
  const r = await api<BankReport>(`/api/bank/report?property_id=${pid}&year=${year}`).catch(() => null);
  if (!r || !r.txns) return "";
  const row = (label: string, v: number, cls = "") => `<div class="repsum ${cls}"><span>${label}</span><b>${money(v)}</b></div>`;
  return `<div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">From the bank, ${year}</h3>
      <a class="btn sm" href="/api/bank/report?property_id=${pid}&year=${year}&format=csv" download>${icon("download")} Spreadsheet (CSV)</a></div>
    <p class="small muted">${r.txns} transaction${r.txns === 1 ? "" : "s"} tagged to this property. Compare with the documents above: what the bank shows is what actually moved.</p>
    ${r.lines.map(L => `<div class="repsum"><span>${esc(L.line)} · ${esc(L.label)} <span class="muted small">(${L.txns.length})</span></span><b>${money(L.total)}</b></div>`).join("")}
    ${row("Income", r.income)}${row("Expenses", r.expenses)}${row("Net", r.net, "net")}
    ${r.missing_receipts.length || r.untagged.length ? `<div class="small" style="margin-top:8px">${[
      r.missing_receipts.length && `<a href="#/bank?show=receipt&property_id=${pid}&year=${year}">${r.missing_receipts.length} payment${r.missing_receipts.length === 1 ? "" : "s"} without a receipt</a>`,
      r.untagged.length && `<a href="#/bank?property_id=${pid}&year=${year}">${r.untagged.length} without a Schedule E line</a>`].filter(Boolean).join(" · ")}</div>` : ""}</div>`;
}

