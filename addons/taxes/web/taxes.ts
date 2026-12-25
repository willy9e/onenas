import type { Item, Params } from "@core/types";
import { api, esc, icon } from "@core/dom";
import { hasAddon } from "@core/addons";
import { money } from "@core/items";
import { onPage, view } from "@core/state";

export async function viewTaxes(params: Params) {
  const y = Number(params.year) || new Date().getFullYear() - (new Date().getMonth() < 9 ? 1 : 0);
  const here = onPage("taxes"), d = await api<TaxYear>(`/api/taxes/${y}`);
  if (!here()) return;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Taxes</h2><select data-act="taxYear" aria-label="Tax year">${Array.from({ length: 8 }, (_, i) => new Date().getFullYear() - i).map(v => `<option ${v === y ? "selected" : ""}>${v}</option>`).join("")}</select>
      <span class="right"><a class="btn primary sm" href="/api/taxes/${y}/zip" download>${icon("download")} Download tax pack</a></span></div>
    <p class="muted small">Your ${y} tax documents in one place: forms (which usually arrive early the next year), property tax, donations and more${hasAddon("rentals") ? ", plus each rental's income and expenses" : ""}. The download is a zip for your accountant with a README. It's a starting point, not tax advice: check it before using it.</p>
    ${d.missing.length ? `<div class="card note" style="margin-bottom:14px"><b>Not found yet for ${y}</b> <span class="muted small">(they came for ${y - 1})</span>
      <ul class="small" style="margin:8px 0 0 18px;padding:0">${d.missing.map(m => `<li>${esc(m.label.split(" (")[0])}${m.from ? ` from <b>${esc(m.from)}</b>` : ""} <a href="javascript:void 0" data-act="open" data-id="${m.last_year}">last year's</a></li>`).join("")}</ul></div>` : ""}
    ${d.rentals.length ? `<h3>Rental properties</h3><div class="list">${d.rentals.map(p => `<a class="it" href="#/properties/${p.id}"><div class="tn"><span class="tnicon">${icon("house")}</span></div><div class="grow"><div class="name">${esc(p.name)}</div>
      <div class="path">Income ${money(p.income)} · expenses ${money(p.expenses)} · net ${money(p.net)}</div></div></a>`).join("")}</div>` : ""}
    ${d.groups.length ? d.groups.map(g => `<h3>${esc(g.label)} <span class="muted small">${g.docs.length}</span></h3><div class="list">${g.docs.map(x => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${esc(x.title || x.name)}</div>
      <div class="path">${[x.correspondent, x.doc_date, x.amount != null ? money(x.amount) : ""].filter(Boolean).map(esc).join(" · ")}</div></div></div>`).join("")}</div>`).join("")
      : `<div class="empty">No ${y} tax documents found yet. W-2s, 1099s and 1098s show up here once OneNAS has read them.</div>`}`;
}

interface TaxYear {
  year: number; count: number;
  groups: { kind: string; label: string; docs: Item[] }[];
  missing: { kind: string; label: string; from: string; last_year: number; title: string }[];
  rentals: { id: number; name: string; income: number; expenses: number; net: number }[];
}
