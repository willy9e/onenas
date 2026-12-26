// Apps: the Docker containers on the NAS (OneNAS's own, Immich, Tailscale...), whether each is
// running and healthy, its CPU and memory, whether a newer image is out, a restart button and its log.
import type { Actions, App, AppLog, Apps } from "./types";
import { $, api, esc, fmtDate, fmtDateTime, guard, icon, toast } from "./dom";
import { S, onPage, view } from "./state";
import { pref } from "./prefs";

const ago = (s: number | null) => s == null ? "" : s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : s < 172800 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} days`;

/** Docker's "3.953MiB" as "4 MB", the way sizes are written everywhere else */
function memory(m: string | null) {
  const x = m?.match(/^([\d.]+)\s*([KMGT]?)i?B$/i);
  if (!x) return m ?? "";
  const n = Number(x[1]), u = (x[2] ?? "").toUpperCase();
  return u === "K" || !u ? "under 1 MB" : `${u === "M" ? Math.round(n) : n.toFixed(1)} ${u}B`;
}
/** The image's name without the 64-character fingerprint some carry (it's in the tooltip) */
const image = (s: string) => s.replace(/@sha256:[0-9a-f]+$/, "");

function stateChip(a: App) {
  if (a.state === "running" && a.health === "unhealthy") return '<span class="chip due over">Unhealthy</span>';
  if (a.state === "running" && a.health === "starting") return '<span class="chip due soon">Starting</span>';
  if (a.state === "running") return '<span class="chip">Running</span>';
  if (a.state === "restarting") return '<span class="chip due over">Restarting over and over</span>';
  if (a.state === "exited") return `<span class="chip ${a.exit_code ? "due over" : "lock"}">${a.exit_code ? `Stopped (error ${a.exit_code})` : "Stopped"}</span>`;
  return `<span class="chip lock">${esc(a.state)}</span>`;
}

function row(a: App) {
  return `<tr><td><b>${esc(a.service || a.name)}</b><div class="small muted ellip" title="${esc(a.image)}">${esc(image(a.image))}</div></td>
    <td>${stateChip(a)}${a.update ? ' <span class="chip due soon" title="A newer image is published for this tag">Update</span>' : ""}</td>
    <td class="small">${a.up_seconds != null ? ago(a.up_seconds) : ""}${a.restarts ? `<div class="${a.restarts > 5 ? "err" : "muted"}">${a.restarts} restart${a.restarts === 1 ? "" : "s"}</div>` : ""}</td>
    <td class="small">${a.cpu != null ? `${a.cpu.toFixed(1)}%` : ""}</td>
    <td class="small">${esc(memory(a.mem))}</td>
    <td class="small">${a.ports.map(p => { const port = p.split("→")[0]; return `<a href="${esc(`${location.protocol}//${location.hostname}:${port}`)}" target="_blank" rel="noopener">${esc(port)}</a>`; }).join(" ")}</td>
    <td><div class="row" style="justify-content:flex-end"><button class="sm" data-act="appLogs" data-name="${esc(a.name)}">Log</button>${a.can_restart ? `<button class="sm" data-act="appRestart" data-name="${esc(a.name)}">Restart</button>` : ""}</div></td></tr>`;
}

export async function viewApps() {
  const here = onPage("apps"), d = S.apps = await api<Apps>("/api/apps");
  if (!here()) return;
  const pins = pref("apps.pins").map(x => x.toLowerCase());
  const pinned = (a: App) => pins.includes(a.name.toLowerCase()) || pins.includes((a.service || "").toLowerCase());
  const list = d.apps.filter(a => !(pref("apps.hide_stopped") && a.state !== "running" && !d.problems.includes(a.name)) && !(pref("apps.hide_onenas") && a.built_here && /onenas/i.test(a.project + a.name)));
  const groups = new Map<string, App[]>();
  if (list.some(pinned)) groups.set("Pinned", list.filter(pinned));
  for (const a of list.filter(a => !pinned(a))) { const g = pref("apps.group") ? a.project || "Other" : "All apps"; groups.set(g, [...(groups.get(g) ?? []), a]); }
  // The same column widths in every table, so they line up from one app to the next
  const head = '<colgroup><col><col style="width:150px"><col style="width:100px"><col style="width:70px"><col style="width:100px"><col style="width:120px"><col style="width:170px"></colgroup><thead><tr><th>App</th><th>State</th><th>Up for</th><th>CPU</th><th>Memory</th><th>Ports</th><th></th></tr></thead>';
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Apps</h2><span class="muted small">${d.apps.length} containers on this NAS</span>
      <button class="sm right" data-act="appsRefresh">${icon("history")}Refresh</button></div>
    ${!d.online ? `<div class="card warn-note small">OneNAS's updater service isn't running, and it's what reads Docker. Run install.sh on the NAS once (or update OneNAS) to add it.</div>` : ""}
    ${d.problems.length ? `<div class="card small"><b class="err">Needs a look:</b> ${d.problems.map(esc).join(", ")}</div>` : ""}
    ${d.updates.length ? `<div class="card small"><b>Newer images published:</b> ${d.updates.map(esc).join(", ")}. Update them the way you installed them (UGOS's Docker app, Portainer, or <code>docker compose pull && docker compose up -d</code>). OneNAS updates itself in Settings → Updates.</div>` : ""}
    ${[...groups].map(([g, list]) => `<div class="card"><b>${esc(g)}</b><div class="tablewrap"><table class="apps">${head}<tbody>${list.map(row).join("")}</tbody></table></div></div>`).join("")}
    ${!d.apps.length && d.online ? '<div class="empty">No containers reported yet. Give it a minute.</div>' : ""}
    <div id="applog"></div>
    <p class="muted small">${d.checked ? `Read ${fmtDateTime(d.checked)}. ` : ""}${d.updates_checked ? `Image updates checked ${fmtDate(d.updates_checked)}. ` : ""}Refreshed every minute; newer images are looked up once a day. Images built on this NAS (like OneNAS's) aren't checked.</p>`;
}

export const actions: Actions = {
  appsRefresh: () => guard(async () => { await api("/api/apps/refresh", { method: "POST" }); toast("Refreshing…"); setTimeout(() => guard(viewApps), 4000); }),
  appRestart: el => guard(async () => {
    const n = el.dataset.name ?? "";
    if (!confirm(`Restart ${n}? It stops for a few seconds.`)) return;
    // The NAS takes up to ten seconds to answer while the updater is still on the request before this one
    el.disabled = true; el.textContent = "Asking…";
    try { await api(`/api/apps/${encodeURIComponent(n)}/restart`, { method: "POST" }); }
    finally { el.disabled = false; el.textContent = "Restart"; }
    toast(`Restarting ${n}…`); setTimeout(() => guard(viewApps), 6000);
  }),
  appLogs: el => guard(async () => {
    const n = el.dataset.name ?? "", url = `/api/apps/${encodeURIComponent(n)}/logs`, box = $("#applog");
    box.innerHTML = `<div class="card"><div class="row"><b class="grow">${esc(n)}: recent log</b><button class="sm" data-act="appLogClose">Close</button></div><pre class="applogpre small">Asking for the log…</pre></div>`;
    box.scrollIntoView({ block: "start" });
    const pre = $("#applog pre");       // this log's own place: off the page once it's closed or another log is asked for
    try { await api(url, { method: "POST" }); } catch (e) { if (pre.isConnected) box.innerHTML = ""; throw e; }
    for (let i = 0; i < 20; i++) {
      await new Promise(r => setTimeout(r, 1500));
      if (!pre.isConnected) return;
      const l = await api<AppLog>(url);
      if (l.ready) { pre.textContent = l.text || "(empty)"; pre.scrollTop = pre.scrollHeight; return; }
    }
    pre.textContent = "The log didn't arrive. Is the updater service running?";
  }),
  appLogClose: () => { $("#applog").innerHTML = ""; },
};
