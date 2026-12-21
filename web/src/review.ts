import type { Actions } from "./types";
import { $, $$, api, debounce, esc, fmtBytes, fmtDate, guard, toast } from "./dom";
import { thumbHTML } from "./items";
import { renderNav } from "./router";
import { ensureFolderList } from "./search";
import { S, view } from "./state";

export const RV_BY = { to: "Where they'd go", from: "Where they are now", category: "Category" };

export const rvKeyLabel = k => k === "" ? (S.rv.by === "category" ? "(no category)" : "(top folder)") : k;

// Review has two tabs: what's waiting, and what was decided (with Undo)
export const rvTabs = (tab, n) => `<div class="tabs rvtabs"><a href="javascript:void 0" data-act="rvTab" data-v="queue" class="${tab === "queue" ? "on" : ""}">Waiting${n != null ? ` <span class="badge">${n.toLocaleString()}</span>` : ""}</a><a href="javascript:void 0" data-act="rvTab" data-v="history" class="${tab === "history" ? "on" : ""}">History</a></div>`;

export const RV_STATUS = { approved: "Approved", rejected: "Rejected", failed: "Failed" };

export async function viewReviewHistory() {
  S.rvh = S.rvh || { status: "", q: "", rows: [], offset: 0 };
  if (!S.rvh.offset || !S.rvh.sel) S.rvh.sel = new Set();
  const d = await api(`/api/suggestions/history?status=${S.rvh.status}&q=${encodeURIComponent(S.rvh.q || "")}&limit=100&offset=${S.rvh.offset}`);
  S.rvh.rows = S.rvh.offset ? S.rvh.rows.concat(d.rows) : d.rows;
  S.rvh.total = d.total;
  const c = d.counts, all = Object.values(c).reduce((t, n) => t + n, 0);
  const undoable = S.rvh.rows.filter(r => r.can_undo), filtered = S.rvh.status || S.rvh.q;
  view().innerHTML = `<h2>Review</h2>${rvTabs("history", S.pending)}
    <div class="toolbar"><label class="small">Show <select data-act="rvhStatus">${[["", `All (${all.toLocaleString()})`], ["approved", `Approved (${(c.approved || 0).toLocaleString()})`], ["rejected", `Rejected (${(c.rejected || 0).toLocaleString()})`], ["failed", `Failed (${(c.failed || 0).toLocaleString()})`]].map(([v, l]) => `<option value="${v}" ${v === S.rvh.status ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <input type="search" class="rvhq" data-act="rvhQ" placeholder="Filter by folder or name" value="${esc(S.rvh.q || "")}" aria-label="Filter History by folder or name">
      <span class="muted small">Undo an approval to move the file back; undo a rejection to see the suggestion again.</span></div>
    ${undoable.length ? `<div class="rvbulk"><label class="small"><input type="checkbox" data-act="rvhAll" ${S.rvh.sel.size && undoable.every(r => S.rvh.sel.has(r.id)) ? "checked" : ""}> Select all shown</label>
      <button class="sm" data-act="rvhUndoSel" ${S.rvh.sel.size ? "" : "disabled"}>Undo selected${S.rvh.sel.size ? ` (${S.rvh.sel.size.toLocaleString()})` : ""}</button>
      <button class="sm" data-act="rvhUndoAll">Undo all ${d.total.toLocaleString()}${filtered ? " matching" : ""}</button></div>` : ""}
    <div class="list">${S.rvh.rows.length ? S.rvh.rows.map(s => `
      <div class="it" data-hid="${s.id}">
        ${s.can_undo ? `<input type="checkbox" class="rvck" data-act="rvhPick" data-id="${s.id}" aria-label="Select" ${S.rvh.sel.has(s.id) ? "checked" : ""}>` : `<span class="rvck"></span>`}
        <div class="tn" data-act="open" data-id="${s.item_id}">${thumbHTML({ id: s.item_id, kind: s.kind, ext: s.ext })}</div>
        <div class="grow"><div class="name"><a href="javascript:void 0" data-act="open" data-id="${s.item_id}">${esc((s.status === "approved" && !s.undone_at ? s.to_path : s.from_path).split("/").pop())}</a></div>
          <div class="path"><span class="rvst ${s.status}">${RV_STATUS[s.status] || esc(s.status)}</span> ${s.decided_at ? new Date(s.decided_at).toLocaleString() : ""}${s.undone_at ? ` · <span class="muted">moved back ${new Date(s.undone_at).toLocaleString()}</span>` : ""}</div>
          <div class="path" style="margin-top:4px">${esc(s.from_path)} → ${esc(s.to_path)}</div>
          ${s.error ? `<div class="err small">${esc(s.error)}</div>` : ""}</div>
        <div>${s.can_undo ? `<button class="sm" data-act="rvUndo" data-id="${s.id}" data-st="${s.status}" data-moved="${s.status === "approved" && !s.undone_at ? 1 : 0}">${s.status === "approved" && !s.undone_at ? "Undo move" : "Back to Review"}</button>` : `<span class="muted small">${s.has_pending ? "Has a newer suggestion" : ""}</span>`}</div>
      </div>`).join("") : `<div class="empty">${filtered ? "Nothing matches." : "No decisions yet."}</div>`}</div>
    ${d.rows.length === 100 ? `<div class="toolbar"><button class="sm" data-act="rvhMore">Show more</button></div>` : ""}`;
}

export function rvhBar() {
  const b = $('[data-act="rvhUndoSel"]'); if (!b) return;
  const n = S.rvh.sel.size; b.disabled = !n; b.textContent = `Undo selected${n ? ` (${n.toLocaleString()})` : ""}`;
}

// Undo many History decisions at once. rows: the ones picked (null: everything matching the filter).
export function rvhBulk(body, n, rows) {
  return guard(async () => {
    if (!n) return;
    const moves = rows ? rows.filter(r => r.status === "approved" && !r.undone_at).length
      : S.rvh.status === "approved" || !S.rvh.status ? -1 : 0;
    const what = `${n.toLocaleString()} decision${n === 1 ? "" : "s"}`;
    const msg = moves > 0 ? `Undo ${what}? ${moves.toLocaleString()} file${moves === 1 ? "" : "s"} will move back where ${moves === 1 ? "it was" : "they were"}, and everything goes back in Review.`
      : moves < 0 ? `Undo ${what}? Approved files move back where they were, and everything goes back in Review.`
      : `Put ${what} back in Review?`;
    if (!confirm(msg)) return;
    toast("Undoing…");
    const r = await api("/api/suggestions/undo", { method: "POST", body: JSON.stringify(body) });
    toast(`${r.done.toLocaleString()} back in Review${r.moved_back ? `, ${r.moved_back.toLocaleString()} moved back` : ""}${r.skipped ? `. ${r.skipped.toLocaleString()} skipped (${r.why[0].reason})` : ""}.`);
    S.pending = (S.pending || 0) + r.done; renderNav("review");
    S.rvh.offset = 0; S.rvh.sel = new Set(); viewReviewHistory();
  });
}

// Review's filters, as sent to the API (a saved view stores the same things)
export const RV_SURE = [["0-1", "Any confidence"], ["0.7-1", "70%+ sure"], ["0.8-1", "80%+ sure"], ["0.9-1", "90%+ sure"], ["0-0.7", "Under 70% sure"], ["0-0.5", "Under 50% sure"]];

export const RV_KIND = [["", "All types"], ["document", "Documents"], ["image", "Photos"], ["video", "Videos"], ["other", "Other"]];

export const rvFilt = () => ({ min_conf: S.rv.min, max_conf: S.rv.max, kind: S.rv.kind, src: S.rv.src, q: S.rv.q });

export const rvQS = (by = true) => Object.entries({ ...(by ? { by: S.rv.by } : {}), ...rvFilt() }).map(([k, v]) => `${k}=${encodeURIComponent(v ?? "")}`).join("&");

export const rvFiltered = () => S.rv.min > 0 || S.rv.max < 1 || S.rv.kind || S.rv.src || S.rv.q;

export const rvViewMatch = v => (v.by || "to") === S.rv.by && (v.min || 0) === S.rv.min && (v.max ?? 1) === S.rv.max && (v.kind || "") === S.rv.kind && (v.src || "") === S.rv.src && (v.q || "") === S.rv.q;

export function rvWhy(s) {
  const rule = /^Rule: /.test(s.reason || "");
  const facts = [s.correspondent, s.doc_type].filter(Boolean).map(esc).join(" · ");
  return `<div class="rvwhy"><span class="rvsrc ${rule ? "rule" : ""}">${rule ? "Rule" : "AI"}</span>
    <span>${rule ? `Matched rule <a href="#/rules">${esc(s.reason.slice(6))}</a>` : esc(s.reason || "No reason given")}${!rule && facts ? ` <span class="muted">(${facts})</span>` : ""}</span>
    <span class="rvconf ${s.confidence < 0.7 ? "low" : ""}">${(s.confidence * 100).toFixed(0)}% sure</span></div>`;
}

// "Always file files like this in <folder>?" shown in place of a Review row
export async function rvRulePrompt(id, folder, row, done) {
  if (!row) return;
  let p;
  try { p = await api(`/api/suggestions/${id}/rule?folder=${encodeURIComponent(folder)}`); }
  catch (e) { if (done) row.remove(); else toast(e.message); return; }
  row.classList.add("rvlearn"); if (done) row.dataset.done = "1";
  row.innerHTML = `<div class="grow">${done ? "<b>Moved.</b> " : ""}Always file <b>${esc(p.describe)}</b> in <b>${esc(p.folder)}</b>?
      <div class="small muted">${p.waiting ? `${p.waiting.toLocaleString()} more waiting in Review would go there too. ` : ""}You can change or delete it in Rules.</div></div>
    <div class="row"><button class="sm primary" data-act="rvMakeRule" data-id="${id}" data-folder="${esc(p.folder)}">Make a rule</button><button class="sm" data-act="rvLearnNo">${done ? "No thanks" : "Cancel"}</button></div>`;
}

export async function viewReview() {
  S.rv = { by: "to", min: 0, max: 1, kind: "", src: "", q: "", key: null, tab: "queue", ...(S.rv || {}) };
  if (S.rv.tab === "history") return viewReviewHistory();
  const q = rvQS();
  const [g, rows, views] = await Promise.all([api(`/api/suggestions/groups?${q}`),
    api(S.rv.key !== null ? `/api/suggestions?${q}&key=${encodeURIComponent(S.rv.key)}&limit=500` : `/api/suggestions?${rvQS(false)}&limit=200`),
    S.rvViews ? Promise.resolve(S.rvViews) : api("/api/review/views")]);
  S.rvViews = views;
  S.pending = g.total; renderNav("review");
  const shown = g.groups.reduce((t, x) => t + x.n, 0), active = views.find(rvViewMatch);
  view().innerHTML = `<h2>Review</h2>${rvTabs("queue", g.total)}
    <div class="rvviews"><button class="chip ${!rvFiltered() && S.rv.by === "to" ? "on" : ""}" data-act="rvView" data-i="-1">Everything</button>
      ${views.map((v, i) => `<span class="chip ${v === active ? "on" : ""}"><a href="javascript:void 0" data-act="rvView" data-i="${i}">${esc(v.name)}</a><button class="x" data-act="rvViewDel" data-i="${i}" aria-label="Delete view ${esc(v.name)}">×</button></span>`).join("")}
      ${rvFiltered() && !active ? `<button class="chip add" data-act="rvViewSave">+ Save this view</button>` : ""}</div>
    <div class="toolbar rvfilters"><label class="small">Group by <select data-act="rvBy">${Object.entries(RV_BY).map(([k, v]) => `<option value="${k}" ${k === S.rv.by ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <select data-act="rvSure" aria-label="Confidence">${RV_SURE.map(([v, l]) => `<option value="${v}" ${v === `${S.rv.min}-${S.rv.max}` ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select data-act="rvKind" aria-label="Type">${RV_KIND.map(([v, l]) => `<option value="${v}" ${v === S.rv.kind ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input type="search" data-act="rvSrc" placeholder="In folder…" value="${esc(S.rv.src)}" aria-label="Only files in a folder">
      <input type="search" data-act="rvQ" placeholder="Name contains…" value="${esc(S.rv.q)}" aria-label="Only names containing"></div>
    <div class="toolbar"><span class="muted small">${g.total.toLocaleString()} waiting${rvFiltered() ? ` · ${shown.toLocaleString()} match these filters` : ""}. Nothing moves until you approve it, and every move can be undone in History.</span>
      ${shown ? `<button class="sm right" data-act="rvEverything">Approve all ${shown.toLocaleString()} shown</button>` : ""}</div>
    ${g.groups.length ? `<div class="card rvgroups"><table>${g.groups.map(x => `<tr class="${x.key === S.rv.key ? "on" : ""}">
        <td><a href="javascript:void 0" data-act="rvShow" data-k="${esc(x.key)}"><b>${esc(rvKeyLabel(x.key))}</b></a><div class="muted small">${esc((x.examples || []).join(", "))}</div></td>
        <td class="small">${x.n.toLocaleString()} file${x.n === 1 ? "" : "s"}<div class="muted">${Math.round(x.avg_conf * 100)}% sure</div></td>
        <td class="rvact"><div class="row" style="justify-content:flex-end"><button class="sm primary" data-act="rvGroup" data-v="approve" data-k="${esc(x.key)}" data-n="${x.n}">Approve ${x.n.toLocaleString()}</button><button class="sm" data-act="rvGroup" data-v="reject" data-k="${esc(x.key)}" data-n="${x.n}">Reject</button></div></td></tr>`).join("")}</table>
      ${g.groups.length >= 200 ? '<div class="muted small">Showing the 200 biggest groups.</div>' : ""}</div>` : ""}
    <div class="toolbar"><b>${S.rv.key !== null ? `${esc(rvKeyLabel(S.rv.key))} <a class="small" href="javascript:void 0" data-act="rvShow" data-k="__all__">show all</a>` : `Most confident first${g.total > rows.length ? ` (top ${rows.length})` : ""}`}</b>
      <button class="sm" data-act="rvAll">Select all</button><button class="sm primary" data-act="rvBulk" data-v="approve">Approve selected</button><button class="sm" data-act="rvBulk" data-v="reject">Reject selected</button></div>
    <div class="list">${rows.length ? rows.map(s => `
      <div class="it" data-sid="${s.id}">
        <input type="checkbox" class="ck rvck" value="${s.id}">
        <div class="tn" data-act="open" data-id="${s.item_id}">${thumbHTML({ id: s.item_id, kind: s.kind, ext: s.ext })}</div>
        <div class="grow"><div class="name"><a href="javascript:void 0" data-act="open" data-id="${s.item_id}">${esc(s.from_path.split("/").pop())}</a></div>
          ${s.summary ? `<div class="sum">${esc(s.summary)}</div>` : ""}
          <div class="path" style="margin-top:6px">From ${esc(s.from_path)}</div>
          <div class="row" style="margin-top:4px"><span class="small muted">To</span><input class="grow rvto" data-id="${s.id}" data-orig="${esc(s.to_path)}" value="${esc(s.to_path)}" list="folderlist"></div>
          ${rvWhy(s)}</div>
        <div class="row wrap" style="flex-direction:column"><button class="sm primary" data-act="rvOne" data-v="approve" data-id="${s.id}">Approve</button><button class="sm" data-act="rvOne" data-v="reject" data-id="${s.id}">Reject</button>
          <button class="sm ghost" data-act="rvRule" data-id="${s.id}" title="Always file files like this here">Make a rule</button></div>
      </div>`).join("") : `<div class="empty">Nothing waiting for review.</div>`}</div>`;
  ensureFolderList();
}

export async function viewDupes() {
  const d = await api("/api/duplicates?limit=100");
  view().innerHTML = `<h2>Duplicates</h2>
    <div class="card"><b>${d.total_groups.toLocaleString()}</b> sets of identical files · <b>${fmtBytes(d.total_wasted)}</b> reclaimable.
      <div class="small muted" style="margin-top:4px">Extra copies move to a <code>_to_delete</code> folder in your share. Nothing is deleted. Empty that folder yourself when you're sure, or undo from History.</div></div>
    ${d.groups.length ? `<div class="toolbar"><button class="sm" data-act="dupAuto">Keep oldest copy in every set below</button></div>` : ""}
    <div id="dgroups">${d.groups.map(g => `
      <div class="card dgroup" data-hash="${esc(g.hash)}">
        <div class="row"><b>${g.copies} copies</b><span class="muted">${fmtBytes(g.size)} each</span><button class="sm right" data-act="dupResolve" data-hash="${esc(g.hash)}">Move extras to _to_delete</button></div>
        ${g.files.map((f, i) => `<label class="row" style="margin-top:6px"><input type="radio" name="k-${esc(g.hash)}" value="${f.id}" ${i === 0 ? "checked" : ""}>
          <span class="grow path" style="color:var(--ink)">${esc(f.path)}</span><span class="small muted">${fmtDate(f.mtime)}</span>
          <a href="javascript:void 0" class="small" data-act="open" data-id="${f.id}">view</a></label>`).join("")}
        <div class="small muted" style="margin-top:6px">The selected copy is kept.</div>
      </div>`).join("") || `<div class="empty">No duplicates found (files are hashed as they're processed).</div>`}</div>`;
  S.dupes = Object.fromEntries(d.groups.map(g => [g.hash, g]));
}

export async function resolveGroup(hash) {
  const g = S.dupes[hash]; const keep = Number($<HTMLInputElement>(`input[name="k-${CSS.escape(hash)}"]:checked`).value);
  const res = await api("/api/duplicates/resolve", { method: "POST", body: { keep_id: keep, remove_ids: g.files.map(f => f.id).filter(id => id !== keep) } });
  $(`.dgroup[data-hash="${CSS.escape(hash)}"]`)?.remove();
  return res;
}

export async function viewRules() {
  const rows = await api("/api/rules");
  const desc = r => {
    const what = r.match_type === "ext" ? `extension is ${esc(r.pattern)}` : `${{ any: "name, path or text", name: "name", path: "path", text: "text" }[r.field]} ${r.match_type === "regex" ? "matches" : "contains"} <b>${esc(r.pattern)}</b>`;
    const then = [r.set_category && `category <b>${esc(r.set_category)}</b>`, r.add_tags.length && `tags ${r.add_tags.map(t => "#" + esc(t)).join(" ")}`, r.target_folder && `file into <b>${esc(r.target_folder)}</b>`].filter(Boolean).join(", ");
    return `If ${what} → ${then || "nothing"}`;
  };
  view().innerHTML = `<h2>Filing rules</h2>
    <div class="toolbar"><button class="primary" data-act="ruleEdit">New rule</button><span class="muted small">Rules run before the AI and win over it. Moves still wait in Review.</span></div>
    ${rows.map(r => `<div class="card"><div class="row wrap">
      <button class="toggle ${r.enabled ? "on" : ""}" data-act="ruleToggle" data-id="${r.id}" aria-label="Enabled"></button>
      <b class="grow">${esc(r.name)}</b>
      <button class="sm" data-act="ruleApply" data-id="${r.id}">Apply to existing files</button><button class="sm" data-act="ruleEdit" data-id="${r.id}">Edit</button><button class="sm danger" data-act="ruleDel" data-id="${r.id}">Delete</button></div>
      <div class="small" style="margin-top:6px">${desc(r)}</div></div>`).join("") || `<div class="empty">No rules yet. Example: if the text contains "electric company", file into Bills/Utilities and tag #utility.</div>`}`;
  S.rules = Object.fromEntries(rows.map(r => [r.id, r]));
}

export function ruleForm(r = {}) {
  ensureFolderList();
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<form class="modal" id="rform"><h2>${r.id ? "Edit rule" : "New rule"}</h2>
    <div class="field"><label>Name</label><input name="name" value="${esc(r.name || "")}" placeholder="Electric bills" required></div>
    <div class="grid2"><div class="field"><label>Look in</label><select name="field">${[["any", "Name, path or text"], ["name", "File name"], ["path", "Folder path"], ["text", "Document text"]].map(([v, l]) => `<option value="${v}" ${r.field === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label>Match</label><select name="match_type">${[["contains", "Contains"], ["regex", "Regex"], ["ext", "File extension(s)"]].map(([v, l]) => `<option value="${v}" ${r.match_type === v ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>
    <div class="field"><label>Pattern</label><input name="pattern" value="${esc(r.pattern || "")}" placeholder="power company   ·   or   pdf, docx" required></div>
    <div class="grid2"><div class="field"><label>Set category</label><select name="set_category"><option value="">(leave as is)</option>${S.cfg.categories.map(c => `<option ${r.set_category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></div>
      <div class="field"><label>Add tags (comma separated)</label><input name="add_tags" value="${esc((r.add_tags || []).join(", "))}" placeholder="utility, bills"></div></div>
    <div class="field"><label>File into folder (optional, goes to Review)</label><input name="target_folder" list="folderlist" value="${esc(r.target_folder || "")}" placeholder="Bills/Utilities"></div>
    <div class="field"><label>Priority (lower runs first)</label><input name="priority" type="number" value="${r.priority || 100}"></div>
    <div class="note small" id="rtest">Type a pattern to see how many files match.</div>
    <div class="actions" style="justify-content:flex-end"><button type="button" data-m="cancel">Cancel</button><button class="primary">Save rule</button></div></form>`;
  document.body.appendChild(bg);
  const form = $("#rform");
  const body = () => { const f = new FormData(form); const o = Object.fromEntries(f); o.add_tags = (o.add_tags || "").split(",").map(s => s.trim()).filter(Boolean); o.enabled = r.enabled ?? true; return o; };
  const test = debounce(async () => {
    if (!form.pattern.value.trim()) return;
    try {
      const t = await api("/api/rules/test", { method: "POST", body: body() });
      $("#rtest").innerHTML = `Matches <b>${t.matched.toLocaleString()}</b> files${t.sample.length ? `<div class="sample">${t.sample.map(s => esc(s.path)).join("<br>")}</div>` : ""}`;
    } catch (e) { $("#rtest").innerHTML = `<span class="err">${esc(e.message)}</span>`; }
  }, 400);
  form.oninput = test; test();
  bg.onclick = e => { if (e.target === bg || e.target.dataset.m === "cancel") bg.remove(); };
  form.onsubmit = async e => {
    e.preventDefault();
    await guard(async () => {
      await api(r.id ? `/api/rules/${r.id}` : "/api/rules", { method: r.id ? "PUT" : "POST", body: body() });
      bg.remove(); toast("Rule saved. It applies to newly tagged files; use Apply to run it on existing ones."); viewRules();
    });
  };
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  addExclude: el => { const t = $("#excl"); const cur = t.value.split(",").map(x => x.trim()).filter(Boolean); if (!cur.includes(el.dataset.v)) cur.push(el.dataset.v); t.value = cur.join(", "); el.remove(); },
  rvAll: () => $$(".rvck").forEach(c => c.checked = true),
  rvTab: el => { S.rv.tab = el.dataset.v; if (S.rvh) S.rvh.offset = 0; viewReview(); },
  rvhMore: () => { S.rvh.offset += 100; viewReviewHistory(); },
  rvhUndoSel: () => rvhBulk({ ids: [...S.rvh.sel] }, S.rvh.sel.size, S.rvh.rows.filter(r => S.rvh.sel.has(r.id))),
  rvhUndoAll: () => rvhBulk({ filter: { status: S.rvh.status, q: S.rvh.q || "" } }, S.rvh.total, null),
  rvUndo: el => guard(async () => {
    const moved = el.dataset.moved === "1";
    if (moved && !confirm("Move this file back where it was and put the suggestion back in Review?")) return;
    const r = await api(`/api/suggestions/${el.dataset.id}/undo`, { method: "POST" });
    toast(r.result === "moved back and back in Review" ? "Moved back. It's waiting in Review again." : "It's waiting in Review again.");
    S.pending = (S.pending || 0) + 1; renderNav("review");
    S.rvh.offset = 0; viewReviewHistory();
  }),
  rvShow: el => { S.rv.key = el.dataset.k === "__all__" || S.rv.key === el.dataset.k ? null : el.dataset.k; viewReview(); },
  rvGroup: async el => {
    const v = el.dataset.v, n = Number(el.dataset.n), k = el.dataset.k;
    const what = `${n.toLocaleString()} file${n === 1 ? "" : "s"} in "${rvKeyLabel(k)}"${rvFiltered() ? " (matching your filters)" : ""}`;
    if (!confirm(v === "approve" ? `Move ${what} to their suggested locations? You can undo each move in History.` : `Reject the suggestions for ${what}?`)) return;
    await guard(async () => {
      const r = await api("/api/suggestions/bulk", { method: "POST", body: { action: v, group: { by: S.rv.by, key: k, ...rvFilt() } } });
      toast(`${v === "approve" ? "Moved" : "Rejected"} ${r.done.length.toLocaleString()}${r.failed.length ? `, ${r.failed.length} couldn't be` : ""}`, 5000);
      if (r.failed.length) alert(`${r.failed.length} failed:\n` + r.failed.slice(0, 20).map(f => f.error).join("\n"));
      if (S.rv.key === k) S.rv.key = null;
      viewReview();
    });
  },
  rvEverything: async () => {
    const n = $$(".rvgroups [data-act=rvGroup][data-v=approve]").reduce((t, b) => t + Number(b.dataset.n), 0);
    if (!confirm(`Move all ${n.toLocaleString()} files shown${rvFiltered() ? " (matching your filters)" : ""} to their suggested locations? You can undo each move in History.`)) return;
    await guard(async () => {
      const r = await api("/api/suggestions/bulk", { method: "POST", body: { action: "approve", group: { all: true, ...rvFilt() } } });
      toast(`Moved ${r.done.length.toLocaleString()}${r.failed.length ? `, ${r.failed.length} couldn't be` : ""}`, 5000);
      S.rv.key = null; viewReview();
    });
  },
  rvOne: async el => {
    const id = el.dataset.id, v = el.dataset.v;
    await guard(async () => {
      const to = $(`.rvto[data-id="${id}"]`), dir = p => p.replace(/\/?[^/]*$/, "");
      if (v === "approve") await api(`/api/suggestions/${id}/approve`, { method: "POST", body: { to_path: to.value } });
      else await api(`/api/suggestions/${id}/reject`, { method: "POST" });
      S.pending = Math.max(0, S.pending - 1); renderNav("review");
      toast(v === "approve" ? "Moved" : "Rejected");
      // a corrected folder: offer to make it a rule, so the next ones go there by themselves
      const row = $(`[data-sid="${id}"]`);
      if (v === "approve" && dir(to.value) !== dir(to.dataset.orig)) await rvRulePrompt(id, dir(to.value), row, true);
      else row?.remove();
    });
  },
  rvRule: el => guard(() => rvRulePrompt(el.dataset.id, $<HTMLInputElement>(`.rvto[data-id="${el.dataset.id}"]`).value.replace(/\/?[^/]*$/, ""), $(`[data-sid="${el.dataset.id}"]`), false)),
  rvMakeRule: el => guard(async () => {
    const r = await api(`/api/suggestions/${el.dataset.id}/rule`, { method: "POST", body: { folder: el.dataset.folder } });
    toast(`Rule made: ${r.name}.${r.retargeted ? ` ${r.retargeted.toLocaleString()} waiting now go there too.` : ""}`, 5000);
    viewReview();
  }),
  rvLearnNo: el => { const row = el.closest(".it"); if (row.dataset.done) row.remove(); else viewReview(); },
  rvView: el => {
    const i = Number(el.dataset.i), v = i < 0 ? {} : S.rvViews[i];
    S.rv = { ...S.rv, by: v.by || "to", min: v.min || 0, max: v.max ?? 1, kind: v.kind || "", src: v.src || "", q: v.q || "", key: null };
    viewReview();
  },
  rvViewSave: () => guard(async () => {
    const name = (prompt("Name this view", [RV_KIND.find(k => k[0] === S.rv.kind && k[0])?.[1], S.rv.src && `in ${S.rv.src}`, S.rv.max < 1 && `under ${Math.round(S.rv.max * 100)}%`, S.rv.min > 0 && `${Math.round(S.rv.min * 100)}%+`, S.rv.q && `"${S.rv.q}"`].filter(Boolean).join(" ") || "My view") || "").trim();
    if (!name) return;
    S.rvViews = await api("/api/review/views", { method: "PUT", body: [...S.rvViews, { name, by: S.rv.by, min: S.rv.min, max: S.rv.max, kind: S.rv.kind, src: S.rv.src, q: S.rv.q }] });
    viewReview();
  }),
  rvViewDel: el => guard(async () => {
    const v = S.rvViews[Number(el.dataset.i)]; if (!confirm(`Delete the view "${v.name}"? Nothing waiting changes.`)) return;
    S.rvViews = await api("/api/review/views", { method: "PUT", body: S.rvViews.filter(x => x !== v) });
    viewReview();
  }),
  rvBulk: async el => {
    const ids = $$(".rvck:checked").map(c => Number(c.value)); if (!ids.length) return;
    if (el.dataset.v === "approve" && !confirm(`Move ${ids.length} file(s) to their suggested locations?`)) return;
    await guard(async () => {
      const r = await api("/api/suggestions/bulk", { method: "POST", body: { action: el.dataset.v, ids } });
      if (r.failed.length) alert(`${r.failed.length} failed:\n` + r.failed.map(f => f.error).join("\n"));
      viewReview();
    });
  },
  dupResolve: el => guard(async () => { const r = await resolveGroup(el.dataset.hash); toast(`Moved ${r.moved.length} file(s) to _to_delete`); }),
  dupAuto: async () => {
    const hashes = $$(".dgroup").map(g => g.dataset.hash); if (!hashes.length) return;
    if (!confirm(`Keep the oldest copy in ${hashes.length} sets and move the rest to _to_delete?`)) return;
    let n = 0;
    for (const h of hashes) { const radios = $$(`input[name="k-${CSS.escape(h)}"]`); radios[0].checked = true; const r = await resolveGroup(h).catch(() => null); if (r) n += r.moved.length; }
    toast(`Moved ${n} extra copies to _to_delete`);
  },
  ruleEdit: el => ruleForm(el.dataset.id ? S.rules[el.dataset.id] : {}),
  ruleToggle: el => guard(async () => { const r = S.rules[el.dataset.id]; await api(`/api/rules/${r.id}`, { method: "PUT", body: { ...r, enabled: !r.enabled } }); viewRules(); }),
  ruleDel: el => guard(async () => { if (!confirm("Delete this rule?")) return; await api(`/api/rules/${el.dataset.id}`, { method: "DELETE" }); viewRules(); }),
} satisfies Actions;
