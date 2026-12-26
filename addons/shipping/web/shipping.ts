// Shipping: packages sent and received, tracking on the carrier's own page, and the address book from the labels
import type { Actions, Params } from "@core/types";
import type { Address, Choice, Package, Shipping } from "./types";
import { $, api, esc, fmtDate, guard, icon, toast } from "@core/dom";
import { homeCard } from "@core/home";
import { money } from "@core/items";
import { pref, setPrefs } from "@core/prefs";
import { go } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";

let D: Shipping | null = null;
let show: "" | "sent" | "received" = "";
const place = (a?: Address) => a ? [a.city, a.state || a.country].filter(Boolean).join(", ") : "";
const who = (a?: Address) => a ? esc(a.name || a.company || a.street || "") + (place(a) ? ` <span class="muted">${esc(place(a))}</span>` : "") : "";
const track = (url: string, carrier: string, direct: boolean) => `<a class="btn sm" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="${direct ? `Opens ${esc(carrier)}'s tracking page` : "Opens 17TRACK, which follows this carrier's packages"}">${icon("truck")} Track</a>`;

export async function viewShipping(params: Params) {
  const here = onPage("shipping"), d = await api<Shipping>(`/api/shipping?year=${Number(params.year) || 0}`);
  if (!here()) return;
  D = d;
  const unsure = d.packages.filter(p => p.label && !p.direction).length;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Shipping</h2>
      <select data-act="shipYear" aria-label="Year">${d.years.map(y => `<option ${y === d.year ? "selected" : ""}>${y}</option>`).join("")}</select>
      <span class="right row"><a class="btn sm" href="/api/shipping/report.csv?year=${d.year}" download>${icon("download")} Spreadsheet</a></span></div>
    <div class="grid4 bizsum">${[["Sent", String(d.sent)], ["Received", String(d.received)], ["Postage on the labels", money(d.postage)], ["Most used", d.carriers[0]?.name ?? "None yet"]].map(([l, x]) => `<div class="card"><div class="muted small">${l}</div><b class="big">${esc(x)}</b></div>`).join("")}</div>
    ${unsure || !d.has_own ? ownHTML(d) : ""}
    <div class="card proprep"><h3 style="margin-top:0">Track a package</h3>
      <form class="row" id="shipfind"><input id="shipnum" class="grow" placeholder="Paste a tracking number" aria-label="Tracking number" autocomplete="off" maxlength="60"><button class="primary" type="submit">Find</button></form><div id="shipwho"></div></div>
    <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Packages in ${d.year}</h3>
        <select data-act="shipShow" aria-label="Which packages">${[["", "All"], ["sent", "Sent"], ["received", "Received"]].map(([v, l]) => `<option value="${v}" ${v === show ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div id="shiplist">${listHTML(d)}</div></div>
    <div class="card proprep"><h3 style="margin-top:0">Address book</h3>${d.book.length ? `<div class="tablewrap"><table class="small"><tr class="muted"><td>Name</td><td>Address</td><td class="num">Sent to</td><td class="num">From them</td><td></td></tr>
      ${d.book.map(a => `<tr><td>${esc(a.name || a.company || "")}</td><td>${esc([a.street, a.city, a.state, a.zip, a.country].filter(Boolean).join(", "))}</td><td class="num">${a.sent_to || ""}</td><td class="num">${a.from_them || ""}</td>
        <td>${a.street && a.zip ? `<button class="sm ghost" data-act="shipCopy" data-v="${esc(a.mine)}">Copy</button><button class="sm ghost" data-act="shipMine" data-v="${esc(a.mine)}" title="Packages from here are ones you sent">This is mine</button>` : ""}</td></tr>`).join("")}</table></div>` : `<p class="small muted">Fills itself from the labels on the NAS.</p>`}</div>`;
  $<HTMLFormElement>("#shipfind").onsubmit = e => { e.preventDefault(); void find(); };
}

/** Which of these addresses are yours: that's how sent and received are told apart */
function ownHTML(d: Shipping) {
  const best = d.book.filter(a => a.street && a.zip).slice(0, 3);
  return `<div class="note small">${d.has_own ? "Some labels have neither of your addresses on them." : "<b>Which address is yours?</b> OneNAS needs it to tell what you sent from what you received."}
    ${!d.has_own && best.length ? `<div class="chips" style="margin:8px 0">${best.map(a => `<button class="sm" data-act="shipMine" data-v="${esc(a.mine)}">${esc([a.name, a.street, a.city].filter(Boolean).join(", "))}</button>`).join("")}</div>` : ""}
    Add your addresses in <a href="#/settings/pages">Settings → Personalize → Pages → Your details and addresses</a>.</div>`;
}

function listHTML(d: Shipping) {
  const rows = d.packages.filter(p => !show || p.direction === show);
  if (!rows.length) return `<p class="small muted">${d.packages.length ? "None of these." : "No packages this year. Labels you save to the NAS or scan show up here once they're read."}</p>`;
  return rows.map(rowHTML).join("");
}

function rowHTML(p: Package) {
  const name = `<b>${esc(p.carrier_name)}</b>${p.service ? ` ${esc(p.service)}` : ""}`;
  const people = [p.from ? `<span class="muted">From</span> ${who(p.from)}` : "", p.to ? `<span class="muted">To</span> ${who(p.to)}` : ""].filter(Boolean).join("<br>");
  const facts = [fmtDate(p.date), p.weight ? esc(p.weight) : "", p.postage ? money(p.postage) : "", p.delivered_on ? `arrived ${fmtDate(p.delivered_on)}` : ""].filter(Boolean).join(" · ");
  return `<div class="shiprow small"><div>${p.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${p.item_id}">${name}</a>` : name}${p.direction ? ` <span class="chip">${p.direction}</span>` : ""}
      <br><code>${esc(p.number || "no number")}</code><br><span class="muted">${facts}</span>${p.note ? `<br>${esc(p.note)}` : ""}</div>
    <div>${people}</div>
    <div class="row">${p.url ? track(p.url, p.carrier_name, p.direct) : ""}${p.delivered_on ? "" : `<button class="sm" data-act="shipDone" data-key="${esc(p.key)}">Arrived</button>`}
      <button class="sm ghost" data-act="shipWay" data-key="${esc(p.key)}" data-v="${p.direction === "sent" ? "received" : "sent"}">${p.direction === "sent" ? "I received it" : "I sent it"}</button>
      <button class="sm ghost" data-act="shipNote" data-key="${esc(p.key)}">Note</button><button class="sm ghost" data-act="shipHide" data-key="${esc(p.key)}">Remove</button></div></div>`;
}

const find = () => guard(async () => {
  const box = $("#shipwho"), r = await api<{ choices: Choice[] }>("/api/shipping/find?number=" + encodeURIComponent($<HTMLInputElement>("#shipnum").value.trim()));
  if (!box.isConnected) return;                                    // another page was opened meanwhile
  box.innerHTML = r.choices.length ? `<div class="small muted" style="margin:10px 0 6px">${r.choices.length > 1 ? "These carriers use numbers like it. Whose is it?" : "Found:"}</div>${r.choices.map(c => `<div class="row" style="margin:6px 0"><b class="grow">${esc(c.carrier_name)}</b>${track(c.url, c.carrier_name, c.direct)}<button class="sm" data-act="shipAdd" data-n="${esc(c.number)}" data-c="${esc(c.carrier)}">${icon("plus")} Keep it here</button></div>`).join("")}`
    : `<p class="small muted">No carrier OneNAS knows has numbers like this. Check it for a missing digit.</p>`;
});

const reload = () => viewShipping({ year: String(D?.year ?? "") });
// Drawn again only when its page is still the open one once the NAS has answered
const put = (el: HTMLElement, body: Record<string, unknown>) => guard(async () => { const here = sameAddress(); await api("/api/shipping/" + encodeURIComponent(el.dataset.key ?? ""), { method: "PUT", body }); if (here()) await reload(); });

export const change = {
  shipYear: (el: HTMLInputElement) => go("shipping", { year: el.value }),
  shipShow: (el: HTMLInputElement) => { show = el.value as typeof show; if (D) $("#shiplist").innerHTML = listHTML(D); },
};

export const actions = {
  shipDone: el => put(el, { delivered_on: new Date().toLocaleDateString("en-CA") }),
  shipWay: el => put(el, { way: el.dataset.v }),
  shipNote: el => { const n = prompt("Note:", D?.packages.find(p => p.key === el.dataset.key)?.note ?? ""); return n === null ? undefined : put(el, { note: n }); },
  shipHide: el => confirm("Remove this from the list? The document stays where it is.") ? put(el, { hidden: true }) : undefined,
  shipAdd: el => guard(async () => { const here = sameAddress(); await api("/api/shipping", { method: "POST", body: { number: el.dataset.n, carrier: el.dataset.c } }); toast("Kept"); if (here()) await reload(); }),
  shipCopy: el => guard(async () => { await navigator.clipboard.writeText(el.dataset.v ?? ""); toast("Address copied"); }),
  shipMine: el => guard(async () => { const here = sameAddress(); await setPrefs({ "me.addresses": [...new Set([...pref("me.addresses"), el.dataset.v ?? ""])] }); toast("Added to your addresses"); if (here()) await reload(); }),
} satisfies Actions;

export async function shippingHome(): Promise<string> {
  const d = await api<Shipping>("/api/shipping").catch(() => null);
  if (!d?.packages.length) return "";
  return homeCard("Shipping", "#/shipping", `<div class="hbig">${d.packages.length}<span>package${d.packages.length === 1 ? "" : "s"} in ${d.year}</span></div><div class="small muted">${d.sent} sent, ${d.received} received</div>`);
}
