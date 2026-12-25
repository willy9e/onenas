import type { Actions } from "./types";
import { $, api, errText, esc, guard, ls, tgtEl, toast } from "./dom";
import { updateBulk } from "./items";
import { render } from "./router";
import { S } from "./state";

export const RENAME_PRESETS = ["{date} {from} {type}", "{date} {title}", "{year}-{month} {name}", "{folder} {n:3}"];

/** /api/rename/preview: the new name of each file, and the {tokens} a pattern can use */
interface RenamePreview { tokens: Record<string, string>; changes: number; rows: { id: number; from: string; to: string | null; error: string | null; same?: boolean }[] }

export function openRename(ids: number[]) {
  if (!ids.length) return;
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal rnm" style="max-width:820px"><h3 style="margin-top:0">Rename ${ids.length.toLocaleString()} file${ids.length === 1 ? "" : "s"}</h3>
    <div class="field"><label>New name</label><input id="rnpat" value="${esc(ls("renamePattern") || RENAME_PRESETS[0])}" autocomplete="off" spellcheck="false">
      <div class="small muted" style="margin-top:4px">Files stay in their folders and keep their extension. Click to add:</div>
      <div class="chips" id="rntok" style="margin-top:6px"></div>
      <div class="small muted" style="margin-top:8px">Or start from: ${RENAME_PRESETS.map(p => `<a href="javascript:void 0" data-p="${esc(p)}" class="rnpre">${esc(p)}</a>`).join(" · ")}</div></div>
    <div id="rnprev" class="rnprev"><div class="muted small">Working out the new names…</div></div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button data-act="closeModal">Cancel</button><button class="primary" id="rngo" disabled>Rename</button></div></div>`;
  bg.onclick = e => { if (e.target === bg) bg.remove(); };
  document.body.appendChild(bg);
  const pat = $<HTMLInputElement>("#rnpat");
  let t: ReturnType<typeof setTimeout> | undefined;
  // The names come a moment after the typing. By then more may be typed, or this window may be closed and another one open for
  // other files: what came for these isn't shown there, as if it were what its button does
  // Until they have come its button waits: pressed at once it gave names other than the ones that stood there
  const refresh = () => { clearTimeout(t); $<HTMLInputElement>("#rngo", bg).disabled = true; t = setTimeout(async () => {
    const p = pat.value, late = () => p !== pat.value || !bg.isConnected; if (late()) return;
    try {
      const r = await api<RenamePreview>("/api/rename/preview", { method: "POST", body: { ids, pattern: p } });
      if (late()) return;
      $("#rntok").innerHTML = Object.entries(r.tokens).map(([k, d]) => `<button class="chip" data-tok="${k}" title="${esc(d)}">{${k}}</button>`).join("");
      $("#rnprev").innerHTML = `<div class="small" style="margin-bottom:6px"><b>${r.changes.toLocaleString()}</b> of ${r.rows.length.toLocaleString()} will change${r.rows.some(x => x.error) ? `, ${r.rows.filter(x => x.error).length} skipped` : ""}. You can undo the whole rename in History.</div>
        <div class="tablewrap"><table class="small"><tr><th>Now</th><th>Becomes</th></tr>${r.rows.slice(0, 200).map(x => `<tr><td>${esc(x.from.split("/").pop())}</td><td>${x.error ? `<span class="muted">skipped: ${esc(x.error)}</span>` : x.same ? '<span class="muted">no change</span>' : `<b>${esc((x.to ?? "").split("/").pop())}</b>`}</td></tr>`).join("")}</table></div>
        ${r.rows.length > 200 ? `<div class="muted small">…and ${r.rows.length - 200} more</div>` : ""}`;
      $<HTMLInputElement>("#rngo").disabled = !r.changes; $("#rngo").textContent = r.changes ? `Rename ${r.changes.toLocaleString()}` : "Rename";
    } catch (e) { if (late()) return; $("#rnprev").innerHTML = `<div class="err small">${esc(errText(e))}</div>`; $<HTMLInputElement>("#rngo").disabled = true; }
  }, 200); };
  pat.oninput = refresh;
  bg.addEventListener("click", e => {
    const tok = tgtEl(e).closest<HTMLElement>("[data-tok]"), pre = tgtEl(e).closest<HTMLElement>(".rnpre");
    if (tok) { const i = pat.selectionStart ?? pat.value.length; pat.value = pat.value.slice(0, i) + `{${tok.dataset.tok}}` + pat.value.slice(pat.selectionEnd ?? i); pat.focus(); refresh(); }
    if (pre) { pat.value = pre.dataset.p ?? ""; refresh(); }
  });
  $("#rngo").onclick = () => guard(async () => {
    const r = await api<{ done: number; skipped: { id: number; reason: string }[] }>("/api/rename/apply", { method: "POST", body: { ids, pattern: pat.value } });
    ls("renamePattern", pat.value); bg.remove();
    toast(`Renamed ${r.done.toLocaleString()}${r.skipped.length ? `, ${r.skipped.length} skipped` : ""}. Undo it in History.`, 5000);
    S.sel.clear(); updateBulk(); render();
  });
  refresh(); pat.focus(); pat.select();
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  bulkRename: () => openRename([...S.sel]),
} satisfies Actions;
