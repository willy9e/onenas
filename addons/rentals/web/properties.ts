import type { Actions, Params } from "@core/types";
import type { Property, PropertyDetail, PropertyReport, ReportLine } from "./api-types";
import type { Unit, UnitsState } from "./types";
import { bankCardHTML } from "./bank";
import { canManage } from "@core/browse";
import { dlRow } from "@core/deadlines";
import { $, $maybe, api, esc, fmtDate, guard, icon, toast } from "@core/dom";
import { homeCard } from "@core/home";
import { money, thumbHTML } from "@core/items";
import { go, meRole } from "@core/router";
import { ensureFolderList } from "@core/search";
import { onPage, S, sameAddress, view } from "@core/state";

/** A property is the owner's to add and change; an editor keeps its units and leases */
const owner = () => meRole() === "owner";

/** This page's own state */
const R: { prop?: Property; propId?: number; units?: UnitsState; unitYear?: number; unitSug: Unit[] } = { unitSug: [] };

export async function viewProperties(params: Params, rest?: string) {
  if (rest) return viewProperty(Number(rest), params);
  const here = onPage("properties"), list = await api<Property[]>("/api/properties");
  if (!here()) return;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Properties</h2>${owner() ? `<button class="sm primary right" data-act="propNew">Add a property</button>` : ""}</div>
    <p class="muted small">A rental, your home or a vacation place: its leases, rent, repairs, insurance and taxes in one page, totals by year, and a zip of a year's documents for your accountant. Files stay where they are.</p>
    <div id="propform"></div>
    ${list.length ? `<div class="propgrid">${list.map(p => `<a class="card propcard" href="#/properties/${p.id}"><div class="row">${icon("house")}<b class="grow">${esc(p.name)}</b></div>
        ${p.address ? `<div class="muted small">${esc(p.address)}</div>` : ""}
        <div class="propstats"><span><b>${(p.n ?? 0).toLocaleString()}</b> documents</span><span><b>${money(p.year_total)}</b> in ${p.year}</span>${p.next_date ? `<span>next date <b>${fmtDate(p.next_date + "T00:00:00")}</b></span>` : ""}</div></a>`).join("")}</div>`
      : `<div class="empty">No properties yet.${owner() ? " Add one and point it at the folder its documents are in, or a word they all mention, like the street address." : ""}</div>`}`;
  if (params.add && owner()) actions.propNew();
}

export function propFormHTML(p: Partial<Property> = {}) {
  return `<form class="card propedit" data-id="${p.id || ""}"><h3 style="margin-top:0">${p.id ? "Edit property" : "Add a property"}</h3>
    <div class="grid2"><div class="field"><label>Name</label><input name="name" required maxlength="80" value="${esc(p.name || "")}" placeholder="Gastonia duplex"></div>
      <div class="field"><label>Address</label><input name="address" maxlength="200" value="${esc(p.address || "")}" placeholder="412 Oak St, Gastonia, NC"></div></div>
    <div class="field"><label>Folders its documents are in (comma separated)</label><input name="folders" list="folderlist" value="${esc((p.folders || []).join(", "))}" placeholder="Properties/Gastonia"></div>
    <div class="field"><label>Words its documents mention, from anywhere on the NAS (comma separated)</label><input name="keywords" value="${esc((p.keywords || []).join(", "))}" placeholder="412 Oak St, Unit B">
      <div class="small muted" style="margin-top:4px">Leave it empty and the street part of the address is used.</div></div>
    <div class="row"><button class="primary" type="submit">${p.id ? "Save" : "Add property"}</button><button type="button" data-act="propCancel">Cancel</button>
      ${p.id ? `<button type="button" class="ghost right" data-act="propDel" data-id="${p.id}">Delete property</button>` : ""}</div></form>`;
}

document.addEventListener("submit", e => {
  const f = (e.target as Element).closest<HTMLFormElement>(".propedit"); if (!f) return;
  e.preventDefault();
  const body = Object.fromEntries(new FormData(f)), id = f.dataset.id;
  guard(async () => {
    const here = sameAddress(), p = await api<Property>(id ? `/api/properties/${id}` : "/api/properties", { method: id ? "PUT" : "POST", body });
    toast(id ? "Saved" : "Property added"); if (here()) go("properties", {}, String(p.id));
  });
});

export async function viewProperty(id: number, params: Params) {
  const here = onPage("properties"), year = params.year ? Number(params.year) : null;
  const d = await api<PropertyDetail>(`/api/properties/${id}${year ? `?year=${year}` : ""}`), p = d.property;
  d.buckets.forEach(b => b.items.forEach(r => S.byId.set(r.id, r)));
  const yrs = d.years, cur = d.year || (yrs[0] && yrs[0].year);
  const keys = [...new Set(yrs.flatMap(y => Object.keys(y.by)))];
  const rep = cur ? await api<PropertyReport>(`/api/properties/${id}/report?year=${cur}`).catch(() => null) : null;
  const bankCard = await bankCardHTML(id, cur || new Date().getFullYear());
  if (!here()) return;
  R.propId = id; R.unitYear = cur || new Date().getFullYear();
  setTimeout(() => unitsLoad(), 0);
  view().innerHTML = `<div class="toolbar"><a href="#/properties" class="small">‹ Properties</a></div>
    <div class="toolbar"><h2 style="margin:0">${esc(p.name)}</h2>${p.address ? `<span class="muted">${esc(p.address)}</span>` : ""}
      <span class="right row">${owner() ? `<button class="sm" data-act="propEdit">Edit</button>` : ""}
      ${cur ? `<a class="btn sm primary" href="/api/properties/${id}/export?year=${cur}" download>Export ${cur} for taxes</a>` : ""}</span></div>
    <div id="propform"></div>
    <p class="muted small">${d.total.toLocaleString()} documents, from ${[...(p.folders || []).map(f => `<code>${esc(f)}</code>`), ...(p.keywords || []).map(k => `"${esc(k)}"`)].join(", ")}. The export is a zip with a folder for each kind and a summary.csv of dates and amounts.</p>
    ${yrs.length ? `<div class="card proptot"><h3 style="margin-top:0">Amounts found on documents, by year</h3><div class="tablewrap"><table class="small"><tr><th>Year</th>${keys.map(k => `<th class="num">${esc(d.labels[k])}</th>`).join("")}<th class="num">All</th><th></th></tr>
      ${yrs.map(y => `<tr class="${y.year === d.year ? "on" : ""}"><td><a href="#/properties/${id}?year=${y.year}">${y.year}</a></td>${keys.map(k => `<td class="num">${y.by[k] ? money(y.by[k]) : ""}</td>`).join("")}<td class="num"><b>${money(y.total)}</b></td><td class="muted">${y.n} doc${y.n === 1 ? "" : "s"}</td></tr>`).join("")}</table></div>
      <div class="small muted" style="margin-top:6px">These add up every amount the AI read off a document, income and spending alike, so check them before you rely on them.</div></div>` : ""}
    <div id="unitbox"></div><div id="unitfound"></div>
    ${rep ? repHTML(rep, id) : ""}
    ${bankCard}
    ${d.upcoming.length ? `<h3>Coming up</h3><div class="list">${d.upcoming.map(dlRow).join("")}</div>` : ""}
    <div class="toolbar" style="margin-top:18px"><h3 style="margin:0">${d.year ? `Documents from ${d.year}` : "All documents"}</h3>
      <select data-act="propYear" data-id="${id}" aria-label="Year"><option value="">All years</option>${yrs.map(y => `<option value="${y.year}" ${y.year === d.year ? "selected" : ""}>${y.year}</option>`).join("")}</select></div>
    ${d.buckets.length ? d.buckets.map(b => `<details class="card propb" ${d.buckets.length <= 3 ? "open" : ""}><summary><b>${esc(b.label)}</b><span class="muted small">${b.n.toLocaleString()} · ${money(b.total)}</span></summary>
        <div class="list">${b.items.map(r => `<div class="it" data-act="open" data-id="${r.id}"><div class="tn">${thumbHTML(r)}</div><div class="grow"><div class="name">${esc(r.title || r.name)}</div>
          <div class="path">${[r.doc_date && fmtDate(r.doc_date + "T00:00:00"), r.correspondent, r.doc_type, r.amount != null && money(r.amount)].filter(Boolean).map(esc).join(" · ")}</div></div></div>`).join("")}
        ${b.n > b.items.length ? `<div class="muted small">…and ${b.n - b.items.length} more</div>` : ""}</div></details>`).join("")
      : `<div class="empty">No documents found yet.${owner() ? " Check the folders and words in Edit." : ""}</div>`}`;
  R.prop = p;
}

export async function unitsLoad() {
  const box = $("#unitbox"); if (!box) return;
  const d = await api<UnitsState>(`/api/properties/${R.propId}/units?year=${R.unitYear}`);
  if (!box.isConnected) return;               // another page by now: R.units stays those of the page on the screen
  R.units = d;
  const M = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], roll = d.rent_roll;
  const row = (label: string, arr: number[]) => `<tr><td>${esc(label)}</td>${arr.map(v => `<td class="num ${v ? "" : "muted"}">${v ? money(v).replace(".00", "") : "–"}</td>`).join("")}<td class="num"><b>${money(arr.reduce((a: number, b) => a + b, 0)).replace(".00", "")}</b></td></tr>`;
  box.innerHTML = `<div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Units and leases</h3>
      ${canManage() ? `<button class="sm" data-act="unitFind">Find leases</button><button class="sm primary" data-act="unitNew">${icon("plus")} Add unit</button>` : ""}</div>
    ${d.units.length ? `<div class="list" style="margin-top:10px">${d.units.map(u => `<div class="it" ${canManage() ? `data-act="unitEdit" data-id="${u.id}"` : ""}><div class="grow"><div class="name">${esc(u.name)}${u.tenant ? ` <span class="muted">· ${esc(u.tenant)}</span>` : ""}</div>
      <div class="path">${[u.rent != null ? money(u.rent) + "/month" : "", u.lease_start && u.lease_end ? `${fmtDate(u.lease_start + "T00:00:00")} to ${fmtDate(u.lease_end + "T00:00:00")}` : u.lease_end ? `until ${fmtDate(u.lease_end + "T00:00:00")}` : "no lease dates", u.deposit != null ? `deposit ${money(u.deposit)}` : ""].filter(Boolean).join(" · ")}</div>
      ${u.ending ? `<div class="chips" style="margin-top:4px"><span class="chip due ${(u.days_left ?? 0) <= 30 ? "over" : ""}">lease ends in ${u.days_left} days</span></div>` : u.days_left != null && u.days_left < 0 ? `<div class="chips" style="margin-top:4px"><span class="chip">lease ended; month to month?</span></div>` : ""}</div>
      ${u.lease_item_id ? `<a class="small" href="javascript:void 0" data-act="open" data-id="${u.lease_item_id}">Lease</a>` : ""}</div>`).join("")}</div>
      <div class="small muted" style="margin:6px 0">Rent due each month: <b>${money(d.monthly_rent)}</b>. Leases ending within 60 days show in Coming up and send an alert.</div>` :
      `<p class="small muted">Add each unit with its tenant, rent and lease dates, or let OneNAS find the leases in this property's folders.</p>`}
    <div id="unitform"></div>
    ${roll.total ? `<h4 style="margin:14px 0 6px">Rent received in ${roll.year}</h4><div class="tablewrap"><table class="small rentroll"><tr class="muted"><td></td>${M.map(m => `<td class="num">${m}</td>`).join("")}<td class="num">Year</td></tr>
      ${d.units.map(u => row(u.name, roll.units[u.id] || Array(12).fill(0))).join("")}${roll.other.some(v => v) ? row(d.units.length ? "Not matched to a unit" : "Rent", roll.other) : ""}</table></div>
      <div class="small muted">From documents sorted as rent received. A document counts for a unit when its title or name has the unit's name or the tenant's.</div>` : ""}</div>`;
}

export function unitForm(unit?: Partial<Unit> | null, fromLease = false) {
  const f = $maybe("#unitform"); if (!f) return; const u = unit || {};
  const v = (k: keyof Unit) => esc(u[k] ?? "");
  f.innerHTML = `<div class="card" style="padding:14px;margin-top:10px"><div class="grid2"><div class="field"><label>Unit</label><input id="unName" value="${v("name")}" placeholder="Unit A, Upstairs, 412 Oak St"></div>
      <div class="field"><label>Tenant(s)</label><input id="unTenant" value="${v("tenant")}"></div></div>
    <div class="grid2"><div class="field"><label>Rent per month</label><input id="unRent" inputmode="decimal" value="${v("rent")}"></div><div class="field"><label>Deposit</label><input id="unDep" inputmode="decimal" value="${v("deposit")}"></div></div>
    <div class="grid2"><div class="field"><label>Lease starts</label><input id="unStart" type="date" value="${v("lease_start")}"></div><div class="field"><label>Lease ends</label><input id="unEnd" type="date" value="${v("lease_end")}"></div></div>
    <div class="field"><label>Notes</label><input id="unNotes" value="${v("notes")}"></div>${fromLease ? `<div class="small muted">From ${esc(u.document || "the lease")}: check each field against it.</div>` : ""}
    <div class="row" style="margin-top:10px">${u.id ? `<button class="sm" data-act="unitDelete" data-id="${u.id}">Delete</button>` : ""}<span class="right row"><button class="sm" data-act="unitCancel">Cancel</button>
      <button class="primary sm" data-act="unitSave" data-id="${u.id || ""}" data-lease="${u.lease_item_id || ""}">Save</button></span></div></div>`;
  $("#unName").focus();
}

// Income and expenses by Schedule E line, for an accountant
export function repHTML(r: PropertyReport, id: number) {
  const inc = r.lines.filter(L => L.kind === "income"), exp = r.lines.filter(L => L.kind === "expense");
  const row = (L: ReportLine) => `<details class="repl"><summary><span class="muted num">${L.line}</span><span class="grow">${esc(L.label)}</span><span class="num">${money(L.total)}</span><span class="muted small">${L.items.length} doc${L.items.length === 1 ? "" : "s"}</span></summary>
    <div class="list">${L.items.map(x => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${esc(x.title || x.name)}</div><div class="path">${[x.doc_date, x.correspondent, money(x.amount)].filter(Boolean).map(esc).join(" · ")}</div></div></div>`).join("")}</div></details>`;
  return `<div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Income and expenses for ${r.year}</h3>
      <a class="btn sm" href="/api/properties/${id}/report?year=${r.year}&format=csv" download>${icon("download")} Spreadsheet (CSV)</a></div>
    <p class="small muted">Sorted by the lines of Schedule E from the amounts read off each document. A starting point for you or your accountant: open each line to check what went into it.</p>
    ${r.lines.length ? `${inc.map(row).join("")}<div class="repsum"><span>Income</span><b>${money(r.income)}</b></div>
      ${exp.map(row).join("")}<div class="repsum"><span>Expenses</span><b>${money(r.expenses)}</b></div>
      <div class="repsum net"><span>Net</span><b>${money(r.net)}</b></div>` : `<div class="muted small">No amounts found on this year's documents yet.</div>`}
    ${r.unsorted.length || r.no_amount.length ? `<div class="small muted" style="margin-top:8px">${[r.unsorted.length && `${r.unsorted.length} with an amount but no clear line (in the spreadsheet as "Not sorted")`, r.no_amount.length && `${r.no_amount.length} bills or receipts with no amount read`].filter(Boolean).join("; ")}.</div>` : ""}</div>`;
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  unitNew: () => unitForm(null),
  unitEdit: el => unitForm(R.units?.units.find(u => u.id === Number(el.dataset.id))),
  unitCancel: () => { $("#unitform").innerHTML = ""; },
  unitSave: el => guard(async () => {
    const body = { name: $<HTMLInputElement>("#unName").value, tenant: $<HTMLInputElement>("#unTenant").value, rent: $<HTMLInputElement>("#unRent").value, deposit: $<HTMLInputElement>("#unDep").value,
      lease_start: $<HTMLInputElement>("#unStart").value || null, lease_end: $<HTMLInputElement>("#unEnd").value || null, notes: $<HTMLInputElement>("#unNotes").value, ...(el.dataset.lease ? { lease_item_id: Number(el.dataset.lease) } : {}) };
    const here = sameAddress();
    if (el.dataset.id) await api(`/api/units/${el.dataset.id}`, { method: "PUT", body }); else await api(`/api/properties/${R.propId}/units`, { method: "POST", body });
    toast("Saved");
    if (el.dataset.lease) {                    // that one's in now, and with the last of them the card they were listed on goes
      $maybe(`#unitfound [data-lease="${el.dataset.lease}"]`)?.remove(); if (!$maybe("#unitfound .it")) $maybe("#unitfound")?.replaceChildren();
    }
    if (here()) unitsLoad(); }),
  unitDelete: el => guard(async () => { if (!confirm("Delete this unit? The lease and rent documents stay where they are.")) return; const here = sameAddress(); await api(`/api/units/${el.dataset.id}`, { method: "DELETE" }); if (here()) unitsLoad(); }),
  unitFind: el => guard(async () => { const pid = R.propId; el.disabled = true; el.textContent = "Reading leases…";
    try { const r = await api<{ suggestions: Unit[]; used_ai: boolean; leases_found: number }>(`/api/properties/${pid}/units/find`, { method: "POST" });
      // listed only on the page of the property they were found for: a unit made from one goes to the property that's open. And in a
      // place of its own: in the form's, the answer (with the AI it can take minutes) took away what was being typed there
      const box = R.propId === pid ? $maybe("#unitfound") : null; if (!box) return;
      R.unitSug = r.suggestions;
      box.innerHTML = r.suggestions.length ? `<div class="card" style="padding:12px;margin-top:10px"><b class="small">Found ${r.suggestions.length} lease${r.suggestions.length === 1 ? "" : "s"}${r.used_ai ? "" : " (set up the AI to read tenants and rent off them too)"}</b>
        <div class="list">${r.suggestions.map((x, i) => `<div class="it" data-lease="${x.lease_item_id ?? ""}"><div class="grow"><div class="name">${esc(x.name)}${x.tenant ? ` · ${esc(x.tenant)}` : ""}</div><div class="path">${esc(x.document)}${x.lease_end ? ` · ends ${x.lease_end}` : ""}${x.rent ? ` · ${money(x.rent)}` : ""}</div></div>
        <button class="sm" data-act="unitUse" data-i="${i}">Check and add</button></div>`).join("")}</div></div>` : `<div class="small muted" style="margin-top:8px">No new leases found in this property's folders.</div>`;
    } finally { el.disabled = false; el.textContent = "Find leases"; } }),
  unitUse: el => unitForm({ ...R.unitSug[Number(el.dataset.i)], id: undefined }, true),
  propNew: () => { $("#propform").innerHTML = propFormHTML(); ensureFolderList(); $("#propform input").focus(); },
  propEdit: () => { $("#propform").innerHTML = propFormHTML(R.prop); ensureFolderList(); },
  propCancel: () => { $("#propform").innerHTML = ""; },
  propDel: el => guard(async () => {
    if (!confirm("Delete this property? Its documents stay exactly where they are.")) return;
    const here = sameAddress(); await api(`/api/properties/${el.dataset.id}`, { method: "DELETE" }); toast("Deleted");
    // back at the list before the NAS has answered: only its card goes there, and what's being typed stays
    if (here()) go("properties"); else $maybe(`.propgrid [href="#/properties/${el.dataset.id}"]`)?.remove();
  }),
} satisfies Actions;

/** The Home card: up to four properties with this year's documents and amounts */
export async function propertiesHome(): Promise<string> {
  const props = await api<Property[]>("/api/properties").catch((): Property[] => []);
  return props.length ? homeCard("Properties", "#/properties", `<div class="hlist">${props.slice(0, 4).map(p => `<a href="#/properties/${p.id}"><span class="grow">${esc(p.name)}</span><span class="muted small">${(p.n ?? 0).toLocaleString()} docs${p.year_total ? ` · ${money(p.year_total)} in ${p.year}` : ""}</span></a>`).join("")}</div>`) : "";
}
