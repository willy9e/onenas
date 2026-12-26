// Vehicles: a card for each, and a page with its dates, reminders, service log and documents
import type { Actions, Params } from "@core/types";
import type { Found, Vehicle, VehiclePage } from "./types";
import { canManage } from "@core/browse";
import { $, $maybe, api, esc, fmtDate, guard, icon, localDay, toast } from "@core/dom";
import { homeCard } from "@core/home";
import { money } from "@core/items";
import { go, parseHash } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";

const V: { page?: VehiclePage; found: Found[] } = { found: [] };
const d = (s: string | null | undefined) => s ? fmtDate(s + "T00:00:00") : "";
/** How far off a day is, counted from the start of today: from the present hour on, tomorrow was "in 0 days" in the afternoon */
const soon = (s: string | null) => {
  if (!s) return "";
  const n = Math.round((new Date(s + "T00:00:00").getTime() - new Date(localDay() + "T00:00:00").getTime()) / 864e5);
  return n < 0 ? `<span class="chip due over">${n === -1 ? "yesterday" : `${-n} days ago`}</span>` : n <= 30 ? `<span class="chip due">${n === 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`}</span>` : "";
};
const mi = (n: number | null | undefined) => n == null ? "" : `${Math.round(n).toLocaleString()} mi`;

export async function viewVehicles(params: Params, rest?: string) {
  if (rest) return viewVehicle(Number(rest));
  const here = onPage("vehicles"), list = await api<Vehicle[]>("/api/vehicles");
  if (!here()) return;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Vehicles</h2>${canManage() ? `<button class="sm primary right" data-act="vhNew">${icon("plus")} Add a vehicle</button>` : ""}</div>
    <p class="muted small">Registration, insurance and inspection dates (they show in Coming up), the service log, mileage, and reminders like an oil change every 5,000 miles or 6 months.</p>
    <div id="vhform"></div>
    ${list.length ? `<div class="propgrid">${list.map(v => `<a class="card propcard" href="#/vehicles/${v.id}"><div class="row">${icon("car")}<b class="grow">${esc(v.name)}</b>${v.overdue ? `<span class="chip due over">${v.overdue} due</span>` : ""}</div>
        <div class="muted small">${[v.year, v.make, v.model].filter(Boolean).map(String).map(esc).join(" ")}${v.plate ? ` · ${esc(v.plate)}` : ""}</div>
        <div class="propstats">${v.miles_now != null ? `<span><b>${mi(v.miles_now)}</b></span>` : ""}${v.next ? `<span>${esc(v.next.what)} <b>${d(v.next.due_on)}</b></span>` : ""}<span><b>${money(v.spent_this_year)}</b> this year</span></div></a>`).join("")}</div>`
      : `<div class="empty">No vehicles yet. Add one with its plate or VIN, and OneNAS finds its receipts and papers.</div>`}`;
  if (params.add) actions.vhNew();
}

function formHTML(v: Partial<Vehicle> = {}) {
  const f = (k: keyof Vehicle, label: string, type = "text", ph = "") => `<div class="field"><label>${label}</label><input name="${k}" type="${type}" value="${esc(String(v[k] ?? ""))}" placeholder="${ph}"></div>`;
  return `<form class="card vhedit" data-id="${v.id || ""}" style="padding:16px;margin-bottom:14px"><h3 style="margin-top:0">${v.id ? "Edit vehicle" : "Add a vehicle"}</h3>
    <div class="grid2">${f("name", "Name", "text", "Family SUV")}${f("year", "Year", "number", "2022")}${f("make", "Make", "text", "Toyota")}${f("model", "Model", "text", "RAV4")}
      ${f("plate", "Plate")}${f("vin", "VIN")}${f("mileage", "Mileage now", "number")}${f("keywords", "Other words its papers use (comma separated)")}
      ${f("reg_expires", "Registration ends", "date")}${f("insurance_expires", "Insurance ends", "date")}${f("inspection_expires", "Inspection due", "date")}</div>
    <div class="row"><button class="primary" type="submit">${v.id ? "Save" : "Add vehicle"}</button><button type="button" data-act="vhCancel">Cancel</button>
      ${v.id ? `<button type="button" class="ghost right" data-act="vhDel" data-id="${v.id}">Delete vehicle</button>` : ""}</div></form>`;
}

document.addEventListener("submit", e => {
  const f = (e.target as Element).closest<HTMLFormElement>(".vhedit"); if (!f) return;
  e.preventDefault();
  const body = Object.fromEntries(new FormData(f)), id = f.dataset.id;
  guard(async () => { const here = sameAddress(), v = await api<Vehicle>(id ? `/api/vehicles/${id}` : "/api/vehicles", { method: id ? "PUT" : "POST", body }); toast(id ? "Saved" : "Vehicle added"); if (here()) go("vehicles", {}, String(v.id)); });
});

export async function viewVehicle(id: number) {
  const here = onPage("vehicles"), p = await api<VehiclePage>(`/api/vehicles/${id}`), v = p.vehicle, can = canManage();
  if (!here()) return;
  const typing = V.page?.vehicle.id === id ? $maybe("#vhsvcform") : null;     // a form that's open in the log stays as it is when its page is drawn again
  V.page = p;                // kept once it's the page on the screen: its buttons act on this vehicle
  const dates: [string, string | null][] = [["Registration ends", v.reg_expires], ["Insurance ends", v.insurance_expires], ["Inspection due", v.inspection_expires]];
  view().innerHTML = `<div class="toolbar"><a href="#/vehicles" class="small">‹ Vehicles</a></div>
    <div class="toolbar"><h2 style="margin:0">${esc(v.name)}</h2><span class="muted">${[v.year, v.make, v.model].filter(Boolean).map(String).map(esc).join(" ")}${v.plate ? ` · ${esc(v.plate)}` : ""}${v.vin ? ` · VIN ${esc(v.vin)}` : ""}</span>
      ${can ? `<span class="right row"><button class="sm" data-act="vhEdit">Edit</button></span>` : ""}</div>
    <div id="vhform"></div>
    <div class="grid2"><div class="card proprep"><h3 style="margin-top:0">Dates</h3>${dates.map(([l, x]) => `<div class="row" style="padding:4px 0"><span class="grow">${l}</span>${x ? `<b>${d(x)}</b> ${soon(x)}` : `<span class="muted">not set</span>`}</div>`).join("")}
        <div class="row" style="padding:4px 0"><span class="grow">Miles now</span><b>${mi(v.miles_now) || "–"}</b>${p.pace ? `<span class="muted small">&nbsp;about ${Math.round(p.pace * 365).toLocaleString()} a year</span>` : ""}</div></div>
      <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Reminders</h3>${can ? `<button class="sm" data-act="vhRemNew">${icon("plus")} Add</button>` : ""}</div>
        ${p.reminders.map(r => `<div class="row" style="padding:6px 0;border-bottom:1px solid var(--line)"><div class="grow"><b>${esc(r.what)}</b> <span class="muted small">every ${[r.every_miles && `${r.every_miles.toLocaleString()} mi`, r.every_months && `${r.every_months} months`].filter(Boolean).join(" or ")}</span>
          <div class="small muted">${r.last_on ? `Last ${d(r.last_on)}${r.last_miles != null ? ` at ${mi(r.last_miles)}` : ""}` : "Not in the log yet"}${r.due_on ? ` · next by ${d(r.due_on)}` : ""}${r.miles_left != null ? ` · ${r.miles_left > 0 ? `${r.miles_left.toLocaleString()} mi to go` : "miles reached"}` : ""}</div></div>
          ${r.overdue ? `<span class="chip due over">due</span>` : ""}${can ? `<a href="javascript:void 0" class="small" data-act="vhRemDel" data-id="${r.id}" aria-label="Remove">✕</a>` : ""}</div>`).join("") || `<p class="small muted">None yet.</p>`}
        <div id="vhremform"></div></div></div>
    <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Service log</h3>${can ? `<button class="sm" data-act="vhFind">Find receipts</button><button class="sm primary" data-act="vhSvcNew">${icon("plus")} Add</button>` : ""}</div>
      <div id="vhsvcform"></div><div id="vhfound"></div>
      ${p.service.length ? `<div class="tablewrap"><table class="small" style="margin-top:8px"><tr class="muted"><td>Date</td><td>What</td><td class="num">Miles</td><td>Where</td><td class="num">Cost</td><td></td></tr>
        ${p.service.map(s => `<tr><td>${d(s.done_on)}</td><td>${esc(s.what)}${s.item_id ? ` <a href="javascript:void 0" data-act="open" data-id="${s.item_id}">receipt</a>` : ""}</td><td class="num">${s.mileage != null ? s.mileage.toLocaleString() : ""}</td><td>${esc(s.shop)}</td><td class="num">${s.cost != null ? money(s.cost) : ""}</td>
          <td>${can ? `<a href="javascript:void 0" class="small" data-act="vhSvcDel" data-id="${s.id}" aria-label="Delete">✕</a>` : ""}</td></tr>`).join("")}</table></div>
        <div class="small muted" style="margin-top:6px">${p.by_year.map(y => `${y.year}: <b>${money(y.total)}</b>`).join(" · ")}</div>` : `<p class="small muted">Nothing logged yet. “Find receipts” looks for receipts that mention this vehicle.</p>`}</div>
    ${p.documents.length ? `<h3>Documents that mention it</h3><div class="list">${p.documents.slice(0, 30).map(x => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="name">${esc(x.title || x.name)}</div><div class="path">${[x.doc_date && d(x.doc_date), x.correspondent, x.amount != null && money(x.amount)].filter(Boolean).map(String).map(esc).join(" · ")}</div></div></div>`).join("")}</div>` : ""}`;
  if (typing?.firstChild) $("#vhsvcform").replaceWith(typing);
}

const val = (id: string) => ($maybe<HTMLInputElement>("#" + id)?.value ?? "").trim();
// What a button does once the NAS has answered, it does only when its page is still the open one (sameAddress, noted as the
// button is pressed): the answer may come after another page was opened. The page drawn again is the one in the address;
// V.page is another vehicle's when that one's page was looked at meanwhile.
const reload = () => viewVehicles({}, parseHash().rest);

export const actions = {
  vhNew: () => { $("#vhform").innerHTML = formHTML(); $("#vhform input").focus(); },
  vhEdit: () => { if (V.page) $("#vhform").innerHTML = formHTML({ ...V.page.vehicle, keywords: V.page.vehicle.keywords.join(", ") as unknown as string[] }); },
  vhCancel: () => { $("#vhform").innerHTML = ""; },
  // back at the list before the NAS has answered: only its card goes there, and what's being typed stays
  vhDel: el => guard(async () => { if (!confirm("Delete this vehicle and its log? Its documents stay where they are.")) return; const here = sameAddress(); await api(`/api/vehicles/${el.dataset.id}`, { method: "DELETE" }); if (here()) go("vehicles"); else $maybe(`.propgrid [href="#/vehicles/${el.dataset.id}"]`)?.remove(); }),
  vhSvcNew: () => { $("#vhsvcform").innerHTML = `<div style="margin-top:10px"><div class="grid2"><div class="field"><label>Date</label><input id="svDay" type="date" value="${localDay()}"></div><div class="field"><label>What was done</label><input id="svWhat" placeholder="Oil change"></div>
      <div class="field"><label>Miles</label><input id="svMiles" type="number"></div><div class="field"><label>Cost</label><input id="svCost" inputmode="decimal"></div><div class="field"><label>Where</label><input id="svShop"></div></div>
      <div class="row"><button class="primary sm" data-act="vhSvcSave">Save</button><button class="sm" data-act="vhSvcCancel">Cancel</button></div></div>`; },
  vhSvcCancel: () => { $("#vhsvcform").innerHTML = ""; },
  vhSvcSave: () => guard(async () => { if (!V.page) return; const here = sameAddress(), form = $("#vhsvcform").firstElementChild; await api(`/api/vehicles/${V.page.vehicle.id}/service`, { method: "POST", body: { done_on: val("svDay"), what: val("svWhat"), mileage: val("svMiles"), cost: val("svCost"), shop: val("svShop") } }); toast("Logged"); form?.remove(); if (here()) reload(); }),
  vhSvcDel: el => guard(async () => { if (!confirm("Delete this entry?")) return; const here = sameAddress(); await api(`/api/vehicle-service/${el.dataset.id}`, { method: "DELETE" }); if (here()) reload(); }),
  vhFind: el => guard(async () => { if (!V.page) return; const id = V.page.vehicle.id; let found: Found[]; el.disabled = true;
    try { found = await api<Found[]>(`/api/vehicles/${id}/find`); } finally { el.disabled = false; }
    // listed only on the page of the vehicle they were found for: Add to log goes by the page that's open. And in a place of its
    // own: in the form's, the answer took away what was being typed there
    const box = V.page.vehicle.id === id ? $maybe("#vhfound") : null; if (!box) return;
    V.found = found;
    box.innerHTML = V.found.length ? `<div class="list small" style="margin-top:10px">${V.found.map((f, i) => `<div class="it"><div class="grow"><div class="name">${esc(f.what)}</div><div class="path">${d(f.done_on)} · ${esc(f.shop)} · ${money(f.cost)} · ${esc(f.path)}</div></div><button class="sm" data-act="vhUse" data-i="${i}">Add to log</button></div>`).join("")}</div>`
      : `<p class="small muted">No receipts mentioning it that aren't in the log. Receipts are matched by the plate, VIN, make and model, and the other words you gave.</p>`; }),
  vhUse: el => guard(async () => { if (!V.page) return; const here = sameAddress(), f = V.found[Number(el.dataset.i)]; await api(`/api/vehicles/${V.page.vehicle.id}/service`, { method: "POST", body: { done_on: f.done_on, what: f.what, cost: f.cost, shop: f.shop, item_id: f.item_id } }); toast("Added. Add the miles if you know them."); if (here()) reload(); }),
  vhRemNew: () => { $("#vhremform").innerHTML = `<div class="grid2" style="margin-top:8px"><div class="field"><label>What</label><input id="rmWhat" placeholder="Oil change"></div><div class="field"><label>Every (miles)</label><input id="rmMiles" type="number" placeholder="5000"></div><div class="field"><label>or every (months)</label><input id="rmMonths" type="number" placeholder="6"></div></div><button class="primary sm" data-act="vhRemSave">Add reminder</button>`; },
  vhRemSave: () => guard(async () => { if (!V.page) return; const here = sameAddress(); await api(`/api/vehicles/${V.page.vehicle.id}/reminders`, { method: "POST", body: { what: val("rmWhat"), every_miles: val("rmMiles"), every_months: val("rmMonths") } }); if (here()) reload(); }),
  vhRemDel: el => guard(async () => { const here = sameAddress(); await api(`/api/vehicle-reminders/${el.dataset.id}`, { method: "DELETE" }); if (here()) reload(); }),
} satisfies Actions;

export async function vehiclesHome(): Promise<string> {
  const list = await api<Vehicle[]>("/api/vehicles").catch((): Vehicle[] => []);
  return list.length ? homeCard("Vehicles", "#/vehicles", `<div class="hlist">${list.slice(0, 4).map(v => `<a href="#/vehicles/${v.id}"><span class="grow">${esc(v.name)}</span><span class="muted small">${v.overdue ? `${v.overdue} due` : v.next ? `${esc(v.next.what)} ${d(v.next.due_on)}` : mi(v.miles_now)}</span></a>`).join("")}</div>`) : "";
}
