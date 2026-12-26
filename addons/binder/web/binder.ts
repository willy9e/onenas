// Emergency binder: who to call, where things are, accounts, and the key documents
import type { Actions, SearchResult } from "@core/types";
import type { Binder, Entry } from "./types";
import { $, $maybe, api, esc, fmtDate, guard, icon, toast } from "@core/dom";
import { money } from "@core/items";
import { onPage, sameAddress, view } from "@core/state";

const B: { d?: Binder; link: number | null } = { link: null };
const val = (id: string) => ($maybe<HTMLInputElement>("#" + id)?.value ?? "").trim();
const day = (s: string | null | undefined) => s ? fmtDate(s + "T00:00:00") : "";

export async function viewBinder() {
  const here = onPage("binder"), d = await api<Binder>("/api/binder");
  if (!here()) return;
  B.d = d;
  const filled = d.sections.reduce((n, s) => n + s.entries.length, 0);
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Emergency binder</h2>
      <span class="right row"><a class="btn sm" href="/api/binder/print" target="_blank" rel="noopener">${icon("download")} Print</a><button class="sm primary" data-act="bdSave">Save to the NAS</button></span></div>
    <p class="muted small">What someone you trust would need if something happened to you. For accounts, say where the sign-in is kept (a password manager, the safe), never the password: the binder is printed and shared.
      ${d.saved ? `Last saved into the <a href="#/browse/Emergency%20binder">Emergency binder</a> folder on ${day(d.saved)}. <a href="javascript:void 0" data-act="shareFolder" data-path="Emergency binder">Share that folder</a>.` : "Save to the NAS writes it, with copies of its documents, into an Emergency binder folder you can share with a share link."}</p>
    ${!filled ? `<div class="card small">Start with <b>Who to call</b> and <b>Where things are</b>: those help most in the first days.</div>` : ""}
    ${d.sections.map(s => `<div class="card"><div class="row"><b class="grow">${esc(s.label)}</b><button class="sm" data-act="bdNew" data-sec="${s.key}">${icon("plus")} Add</button></div>
      ${s.hint ? `<div class="small muted">${esc(s.hint)}</div>` : ""}<div id="bdform-${s.key}"></div>
      ${s.entries.map(e => `<div class="it" data-act="bdEdit" data-id="${e.id}"><div class="grow"><div class="name">${esc(e.title)}</div>${e.body ? `<div class="small" style="white-space:pre-wrap">${esc(e.body)}</div>` : ""}
        ${e.item_id ? `<div class="small muted">${icon("file")} ${esc(e.file_title || e.file_name || "document")}</div>` : ""}</div></div>`).join("")}</div>`).join("")}
    ${d.family.length ? `<div class="card"><b>Family and pets</b> <span class="small muted">from Family & pets</span>${d.family.map(p => `<div class="small" style="margin-top:6px"><b>${esc(p.name)}</b>${p.species ? ` · ${esc(p.species)}` : ""}${p.birthday ? ` · born ${day(p.birthday)}` : ""}${p.ids.length ? `<div class="muted">Has: ${p.ids.map(i => esc(i.title) + (i.expires ? ` (ends ${day(i.expires)})` : "")).join(", ")}</div>` : ""}</div>`).join("")}</div>` : ""}
    ${d.home && d.home.items ? `<div class="card"><b>What you own</b> <span class="small muted">from Household</span><div class="small">${d.home.items} things, ${money(d.home.total)} in all. ${d.home.top.slice(0, 5).map(t => esc(t.name)).join(", ")}…</div></div>` : ""}
    ${d.suggested.length ? `<div class="card"><b>Key documents on the NAS</b> <span class="small muted">wills, policies, deeds, titles, IDs: add the ones that matter</span>
      <div class="list small" style="margin-top:6px">${d.suggested.map(s => `<div class="it"><div class="grow"><div class="name">${esc(s.title || s.name)}</div><div class="path">${esc(s.path)}</div></div><button class="sm" data-act="bdUseDoc" data-id="${s.id}" data-name="${esc(s.title || s.name)}">Add</button></div>`).join("")}</div></div>` : ""}`;
}

function form(sec: string, e: Partial<Entry> = {}) {
  B.link = e.item_id ?? null;
  const secs = B.d?.sections ?? [];
  return `<div class="card" style="padding:14px;margin:8px 0"><div class="grid2"><div class="field"><label>Title</label><input id="bdTitle" value="${esc(e.title ?? "")}" placeholder="${sec === "accounts" ? "Chase checking" : sec === "contacts" ? "Our lawyer, Jane Smith" : ""}"></div>
      <div class="field"><label>Section</label><select id="bdSec">${secs.map(s => `<option value="${s.key}" ${s.key === sec ? "selected" : ""}>${esc(s.label)}</option>`).join("")}</select></div></div>
    <div class="field"><label>Details</label><textarea id="bdBody" rows="3" placeholder="${sec === "accounts" ? "Sign-in is in 1Password under Family. Statements go to my email." : ""}">${esc(e.body ?? "")}</textarea></div>
    <div class="field"><label>Document</label><div id="bdDoc" class="small">${e.item_id ? `${esc(e.file_title || e.file_name || "linked")} <a href="javascript:void 0" data-act="bdUnlink">✕</a>` : '<span class="muted">None</span>'}</div>
      <div class="row" style="margin-top:6px"><input id="bdFind" placeholder="Search for a document to link"><button class="sm" data-act="bdFindGo">Find</button></div><div id="bdHits" class="list small"></div></div>
    <div class="row"><button class="primary sm" data-act="bdSaveEntry" data-id="${e.id ?? ""}">Save</button><button class="sm" data-act="bdCancel">Cancel</button>${e.id ? `<button class="sm ghost right" data-act="bdDel" data-id="${e.id}">Delete</button>` : ""}</div></div>`;
}

const clearForms = () => document.querySelectorAll("[id^=bdform-]").forEach(x => { x.innerHTML = ""; });

export const actions = {
  bdNew: el => { clearForms(); const s = el.dataset.sec ?? "other"; $(`#bdform-${s}`).innerHTML = form(s); $("#bdTitle").focus(); },
  bdEdit: el => { const e = B.d?.sections.flatMap(s => s.entries).find(x => x.id === Number(el.dataset.id)); if (!e) return; clearForms(); $(`#bdform-${e.section}`).innerHTML = form(e.section, e); },
  bdCancel: () => clearForms(),
  bdUnlink: () => { B.link = null; $("#bdDoc").innerHTML = '<span class="muted">None</span>'; },
  bdFindGo: () => guard(async () => { const q = val("bdFind"); if (!q) return; const box = $("#bdHits"), r = await api<SearchResult>(`/api/search?q=${encodeURIComponent(q)}&limit=8`);
    if (!box.isConnected) return;               // the entry was closed meanwhile, or another page opened
    box.innerHTML = r.results.map(x => `<a class="it" href="javascript:void 0" data-act="bdPick" data-id="${x.id}" data-name="${esc(x.title || x.name)}"><div class="grow"><div class="name">${esc(x.title || x.name)}</div><div class="path">${esc(x.path)}</div></div><span>Link</span></a>`).join("") || '<div class="muted">Nothing found.</div>'; }),
  bdPick: el => { B.link = Number(el.dataset.id); $("#bdDoc").innerHTML = `${esc(el.dataset.name)} <a href="javascript:void 0" data-act="bdUnlink">✕</a>`; $("#bdHits").innerHTML = ""; },
  bdSaveEntry: el => guard(async () => {
    const body = { section: val("bdSec"), title: val("bdTitle"), body: ($("#bdBody") as HTMLTextAreaElement).value, item_id: B.link };
    const here = sameAddress(); await api(el.dataset.id ? `/api/binder/${el.dataset.id}` : "/api/binder", { method: el.dataset.id ? "PUT" : "POST", body });
    toast("Saved"); if (here()) viewBinder();
  }),
  bdDel: el => guard(async () => { if (!confirm("Delete this entry?")) return; const here = sameAddress(); await api(`/api/binder/${el.dataset.id}`, { method: "DELETE" }); if (here()) viewBinder(); }),
  bdUseDoc: el => guard(async () => { const name = el.dataset.name ?? "Document"; const sec = /insur|policy/i.test(name) ? "insurance" : /will|trust|directive|attorney/i.test(name) ? "wishes" : "places";
    const here = sameAddress(); await api("/api/binder", { method: "POST", body: { section: sec, title: name, item_id: Number(el.dataset.id) } }); toast("Added"); if (here()) viewBinder(); }),
  bdSave: () => guard(async () => { const here = sameAddress(), r = await api<{ documents: number; changed_page?: string }>("/api/binder/save", { method: "POST" });
    toast(`Saved into the Emergency binder folder, with ${r.documents} document${r.documents === 1 ? "" : "s"}${r.changed_page ? `. Somebody had changed the page there: that one ${r.changed_page}` : ""}`, r.changed_page ? 9000 : 4000); if (here()) viewBinder(); }),
} satisfies Actions;
