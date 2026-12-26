// Travel: trips, their bookings, and the passport check
import type { Actions, Params } from "@core/types";
import type { Found, Trip, TripPage } from "./types";
import { canManage } from "@core/browse";
import { $, $maybe, api, esc, fmtDate, guard, icon, toast } from "@core/dom";
import { go, parseHash } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";

const T: { page?: TripPage; found: Found[] } = { found: [] };
const d = (s: string | null | undefined) => s ? fmtDate(s + "T00:00:00") : "";
const v = (id: string) => ($maybe<HTMLInputElement>("#" + id)?.value ?? "").trim();
const when = (t: Trip) => t.starts ? `${d(t.starts)}${t.ends && t.ends !== t.starts ? ` – ${d(t.ends)}` : ""}` : "Dates not set";

export async function viewTrips(params: Params, rest?: string) {
  if (rest) return viewTrip(Number(rest));
  const here = onPage("trips"), list = await api<Trip[]>("/api/trips");
  if (!here()) return;
  const card = (t: Trip) => `<a class="card propcard" href="#/trips/${t.id}"><div class="row">${icon("plane")}<b class="grow">${esc(t.name)}</b></div>
      <div class="propstats"><span>${when(t)}</span><span><b>${t.bookings ?? 0}</b> bookings</span>${t.passport_problems ? `<span class="err">${t.passport_problems} passport problem${t.passport_problems === 1 ? "" : "s"}</span>` : ""}</div></a>`;
  const up = list.filter(t => !t.past), past = list.filter(t => t.past), can = canManage();
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Travel</h2>${can ? `<button class="sm primary right" data-act="trNew">${icon("plus")} Add a trip</button>` : ""}</div>
    <p class="muted small">Each trip's confirmations, tickets and itineraries, found among what's on the NAS, and whether everyone's passport is good for it.</p>
    <div id="trform"></div>
    ${up.length ? `<div class="propgrid">${up.map(card).join("")}</div>` : `<div class="empty">No trips coming up.${can ? " Add one and OneNAS finds its bookings." : ""}</div>`}
    ${past.length ? `<h3>Past trips</h3><div class="propgrid">${past.map(card).join("")}</div>` : ""}`;
}

function tripForm(t: Partial<Trip> = {}) {
  return `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2">
    <div class="field"><label>Trip</label><input id="ttName" value="${esc(t.name ?? "")}" placeholder="Lisbon in May"></div>
    <div class="field"><label>Where (cities or countries, for finding bookings)</label><input id="ttDest" value="${esc(t.destination ?? "")}" placeholder="Lisbon, Porto"></div>
    <div class="field"><label>Leaves</label><input id="ttStart" type="date" value="${t.starts ?? ""}"></div><div class="field"><label>Back</label><input id="ttEnd" type="date" value="${t.ends ?? ""}"></div>
    <div class="field"><label>Who's going (comma separated)</label><input id="ttWho" value="${esc((t.travelers ?? []).join(", "))}"></div>
    <div class="field"><label>Passports</label><select id="ttAbroad"><option value="1" ${t.abroad !== false ? "selected" : ""}>Needed (abroad)</option><option value="" ${t.abroad === false ? "selected" : ""}>Not needed</option></select></div></div>
    <div class="field"><label>Notes</label><textarea id="ttNotes" rows="2">${esc(t.notes ?? "")}</textarea></div>
    <div class="row"><button class="primary sm" data-act="trSave" data-id="${t.id ?? ""}">Save</button><button class="sm" data-act="trCancel">Cancel</button>${t.id ? `<button class="sm ghost right" data-act="trDel" data-id="${t.id}">Delete the trip</button>` : ""}</div></div>`;
}

const PP: Record<string, [string, string]> = { ok: ["Good", ""], short: ["Ends too soon", "due over"], expired: ["Expired", "due over"], unknown: ["Not found", "due soon"] };

// Two kinds changed one after another each draw the page again: the answer that was asked for last is drawn, and not the one that
// comes last. That could be the first one's, and showed the second booking under its old kind
let asked = 0;

export async function viewTrip(id: number) {
  const here = onPage("trips"), mine = ++asked, p = await api<TripPage>(`/api/trips/${id}`), t = p.trip, can = canManage();
  if (!here()) return;
  if (mine !== asked) return;
  T.page = p;                // kept once it's the page on the screen: its buttons act on this trip
  view().innerHTML = `<div class="toolbar"><a href="#/trips" class="small">‹ Travel</a></div>
    <div class="toolbar"><h2 style="margin:0">${esc(t.name)}</h2><span class="muted">${when(t)}${t.destination ? ` · ${esc(t.destination)}` : ""}</span>
      ${can ? `<span class="right row"><button class="sm" data-act="trEdit">Edit</button></span>` : ""}</div>
    <div id="trform"></div>
    ${t.notes ? `<div class="card note" style="white-space:pre-wrap">${esc(t.notes)}</div>` : ""}
    ${t.abroad ? `<div class="card"><b>Passports</b> <span class="small muted">${p.passports[0]?.needed_until ? `should be valid until at least ${d(p.passports[0].needed_until)}, 6 months after you're back` : "valid for 6 months after the trip"}</span>
      ${p.passports.length ? `<table class="small" style="margin-top:6px">${p.passports.map(x => `<tr><td><b>${esc(x.traveler)}</b></td><td><span class="chip ${PP[x.state][1]}">${PP[x.state][0]}</span></td>
          <td>${x.expires ? `ends ${d(x.expires)}` : ""}</td><td class="muted">${x.link ? `<a href="${esc(x.link)}">${esc(x.source)}</a>` : esc(x.source ?? (p.family ? "Add the passport to their page in Family & pets" : "No passport document you can open mentions them"))}</td></tr>`).join("")}</table>`
        : `<div class="small muted">Add who's going to check their passports.</div>`}</div>` : ""}
    ${p.groups.map(g => `<h3>${esc(g.label)}</h3><div class="list">${g.bookings.map(b => `<div class="it"><div class="grow"><div class="name">${b.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${b.item_id}">${esc(b.title)}</a>` : esc(b.title)}</div>
        <div class="path">${[d(b.on_date), b.confirmation && `confirmation ${b.confirmation}`, b.notes].filter(Boolean).map(x => esc(x)).join(" · ")}</div></div>
        ${can ? `<select class="sm" data-act="trKind" data-id="${b.id}" aria-label="Kind">${p.kinds.map(k => `<option value="${k.kind}" ${k.kind === b.kind ? "selected" : ""}>${esc(k.label)}</option>`).join("")}</select>
        <a href="javascript:void 0" data-act="trBkDel" data-id="${b.id}" aria-label="Remove">✕</a>` : ""}</div>`).join("")}</div>`).join("") || `<p class="muted">No bookings yet.</p>`}
    ${can ? `<div style="margin-top:16px"><div class="row"><button class="sm primary" data-act="trFind">Find its bookings</button><button class="sm" data-act="trBkNew">${icon("plus")} Add one by hand</button></div><div id="trbkform"></div><div id="trfound"></div></div>` : ""}`;
}

// What a button does once the NAS has answered, it does only when its page is still the open one (sameAddress, noted as the
// button is pressed): the answer may come after another page was opened. The page drawn again is the one in the address;
// T.page is another trip's when that one's page was looked at meanwhile.
const reload = () => viewTrips({}, parseHash().rest);

export const change = {
  trKind: (el: HTMLInputElement) => guard(async () => { const here = sameAddress(); await api(`/api/trip-bookings/${el.dataset.id}`, { method: "PUT", body: { kind: el.value } }); toast("Moved"); if (here()) reload(); }),
};

export const actions = {
  trNew: () => { $("#trform").innerHTML = tripForm(); $("#ttName").focus(); },
  trEdit: () => { if (T.page) $("#trform").innerHTML = tripForm(T.page.trip); },
  trCancel: () => { $("#trform").innerHTML = ""; },
  trSave: el => guard(async () => {
    const body = { name: v("ttName"), destination: v("ttDest"), starts: v("ttStart") || null, ends: v("ttEnd") || null, travelers: v("ttWho"), abroad: !!v("ttAbroad"), notes: ($("#ttNotes") as HTMLTextAreaElement).value };
    const here = sameAddress(), t = await api<Trip>(el.dataset.id ? `/api/trips/${el.dataset.id}` : "/api/trips", { method: el.dataset.id ? "PUT" : "POST", body });
    toast("Saved"); if (here()) go("trips", {}, String(t.id));
  }),
  // back at the list before the NAS has answered: only its card goes there, and what's being typed stays
  trDel: el => guard(async () => { if (!confirm("Delete this trip? Its documents stay where they are.")) return; const here = sameAddress(); await api(`/api/trips/${el.dataset.id}`, { method: "DELETE" }); if (here()) go("trips"); else $maybe(`.propgrid [href="#/trips/${el.dataset.id}"]`)?.remove(); }),
  trFind: el => guard(async () => {
    if (!T.page) return; const id = T.page.trip.id; let found: Found[]; el.disabled = true;
    try { found = await api<Found[]>(`/api/trips/${id}/find`); } finally { el.disabled = false; }
    // listed only on the page of the trip they were found for: Add goes by the page that's open. And in a place of its own: in the
    // form's, the answer took away what was being typed there
    const box = T.page.trip.id === id ? $maybe("#trfound") : null; if (!box) return;
    T.found = found;
    const kinds = T.page.kinds;
    box.innerHTML = T.found.length ? `<div class="list small" style="margin-top:10px">${T.found.map((f, i) => `<div class="it"><div class="grow"><div class="name">${esc(f.title)}</div><div class="path">${esc(f.path)}${f.on_date ? ` · ${d(f.on_date)}` : ""}</div></div>
        <select class="sm" id="trk${i}" aria-label="Kind">${kinds.map(k => `<option value="${k.kind}" ${k.kind === f.kind ? "selected" : ""}>${esc(k.label)}</option>`).join("")}</select><button class="sm" data-act="trUse" data-i="${i}">Add</button></div>`).join("")}</div>`
      : `<p class="small muted">No bookings found. Confirmations that arrive by email land here once the inbox imports them; or add one by hand.</p>`;
  }),
  trUse: el => guard(async () => { if (!T.page) return; const i = Number(el.dataset.i), f = T.found[i];
    await api(`/api/trips/${T.page.trip.id}/bookings`, { method: "POST", body: { item_id: f.item_id, kind: v(`trk${i}`) } }); el.closest(".it")?.remove(); toast("Added"); }),
  trBkCancel: () => { $("#trbkform").innerHTML = ""; },
  trBkNew: () => { if (!T.page) return; $("#trbkform").innerHTML = `<div class="grid2" style="margin-top:10px"><div class="field"><label>What</label><input id="tbTitle" placeholder="Flight to Lisbon"></div>
      <div class="field"><label>Kind</label><select id="tbKind">${T.page.kinds.map(k => `<option value="${k.kind}">${esc(k.label)}</option>`).join("")}</select></div>
      <div class="field"><label>Date</label><input id="tbDate" type="date"></div><div class="field"><label>Confirmation number</label><input id="tbConf"></div></div><div class="row"><button class="primary sm" data-act="trBkSave">Add</button><button class="sm" data-act="trBkCancel">Cancel</button></div>`; },
  trBkSave: () => guard(async () => { if (!T.page) return; const here = sameAddress(); await api(`/api/trips/${T.page.trip.id}/bookings`, { method: "POST", body: { title: v("tbTitle"), kind: v("tbKind"), on_date: v("tbDate") || null, confirmation: v("tbConf") } }); if (here()) reload(); }),
  trBkDel: el => guard(async () => { const here = sameAddress(); await api(`/api/trip-bookings/${el.dataset.id}`, { method: "DELETE" }); if (here()) reload(); }),
} satisfies Actions;
