import type { UpdateState } from "./state";
import type { Actions } from "./types";
import { $, $maybe, api, esc, fmtDateTime, guard, toast } from "./dom";
import { V, drawPart } from "./settings";
import { S } from "./state";
import { mayOpen } from "./router";

/** "Update 1.2" in the top bar. It leads to Settings, which only the owner can open: anyone else it took back to Home */
export function refreshUpdatePill() {
  const p = $("#updPill"), on = !!S.cfg.update_available && mayOpen("settings"); if (!p) return;
  p.classList.toggle("hidden", !on);
  p.innerHTML = on ? `Update<span class="hide-sm"> ${esc(S.cfg.update_latest)}</span>` : "";
}

export function mdLite(md: string) {
  return esc(md).split("\n").map(l => l.startsWith("## ") ? `<h4>${l.slice(3)}</h4>` : l.startsWith("- ") ? `<li>${l.slice(2)}</li>` : l.startsWith("  ") ? ` ${l.trim()}` : l ? `<p>${l}</p>` : "")
    .join("").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>").replace(/(<li>[\s\S]*?)(?=<h4>|$)/g, "<ul>$1</ul>");
}

export function updatesHTML() {
  const u: UpdateState = S.upd || {}, st = u.status || {};
  const busy = ["queued", "running"].includes(st.state ?? "");
  const saved = V("github_token").set;
  return `<div class="row wrap"><div class="grow"><div class="muted small">Installed</div><div class="stat-v">v${esc(u.current || "")}</div></div>
      <div class="grow"><div class="muted small">Latest on GitHub</div><div class="stat-v">${u.latest ? esc(u.latest) : "–"}</div></div>
      <button data-act="updCheck">Check now</button></div>
    <div class="small muted" style="margin:6px 0 10px">${u.checked ? "Checked " + fmtDateTime(u.checked) : "Not checked yet"}${u.error ? ` · <span class="err">${esc(u.error)}</span>` : ""}</div>
    ${busy || st.state ? `<div id="updStatus">${updStatusHTML(u, false)}</div>` : ""}
    ${u.available && !busy ? `<div class="card" style="background:var(--soft);border-color:var(--accent)"><div class="row wrap"><b class="grow">${esc(u.latest)} is available</b>
        <button class="primary" data-act="updApply" ${u.updater_online ? "" : "disabled"}>Update now</button></div>
        ${u.updater_online ? "" : '<div class="small err" style="margin-top:6px">The updater isn\'t running on the NAS yet. Run <code>install.sh</code> on the NAS once (see the README); after that, updates install from here.</div>'}
        ${u.notes ? `<div class="notes">${mdLite(u.notes)}</div>` : ""}</div>` : !busy && u.latest ? `<div class="small">✓ You're on the latest version.</div>` : ""}
    <h3>System tools</h3><div id="sysbox">${systemHTML()}</div>
    <h3>Restart</h3>
    <p class="small">Restarts OneNAS itself: its pages, the background worker and the inbox. Your files, the database and other apps on the NAS aren't touched. It takes about half a minute, and whatever was being read carries on afterwards.</p>
    <div class="row wrap"><button data-act="updRestart" ${u.updater_online ? "" : "disabled"}>Restart OneNAS</button>${u.updater_online ? "" : '<span class="small muted">Needs the updater, which isn\'t running on the NAS.</span>'}</div>
    <h3>Update source</h3>
    <p class="small">Updates come from <code>${esc(u.repo || "")}</code>, branch <code>${esc(u.branch || "main")}</code>. For safety this can only be changed in <code>.env</code> on the NAS (<code>UPDATE_REPO</code>, <code>UPDATE_BRANCH</code>), not here.</p>
    <div class="field"><label>GitHub token (needed for a private repo)</label><input type="password" data-k="github_token" autocomplete="off" placeholder="${saved ? "Saved. Leave blank to keep it" : "Paste a read-only token"}">
      <div class="small muted" style="margin-top:4px">On GitHub: Settings → Developer settings → Fine-grained tokens → Generate. Repository access: only this repo. Permissions: Contents → Read-only.</div></div>
    <div class="field"><label>Check for updates automatically</label><select data-k="update_check">${[["daily", "Once a day"], ["weekly", "Once a week"], ["monthly", "Once a month"], ["off", "Never (only when I click Check now)"]].map(([v, l]) => `<option value="${v}" ${V("update_check") === v ? "selected" : ""}>${l}</option>`).join("")}</select>
      <div class="small muted" style="margin-top:4px">OneNAS only tells you about a new version; nothing installs until you click Update.</div></div>`;
}

/** The monthly refresh of ffmpeg, LibreOffice and the rest inside OneNAS's images */
export function systemHTML() {
  const y = S.upd?.system; if (!y) return "";
  const busy = y.state === "queued" || y.state === "running";
  return `<p class="small muted">The programs OneNAS uses inside its containers (ffmpeg, LibreOffice, Ghostscript and others) get their security fixes by being fetched again about once a month, at 4 in the morning. The new ones are tried first; if anything's wrong, OneNAS keeps the ones it has. OneNAS is away for under a minute.</p>
    <div class="row wrap"><select id="sysAuto" aria-label="Monthly refresh" style="max-width:260px"><option value="1" ${y.auto ? "selected" : ""}>Refresh once a month</option><option value="" ${y.auto ? "" : "selected"}>Only when I ask</option></select>
      <button data-act="sysNow" ${busy ? "disabled" : ""}>${busy ? "Refreshing…" : "Refresh now"}</button><span class="small muted">${y.done ? `Last refreshed ${fmtDateTime(y.done)}` : "Not refreshed yet"}</span></div>
    ${busy ? `<p class="small">${esc(y.message || "Waiting for the updater")}. It takes 5 to 20 minutes; you can leave this page.</p>` : y.state === "failed" ? `<p class="small err">${esc(y.message)}</p>` : ""}`;
}
let sysPoll: ReturnType<typeof setTimeout> | undefined;
export function watchSystem() {
  const sel = $maybe<HTMLSelectElement>("#sysAuto");
  // Saved as soon as it's chosen. Saved or refused, the box then counts as drawn with what the NAS has: a choice that's only left standing in it would be
  // taken for something typed, and kept when the part is drawn again (drawPart)
  if (sel) sel.onchange = () => guard(async () => {
    try { if (S.upd) S.upd.system = await api("/api/updates/system", { method: "POST", body: { auto: !!sel.value } }); }
    finally {
      const auto = S.upd?.system?.auto ? "1" : "";
      for (const o of $maybe<HTMLSelectElement>("#sysAuto")?.options ?? []) o.defaultSelected = o.selected = o.value === auto;
    }
    toast("Saved", 1200);
  });
  clearTimeout(sysPoll);
  if (S.upd?.system && ["queued", "running"].includes(S.upd.system.state ?? "")) sysPoll = setTimeout(async () => {
    if (!$maybe("#sysbox")) return;
    const u = await api<UpdateState>("/api/updates").catch(() => null);       // OneNAS restarts at the end
    if (u && S.upd) S.upd.system = u.system;
    const b = $maybe("#sysbox"); if (b) b.innerHTML = systemHTML(); watchSystem();
  }, 5000);
}

// Progress is read from the updater's status and its build log, and never goes backwards.
export const UPD_STAGES = ["Download", "Build", "Restart", "Done"];

export function updProgress(u: UpdateState, offline: boolean) {
  const st = u.status || {}, log = u.log || "";
  let pct = 2, stage = 0, label = st.message || "Waiting for the updater…";
  if (offline) { pct = 95; stage = 2; label = "Restarting OneNAS…"; }
  else if (st.state === "done") { pct = 100; stage = 3; }
  else if (st.state === "queued") { pct = 3; label = "Waiting for the updater to start…"; }
  else if (st.state === "running" || st.state === "failed") {
    const started = (log.match(/Container \S+\s+Started/g) || []).length;
    const recreating = /Container \S+\s+(Recreate|Starting)/.test(log);
    const ids = [...log.matchAll(/^#(\d+) /gm)].map(m => +m[1]);
    const finished = new Set([...log.matchAll(/^#(\d+) (DONE|CACHED)/gm)].map(m => m[1])).size;
    if (started || recreating) { stage = 2; pct = 88 + Math.min(3, started) * 3; label = "Restarting OneNAS…"; }
    else if (ids.length || /Rebuilding/.test(st.message || "")) {
      stage = 1; pct = 12 + Math.round(70 * Math.min(1, finished / Math.max(18, ...ids)));
      if (/exporting to image/.test(log)) pct = Math.max(pct, 84);
      label = "Building the new version";
    } else { stage = 0; pct = 8; label = st.message || "Downloading"; }
  }
  if (st.state !== "failed") S.updPct = Math.max(S.updPct || 0, pct); else S.updPct = S.updPct || pct;
  return { pct: st.state === "failed" ? S.updPct : Math.max(S.updPct, pct), stage, label };
}

export function updStatusHTML(u: UpdateState, offline: boolean) {
  const st = u.status || {};
  const failed = st.state === "failed", done = st.state === "done" && !offline;
  const p = updProgress(u, offline);
  const secs = S.updStart ? Math.round((Date.now() - S.updStart) / 1000) : 0;
  const open = S.updLogOpen ?? failed;
  return `<div class="upd ${failed ? "failed" : done ? "done" : ""}">
      <div class="upd-head"><b>${failed ? "Update failed" : done ? esc(st.message || "Updated") : esc(p.label)}</b>
        <span class="muted small">${failed || done ? "" : `${p.pct}%${secs ? ` · ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}` : ""}`}</span></div>
      <div class="bar"><i style="width:${p.pct}%"></i></div>
      <div class="upd-steps">${UPD_STAGES.map((s, i) => `<span class="${failed && i === p.stage ? "bad" : i < p.stage || done ? "ok" : i === p.stage ? "now" : ""}">${i < p.stage || done ? "✓" : failed && i === p.stage ? "✕" : i + 1} ${s}</span>`).join("")}</div>
      ${failed ? `<div class="small err" style="margin-top:8px">${esc(st.message || "")}</div>` : !done ? `<div class="small muted" style="margin-top:8px">This takes a few minutes. You can leave this page; the update keeps going, and OneNAS reloads itself when it's done.</div>` : ""}
      ${u.log ? `<details class="upd-log" ${open ? "open" : ""}><summary class="small">Details</summary><pre>${esc(u.log)}</pre></details>` : ""}
    </div>`;
}

export function renderUpdStatus(u: UpdateState, offline = false) {
  const el = $("#updStatus"); if (!el) return;
  const pre = el.querySelector(".upd-log pre");
  const stick = !pre || pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 20;
  el.innerHTML = updStatusHTML(u, offline);
  const np = el.querySelector(".upd-log pre"); if (np && stick) np.scrollTop = np.scrollHeight;
}

export async function pollUpdate() {
  const before = S.cfg.version;
  S.updStart = S.updStart || Date.now(); S.updPct = S.updPct || 0;
  for (let i = 0; i < 600; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const u = await api<UpdateState>("/api/updates").catch(() => null);
    if (!u) { renderUpdStatus(S.upd || {}, true); continue; }
    if (u.current !== before) {
      S.upd = { ...u, status: { state: "done", message: `Updated to v${u.current}` } }; renderUpdStatus(S.upd);
      toast(`Updated to v${u.current}`); setTimeout(() => location.reload(), 2000); return;
    }
    S.upd = u;
    const busy = !!u.status && ["queued", "running"].includes(u.status.state ?? "");
    if ($("#updStatus")) renderUpdStatus(u);
    else redraw();
    if (!busy) { S.updStart = undefined; S.updPct = 0; return; }
  }
}

/** The Updates part as things are now, if it's the one that's open. The box for the system tools in it is new too, and has to be watched again. */
const redraw = () => { drawPart("updates", updatesHTML); watchSystem(); };

// What this page's buttons and links do (see events.ts)
export const actions = {
  updCheck: () => guard(async () => { const upd = S.upd = await api<UpdateState>("/api/updates/check", { method: "POST" }); if (upd.check && !upd.check.ok) toast(upd.check.message ?? "Couldn't check for updates", 4000); redraw(); S.cfg = await api("/api/config"); refreshUpdatePill(); }),
  updRestart: btn => guard(async () => {
    if (!confirm("Restart OneNAS now? It's back in about half a minute.")) return;
    await api("/api/updates/restart", { method: "POST" });
    if (btn instanceof HTMLButtonElement) { btn.disabled = true; btn.textContent = "Restarting…"; }
    toast("Restarting. This page reloads when OneNAS is back.", 8000);
    const up = async () => { try { return (await fetch("/api/health", { cache: "no-store" })).ok; } catch { return false; } };
    const end = Date.now() + 180000;
    let went = false;                                     // first it has to go away, then come back
    const look = async () => {
      const ok = await up();
      if (!ok) went = true;
      if ((went && ok) || Date.now() > end) { location.reload(); return; }
      if (!went && Date.now() > end - 150000) went = true;   // never saw it go (a quick restart): half a minute is enough
      setTimeout(() => void look(), 2000);
    };
    setTimeout(() => void look(), 3000);
  }),
  sysNow: () => guard(async () => { const y = await api<UpdateState["system"]>("/api/updates/system", { method: "POST", body: { now: true } }); if (S.upd) S.upd.system = y; const b = $maybe("#sysbox"); if (b) b.innerHTML = systemHTML(); watchSystem(); }),
  updApply: () => guard(async () => {
    if (!confirm(`Install ${S.upd?.latest ?? "the update"}? OneNAS will be unavailable for a few minutes while it rebuilds. Your settings and index are kept.`)) return;
    await api("/api/updates/apply", { method: "POST" });
    S.updStart = Date.now(); S.updPct = 0; S.updLogOpen = false;
    S.upd = await api<UpdateState>("/api/updates"); redraw(); pollUpdate();
  }),
} satisfies Actions;

// Remember whether the build log is open, and keep it scrolled to the end when it opens.
// ("toggle" doesn't bubble, so listen while it travels down.)
document.addEventListener("toggle", e => {
  const d = e.target;
  if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("upd-log")) return;
  S.updLogOpen = d.open;
  const pre = d.querySelector("pre"); if (d.open && pre) pre.scrollTop = pre.scrollHeight;
}, true);
