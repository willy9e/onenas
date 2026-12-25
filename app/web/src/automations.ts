// Automations: when a file arrives that matches, do these things (automations.py). And reminders in a
// file's details.
import type { Actions, Automation, Reminder } from "./types";
import { $, $maybe, api, debounce, errText, esc, field, fmtDate, fmtDateTime, guard, icon, need, toast } from "./dom";
import { ensureFolderList } from "./search";
import { stillOpen } from "./preview";
import { S, onPage, view } from "./state";

let list: Automation[] = [];
const WHERE: Record<string, string> = { any: "name, folder or text", name: "name", path: "folder path", text: "text" };

function sentence(a: Pick<Automation, "match" | "actions">) {
  const m = a.match, x = a.actions;
  const when = [m.pattern && (m.match_type === "ext" ? `is a <b>${esc(m.pattern)}</b> file` : `has “<b>${esc(m.pattern)}</b>” in its ${WHERE[m.field]}`), m.folder && `is in <b>${esc(m.folder)}</b>`, m.category && `is tagged <b>${esc(m.category)}</b> by the AI`].filter(Boolean).join(" and ");
  const then = [x.folder && `${x.review ? "suggest moving it to" : "move it to"} <b>${esc(x.folder)}</b>`, x.category && `set its category to <b>${esc(x.category)}</b>`, x.add_tags?.length && `tag it ${x.add_tags.map(t => "#" + esc(t)).join(" ")}`,
    x.remind_before != null && `remind me <b>${x.remind_before} days</b> before it ends`, x.remind_after != null && `remind me after <b>${x.remind_after} days</b>`, x.notify && "send me an alert"].filter(Boolean).join(", ");
  return `When a file arrives that ${when}: ${then}.`;
}

export async function viewAutomations() {
  const here = onPage("automations"), now = await api<Automation[]>("/api/automations");
  if (!here()) return;
  list = now;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Automations</h2><span class="right"><button class="primary" data-act="auNew">New automation</button></span></div>
    <p class="muted small">When a file arrives, OneNAS does these by itself, once its text has been read. Unlike filing rules, they don't wait for the AI. Moves are in History, where you can undo them.</p>
    ${list.map((a, i) => `<div class="card"><div class="row wrap"><button class="toggle ${a.enabled ? "on" : ""}" data-act="auToggle" data-i="${i}" aria-label="${a.enabled ? "Turn off" : "Turn on"}"></button><b class="grow auname">${esc(a.name)}</b>
        <button class="sm" data-act="auRun" data-i="${i}" ${a.enabled ? "" : 'disabled title="Turn it on first"'}>Run on files already here</button><button class="sm" data-act="auEdit" data-i="${i}">Edit</button><button class="sm danger" data-act="auDel" data-i="${i}">Delete</button></div>
      <div class="small" style="margin-top:6px">${sentence(a)}</div>
      ${a.times ? `<details class="small" style="margin-top:8px"><summary class="muted">Done ${a.times.toLocaleString()} time${a.times === 1 ? "" : "s"}, last ${fmtDateTime(a.recent[0]?.at)}</summary>${a.recent.map(r => `<div class="row" style="padding:4px 0"><a href="javascript:void 0" data-act="open" data-id="${r.id}" class="ellip">${esc(r.name)}</a><span class="muted">${esc(r.said)}</span></div>`).join("")}</details>` : `<div class="small muted" style="margin-top:6px">Hasn't run yet.</div>`}</div>`).join("")
      || `<div class="empty">None yet. Some ideas:<div class="row wrap" style="justify-content:center;margin-top:12px">${IDEAS.map((x, i) => `<button class="sm" data-act="auIdea" data-i="${i}">${esc(x.name)}</button>`).join("")}</div></div>`}`;
}

type Draft = Pick<Automation, "name" | "match" | "actions"> & { id?: number; enabled?: boolean };
const M = { field: "any" as const, match_type: "contains" as const, pattern: "", folder: "", category: "" };
const IDEAS: Draft[] = [
  { name: "Remind me before a lease ends", match: { ...M, field: "text", pattern: "lease agreement" }, actions: { add_tags: ["lease"], remind_before: 60, notify: true, note: "Decide on the renewal" } },
  { name: "File bank statements by year", match: { ...M, field: "text", pattern: "account statement" }, actions: { folder: "Finance/Statements/{year}", add_tags: ["statement"] } },
  { name: "Tell me when a file lands in the inbox", match: { ...M, folder: "Inbox" }, actions: { notify: true } },
];

function form(a: Draft) {
  ensureFolderList();
  const m = a.match, x = a.actions, opt = (l: [string, string][], v: string) => l.map(([k, t]) => `<option value="${k}" ${k === v ? "selected" : ""}>${t}</option>`).join(""), cats = (v: string, none: string) => `<option value="">${none}</option>${S.cfg.categories.map(c => `<option ${c === v ? "selected" : ""}>${esc(c)}</option>`).join("")}`;
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<form class="modal" id="auf"><h2>${a.id ? "Edit automation" : "New automation"}</h2><div class="field"><label>Name</label><input name="name" value="${esc(a.name)}" maxlength="100" placeholder="Leases" required></div>
    <h3>When a file arrives that…</h3>
    <div class="grid2"><div class="field"><label>Look in its</label><select name="field">${opt([["any", "Name, folder or text"], ["name", "Name"], ["path", "Folder path"], ["text", "Text"]], m.field)}</select></div>
      <div class="field"><label>Match</label><select name="match_type">${opt([["contains", "Contains"], ["ext", "File type"], ["regex", "Regex"]], m.match_type)}</select></div></div>
    <div class="field"><label>Words (or types, like pdf, docx)</label><input name="pattern" value="${esc(m.pattern)}" placeholder="lease agreement"></div>
    <div class="grid2"><div class="field"><label>And is in this folder (optional)</label><input name="mfolder" list="folderlist" value="${esc(m.folder)}" placeholder="Inbox"></div>
      <div class="field"><label>And the AI says it's (optional)</label><select name="mcat">${cats(m.category, "Anything")}</select></div></div>
    <div class="note small" id="autest"></div>
    <h3>Do this</h3>
    <div class="grid2"><div class="field"><label>Move it to</label><input name="folder" list="folderlist" value="${esc(x.folder ?? "")}" placeholder="Leave it where it is"></div>
      <div class="field"><label>How</label><select name="review">${opt([["", "Move it right away"], ["1", "Ask me first, in Review"]], x.review ? "1" : "")}</select></div></div>
    <p class="small muted" style="margin-top:-6px"><code>{year}</code> and <code>{month}</code> in the folder become the document's date.</p>
    <div class="grid2"><div class="field"><label>Set its category</label><select name="category">${cats(x.category ?? "", "Leave as is")}</select></div>
      <div class="field"><label>Add tags (comma separated)</label><input name="add_tags" value="${esc((x.add_tags ?? []).join(", "))}"></div>
      <div class="field"><label>Remind me this many days before it ends</label><input name="remind_before" type="number" min="0" max="3650" value="${x.remind_before ?? ""}" placeholder="No reminder"></div>
      <div class="field"><label>Remind me this many days after it arrives</label><input name="remind_after" type="number" min="0" max="3650" value="${x.remind_after ?? ""}" placeholder="No reminder"></div></div>
    <div class="field"><label>What the reminder or alert says (optional)</label><input name="note" maxlength="200" value="${esc(x.note ?? "")}" placeholder="Send the renewal letter"></div>
    <label class="row"><input type="checkbox" name="notify" ${x.notify ? "checked" : ""}> Send me an alert when it happens</label>
    <div class="actions" style="justify-content:flex-end"><button type="button" data-m="x">Cancel</button><button class="primary">Save</button></div></form>`;
  document.body.appendChild(bg);
  const f = $<HTMLFormElement>("#auf");
  const read = () => { const d = Object.fromEntries(new FormData(f)) as Record<string, string>; return { name: d.name, enabled: a.enabled ?? true, match: { field: d.field, match_type: d.match_type, pattern: d.pattern, folder: d.mfolder, category: d.mcat },
    actions: { folder: d.folder, review: d.review === "1", category: d.category, add_tags: d.add_tags.split(","), remind_before: d.remind_before, remind_after: d.remind_after, note: d.note, notify: d.notify === "on" } }; };
  // As in a rule's form (ruleForm in review.ts): by the time the NAS has counted, this form may be closed, another one open in its
  // place, or more typed. The line is this form's own, and gets the newest count only
  let asked = 0;
  const test = debounce(async () => { const n = ++asked, b = read(), t = $("#autest", f), late = () => n !== asked || !f.isConnected; if (late()) return;
    if (!b.match.pattern.trim() && !b.match.folder.trim() && !b.match.category) { t.textContent = "Say which files it's for."; return; }
    try { const r = await api<{ matched: number; sample: { path: string }[] }>("/api/automations/test", { method: "POST", body: b }); if (late()) return;
      t.innerHTML = `<b>${r.matched.toLocaleString()}</b> file${r.matched === 1 ? "" : "s"} already here match${r.matched === 1 ? "es" : ""}. ${r.matched === 1 ? "It stays as it is; this" : r.matched ? "They stay as they are; this" : "This"} is for ones that arrive from now on.${r.sample.length ? `<div class="sample">${r.sample.map(s => esc(s.path)).join("<br>")}</div>` : ""}`; }
    catch (e) { if (!late()) t.innerHTML = `<span class="err">${esc(errText(e))}</span>`; } }, 400);
  f.oninput = test; test();
  bg.onclick = e => { if (e.target === bg || (e.target as HTMLElement).dataset.m) bg.remove(); };
  f.onsubmit = e => { e.preventDefault(); guard(async () => { await api(a.id ? `/api/automations/${a.id}` : "/api/automations", { method: a.id ? "PUT" : "POST", body: read() }); bg.remove(); toast("Saved"); viewAutomations(); }); };
}

// ---------------------------------------------------------------- reminders, in a file's details
export async function remindersHTML(id: number, ends: string | null | undefined): Promise<string> {
  const r = await api<Reminder[]>(`/api/items/${id}/reminders`).catch((): Reminder[] => []);
  return `${r.map(x => `<div class="row small">${icon("bell")}<span class="grow">${esc(x.text || "Reminder")} <span class="muted">${x.due ? fmtDate(x.due) : "once it has an end date"}${x.before_days != null ? ` (${x.before_days} days before it ends)` : ""}${x.sent_at ? " · sent" : ""}</span></span><button class="x" data-act="rmDrop" data-id="${x.id}" data-item="${id}" data-ends="${esc(ends ?? "")}" aria-label="Remove">${icon("x")}</button></div>`).join("")}
    <button class="sm" data-act="rmAdd" data-item="${id}" data-ends="${esc(ends ?? "")}">${icon("bell")} Remind me…</button>`;
}
const showReminders = async (id: number, ends: string) => { const b = stillOpen(id) ? $maybe("#pvrem") : null; if (b) b.innerHTML = await remindersHTML(id, ends); };

export const actions = {
  auNew: () => form({ name: "", match: { ...M }, actions: {} }),
  auIdea: el => form(IDEAS[Number(el.dataset.i)]),
  auEdit: el => form(list[Number(el.dataset.i)]),
  auToggle: el => guard(async () => { const a = list[Number(el.dataset.i)]; await api(`/api/automations/${a.id}`, { method: "PUT", body: { ...a, enabled: !a.enabled } }); viewAutomations(); }),
  auDel: el => guard(async () => { const a = list[Number(el.dataset.i)]; if (!confirm(`Delete “${a.name}”? What it already did stays.`)) return; await api(`/api/automations/${a.id}`, { method: "DELETE" }); viewAutomations(); }),
  auRun: el => guard(async () => { const a = list[Number(el.dataset.i)], t = await api<{ matched: number }>("/api/automations/test", { method: "POST", body: a });
    if (!t.matched) { toast("No files here match it"); return; }
    if (!confirm(`Do this for the ${t.matched.toLocaleString()} matching file${t.matched === 1 ? "" : "s"} already here?${a.actions.folder && !a.actions.review ? " They'll be moved." : ""}${a.actions.notify ? " You'd get an alert for each." : ""}`)) return;
    await api(`/api/automations/${a.id}/existing`, { method: "POST" }); toast("Started. It works through them in the background.", 4000); }),
  rmAdd: el => { const id = Number(el.dataset.item), ends = el.dataset.ends ?? "", bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<form class="modal" style="max-width:420px"><h3 style="margin-top:0">Remind me about this file</h3><div class="field"><label>About</label><input name="text" maxlength="200" placeholder="Renew it"></div>
      <div class="grid2"><div class="field"><label>On</label><input name="on" type="date"></div>${ends ? `<div class="field"><label>Or days before it ends (${fmtDate(ends)})</label><input name="before" type="number" min="0" max="3650" placeholder="30"></div>` : ""}</div>
      <div class="row" style="justify-content:flex-end"><button type="button" data-act="closeModal">Cancel</button><button class="primary">Save</button></div></form>`;
    document.body.appendChild(bg); field("[name=text]", bg).focus();
    need(bg.querySelector("form"), "The form").onsubmit = e => { e.preventDefault(); const d = Object.fromEntries(new FormData(e.target as HTMLFormElement)) as Record<string, string>;
      guard(async () => { await api(`/api/items/${id}/reminders`, { method: "POST", body: { text: d.text, on_date: d.on || null, before_days: d.on ? null : d.before || null } }); bg.remove(); toast("You'll be reminded"); showReminders(id, ends); }); }; },
  rmDrop: el => guard(async () => { await api(`/api/reminders/${el.dataset.id}`, { method: "DELETE" }); showReminders(Number(el.dataset.item), el.dataset.ends ?? ""); }),
} satisfies Actions;
