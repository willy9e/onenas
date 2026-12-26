// Family records: each person's documents by kind, suggestions, and a one-page summary to print
import type { Actions, Params } from "@core/types";
import type { Person, PersonPage, Suggestion } from "./types";
import { $, $maybe, api, esc, fmtDate, guard, icon, toast } from "@core/dom";
import { go, parseHash } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";

const F: { page?: PersonPage; sug: Suggestion[] } = { sug: [] };
const d = (s: string | null | undefined) => s ? fmtDate(s + "T00:00:00") : "";
const v = (id: string) => ($maybe<HTMLInputElement>("#" + id)?.value ?? "").trim();

export async function viewFamily(params: Params, rest?: string) {
  if (rest) return viewPerson(Number(rest), params);
  const here = onPage("family"), list = await api<Person[]>("/api/family");
  if (!here()) return;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Family & pets</h2><span class="right row"><button class="sm primary" data-act="fmNew">${icon("plus")} Add a person</button><button class="sm" data-act="fmNewPet">${icon("paw")} Add a pet</button></span></div>
    <p class="muted small">IDs, medical papers, vaccines, school and insurance documents for each person, and vaccines, vet visits and medicines for each pet, where they already are on the NAS. IDs that end and vaccines due show in Coming up. Each has a page to print, for a new doctor, a school, a trip or a pet sitter.</p>
    <div id="fmform"></div>
    ${list.length ? `<div class="propgrid">${list.map(p => `<a class="card propcard" href="#/family/${p.id}"><div class="row">${icon(p.kind === "pet" ? "paw" : "people")}<b class="grow">${esc(p.name)}</b>${p.species ? `<span class="muted small">${esc(p.species)}</span>` : ""}</div>
        <div class="propstats"><span><b>${p.records ?? 0}</b> records</span>${p.birthday ? `<span>born ${d(p.birthday)}</span>` : ""}${p.next_expiry ? `<span>next end <b>${d(p.next_expiry)}</b></span>` : ""}</div></a>`).join("")}</div>`
      : `<div class="empty">No one yet. Add each person (and pet) and OneNAS suggests the documents that mention them.</div>`}`;
}

function personForm(p: Partial<Person> = {}) {
  const pet = p.kind === "pet";
  return `<div class="card" style="padding:16px;margin-bottom:14px"><input type="hidden" id="fpKind" value="${pet ? "pet" : "person"}"><div class="grid2"><div class="field"><label>Name</label><input id="fpName" value="${esc(p.name ?? "")}"></div><div class="field"><label>${pet ? "Born (or adopted)" : "Birthday"}</label><input id="fpBday" type="date" value="${p.birthday ?? ""}"></div>
      ${pet ? `<div class="field"><label>What kind (dog, cat…)</label><input id="fpSpecies" value="${esc(p.species ?? "")}"></div><div class="field"><label>Microchip number</label><input id="fpChip" value="${esc(p.chip ?? "")}"></div>
      <div class="field"><label>Vet (name and phone)</label><input id="fpVet" value="${esc(p.vet ?? "")}"></div>` : ""}
      <div class="field"><label>Other names their documents use (comma separated)</label><input id="fpKw" value="${esc((p.keywords ?? []).join(", "))}"></div></div>
    <div class="field"><label>${pet ? "Notes for the summary (food, medicines, allergies, habits, the sitter's instructions)" : "Notes for the summary (allergies, blood type, doctors, medicines)"}</label><textarea id="fpNotes" rows="3">${esc(p.notes ?? "")}</textarea></div>
    <div class="row"><button class="primary sm" data-act="fmSave" data-id="${p.id ?? ""}">Save</button><button class="sm" data-act="fmCancel">Cancel</button>${p.id ? `<button class="sm ghost right" data-act="fmDel" data-id="${p.id}">Remove</button>` : ""}</div></div>`;
}

// Two kinds changed one after another each draw the page again: the answer that was asked for last is drawn, and not the one that
// comes last. That could be the first one's, and showed the second record under its old kind
let asked = 0;

export async function viewPerson(id: number, params: Params) {
  const here = onPage("family"), mine = ++asked, p = await api<PersonPage>(`/api/family/${id}`), pr = p.person;
  if (!here()) return;
  if (mine !== asked) return;
  F.page = p;                // kept once it's the page on the screen: its buttons act on this person
  const print = params.print === "1";
  view().innerHTML = `<div class="toolbar noprint"><a href="#/family" class="small">‹ Family & pets</a></div>
    <div class="toolbar"><h2 style="margin:0">${esc(pr.name)}</h2><span class="muted">${[pr.species, pr.birthday && `born ${d(pr.birthday)}${p.age != null ? ` (${p.age})` : ""}`].filter(Boolean).map(x => esc(x)).join(" · ")}</span>
      <span class="right row noprint"><button class="sm" data-act="fmEdit">Edit</button><button class="sm" data-act="fmPrint">${icon("download")} Print summary</button></span></div>
    <div id="fmform" class="noprint"></div>
    ${pr.kind === "pet" && (pr.chip || pr.vet) ? `<div class="small" style="margin-bottom:8px">${pr.chip ? `Microchip <b>${esc(pr.chip)}</b>` : ""}${pr.chip && pr.vet ? " · " : ""}${pr.vet ? `Vet: ${esc(pr.vet)}` : ""}</div>` : ""}
    ${pr.notes ? `<div class="card note" style="white-space:pre-wrap;margin-bottom:12px">${esc(pr.notes)}</div>` : ""}
    ${p.groups.map(g => `<h3>${esc(g.label)}</h3><div class="tablewrap"><table class="small fmtable"><tr class="muted"><td>What</td><td>Date</td><td>Ends</td><td class="noprint"></td></tr>
      ${g.records.map(r => `<tr><td>${r.item_id ? `<a href="javascript:void 0" data-act="open" data-id="${r.item_id}">${esc(r.title)}</a>` : esc(r.title)}${r.notes ? `<div class="muted">${esc(r.notes)}</div>` : ""}</td><td>${d(r.on_date)}</td><td>${d(r.expires)}</td>
        <td class="noprint"><select class="sm" data-act="fmKind" data-id="${r.id}" aria-label="Kind">${p.kinds.map(k => `<option value="${k.kind}" ${k.kind === r.kind ? "selected" : ""}>${esc(k.label)}</option>`).join("")}</select> <a href="javascript:void 0" data-act="fmRecDel" data-id="${r.id}" aria-label="Remove">✕</a></td></tr>`).join("")}</table></div>`).join("")
      || `<p class="muted">No records yet.</p>`}
    <div class="noprint" style="margin-top:16px"><div class="row"><button class="sm primary" data-act="fmFind">Find their documents</button><button class="sm" data-act="fmRecNew">${icon("plus")} Add a record without a document</button></div><div id="fmrec"></div><div id="fmsug"></div></div>
    <p class="small muted onlyprint">From OneNAS, ${fmtDate(Date.now())}.</p>`;
  if (print) setTimeout(() => window.print(), 300);
}

// What a button does once the NAS has answered, it does only when its page is still the open one (sameAddress, noted as the
// button is pressed): the answer may come after another page was opened. The page drawn again is the one in the address;
// F.page is another person's when that one's page was looked at meanwhile.
const reload = () => viewFamily({}, parseHash().rest);

export const change = {
  fmKind: (el: HTMLInputElement) => guard(async () => { const here = sameAddress(); await api(`/api/family-records/${el.dataset.id}`, { method: "PUT", body: { kind: el.value } }); toast("Moved"); if (here()) reload(); }),
};

export const actions = {
  fmNew: () => { $("#fmform").innerHTML = personForm(); $("#fpName").focus(); },
  fmNewPet: () => { $("#fmform").innerHTML = personForm({ kind: "pet" }); $("#fpName").focus(); },
  fmEdit: () => { if (F.page) $("#fmform").innerHTML = personForm(F.page.person); },
  fmCancel: () => { $("#fmform").innerHTML = ""; },
  fmSave: el => guard(async () => {
    const body = { name: v("fpName"), birthday: v("fpBday") || null, keywords: v("fpKw"), notes: ($("#fpNotes") as HTMLTextAreaElement).value,
      kind: v("fpKind") || "person", species: v("fpSpecies"), chip: v("fpChip"), vet: v("fpVet") };
    const here = sameAddress(), p = await api<Person>(el.dataset.id ? `/api/family/${el.dataset.id}` : "/api/family", { method: el.dataset.id ? "PUT" : "POST", body });
    toast("Saved"); if (here()) go("family", {}, String(p.id));
  }),
  // back at the list before the NAS has answered: only their card goes there, and what's being typed stays
  fmDel: el => guard(async () => { if (!confirm("Remove this person and their records? The documents stay where they are.")) return; const here = sameAddress(); await api(`/api/family/${el.dataset.id}`, { method: "DELETE" }); if (here()) go("family"); else $maybe(`.propgrid [href="#/family/${el.dataset.id}"]`)?.remove(); }),
  fmPrint: () => window.print(),
  fmFind: el => guard(async () => {
    if (!F.page) return; const id = F.page.person.id; let sug: Suggestion[]; el.disabled = true;
    try { sug = await api<Suggestion[]>(`/api/family/${id}/find`); } finally { el.disabled = false; }
    // listed only on the page of the person they were found for: Add goes by the page that's open. And in a place of its own:
    // in the form's, the answer took away what was being typed there
    const box = F.page.person.id === id ? $maybe("#fmsug") : null; if (!box) return;
    F.sug = sug;
    const kinds = F.page.kinds;
    box.innerHTML = F.sug.length ? `<div class="list small" style="margin-top:10px">${F.sug.map((s, i) => `<div class="it"><div class="grow"><div class="name">${esc(s.title)}</div><div class="path">${esc(s.path)}${s.on_date ? ` · ${d(s.on_date)}` : ""}${s.expires ? ` · ends ${d(s.expires)}` : ""}</div></div>
        <select class="sm" id="fmk${i}" aria-label="Kind">${kinds.map(k => `<option value="${k.kind}" ${k.kind === s.kind ? "selected" : ""}>${esc(k.label)}</option>`).join("")}</select><button class="sm" data-act="fmUse" data-i="${i}">Add</button></div>`).join("")}</div>`
      : `<p class="small muted">No documents mention ${esc(F.page.person.name)} that aren't already here. Add other names their documents use in Edit.</p>`;
  }),
  fmUse: el => guard(async () => {
    if (!F.page) return; const i = Number(el.dataset.i), s = F.sug[i];
    await api(`/api/family/${F.page.person.id}/records`, { method: "POST", body: { item_id: s.item_id, kind: v(`fmk${i}`) } });
    el.closest(".it")?.remove(); toast("Added");
  }),
  fmRecCancel: () => { $("#fmrec").innerHTML = ""; },
  fmRecNew: () => { if (!F.page) return; $("#fmrec").innerHTML = `<div class="grid2" style="margin-top:10px"><div class="field"><label>What</label><input id="frTitle" placeholder="${F.page.person.kind === "pet" ? "Rabies vaccine" : "Flu shot"}"></div><div class="field"><label>Kind</label><select id="frKind">${F.page.kinds.map(k => `<option value="${k.kind}">${esc(k.label)}</option>`).join("")}</select></div>
      <div class="field"><label>Date</label><input id="frDate" type="date"></div><div class="field"><label>Ends, or due again</label><input id="frEnds" type="date"></div></div><div class="row"><button class="primary sm" data-act="fmRecSave">Add</button><button class="sm" data-act="fmRecCancel">Cancel</button></div>`; },
  fmRecSave: () => guard(async () => { if (!F.page) return; const here = sameAddress(); await api(`/api/family/${F.page.person.id}/records`, { method: "POST", body: { title: v("frTitle"), kind: v("frKind"), on_date: v("frDate") || null, expires: v("frEnds") || null } }); if (here()) reload(); }),
  fmRecDel: el => guard(async () => { const here = sameAddress(); await api(`/api/family-records/${el.dataset.id}`, { method: "DELETE" }); if (here()) reload(); }),
} satisfies Actions;
