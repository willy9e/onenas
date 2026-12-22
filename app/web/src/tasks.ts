// Tasks: what OneNAS is doing right now, what's waiting and why, and the CPU and memory it uses
// (tasks.py). The sidebar's card shows the short version and opens this page.
import type { Actions, Task, Tasks, TasksNow } from "./types";
import { $, $$, $maybe, api, esc, fmtBytes, fmtDateTime, guard, icon, toast } from "./dom";
import { meRole, parseHash } from "./router";
import { view } from "./state";

const n = (x: number) => x.toLocaleString();
const pct = (x: number | null) => x == null ? "" : `${x < 10 ? x.toFixed(1).replace(/\.0$/, "") : Math.round(x)}%`;
let last: TasksNow | null = null;

// ---------------------------------------------------------------- the sidebar's line
/** The row in the sidebar's bottom card (drawn with what's known; refreshTasks() keeps it current) */
export function tasksRowHTML(): string {
  const d = last, j = d?.jobs[0], more = (d?.jobs.length ?? 0) - 1;
  const use = d && (d.cpu != null || d.mem != null) ? `<span class="muted">${[d.cpu != null ? `CPU ${pct(d.cpu)}` : "", d.mem != null ? fmtBytes(d.mem) : ""].filter(Boolean).join(" · ")}</span>` : "";
  return `<a class="sfbk sftask" id="sftask" href="#/tasks" title="What OneNAS is working on">${icon(j ? "spin" : "check")}
    <span class="sftxt"><span class="ellip">${j ? `${esc(j.name)}${j.left ? ` <span class="muted">${n(j.left)} left</span>` : more > 0 ? ` <span class="muted">+${more} more</span>` : ""}` : d ? "Nothing running" : "Tasks"}</span>${use}</span></a>`;
}

/** Keeps the sidebar's line current, while this tab is on screen */
export async function refreshTasks() {
  if (document.hidden || meRole() !== "owner" || !$maybe("#sftask")) return;
  last = await api<TasksNow>("/api/tasks/now").catch(() => last);
  const el = $maybe("#sftask"); if (el) { el.outerHTML = tasksRowHTML(); $maybe("#sftask")?.classList.toggle("busy", !!last?.jobs.length); }
}

// ---------------------------------------------------------------- the page
const howLong = (s: number) => s < 90 ? "about a minute" : s < 5400 ? `about ${Math.round(s / 60)} minutes` : s < 172800 ? `about ${Math.round(s / 3600)} hours` : `about ${Math.round(s / 86400)} days`;

/** Jobs that are one long run, not a count of files */
const ONCE = new Set(["scan", "measure", "backup", "update", "import", "cloud", "offsite"]);

function row(t: Task): string {
  const bits = [
    t.left ? `<b>${n(t.left)}</b> waiting` : "",
    t.progress ? `${n(t.progress[0])} of ${n(t.progress[1])}` : "",
    ONCE.has(t.key) ? "" : t.hour ? `${n(t.hour)} done in the last hour` : t.day ? `${n(t.day)} done in the last day` : "",
    t.eta ? `${howLong(t.eta)} left at this pace` : "",
    t.state !== "running" && t.last ? `last ${fmtDateTime(t.last)}` : "",
  ].filter(Boolean).join(" · ");
  return `<div class="taskrow ${t.state}"><span class="tico">${icon(t.icon)}</span><div class="grow" style="min-width:0">
      <div class="row"><b>${esc(t.name)}</b>${t.state === "failed" ? '<span class="chip err">Failed</span>' : ""}</div>
      <div class="small muted">${t.state === "running" && t.detail ? `<span class="ellip" title="${esc(t.detail)}">${esc(t.detail)}</span>` : esc(t.why || t.what)}</div>
      ${bits ? `<div class="small">${bits}</div>` : ""}
      ${t.progress && t.progress[1] ? `<span class="sfbar"><i style="width:${Math.min(100, t.progress[0] / t.progress[1] * 100).toFixed(1)}%"></i></span>` : ""}</div>
    ${t.mode ? `<select class="tmode" data-job="${t.key}" aria-label="When ${esc(t.name)} runs">${[["auto", "Any time"], ["night", "At night"], ["off", "Paused"]].map(([v, l]) => `<option value="${v}" ${v === t.mode ? "selected" : ""}>${l}</option>`).join("")}</select>` : ""}
    ${t.key === "scan" && t.state !== "running" ? `<button class="sm" data-act="taskScan">Scan now</button>` : t.key === "backup" && t.state !== "running" ? `<button class="sm" data-act="taskBackup">Back up now</button>` : ""}</div>`;
}

const hour = (h: number) => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: "numeric" });
function controlHTML(d: Tasks) {
  const c = d.control, hrs = (v: number, id: string) => `<select id="${id}" aria-label="Hour">${Array.from({ length: 24 }, (_, h) => `<option value="${h}" ${h === v ? "selected" : ""}>${hour(h)}</option>`).join("")}</select>`;
  const until = c.paused_until && c.paused_until * 1000 < Date.now() + 30 * 864e5 ? ` until ${fmtDateTime(new Date(c.paused_until * 1000))}` : "";
  return `<div class="card taskctl">${c.paused ? `<div class="row wrap"><b class="grow">${icon("pause")} Background work is paused${until}</b><button class="primary sm" data-act="taskPause" data-v="0">Carry on now</button></div>
      <div class="small muted">New files are still found, and backups and email still run.</div>`
    : `<div class="row wrap"><span class="grow">Background work</span><button class="sm" data-act="taskPause" data-v="60">Pause for an hour</button><button class="sm" data-act="taskPause" data-v="morning">Until morning</button><button class="sm" data-act="taskPause" data-v="on">Until I say</button></div>`}
    <div class="row wrap tctl2"><label>Runs <select id="tcNight"><option value="">at any hour</option><option value="1" ${c.night_all ? "selected" : ""}>only at night</option></select></label>
      <label>Night is ${hrs(c.night[0], "tcA")} to ${hrs(c.night[1], "tcB")}</label>
      <label>May use <select id="tcCpu">${[25, 50, 75, 100].map(v => `<option value="${v}" ${v === c.cpu ? "selected" : ""}>${v === 100 ? "the whole processor" : `${v}% of the processor`}</option>`).join("")}</select></label></div></div>`;
}
const control = (b: Record<string, unknown>) => guard(async () => { await api("/api/tasks/control", { method: "PUT", body: b }); await viewTasks(); });

export async function viewTasks() {
  const d = await api<Tasks>("/api/tasks");
  if (parseHash().route !== "tasks") return;            // went elsewhere while it loaded
  const by = (...s: string[]) => d.tasks.filter(t => s.includes(t.state));
  const run = by("running"), wait = by("waiting", "paused", "failed"), idle = by("idle").filter(t => t.key !== "update"), off = by("off");
  const card = (title: string, list: Task[], none = "") => list.length || none ? `<h3>${title}</h3><div class="card tasklist">${list.length ? list.map(row).join("") : `<div class="muted small" style="padding:12px 14px">${none}</div>`}</div>` : "";
  const top = Math.max(1, ...d.containers.map(c => c.mem ?? 0));
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Tasks</h2><span class="muted small">Updates by itself</span></div>
    ${d.worker_ok ? "" : `<div class="note err">The background worker hasn't reported in for a while. It may be restarting; if this stays, check it on <a href="#/apps">Apps</a>.</div>`}
    ${d.ai_ok ? "" : `<div class="note">The AI (Ollama) isn't answering, so tagging and other AI work is waiting. Everything else carries on. Check its address in <a href="#/settings/general">Settings → General</a>.</div>`}
    <div class="stats tasknums"><div class="stat"><div class="small muted">CPU</div><div class="v">${pct(d.cpu) || "–"}</div><div class="small muted">of this NAS's ${d.cores} cores, by OneNAS</div></div>
      <div class="stat"><div class="small muted">Memory</div><div class="v">${d.mem != null ? fmtBytes(d.mem) : "–"}</div><div class="small muted">${d.mem_total ? `of ${fmtBytes(d.mem_total)}, by OneNAS` : "used by OneNAS"}</div></div>
      <div class="stat"><div class="small muted">Running</div><div class="v">${run.length}</div><div class="small muted">${wait.length} waiting</div></div>
      ${d.errors ? `<div class="stat"><div class="small muted">Couldn't be read</div><div class="v">${n(d.errors)}</div><div class="small"><a href="#/status">See which files</a></div></div>` : ""}</div>
    ${controlHTML(d)}
    ${card("Working on now", run, "Nothing right now. OneNAS looks for new files on its own.")}
    ${card("Waiting", wait)}
    ${d.containers.length ? `<h3>CPU and memory by part</h3><div class="card taskbox">${d.containers.map(c => `<div class="row small"><span class="tname">${esc(c.name)}</span><span class="sfbar grow"><i style="width:${((c.mem ?? 0) / top * 100).toFixed(1)}%"></i></span><span class="tnum">${c.mem != null ? fmtBytes(c.mem) : "–"}</span><span class="tnum muted">${c.cpu != null ? pct(c.cpu) + " CPU" : "–"}</span></div>`).join("")}
      <div class="small muted" style="margin-top:8px">The bars are memory. CPU here is per core: 100% is one core fully busy. Parts that don't report themselves are up to a minute old.</div></div>` : ""}
    ${card("Done for now", idle)}
    ${off.length ? `<p class="small muted">Turned off or not set up: ${off.map(t => esc(t.name)).join(", ")}.</p>` : ""}`;
  $$<HTMLSelectElement>(".tmode").forEach(x => { x.onchange = () => control({ jobs: { [x.dataset.job ?? ""]: x.value } }); });
  $<HTMLSelectElement>("#tcNight").onchange = e => control({ night_all: !!(e.target as HTMLSelectElement).value });
  $("#tcA").onchange = $("#tcB").onchange = () => control({ night: [Number($<HTMLSelectElement>("#tcA").value), Number($<HTMLSelectElement>("#tcB").value)] });
  $<HTMLSelectElement>("#tcCpu").onchange = e => control({ cpu: Number((e.target as HTMLSelectElement).value) });
  clearTimeout(timer);
  const again = () => { if (parseHash().route !== "tasks") return; if (document.hidden || document.activeElement?.tagName === "SELECT") { timer = setTimeout(again, 4000); return; } viewTasks().catch(() => { timer = setTimeout(again, 15000); }); };
  timer = setTimeout(again, 4000);
}
let timer: ReturnType<typeof setTimeout> | undefined;

export const actions = {
  taskPause: el => control({ pause: /^\d+$/.test(el.dataset.v ?? "") ? Number(el.dataset.v) : el.dataset.v }),
  taskScan: () => guard(async () => { await api("/api/scan", { method: "POST" }); toast("Asked for a scan; it starts within a minute"); }),
  taskBackup: () => guard(async () => { await api("/api/backups/run", { method: "POST" }); toast("Asked for a backup; it takes a minute or so"); }),
} satisfies Actions;
