// Resumes: resumes and cover letters by person, versions compared, a check against a job posting,
// and the applications you've sent
import type { Actions, Params } from "@core/types";
import type { Check, Compare, JobApp, JobApps, ResumeDoc, Resumes } from "./types";
import { $, $$, $maybe, api, esc, fmtDate, guard, icon, localDay, toast } from "@core/dom";
import { thumbHTML } from "@core/items";
import { go } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";

const R: { d?: Resumes; apps?: JobApps; pick: number[] } = { pick: [] };
const d = (s: string | null | undefined) => s ? fmtDate(s + "T00:00:00") : "";
const v = (id: string) => ($maybe<HTMLInputElement>("#" + id)?.value ?? "").trim();
const STATUS: Record<string, [string, string]> = { saved: ["Saved", "lock"], applied: ["Applied", ""], interview: ["Interview", "due soon"], offer: ["Offer", ""],
  rejected: ["Not this time", "due over"], withdrawn: ["Withdrawn", "lock"] };

const tabs = (on: string) => `<div class="segl" style="margin-bottom:10px"><a href="#/resumes" class="${on === "docs" ? "on" : ""}">Resumes</a><a href="#/resumes?tab=apps" class="${on === "apps" ? "on" : ""}">Applications</a></div>`;

export async function viewResumes(params: Params) {
  if (params.tab === "apps") return viewApps();
  const here = onPage("resumes"), r = await api<Resumes>("/api/resumes");
  if (!here()) return;
  R.d = r; R.pick = [];
  const doc = (x: ResumeDoc, person: string) => `<div class="it"><label class="rspick" title="Pick two to compare"><input type="checkbox" data-rspick="${x.item_id}"></label>
      <div class="tn" data-act="open" data-id="${x.item_id}">${thumbHTML({ id: x.item_id, kind: x.kind, ext: x.ext, sensitive: x.sensitive })}</div>
      <div class="grow" data-act="open" data-id="${x.item_id}"><div class="name">${esc(x.title)} ${x.current ? '<span class="chip">current</span>' : ""}</div><div class="path">${esc(x.path)}${x.dated ? ` · ${d(x.dated)}` : ""}</div></div>
      <button class="x fmenu" data-act="rsMenu" data-id="${x.item_id}" data-person="${esc(person)}" aria-label="More">⋯</button></div>`;
  view().innerHTML = `${tabs("docs")}<div class="toolbar"><h2 style="margin:0">Resumes</h2><span class="muted small">${r.people.reduce((n, p) => n + p.resumes.length, 0)} resumes, ${r.people.reduce((n, p) => n + p.covers.length, 0)} cover letters</span>
      <span class="right row"><button class="sm" data-act="rsCompare">Compare the two ticked</button><button class="sm primary" data-act="rsCheckOpen">Check against a job posting</button></span></div>
    <p class="muted small">Every resume, CV and cover letter on the NAS, by whose it is, newest first. Tick two to see what changed between them. ${r.hidden ? `${r.hidden} marked “not a resume”.` : ""}</p>
    <div id="rsout"></div>
    ${r.people.length ? r.people.map(p => `<div class="card"><div class="row"><b class="grow">${icon("people")} ${esc(p.name)}</b><span class="small muted">${p.resumes.length} resume${p.resumes.length === 1 ? "" : "s"}${p.covers.length ? `, ${p.covers.length} cover letter${p.covers.length === 1 ? "" : "s"}` : ""}</span></div>
        ${p.resumes.length ? `<div class="list" style="margin-top:8px">${p.resumes.map(x => doc(x, p.name)).join("")}</div>` : ""}
        ${p.covers.length ? `<h4 class="small muted" style="margin:12px 0 4px">Cover letters</h4><div class="list">${p.covers.map(x => doc(x, p.name)).join("")}</div>` : ""}</div>`).join("")
      : `<div class="empty">No resumes found yet. OneNAS finds documents whose title or name says resume, CV or cover letter once the AI has read them.</div>`}`;
}

async function viewApps() {
  const here = onPage("resumes"), a = await api<JobApps>("/api/job-apps");
  // the resumes the form offers. When they don't come, that isn't kept as "there are none": they're asked for again the next time
  const docs = R.d ?? await api<Resumes>("/api/resumes").catch(() => undefined);
  if (!here()) return;
  R.apps = a; R.d = docs;
  const open = a.apps.filter(x => !["rejected", "withdrawn"].includes(x.status));
  view().innerHTML = `${tabs("apps")}<div class="toolbar"><h2 style="margin:0">Applications</h2>
      <span class="muted small">${a.statuses.filter(s => a.counts[s]).map(s => `${a.counts[s]} ${STATUS[s][0].toLowerCase()}`).join(" · ") || "none yet"}</span>
      <button class="sm primary right" data-act="jaNew">${icon("plus")} Add one</button></div>
    <div id="jaform"></div>
    ${a.apps.length ? `<div class="tablewrap"><table class="small jatable"><tr class="muted"><td>Company and role</td><td>Status</td><td>Applied</td><td>Next</td><td>Sent</td><td></td></tr>
      ${a.apps.map(x => `<tr class="${open.includes(x) ? "" : "muted"}"><td><b>${esc(x.company)}</b>${x.role ? `<div>${esc(x.role)}</div>` : ""}${x.link ? `<a href="${esc(x.link)}" target="_blank" rel="noopener" class="small">posting</a>` : ""}</td>
        <td><select data-jastatus="${x.id}" aria-label="Status">${a.statuses.map(s => `<option value="${s}" ${s === x.status ? "selected" : ""}>${STATUS[s][0]}</option>`).join("")}</select></td>
        <td>${d(x.applied_on)}</td><td>${x.interview_on ? `Interview ${d(x.interview_on)}` : x.follow_up ? `Follow up ${d(x.follow_up)}` : ""}</td>
        <td>${x.resume_id ? `<a href="javascript:void 0" data-act="open" data-id="${x.resume_id}">${esc(x.resume_name ?? "resume")}</a>` : ""}${x.cover_id ? `<div><a href="javascript:void 0" data-act="open" data-id="${x.cover_id}">${esc(x.cover_name ?? "cover letter")}</a></div>` : ""}</td>
        <td><button class="sm" data-act="jaEdit" data-id="${x.id}">Edit</button></td></tr>`).join("")}</table></div>`
      : `<div class="empty">No applications yet. Add each one you send to keep track of where it stands and when to follow up.</div>`}`;
}

/** The resumes or cover letters to pick from. The one that's set stays on offer when it isn't on the list: marked "not a resume" since,
 *  or not listed just now. Without it the box said None, and the next Save took it off the application. One in the Trash has no name
 *  here, and is this application's again once it's put back. */
function docOpts(kind: "resumes" | "covers", sel: number | null, name?: string | null) {
  const all = (R.d?.people ?? []).flatMap(p => p[kind].map(x => [x.item_id, `${p.name}: ${x.title}${x.dated ? ` (${d(x.dated)})` : ""}`] as const));
  const own = sel && !all.some(([id]) => id === sel) ? `<option value="${sel}" selected>${esc(name || "A file that's in the Trash, or gone")}</option>` : "";
  return `<option value="">None</option>${own}${all.map(([id, l]) => `<option value="${id}" ${id === sel ? "selected" : ""}>${esc(l)}</option>`).join("")}`;
}

function appForm(x: Partial<JobApp> = {}) {
  const cur = (R.d?.people ?? []).flatMap(p => p.resumes).find(r => r.current);
  return `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2">
    <div class="field"><label>Company</label><input id="jaCo" value="${esc(x.company ?? "")}"></div><div class="field"><label>Role</label><input id="jaRole" value="${esc(x.role ?? "")}"></div>
    <div class="field"><label>Link to the posting</label><input id="jaLink" value="${esc(x.link ?? "")}"></div>
    <div class="field"><label>Status</label><select id="jaStatus">${(R.apps?.statuses ?? []).map(s => `<option value="${s}" ${s === (x.status ?? "applied") ? "selected" : ""}>${STATUS[s][0]}</option>`).join("")}</select></div>
    <div class="field"><label>Applied on</label><input id="jaOn" type="date" value="${x.applied_on ?? (x.id ? "" : localDay())}"></div>
    <div class="field"><label>Follow up on</label><input id="jaFu" type="date" value="${x.follow_up ?? ""}"></div>
    <div class="field"><label>Interview on</label><input id="jaIv" type="date" value="${x.interview_on ?? ""}"></div>
    <div class="field"><label>Contact (recruiter, hiring manager)</label><input id="jaContact" value="${esc(x.contact ?? "")}"></div>
    <div class="field"><label>Resume sent</label><select id="jaRes">${docOpts("resumes", x.id ? x.resume_id ?? null : cur?.item_id ?? null, x.resume_name)}</select></div>
    <div class="field"><label>Cover letter sent</label><select id="jaCov">${docOpts("covers", x.cover_id ?? null, x.cover_name)}</select></div></div>
    ${R.d ? "" : `<div class="small muted">Your resumes couldn't be listed just now. Open this page again to pick another one.</div>`}
    <div class="field"><label>Notes</label><textarea id="jaNotes" rows="2">${esc(x.notes ?? "")}</textarea></div>
    <div class="row"><button class="primary sm" data-act="jaSave" data-id="${x.id ?? ""}">Save</button><button class="sm" data-act="jaCancel">Cancel</button>${x.id ? `<button class="sm ghost right" data-act="jaDel" data-id="${x.id}">Delete</button>` : ""}</div></div>`;
}

document.addEventListener("change", e => {
  const el = e.target as HTMLInputElement;
  if (el.dataset.rspick) { const id = Number(el.dataset.rspick); R.pick = el.checked ? [...R.pick.filter(x => x !== id), id].slice(-2) : R.pick.filter(x => x !== id);
    $$<HTMLInputElement>("input[data-rspick]").forEach(c => { c.checked = R.pick.includes(Number(c.dataset.rspick)); }); }
  if (el.dataset.jastatus) {
    // What the form is filled in from goes along, and so does the form when it's open: its next Save put the status from before back
    const id = Number(el.dataset.jastatus), x = R.apps?.apps.find(a => a.id === id); if (x) x.status = el.value;
    if ($maybe(`#jaform [data-act="jaSave"][data-id="${id}"]`)) $<HTMLSelectElement>("#jaStatus").value = el.value;
    guard(async () => { await api(`/api/job-apps/${id}`, { method: "PUT", body: { status: el.value } }); toast("Saved", 1200); });
  }
});

export const actions = {
  rsCompare: () => guard(async () => {
    if (R.pick.length !== 2) { toast("Tick two versions to compare"); return; }
    const dates = Object.fromEntries((R.d?.people ?? []).flatMap(p => [...p.resumes, ...p.covers]).map(x => [x.item_id, x.dated ?? ""]));
    const [a, b] = [...R.pick].sort((x, y) => (dates[x] ?? "").localeCompare(dates[y] ?? ""));
    const out = $("#rsout"), c = await api<Compare>(`/api/resumes/compare?a=${a}&b=${b}`);
    if (!out.isConnected) return;               // another page by now
    out.innerHTML = `<div class="card"><div class="row"><b class="grow">From “${esc(c.a.title)}” to “${esc(c.b.title)}”</b><span class="small"><span class="rsadd">+${c.added}</span> <span class="rsdel">−${c.removed}</span></span><button class="x" data-act="rsClose" aria-label="Close">${icon("x")}</button></div>
      <div class="rsdiff">${c.lines.filter((l, i, all) => l.op !== "same" || all.slice(Math.max(0, i - 2), i + 3).some(n => n.op !== "same")).map(l => `<div class="${l.op}">${l.op === "added" ? "+ " : l.op === "removed" ? "− " : "  "}${esc(l.text)}</div>`).join("") || '<div class="muted">No differences in their text.</div>'}</div></div>`;
    out.scrollIntoView({ block: "start" });
  }),
  rsClose: () => { $("#rsout").innerHTML = ""; },
  rsCheckOpen: () => {
    const all = (R.d?.people ?? []).flatMap(p => p.resumes.map(x => [x, p.name] as const));
    if (!all.length) { toast("No resumes found yet"); return; }
    $("#rsout").innerHTML = `<div class="card"><div class="row"><b class="grow">Check a resume against a job posting</b><button class="x" data-act="rsClose" aria-label="Close">${icon("x")}</button></div>
      <div class="field"><label>Resume</label><select id="rsDoc">${all.map(([x, n]) => `<option value="${x.item_id}" ${x.current ? "selected" : ""}>${esc(n)}: ${esc(x.title)}${x.current ? " (current)" : ""}</option>`).join("")}</select></div>
      <div class="field"><label>The job posting (paste all of it)</label><textarea id="rsPost" rows="8"></textarea></div>
      <button class="primary sm" data-act="rsCheck">Check</button><div id="rsres"></div></div>`;
  },
  rsCheck: () => guard(async () => {
    const res = $("#rsres"), r = await api<Check>("/api/resumes/check", { method: "POST", body: { item_id: Number(v("rsDoc")), posting: ($("#rsPost") as HTMLTextAreaElement).value } });
    if (!res.isConnected) return;               // closed meanwhile, or another page opened
    res.innerHTML = `<div style="margin-top:12px"><b>${r.score}%</b> of the posting's key terms are in the resume.
      <div class="small" style="margin-top:8px">Missing:</div><div class="chips">${r.missing.map(k => `<span class="chip due over">${esc(k)}</span>`).join("") || '<span class="small muted">none</span>'}</div>
      <div class="small" style="margin-top:8px">Has:</div><div class="chips">${r.found.map(k => `<span class="chip">${esc(k)}</span>`).join("") || '<span class="small muted">none</span>'}</div>
      <p class="small muted">Only add what's true of you. Matching the posting's own words helps with the systems that screen resumes.</p></div>`;
  }),
  rsMenu: el => {
    const id = Number(el.dataset.id), person = el.dataset.person ?? "";
    const doc = (R.d?.people ?? []).flatMap(p => [...p.resumes, ...p.covers]).find(x => x.item_id === id);
    $("#rsout").innerHTML = `<div class="card"><div class="row"><b class="grow">${esc(doc?.title ?? "")}</b><button class="x" data-act="rsClose" aria-label="Close">${icon("x")}</button></div>
      <div class="grid2"><div class="field"><label>Whose it is</label><input id="rsPerson" value="${esc(person === "Unknown" ? "" : person)}" list="rspeople"><datalist id="rspeople">${(R.d?.people ?? []).map(p => `<option>${esc(p.name)}</option>`).join("")}</datalist></div>
      <div class="field"><label>It's a</label><select id="rsKind"><option value="resume">Resume or CV</option><option value="cover" ${(R.d?.people ?? []).some(p => p.covers.some(c => c.item_id === id)) ? "selected" : ""}>Cover letter</option></select></div></div>
      <div class="row wrap"><button class="primary sm" data-act="rsSaveMark" data-id="${id}">Save</button><button class="sm" data-act="rsCurrent" data-id="${id}" data-person="${esc(person)}">Make it the current one</button><button class="sm ghost" data-act="rsHide" data-id="${id}">Not a resume</button></div></div>`;
    $("#rsout").scrollIntoView({ block: "start" });
  },
  rsSaveMark: el => guard(async () => { const here = sameAddress(); await api(`/api/resumes/${el.dataset.id}`, { method: "PUT", body: { person: v("rsPerson"), kind: v("rsKind") } }); toast("Saved"); if (here()) viewResumes({}); }),
  rsCurrent: el => guard(async () => { const here = sameAddress(); await api(`/api/resumes/${el.dataset.id}`, { method: "PUT", body: { current: true, for_person: el.dataset.person } }); toast("Marked current"); if (here()) viewResumes({}); }),
  rsHide: el => guard(async () => { const here = sameAddress(); await api(`/api/resumes/${el.dataset.id}`, { method: "PUT", body: { hidden: true } }); toast("Left out"); if (here()) viewResumes({}); }),
  rsAdd: el => guard(async () => { await api(`/api/resumes/${el.dataset.id}`, { method: "PUT", body: { added: true, hidden: false } }); toast("Added to Resumes"); }),
  jaNew: () => { $("#jaform").innerHTML = appForm(); $("#jaCo").focus(); },
  jaEdit: el => { const x = R.apps?.apps.find(a => a.id === Number(el.dataset.id)); $("#jaform").innerHTML = appForm(x); $("#jaform").scrollIntoView({ block: "start" }); },
  jaCancel: () => { $("#jaform").innerHTML = ""; },
  jaSave: el => guard(async () => {
    const body = { company: v("jaCo"), role: v("jaRole"), link: v("jaLink"), status: v("jaStatus"), applied_on: v("jaOn") || null, follow_up: v("jaFu") || null,
      interview_on: v("jaIv") || null, contact: v("jaContact"), resume_id: v("jaRes") || null, cover_id: v("jaCov") || null, notes: ($("#jaNotes") as HTMLTextAreaElement).value,
      offered: true };              // the ones that are set were among the choices, so None was picked (resumes.py, edit_app)
    const here = sameAddress(); await api(el.dataset.id ? `/api/job-apps/${el.dataset.id}` : "/api/job-apps", { method: el.dataset.id ? "PUT" : "POST", body });
    toast("Saved"); if (here()) go("resumes", { tab: "apps" });
  }),
  jaDel: el => guard(async () => { if (!confirm("Delete this application?")) return; const here = sameAddress(); await api(`/api/job-apps/${el.dataset.id}`, { method: "DELETE" }); if (here()) go("resumes", { tab: "apps" }); }),
} satisfies Actions;

/** "Add to Resumes" in a document's details, for one OneNAS didn't recognize */
export const drawerButton = (it: { id: number; kind?: string | null; title?: string | null; name: string; summary?: string | null }) =>
  ["pdf", "document"].includes(it.kind ?? "") && !/resume|résumé|\bcv\b|curriculum|cover letter/i.test(`${it.title ?? ""} ${it.name}`)
    && /resume|résumé|curriculum|work history|professional experience|cover letter|job application/i.test(it.summary ?? "")
    ? `<button data-act="rsAdd" data-id="${it.id}">${icon("briefcase")} Add to Resumes</button>` : "";
