// One drive in full: what its health means, its numbers and how they've changed, its self-tests,
// and every reading it reports (Status → click a drive)
import type { Actions, DriveDay, DriveDetail } from "./types";
import { api, esc, fmtBytes, fmtDate, fmtDateTime, guard, localDay, toast } from "./dom";
import { go } from "./router";
import { onPage, view } from "./state";

const ST: Record<string, [string, string]> = { ok: ["Healthy", ""], warn: ["Needs attention", "due soon"], fail: ["Failing", "due over"], unknown: ["No health data", "lock"] };
let cur: DriveDetail | null = null;

const days = (h: number | null) => h == null ? "–" : h >= 24 * 365 ? `${(h / 24 / 365).toFixed(1)} years` : `${Math.round(h / 24).toLocaleString()} days`;

/** A small line chart of one reading over the days recorded */
function spark(rows: DriveDay[], k: keyof DriveDay, label: string, unit = "") {
  const pts = rows.filter(r => typeof r[k] === "number") as (DriveDay & Record<string, number>)[];
  if (pts.length < 2) return "";
  const vals = pts.map(r => Number(r[k])), lo = Math.min(...vals), hi = Math.max(...vals), w = 520, h = 70, span = hi - lo || 1;
  const xy = vals.map((v, i) => `${(i / (vals.length - 1) * w).toFixed(1)},${(h - 6 - (v - lo) / span * (h - 12)).toFixed(1)}`).join(" ");
  return `<div class="dspark"><div class="row small"><b class="grow">${label}</b><span class="muted">${fmtDate(pts[0].day + "T12:00:00")} – now · ${lo.toLocaleString()}${unit} to ${hi.toLocaleString()}${unit}</span></div>
    <svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="${esc(label)} over time"><polyline points="${xy}" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg></div>`;
}

/** How a reading changed over the last 30 days of history */
function trend(rows: DriveDay[], k: "reallocated" | "pending" | "uncorrectable") {
  const back = localDay(new Date(Date.now() - 30 * 864e5));
  const old = rows.find(r => r.day >= back && r[k] != null), now = rows[rows.length - 1];
  if (!old || !now || now[k] == null || old.day === now.day) return "";
  const dlt = Number(now[k]) - Number(old[k]);
  return dlt > 0 ? `<span class="chip due over">up ${dlt.toLocaleString()} since ${fmtDate(old.day + "T12:00:00")}</span>` : `<span class="chip">no change since ${fmtDate(old.day + "T12:00:00")}</span>`;
}

export async function viewDrive(_p: unknown, key?: string) {
  if (!key) return go("status");             // no drive in the address: they're all listed there
  const here = onPage("drives");
  const d = await api<DriveDetail>(`/api/drives/${encodeURIComponent(key ?? "")}`), r = d.readings, h = d.history;
  if (!here()) return;
  cur = d;
  const field = { "Reallocated sectors": "reallocated", "Sectors waiting to be reallocated": "pending", "Unreadable sectors": "uncorrectable", "Uncorrectable errors": "uncorrectable" } as const;
  const nums: [string, string][] = [
    ["Temperature", r.temp != null ? `${r.temp}°C${d.temp_min != null && d.temp_max != null ? ` <span class="muted small">(${d.temp_min}–${d.temp_max}°C over its life)</span>` : ""}` : "–"],
    ["Powered on", days(r.hours)], ["Power cycles", d.power_cycles != null ? d.power_cycles.toLocaleString() : "–"],
    ["Written over its life", r.written != null ? fmtBytes(r.written) : "–"],
    ...(r.wear != null ? [["Rated life used", `${r.wear}%`] as [string, string]] : []),
    ...(d.unsafe_shutdowns != null ? [["Power lost without shutting down", d.unsafe_shutdowns.toLocaleString()] as [string, string]] : []),
    ["Errors it has logged", d.errors_logged != null ? d.errors_logged.toLocaleString() : "0"]];
  view().innerHTML = `<div class="toolbar"><a href="#/status" class="small">‹ Status</a></div>
    <div class="toolbar"><h2 style="margin:0">${esc(d.name)}</h2><span class="chip ${ST[d.status][1]}">${ST[d.status][0]}</span><span class="muted">${[d.device, d.size && fmtBytes(d.size)].filter(Boolean).map(String).map(esc).join(" · ")}</span></div>
    <div class="card note ${d.status === "fail" ? "bad" : ""}" style="margin-bottom:12px">${d.status === "ok" ? "" : `<b>${esc(d.notes.join(" · "))}</b><br>`}${esc(d.advice)}</div>
    ${d.issues.length ? `<div class="card proprep"><h3 style="margin-top:0">What to look at</h3>${d.issues.map(i => `<div style="padding:6px 0;border-bottom:1px solid var(--line)"><div class="row"><b class="grow">${esc(i.name)}: ${esc(i.value)}</b>${i.name in field ? trend(h, field[i.name as keyof typeof field]) : ""}</div><div class="small muted">${esc(i.what)}</div></div>`).join("")}</div>` : ""}
    <div class="dnums">${nums.map(([k, v]) => `<div class="card"><div class="muted small">${k}</div><b>${v}</b></div>`).join("")}</div>
    ${h.length >= 2 ? `<div class="card proprep"><h3 style="margin-top:0">Over time</h3>${spark(h, "temp", "Temperature", "°C")}${h.some(x => x.reallocated) ? spark(h, "reallocated", "Reallocated sectors") : ""}${h.some(x => x.pending) ? spark(h, "pending", "Sectors waiting to be reallocated") : ""}${h.some(x => x.wear != null) ? spark(h, "wear", "Rated life used", "%") : ""}</div>`
      : `<p class="small muted">OneNAS starts keeping this drive's readings day by day now; charts of how they change show up after a couple of days.</p>`}
    <div class="card proprep"><div class="row"><h3 style="margin:0" class="grow">Self-tests</h3>${d.can_test ? `<button class="sm" data-act="driveTest" ${d.test_running ? "disabled" : ""}>${d.test_running ? "Testing…" : "Run a short self-test"}</button>` : ""}</div>
      <p class="small muted">The drive checks itself (about two minutes; your files aren't touched, and the drive keeps working). The result shows here when it's done.</p>
      ${d.tests.length ? `<table class="small"><tr class="muted"><td>Test</td><td>Result</td><td class="num">At</td></tr>${d.tests.map(t => `<tr><td>${esc(t.kind)}</td><td class="${t.passed === false ? "err" : ""}">${esc(t.result)}</td><td class="num">${t.hours != null ? days(t.hours) : ""}</td></tr>`).join("")}</table>` : `<p class="small muted">No tests on record.</p>`}</div>
    <div class="card proprep"><h3 style="margin-top:0">About this drive</h3><table class="small">${d.facts.map(f => `<tr><td class="muted" style="padding-right:16px">${esc(f.label)}</td><td>${esc(f.value)}</td></tr>`).join("")}</table></div>
    ${d.attributes.length || d.nvme.length ? `<details class="card proprep"><summary><b>Every reading it reports</b> <span class="muted small">(SMART)</span></summary>
      ${d.attributes.length ? `<p class="small muted">“Value” counts down from 100 or more as a part wears; the drive is in trouble when it reaches “Limit”. “Raw” is the actual count or measurement.</p>
        <div class="tablewrap"><table class="small dattr"><tr class="muted"><td>ID</td><td>Reading</td><td class="num">Value</td><td class="num">Worst</td><td class="num">Limit</td><td class="num">Raw</td></tr>
        ${d.attributes.map(a => `<tr class="${a.failing ? "err" : a.watch ? "warnt" : ""}"><td>${a.id ?? ""}</td><td>${esc(a.name)}</td><td class="num">${a.value ?? ""}</td><td class="num">${a.worst ?? ""}</td><td class="num">${a.thresh ?? ""}</td><td class="num">${esc(a.raw)}</td></tr>`).join("")}</table></div>`
      : `<table class="small">${d.nvme.map(n => `<tr><td class="muted" style="padding-right:16px">${esc(n.name)}</td><td class="num">${esc(n.raw)}</td></tr>`).join("")}</table>`}</details>` : ""}
    <p class="small muted">${d.checked ? `Read ${fmtDateTime(d.checked)}. ` : ""}Read once an hour; <a href="javascript:void 0" data-act="healthNow">read it now</a>.</p>`;
}

export const actions = {
  driveTest: el => guard(async () => {
    if (!cur) return;
    await api(`/api/drives/${encodeURIComponent(cur.key)}/test`, { method: "POST" });
    el.disabled = true; el.textContent = "Testing…"; toast("Self-test started. The result shows here in a few minutes.", 4000);
  }),
} satisfies Actions;
