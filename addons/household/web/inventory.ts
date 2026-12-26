import type { Actions, Item, SearchResult } from "@core/types";
import type { InventoryItem, InventoryState } from "./types";
import { canManage } from "@core/browse";
import { $, $maybe, api, esc, fmtDate, guard, icon, toast } from "@core/dom";
import { money, thumbHTML } from "@core/items";
import { closePreview, stillOpen } from "@core/preview";
import { go } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";
import { homeTabs } from "./upkeep";

/** This page's own state */
const S: { inv?: InventoryState; invDraft?: Partial<InventoryItem> | null; ivFiles: number[] } = { ivFiles: [] };

export async function viewInventory() {
  const here = onPage("inventory"), d = await api<InventoryState>("/api/inventory");
  if (!here()) return;
  S.inv = d; const can = canManage();
  const kept = d.items.filter(i => i.hidden_files).length, byCat: Record<string, InventoryItem[]> = {}; d.items.forEach(i => (byCat[i.category || "Other"] ||= []).push(i));
  view().innerHTML = `${homeTabs("inventory")}<div class="toolbar"><h2 style="margin:0">Inventory</h2><span class="muted small">${d.items.length} item${d.items.length === 1 ? "" : "s"} · ${money(d.total)}</span>
      <span class="right row">${can ? `<button class="primary sm" data-act="invNew">${icon("plus")} Add</button>` : ""}${d.items.length ? `<a class="btn sm" href="/api/inventory/export.csv" download>Spreadsheet</a><a class="btn sm" href="/api/inventory/claim.zip" download>${icon("download")} Claim pack</a>` : ""}</span></div>
    <p class="muted small">What you'd claim after a theft, fire or flood, with receipts, photos and serial numbers. The claim pack is a spreadsheet plus every linked file.${can ? " Open a receipt and choose “Add to inventory” to fill one in from it." : ""}${d.missing_receipts ? ` <b>${d.missing_receipts} without a receipt or photo.</b>` : ""}${kept ? ` ${kept} with files that are hidden from this account: the claim pack goes without those.` : ""}</p>
    <div id="invform"></div>
    ${d.items.length ? Object.entries(byCat).map(([c, items]) => `<h3>${esc(c)} <span class="muted small">${money(items.reduce((a: number, i) => a + Number(i.price || 0), 0))}</span></h3>
      <div class="list">${items.map(i => `<div class="it" ${can ? `data-act="invEdit" data-id="${i.id}"` : ""}><div class="tn">${i.file_rows[0] ? thumbHTML(i.file_rows[0]) : `<span class="tnicon">${icon("box")}</span>`}</div>
        <div class="grow"><div class="name">${esc(i.name)}</div><div class="path">${[i.brand, i.model, i.serial && "S/N " + i.serial, i.room, i.purchased, i.price != null ? money(i.price) : ""].filter(Boolean).map(esc).join(" · ")}</div>
        <div class="chips" style="margin-top:4px">${i.warranty_until ? `<span class="chip">warranty to ${fmtDate(i.warranty_until + "T00:00:00")}</span>` : ""}${i.file_rows.length ? `<span class="chip">${i.file_rows.length} file${i.file_rows.length === 1 ? "" : "s"}</span>` : i.hidden_files ? "" : `<span class="chip due over">no receipt</span>`}${i.hidden_files ? `<span class="chip">${i.hidden_files} hidden from this account</span>` : ""}</div></div></div>`).join("")}</div>`).join("")
      : `<div class="empty">Nothing yet.${can ? " Add your most valuable things first: the car, electronics, appliances, jewelry, tools." : ""}</div>`}`;
  if (S.invDraft) { invForm(S.invDraft); S.invDraft = null; }
}

export function invForm(item: Partial<InventoryItem> | null | undefined) {
  const f = $maybe("#invform"); if (!f) return; const it = item || {};
  const v = (k: keyof InventoryItem) => esc(it[k] ?? "");
  // The category that's set stays on offer when it isn't on the list, and so does none at all, which is what the iPhone app starts
  // with: the next Save made it the first of the list. And the notes may have more lines than one: those ran into each other
  const cats = S.inv?.categories ?? [], own = it.id && !cats.includes(it.category ?? "") ? `<option value="${v("category")}" selected>${v("category") || "(none)"}</option>` : "";
  f.innerHTML = `<div class="card" style="padding:16px;margin-bottom:14px"><h4 style="margin-top:0">${it.id ? `Edit ${esc(it.name)}` : "Add to the inventory"}</h4>
    <div class="grid2"><div class="field"><label>What it is</label><input id="ivName" value="${v("name")}" maxlength="200"></div>
      <div class="field"><label>Category</label><select id="ivCat">${own}${cats.map(c => `<option ${it.category === c ? "selected" : ""}>${c}</option>`).join("")}</select></div></div>
    <div class="grid2"><div class="field"><label>Brand or store</label><input id="ivBrand" value="${v("brand")}"></div><div class="field"><label>Model</label><input id="ivModel" value="${v("model")}"></div></div>
    <div class="grid2"><div class="field"><label>Serial number</label><input id="ivSerial" value="${v("serial")}"></div><div class="field"><label>Room</label><input id="ivRoom" value="${v("room")}" placeholder="Garage, office…"></div></div>
    <div class="grid2"><div class="field"><label>Bought</label><input id="ivBought" type="date" value="${v("purchased")}"></div><div class="field"><label>Price</label><input id="ivPrice" inputmode="decimal" value="${v("price")}"></div></div>
    <div class="grid2"><div class="field"><label>Warranty until</label><input id="ivWarr" type="date" value="${v("warranty_until")}"></div><div class="field"><label>Notes</label><textarea id="ivNotes" rows="2">${v("notes")}</textarea></div></div>
    <div class="field"><label>Receipts, photos, manuals</label><div id="ivFiles" class="chips">${(it.file_rows || (it.files || []).map((id): Pick<Item, "id" | "name" | "title"> => ({ id, name: `file ${id}` }))).map(x => `<span class="chip">${esc(x.title || x.name)} <a href="javascript:void 0" data-act="ivUnlink" data-id="${x.id}" aria-label="Remove">✕</a></span>`).join("")}${it.hidden_files ? `<span class="chip">${it.hidden_files} hidden from this account</span>` : ""}</div>
      <div class="row" style="margin-top:6px"><input id="ivFind" placeholder="Search for a receipt or photo to link"><button class="sm" data-act="ivFindGo">Find</button></div><div id="ivHits" class="list"></div></div>
    <div class="row" style="margin-top:12px">${it.id ? `<button class="sm" data-act="invDelete" data-id="${it.id}">Delete</button>` : ""}<span class="right row"><button class="sm" data-act="invCancel">Cancel</button><button class="primary sm" data-act="invSave" data-id="${it.id || ""}">Save</button></span></div></div>`;
  S.ivFiles = [...(it.files || [])];
  f.scrollIntoView({ behavior: "smooth", block: "start" }); $("#ivName").focus();
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  invNew: () => invForm(null),
  invEdit: el => invForm(S.inv?.items.find(i => i.id === Number(el.dataset.id))),
  invCancel: () => { $("#invform").innerHTML = ""; },
  ivUnlink: el => { S.ivFiles = S.ivFiles.filter(i => i !== Number(el.dataset.id)); el.closest(".chip")?.remove(); },
  ivFindGo: () => guard(async () => { const q = $<HTMLInputElement>("#ivFind").value.trim(); if (!q) return; const box = $("#ivHits"), r = await api<SearchResult>(`/api/search?q=${encodeURIComponent(q)}&limit=8`);
    if (!box.isConnected) return;               // the form was closed meanwhile, or another page opened
    box.innerHTML = r.results.map(x => `<a class="it" href="javascript:void 0" data-act="ivLink" data-id="${x.id}" data-name="${esc(x.title || x.name)}"><div class="grow"><div class="name">${esc(x.title || x.name)}</div><div class="path">${esc(x.path)}</div></div><span class="small">Link</span></a>`).join("") || `<div class="muted small">Nothing found.</div>`; }),
  ivLink: el => { const id = Number(el.dataset.id); if (!S.ivFiles.includes(id)) { S.ivFiles.push(id); $("#ivFiles").insertAdjacentHTML("beforeend", `<span class="chip">${esc(el.dataset.name)} <a href="javascript:void 0" data-act="ivUnlink" data-id="${id}">✕</a></span>`); } el.remove(); },
  invSave: el => guard(async () => {
    const body = { name: $<HTMLInputElement>("#ivName").value, category: $<HTMLInputElement>("#ivCat").value, brand: $<HTMLInputElement>("#ivBrand").value, model: $<HTMLInputElement>("#ivModel").value, serial: $<HTMLInputElement>("#ivSerial").value, room: $<HTMLInputElement>("#ivRoom").value,
      purchased: $<HTMLInputElement>("#ivBought").value || null, price: $<HTMLInputElement>("#ivPrice").value, warranty_until: $<HTMLInputElement>("#ivWarr").value || null, notes: $<HTMLTextAreaElement>("#ivNotes").value, files: S.ivFiles };
    const here = sameAddress();
    if (el.dataset.id) await api(`/api/inventory/${el.dataset.id}`, { method: "PUT", body }); else await api("/api/inventory", { method: "POST", body });
    toast("Saved"); if (here()) viewInventory(); }),
  invDelete: el => guard(async () => { if (!confirm("Remove this from the inventory? Its files stay where they are.")) return; const here = sameAddress(); await api(`/api/inventory/${el.dataset.id}`, { method: "DELETE" }); if (here()) viewInventory(); }),
  // (a button in a file's details: it leads on to the inventory only while those are still open)
  invFrom: el => guard(async () => { const id = Number(el.dataset.id), pre = await api<Partial<InventoryItem>>(`/api/inventory/from/${id}`); if (!stillOpen(id)) return; closePreview(); S.invDraft = pre; go("inventory"); }),
} satisfies Actions;

/** "Add to inventory" in a receipt's details */
export const drawerButton = (it: Item) => canManage() && (it.amount || /receipt|invoice|order/i.test(`${it.doc_type || ""} ${it.title || ""}`))
  ? `<button data-act="invFrom" data-id="${it.id}">${icon("box")} Add to inventory</button>` : "";
