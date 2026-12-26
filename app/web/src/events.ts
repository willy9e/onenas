import type { Action, ActEl, Actions } from "./types";
import { actions as itemsActions } from "./items";
import { actions as safetyActions } from "./safety";
import { actions as addonsPageActions } from "./addons-page";
import { actions as cleanupActions } from "./cleanup";
import { actions as recycleActions } from "./recycle";
import { actions as driveActions } from "./drive";
import { actions as offfilesActions } from "./offfiles";
import { actions as storageActions } from "./storage";
import { actions as prefsActions } from "./prefs";
import { actions as menuActions } from "./menu-settings";
import { actions as appsActions } from "./apps";
import { actions as importActions } from "./import";
import { actions as changesActions, change as changesChange } from "./changes";
import { actions as searchActions } from "./search";
import { actions as browseActions } from "./browse";
import { actions as trashActions } from "./trash";
import { actions as similarActions } from "./similar";
import { actions as photosActions } from "./photos";
import { actions as previewActions } from "./preview";
import { actions as reviewActions } from "./review";
import { actions as statusActions } from "./status";
import { actions as analyticsActions } from "./analytics";
import { actions as askActions } from "./ask";
import { actions as homeActions } from "./home";
import { actions as securityActions } from "./security";
import { actions as accountsPageActions } from "./accounts-page";
import { actions as profileActions } from "./profile";
import { actions as scanActions } from "./scan";
import { actions as musicActions } from "./music";
import { actions as deadlinesActions } from "./deadlines";
import { actions as settingsActions, drawPart, settle } from "./settings";
import { actions as connectionsActions } from "./connections";
import { actions as updatesActions } from "./updates";
import { actions as appearanceActions } from "./appearance";
import { actions as renameActions } from "./rename";
import { actions as mainActions } from "./main";
import { actions as peopleActions } from "./people";
import { actions as albumsActions } from "./albums";
import { actions as offlineActions } from "./offline";
import { actions as tasksActions } from "./tasks";
import { actions as automationsActions } from "./automations";
import { actions as libraryActions } from "./library";
import { actions as moveActions } from "./movein";
import { actions as pdfActions } from "./pdf";
import { actions as phoneActions } from "./phone";
import { actions as formActions } from "./form";
import { actions as checkActions } from "./check";
import { actions as tipActions } from "./tips";
import { HEX, pickAccent } from "./appearance";
import { $, $$, $maybe, api, copyText, esc, guard, icon, ls, tgt, tgtEl, toast } from "./dom";
import { itemsHTML, layoutButtons } from "./items";
import { closePalette, openPalette, paletteKey } from "./palette";
import { applyTileSize } from "./photos";
import { closePreview } from "./preview";
import { rvhBar, viewReview } from "./review";
import { go, moreGroups, parseHash, setParams } from "./router";
import { XA, addonChange } from "./addons";
import { scanUpload } from "./scan";
import { closeFacets, megabytes, usualMode, usualSort } from "./search";
import { actReload, cfgPreview, offsiteHTML } from "./security";
import { S } from "./state";
import { pref } from "./prefs";

export function rerenderItems() {
  const r = $("#results"); if (!r) return;
  const { route } = parseHash();
  if (route === "search" || route === "browse") { if (S.results.length) r.innerHTML = itemsHTML(S.results); }
  $$(".toolbar .right").forEach(el => { const keep = [...el.children].filter(c => !["layout", "selecting"].includes((c as HTMLElement).dataset.act ?? "")); el.innerHTML = layoutButtons(); keep.forEach(c => el.appendChild(c)); });
}

/** The ticks and round buttons whose action runs on a click, like a button's. Every other input acts when it changes (below). */
const TICKS = ["pick", "albumPick", "simPick", "trPick"];

document.addEventListener("click", e => {
  const el = (e.target as Element).closest<ActEl>("[data-act]");
  if (!el || el.tagName === "SELECT" || (el.tagName === "INPUT" && !TICKS.includes(el.dataset.act ?? ""))) return;
  const fn: Action | undefined = (A as Actions)[el.dataset.act ?? ""] ?? XA[el.dataset.act ?? ""]; if (!fn) return;
  if (el.tagName === "A" && el.getAttribute("href") === "javascript:void 0") e.preventDefault();
  if (el.dataset.act === "open" && S.selecting && el.classList.contains("it")) { const ck = $<HTMLInputElement>(".ck", el); ck.checked = !ck.checked; return A.pick(ck, e); }
  fn(el, e);
});

document.addEventListener("input", e => {
  const el = tgt(e);
  if (el.dataset.act === "ptile") { ls("ptile", el.value); applyTileSize(); }
  if (el.dataset.act === "accentPick" && HEX.test(el.value)) pickAccent(el.value);      // live while the picker is open
});

// A box for a search says what's typed in it when it's left, and so it does as its page is taken off the screen: gone Back without
// pressing Enter, one landed on that search, and had to go Back once more. Nobody asked for it, so nothing hears of it.
let typedAt = "";
document.addEventListener("input", () => { typedAt = location.hash; }, true);
document.addEventListener("change", e => {
  const el = tgt(e);
  if ((el.type === "search" || el.dataset.act === "fin") && typedAt !== location.hash) e.stopImmediatePropagation();
}, true);

document.addEventListener("change", e => {
  const el = tgt(e), act = el.dataset.act;
  // a choice is kept in the address unless it is what this account's Search options give anyway
  if (act === "sort") setParams({ sort: el.value === usualSort(S.params) ? "" : el.value });
  if (act === "mode") setParams({ mode: el.value === usualMode(S.params) ? "" : el.value });
  if (act === "fin" && el.dataset.k) setParams({ [el.dataset.k]: el.dataset.k.startsWith("size_") ? megabytes(el.value.trim()) : el.value.trim() });
  if (act === "ddays") go("deadlines", { days: el.value });
  if (act === "rvBy") { S.rv = { ...S.rv, by: el.value, key: null }; guard(viewReview); }
  if (act === "accentPick" && HEX.test(el.value)) pickAccent(el.value);
  if (act === "rvhStatus" && S.rvh) { S.rvh.status = el.value; guard(viewReview); }
  if (act === "rvhQ" && S.rvh) { S.rvh.q = el.value.trim(); guard(viewReview); }
  if (act === "rvhPick" && S.rvh) { const sel = S.rvh.sel ??= new Set(), id = Number(el.dataset.id); el.checked ? sel.add(id) : sel.delete(id); rvhBar(); }
  if (act === "rvhAll" && S.rvh) { const sel = S.rvh.sel ??= new Set(); S.rvh.rows.filter(r => r.can_undo).forEach(r => el.checked ? sel.add(r.id) : sel.delete(r.id)); $$<HTMLInputElement>(".rvck[data-id]").forEach(ck => { ck.checked = el.checked; }); rvhBar(); }
  if (act === "muQ") { const p = parseHash().params; go("music", { tab: p.tab || "albums", q: el.value.trim() }); }
  if ((el.id === "scanCam" || el.id === "scanPick") && el.files?.length) { const fs = [...el.files]; el.value = ""; guard(() => scanUpload(fs)); }
  if (el.id === "scanName" && S.scan) S.scan.name = el.value;
  if (el.id === "scanColor" && S.scan) S.scan.look = el.value;
  // Another place for the backups has its own boxes. The passphrase and the rest that's typed stays; the key for the one place isn't the other's password
  if (act === "offKind" && S.st) { S.st.values.offsite_kind = el.value; settle('[data-k="offsite_secret"]'); drawPart("offsite", offsiteHTML); }
  if (el.id === "cfgSecrets") { $("#cfgPhrase").hidden = !el.checked; if (el.checked) $("#cfgP1").focus(); }
  const file = el.id === "cfgFile" ? el.files?.[0] : undefined;
  if (file) {
    const f = file; el.value = "";
    if (f.size > 5e6) { toast("That file is too big to be a OneNAS settings file"); return; }
    f.text().then((text: string) => { S.cfgFile = { text, name: f.name, replace: false }; cfgPreview(); });
  }
  if (el.name === "cfgMode" && S.cfgFile) { S.cfgFile.replace = el.value === "replace"; cfgPreview(); }
  if (act === "actKind" || act === "actQ") { S.act[act === "actKind" ? "kind" : "q"] = el.value.trim(); guard(() => actReload()); }
  if (act === "rvSure") { const [a, b] = el.value.split("-").map(Number); S.rv.min = a; S.rv.max = b; S.rv.key = null; guard(viewReview); }
  if (act === "rvKind") { S.rv.kind = el.value; S.rv.key = null; guard(viewReview); }
  if (act === "rvSrc" || act === "rvQ") { S.rv[act === "rvSrc" ? "src" : "q"] = el.value.trim(); S.rv.key = null; guard(viewReview); }
  if (act === "bsort") { const { rest } = parseHash(); go("browse", { sort: el.value }, rest); }
  if (act === "chDays" || act === "chKind") changesChange[act](el);
  if (act) addonChange(act, el);
});

$("#qform").addEventListener("submit", e => {
  e.preventDefault(); $("#q").blur();
  const q = $<HTMLInputElement>("#q").value.trim(); const { route } = parseHash();
  route === "search" ? setParams({ q, sort: "", exact: "" }) : go("search", q ? { q } : {});
});

// Escape takes away the box that lies over the page, but not one with something that's shown only once (data-once: the recovery codes, a
// new phone's key): that one stays until its own button is pressed, as when another page opens (closeBoxes in main.ts).
document.addEventListener("keydown", e => {
  if (!pref("ui.shortcuts")) { if (e.key === "Escape") { $maybe(".modal-bg:not([data-once])")?.remove(); if ($("#pv").classList.contains("open")) closePreview(); } return; }
  if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") { e.preventDefault(); $maybe(".palette") ? closePalette() : openPalette(); return; }
  if ($maybe(".palette")) return paletteKey(e);
  if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName ?? "")) { e.preventDefault(); $("#q").focus(); }
  if (e.key === "Escape") { const pop = $maybe(".themepop"); if (pop) { pop.remove(); return; } }
  if (e.key === "Escape") { const m = $maybe(".modal-bg:not([data-once])"); if (m) m.remove(); else if ($("#pv").classList.contains("open")) closePreview(); else closeFacets(); }
});

// What this page's buttons and links do (see events.ts)
// Built on first use, not when this module loads: modules import each other in a circle (this one
// imports every page, and some pages import it back), so at load time some pages' actions aren't
// defined yet. By the first click, every module has finished loading.
const build = () => ({
  ...itemsActions, ...safetyActions, ...addonsPageActions, ...cleanupActions, ...recycleActions, ...driveActions, ...changesActions, ...offfilesActions, ...storageActions, ...prefsActions, ...menuActions, ...appsActions, ...importActions, ...searchActions, ...browseActions, ...trashActions, ...similarActions, ...photosActions, ...previewActions, ...reviewActions, ...statusActions, ...analyticsActions, ...askActions, ...homeActions, ...securityActions, ...accountsPageActions, ...profileActions, ...scanActions, ...musicActions, ...deadlinesActions, ...settingsActions, ...connectionsActions, ...updatesActions, ...appearanceActions, ...renameActions, ...mainActions, ...peopleActions, ...albumsActions, ...offlineActions, ...tasksActions, ...automationsActions, ...libraryActions, ...moveActions, ...pdfActions, ...phoneActions, ...formActions, ...checkActions, ...tipActions,
  closePv: () => closePreview(),
  // data-v carries the text itself; data-t names the element that holds it (a box or a <pre>)
  copyText: el => {
    if (el.dataset.v !== undefined) { void copyText(el.dataset.v); return; }
    const t = $maybe("#" + (el.dataset.t ?? "")); if (!t) return;
    void copyText(t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement ? t.value : t.textContent ?? "");
  },
  closeModal: el => el.closest(".modal-bg")?.remove(),
  goto: el => { location.hash = el.dataset.to ?? ""; },
  scan: () => guard(async () => { await api("/api/scan", { method: "POST" }); toast("Scan queued; the worker picks it up within a minute."); }),
  moreMenu: () => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal moremenu">${moreGroups().map(g => `${g.label ? `<h3>${esc(g.label)}</h3>` : ""}<div class="nav${g.id === "System" && !g.label ? " navlast" : ""}">${g.items.map(i => `<a href="${esc(i.href)}">${icon(i.icon)}${esc(i.label)}${i.badge}</a>`).join("")}</div>`).join("")}
      ${S.saved.length ? `<h3>Saved searches</h3><div class="saved">${S.saved.map(s => `<a href="javascript:void 0" data-act="runSaved" data-id="${s.id}">${icon("star")}${esc(s.name)}</a>`).join("")}</div>` : ""}</div>`;
    bg.onclick = e => { if (e.target === bg || tgtEl(e).closest("a[href]")) bg.remove(); };
    document.body.appendChild(bg);
  },
}) satisfies Actions;
let built: ReturnType<typeof build> | null = null;
export const A = new Proxy({}, { get: (_t, k) => (built ??= build())[k as keyof ReturnType<typeof build>] }) as ReturnType<typeof build>;
