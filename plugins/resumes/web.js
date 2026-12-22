/* OneNAS extra "resumes": built from plugins/resumes/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */
(() => {
  var __create = Object.create;
  var __defProp = Object.defineProperty;
  var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
  var __getOwnPropNames = Object.getOwnPropertyNames;
  var __getProtoOf = Object.getPrototypeOf;
  var __hasOwnProp = Object.prototype.hasOwnProperty;
  var __commonJS = (cb, mod) => function __require() {
    return mod || (0, cb[__getOwnPropNames(cb)[0]])((mod = { exports: {} }).exports, mod), mod.exports;
  };
  var __copyProps = (to, from, except, desc) => {
    if (from && typeof from === "object" || typeof from === "function") {
      for (let key of __getOwnPropNames(from))
        if (!__hasOwnProp.call(to, key) && key !== except)
          __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
    }
    return to;
  };
  var __toESM = (mod, isNodeMode, target) => (target = mod != null ? __create(__getProtoOf(mod)) : {}, __copyProps(
    // If the importer is in node compatibility mode or this is not an ESM
    // file that has been converted to a CommonJS file using a Babel-
    // compatible transform (i.e. "__esModule" has not been set), then set
    // "default" to the CommonJS "module.exports" for node compatibility.
    isNodeMode || !mod || !mod.__esModule ? __defProp(target, "default", { value: mod, enumerable: true }) : target,
    mod
  ));

  // core:extras
  var require_extras = __commonJS({
    "core:extras"(exports, module) {
      module.exports = window.OneNAS.mods["extras"];
    }
  });

  // core:dom
  var require_dom = __commonJS({
    "core:dom"(exports, module) {
      module.exports = window.OneNAS.mods["dom"];
    }
  });

  // core:items
  var require_items = __commonJS({
    "core:items"(exports, module) {
      module.exports = window.OneNAS.mods["items"];
    }
  });

  // core:router
  var require_router = __commonJS({
    "core:router"(exports, module) {
      module.exports = window.OneNAS.mods["router"];
    }
  });

  // core:state
  var require_state = __commonJS({
    "core:state"(exports, module) {
      module.exports = window.OneNAS.mods["state"];
    }
  });

  // ../../plugins/resumes/web/index.ts
  var import_extras = __toESM(require_extras());

  // ../../plugins/resumes/web/resumes.ts
  var import_dom = __toESM(require_dom());
  var import_items = __toESM(require_items());
  var import_router = __toESM(require_router());
  var import_state = __toESM(require_state());
  var R = { pick: [] };
  var d = (s) => s ? (0, import_dom.fmtDate)(s + "T00:00:00") : "";
  var v = (id) => ((0, import_dom.$maybe)("#" + id)?.value ?? "").trim();
  var STATUS = {
    saved: ["Saved", "lock"],
    applied: ["Applied", ""],
    interview: ["Interview", "due soon"],
    offer: ["Offer", ""],
    rejected: ["Not this time", "due over"],
    withdrawn: ["Withdrawn", "lock"]
  };
  var tabs = (on) => `<div class="segl" style="margin-bottom:10px"><a href="#/resumes" class="${on === "docs" ? "on" : ""}">Resumes</a><a href="#/resumes?tab=apps" class="${on === "apps" ? "on" : ""}">Applications</a></div>`;
  async function viewResumes(params) {
    if (params.tab === "apps") return viewApps();
    const r = R.d = await (0, import_dom.api)("/api/resumes");
    R.pick = [];
    const doc = (x, person) => `<div class="it"><label class="rspick" title="Pick two to compare"><input type="checkbox" data-rspick="${x.item_id}"></label>
      <div class="tn" data-act="open" data-id="${x.item_id}">${(0, import_items.thumbHTML)({ id: x.item_id, kind: x.kind, ext: x.ext })}</div>
      <div class="grow" data-act="open" data-id="${x.item_id}"><div class="name">${(0, import_dom.esc)(x.title)} ${x.current ? '<span class="chip">current</span>' : ""}</div><div class="path">${(0, import_dom.esc)(x.path)}${x.dated ? ` · ${d(x.dated)}` : ""}</div></div>
      <button class="x fmenu" data-act="rsMenu" data-id="${x.item_id}" data-person="${(0, import_dom.esc)(person)}" aria-label="More">⋯</button></div>`;
    (0, import_state.view)().innerHTML = `${tabs("docs")}<div class="toolbar"><h2 style="margin:0">Resumes</h2><span class="muted small">${r.people.reduce((n, p) => n + p.resumes.length, 0)} resumes, ${r.people.reduce((n, p) => n + p.covers.length, 0)} cover letters</span>
      <span class="right row"><button class="sm" data-act="rsCompare">Compare the two ticked</button><button class="sm primary" data-act="rsCheckOpen">Check against a job posting</button></span></div>
    <p class="muted small">Every resume, CV and cover letter on the NAS, by whose it is, newest first. Tick two to see what changed between them. ${r.hidden ? `${r.hidden} marked “not a resume”.` : ""}</p>
    <div id="rsout"></div>
    ${r.people.length ? r.people.map((p) => `<div class="card"><div class="row"><b class="grow">${(0, import_dom.icon)("people")} ${(0, import_dom.esc)(p.name)}</b><span class="small muted">${p.resumes.length} resume${p.resumes.length === 1 ? "" : "s"}${p.covers.length ? `, ${p.covers.length} cover letter${p.covers.length === 1 ? "" : "s"}` : ""}</span></div>
        ${p.resumes.length ? `<div class="list" style="margin-top:8px">${p.resumes.map((x) => doc(x, p.name)).join("")}</div>` : ""}
        ${p.covers.length ? `<h4 class="small muted" style="margin:12px 0 4px">Cover letters</h4><div class="list">${p.covers.map((x) => doc(x, p.name)).join("")}</div>` : ""}</div>`).join("") : `<div class="empty">No resumes found yet. OneNAS finds documents whose title or name says resume, CV or cover letter once the AI has read them.</div>`}`;
  }
  async function viewApps() {
    const a = R.apps = await (0, import_dom.api)("/api/job-apps");
    if (!R.d) R.d = await (0, import_dom.api)("/api/resumes").catch(() => ({ people: [], hidden: 0 }));
    const open = a.apps.filter((x) => !["rejected", "withdrawn"].includes(x.status));
    (0, import_state.view)().innerHTML = `${tabs("apps")}<div class="toolbar"><h2 style="margin:0">Applications</h2>
      <span class="muted small">${a.statuses.filter((s) => a.counts[s]).map((s) => `${a.counts[s]} ${STATUS[s][0].toLowerCase()}`).join(" · ") || "none yet"}</span>
      <button class="sm primary right" data-act="jaNew">${(0, import_dom.icon)("plus")} Add one</button></div>
    <div id="jaform"></div>
    ${a.apps.length ? `<div class="tablewrap"><table class="small jatable"><tr class="muted"><td>Company and role</td><td>Status</td><td>Applied</td><td>Next</td><td>Sent</td><td></td></tr>
      ${a.apps.map((x) => `<tr class="${open.includes(x) ? "" : "muted"}"><td><b>${(0, import_dom.esc)(x.company)}</b>${x.role ? `<div>${(0, import_dom.esc)(x.role)}</div>` : ""}${x.link ? `<a href="${(0, import_dom.esc)(x.link)}" target="_blank" rel="noopener" class="small">posting</a>` : ""}</td>
        <td><select data-jastatus="${x.id}" aria-label="Status">${a.statuses.map((s) => `<option value="${s}" ${s === x.status ? "selected" : ""}>${STATUS[s][0]}</option>`).join("")}</select></td>
        <td>${d(x.applied_on)}</td><td>${x.interview_on ? `Interview ${d(x.interview_on)}` : x.follow_up ? `Follow up ${d(x.follow_up)}` : ""}</td>
        <td>${x.resume_id ? `<a href="javascript:void 0" data-act="open" data-id="${x.resume_id}">${(0, import_dom.esc)(x.resume_name ?? "resume")}</a>` : ""}${x.cover_id ? `<div><a href="javascript:void 0" data-act="open" data-id="${x.cover_id}">${(0, import_dom.esc)(x.cover_name ?? "cover letter")}</a></div>` : ""}</td>
        <td><button class="sm" data-act="jaEdit" data-id="${x.id}">Edit</button></td></tr>`).join("")}</table></div>` : `<div class="empty">No applications yet. Add each one you send to keep track of where it stands and when to follow up.</div>`}`;
  }
  function docOpts(kind, sel) {
    const all = (R.d?.people ?? []).flatMap((p) => p[kind].map((x) => [x.item_id, `${p.name}: ${x.title}${x.dated ? ` (${d(x.dated)})` : ""}`]));
    return `<option value="">None</option>${all.map(([id, l]) => `<option value="${id}" ${id === sel ? "selected" : ""}>${(0, import_dom.esc)(l)}</option>`).join("")}`;
  }
  function appForm(x = {}) {
    const cur = (R.d?.people ?? []).flatMap((p) => p.resumes).find((r) => r.current);
    return `<div class="card" style="padding:16px;margin-bottom:14px"><div class="grid2">
    <div class="field"><label>Company</label><input id="jaCo" value="${(0, import_dom.esc)(x.company ?? "")}"></div><div class="field"><label>Role</label><input id="jaRole" value="${(0, import_dom.esc)(x.role ?? "")}"></div>
    <div class="field"><label>Link to the posting</label><input id="jaLink" value="${(0, import_dom.esc)(x.link ?? "")}"></div>
    <div class="field"><label>Status</label><select id="jaStatus">${(R.apps?.statuses ?? []).map((s) => `<option value="${s}" ${s === (x.status ?? "applied") ? "selected" : ""}>${STATUS[s][0]}</option>`).join("")}</select></div>
    <div class="field"><label>Applied on</label><input id="jaOn" type="date" value="${x.applied_on ?? (x.id ? "" : (/* @__PURE__ */ new Date()).toISOString().slice(0, 10))}"></div>
    <div class="field"><label>Follow up on</label><input id="jaFu" type="date" value="${x.follow_up ?? ""}"></div>
    <div class="field"><label>Interview on</label><input id="jaIv" type="date" value="${x.interview_on ?? ""}"></div>
    <div class="field"><label>Contact (recruiter, hiring manager)</label><input id="jaContact" value="${(0, import_dom.esc)(x.contact ?? "")}"></div>
    <div class="field"><label>Resume sent</label><select id="jaRes">${docOpts("resumes", x.id ? x.resume_id ?? null : cur?.item_id ?? null)}</select></div>
    <div class="field"><label>Cover letter sent</label><select id="jaCov">${docOpts("covers", x.cover_id ?? null)}</select></div></div>
    <div class="field"><label>Notes</label><textarea id="jaNotes" rows="2">${(0, import_dom.esc)(x.notes ?? "")}</textarea></div>
    <div class="row"><button class="primary sm" data-act="jaSave" data-id="${x.id ?? ""}">Save</button><button class="sm" data-act="jaCancel">Cancel</button>${x.id ? `<button class="sm ghost right" data-act="jaDel" data-id="${x.id}">Delete</button>` : ""}</div></div>`;
  }
  document.addEventListener("change", (e) => {
    const el = e.target;
    if (el.dataset.rspick) {
      const id = Number(el.dataset.rspick);
      R.pick = el.checked ? [...R.pick.filter((x) => x !== id), id].slice(-2) : R.pick.filter((x) => x !== id);
      (0, import_dom.$$)("input[data-rspick]").forEach((c) => {
        c.checked = R.pick.includes(Number(c.dataset.rspick));
      });
    }
    if (el.dataset.jastatus) (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/job-apps/${el.dataset.jastatus}`, { method: "PUT", body: { status: el.value } });
      (0, import_dom.toast)("Saved", 1200);
    });
  });
  var actions = {
    rsCompare: () => (0, import_dom.guard)(async () => {
      if (R.pick.length !== 2) {
        (0, import_dom.toast)("Tick two versions to compare");
        return;
      }
      const dates = Object.fromEntries((R.d?.people ?? []).flatMap((p) => [...p.resumes, ...p.covers]).map((x) => [x.item_id, x.dated ?? ""]));
      const [a, b] = [...R.pick].sort((x, y) => (dates[x] ?? "").localeCompare(dates[y] ?? ""));
      const c = await (0, import_dom.api)(`/api/resumes/compare?a=${a}&b=${b}`);
      (0, import_dom.$)("#rsout").innerHTML = `<div class="card"><div class="row"><b class="grow">From “${(0, import_dom.esc)(c.a.title)}” to “${(0, import_dom.esc)(c.b.title)}”</b><span class="small"><span class="rsadd">+${c.added}</span> <span class="rsdel">−${c.removed}</span></span><button class="x" data-act="rsClose" aria-label="Close">${(0, import_dom.icon)("x")}</button></div>
      <div class="rsdiff">${c.lines.filter((l, i, all) => l.op !== "same" || all.slice(Math.max(0, i - 2), i + 3).some((n) => n.op !== "same")).map((l) => `<div class="${l.op}">${l.op === "added" ? "+ " : l.op === "removed" ? "− " : "  "}${(0, import_dom.esc)(l.text)}</div>`).join("") || '<div class="muted">No differences in their text.</div>'}</div></div>`;
      (0, import_dom.$)("#rsout").scrollIntoView({ block: "start" });
    }),
    rsClose: () => {
      (0, import_dom.$)("#rsout").innerHTML = "";
    },
    rsCheckOpen: () => {
      const all = (R.d?.people ?? []).flatMap((p) => p.resumes.map((x) => [x, p.name]));
      if (!all.length) {
        (0, import_dom.toast)("No resumes found yet");
        return;
      }
      (0, import_dom.$)("#rsout").innerHTML = `<div class="card"><div class="row"><b class="grow">Check a resume against a job posting</b><button class="x" data-act="rsClose" aria-label="Close">${(0, import_dom.icon)("x")}</button></div>
      <div class="field"><label>Resume</label><select id="rsDoc">${all.map(([x, n]) => `<option value="${x.item_id}" ${x.current ? "selected" : ""}>${(0, import_dom.esc)(n)}: ${(0, import_dom.esc)(x.title)}${x.current ? " (current)" : ""}</option>`).join("")}</select></div>
      <div class="field"><label>The job posting (paste all of it)</label><textarea id="rsPost" rows="8"></textarea></div>
      <button class="primary sm" data-act="rsCheck">Check</button><div id="rsres"></div></div>`;
    },
    rsCheck: () => (0, import_dom.guard)(async () => {
      const r = await (0, import_dom.api)("/api/resumes/check", { method: "POST", body: { item_id: Number(v("rsDoc")), posting: (0, import_dom.$)("#rsPost").value } });
      (0, import_dom.$)("#rsres").innerHTML = `<div style="margin-top:12px"><b>${r.score}%</b> of the posting's key terms are in the resume.
      <div class="small" style="margin-top:8px">Missing:</div><div class="chips">${r.missing.map((k) => `<span class="chip due over">${(0, import_dom.esc)(k)}</span>`).join("") || '<span class="small muted">none</span>'}</div>
      <div class="small" style="margin-top:8px">Has:</div><div class="chips">${r.found.map((k) => `<span class="chip">${(0, import_dom.esc)(k)}</span>`).join("") || '<span class="small muted">none</span>'}</div>
      <p class="small muted">Only add what's true of you. Matching the posting's own words helps with the systems that screen resumes.</p></div>`;
    }),
    rsMenu: (el) => {
      const id = Number(el.dataset.id), person = el.dataset.person ?? "";
      const doc = (R.d?.people ?? []).flatMap((p) => [...p.resumes, ...p.covers]).find((x) => x.item_id === id);
      (0, import_dom.$)("#rsout").innerHTML = `<div class="card"><div class="row"><b class="grow">${(0, import_dom.esc)(doc?.title ?? "")}</b><button class="x" data-act="rsClose" aria-label="Close">${(0, import_dom.icon)("x")}</button></div>
      <div class="grid2"><div class="field"><label>Whose it is</label><input id="rsPerson" value="${(0, import_dom.esc)(person === "Unknown" ? "" : person)}" list="rspeople"><datalist id="rspeople">${(R.d?.people ?? []).map((p) => `<option>${(0, import_dom.esc)(p.name)}</option>`).join("")}</datalist></div>
      <div class="field"><label>It's a</label><select id="rsKind"><option value="resume">Resume or CV</option><option value="cover" ${(R.d?.people ?? []).some((p) => p.covers.some((c) => c.item_id === id)) ? "selected" : ""}>Cover letter</option></select></div></div>
      <div class="row wrap"><button class="primary sm" data-act="rsSaveMark" data-id="${id}">Save</button><button class="sm" data-act="rsCurrent" data-id="${id}" data-person="${(0, import_dom.esc)(person)}">Make it the current one</button><button class="sm ghost" data-act="rsHide" data-id="${id}">Not a resume</button></div></div>`;
      (0, import_dom.$)("#rsout").scrollIntoView({ block: "start" });
    },
    rsSaveMark: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/resumes/${el.dataset.id}`, { method: "PUT", body: { person: v("rsPerson"), kind: v("rsKind") } });
      (0, import_dom.toast)("Saved");
      viewResumes({});
    }),
    rsCurrent: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/resumes/${el.dataset.id}`, { method: "PUT", body: { current: true, for_person: el.dataset.person } });
      (0, import_dom.toast)("Marked current");
      viewResumes({});
    }),
    rsHide: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/resumes/${el.dataset.id}`, { method: "PUT", body: { hidden: true } });
      (0, import_dom.toast)("Left out");
      viewResumes({});
    }),
    rsAdd: (el) => (0, import_dom.guard)(async () => {
      await (0, import_dom.api)(`/api/resumes/${el.dataset.id}`, { method: "PUT", body: { added: true, hidden: false } });
      (0, import_dom.toast)("Added to Resumes");
    }),
    jaNew: () => {
      (0, import_dom.$)("#jaform").innerHTML = appForm();
      (0, import_dom.$)("#jaCo").focus();
    },
    jaEdit: (el) => {
      const x = R.apps?.apps.find((a) => a.id === Number(el.dataset.id));
      (0, import_dom.$)("#jaform").innerHTML = appForm(x);
      (0, import_dom.$)("#jaform").scrollIntoView({ block: "start" });
    },
    jaCancel: () => {
      (0, import_dom.$)("#jaform").innerHTML = "";
    },
    jaSave: (el) => (0, import_dom.guard)(async () => {
      const body = {
        company: v("jaCo"),
        role: v("jaRole"),
        link: v("jaLink"),
        status: v("jaStatus"),
        applied_on: v("jaOn") || null,
        follow_up: v("jaFu") || null,
        interview_on: v("jaIv") || null,
        contact: v("jaContact"),
        resume_id: v("jaRes") || null,
        cover_id: v("jaCov") || null,
        notes: (0, import_dom.$)("#jaNotes").value
      };
      await (0, import_dom.api)(el.dataset.id ? `/api/job-apps/${el.dataset.id}` : "/api/job-apps", { method: el.dataset.id ? "PUT" : "POST", body });
      (0, import_dom.toast)("Saved");
      (0, import_router.go)("resumes", { tab: "apps" });
    }),
    jaDel: (el) => (0, import_dom.guard)(async () => {
      if (!confirm("Delete this application?")) return;
      await (0, import_dom.api)(`/api/job-apps/${el.dataset.id}`, { method: "DELETE" });
      (0, import_router.go)("resumes", { tab: "apps" });
    })
  };
  var drawerButton = (it) => ["pdf", "document"].includes(it.kind ?? "") && !/resume|résumé|\bcv\b|curriculum|cover letter/i.test(`${it.title ?? ""} ${it.name}`) && /resume|résumé|curriculum|work history|professional experience|cover letter|job application/i.test(it.summary ?? "") ? `<button data-act="rsAdd" data-id="${it.id}">${(0, import_dom.icon)("briefcase")} Add to Resumes</button>` : "";

  // ../../plugins/resumes/web/index.ts
  (0, import_extras.register)({
    id: "resumes",
    nav: [["resumes", "Resumes", "briefcase"]],
    pages: { resumes: viewResumes },
    actions,
    drawer: drawerButton
  });
})();
