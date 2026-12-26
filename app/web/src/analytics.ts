import type { Actions, Analytics, FoundBackup, SqlNum } from "./types";
import { $, $maybe, KIND_LABEL, api, dirOf, esc, fmtBytes, fmtDate, guard, icon, toast } from "./dom";
import { parseHash, renderNav } from "./router";
import { hiddenPart } from "./prefs";
import { S, onPage, view } from "./state";

// Charts follow one rule set: single-hue ranked bars, a segmented bar for "what's using the space"
// (fixed color per group), values in text ink beside the marks, hover tooltips, and a table view.
export const GROUP_SLOT: Record<string, number> = { "Your files": 1, "Photo library": 2, "Backups": 3, "Apps (Docker)": 4, "Recycle bin": 5, "System & other": 6 };

/** How long ago: a Unix time in seconds, or a date string */
export const ago = (t: number | string | null | undefined) => { if (!t) return "never"; const s = (Date.now() - (typeof t === "number" ? t * 1000 : new Date(t).getTime())) / 1000;
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : Math.round(s / 86400) === 1 ? "1 day ago" : `${Math.round(s / 86400)} days ago`; };

export const pct = (a: number, b: number) => b ? (a / b * 100) : 0;

/** A chart card; with table rows, a Table button shows the same numbers as a table */
export function vizCard(title: string, sub: string, body: string, tableRows?: (string | number)[][] | null, cols: string[] = []) {
  const id = "t" + Math.random().toString(36).slice(2, 8);
  return `<div class="card viz"><div class="viz-head"><div><b>${title}</b>${sub ? `<div class="small muted">${sub}</div>` : ""}</div>
    ${tableRows ? `<button class="sm ghost" data-act="vizTable" data-t="${id}">Table</button>` : ""}</div>${body}
    ${tableRows ? `<div class="viz-table hidden" id="${id}"><table><tr>${cols.map(c => `<th>${c}</th>`).join("")}</tr>${tableRows.map(r => `<tr>${r.map((v, i) => `<td class="${i ? "num" : ""}">${v}</td>`).join("")}</tr>`).join("")}</table></div>` : ""}</div>`;
}

/** One ranked bar */
export interface BarRow { label: string; value: number; text: string; tip?: string; href?: string }
export function hbars(rows: BarRow[]) {
  const max = Math.max(1, ...rows.map(r => Number(r.value)));
  return `<div class="hbars">${rows.map(r => `<div class="hb" tabindex="0" data-tip="${esc(r.tip || "")}">
      <div class="hb-l" title="${esc(r.label)}">${r.href ? `<a href="${r.href}">${esc(r.label)}</a>` : esc(r.label)}</div>
      <div class="hb-t"><i style="width:${Math.max(0.6, Number(r.value) / max * 100)}%"></i><span>${esc(r.text)}</span></div></div>`).join("")}</div>`;
}

/** The whole disk in one bar: what was measured, what's in use without having been measured, and what the disk says is free */
export function segbar(groups: { name: string; bytes: number }[], disk: { total: number; free: number; used: number }) {
  const parts = groups.filter(g => g.bytes > 0).map(g => ({ name: g.name, bytes: g.bytes, look: "s" + GROUP_SLOT[g.name] }));
  // The disk keeps a little for itself, so there's always some left over: that's no news under 1%. The room that it holds back for
  // the system (5% of it on many) is neither free nor used, and isn't in here
  const rest = disk.used - parts.reduce((t, g) => t + g.bytes, 0);
  if (rest > disk.total / 100) parts.push({ name: "Not measured", bytes: rest, look: "rest" });
  if (disk.free > 0) parts.push({ name: "Free", bytes: disk.free, look: "free" });
  return `<div class="segbar">${parts.map(g => { const p = pct(g.bytes, disk.total);
      return `<i class="${g.look}" style="flex-grow:${g.bytes}" tabindex="0" data-tip="${esc(`${g.name}: ${fmtBytes(g.bytes)} (${p.toFixed(1)}%)`)}">${p >= 9 ? `<span>${Math.round(p)}%</span>` : ""}</i>`; }).join("")}</div>
    <div class="seglegend">${parts.map(g => `<span><b class="sw ${g.look}"></b>${esc(g.name)} <span class="muted">${fmtBytes(g.bytes)}</span></span>`).join("")}</div>`;
}

export function columns(rows: { label: string; value: number; tip: string }[]) {
  const max = Math.max(1, ...rows.map(r => r.value));
  const every = Math.ceil(rows.length / 12);
  return `<div class="cols">${rows.map((r, i) => `<div class="col" tabindex="0" data-tip="${esc(r.tip)}"><div class="col-t"><i style="height:${Math.max(1, r.value / max * 100)}%"></i></div>
    <div class="col-l">${i % every === 0 || i === rows.length - 1 ? esc(r.label) : ""}</div></div>`).join("")}</div>`;
}

export function lineChart(points: { x: Date; y: number }[]) {
  const W = 600, H = 180, P = { l: 52, r: 12, t: 10, b: 22 };
  const xs = points.map(p => +p.x), ys = points.map(p => p.y);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y1 = Math.max(...ys) * 1.05, y0 = 0;
  const X = (v: number) => P.l + (v - x0) / Math.max(1, x1 - x0) * (W - P.l - P.r), Y = (v: number) => H - P.b - (v - y0) / Math.max(1, y1 - y0) * (H - P.t - P.b);
  const d = points.map((p, i) => `${i ? "L" : "M"}${X(+p.x).toFixed(1)},${Y(p.y).toFixed(1)}`).join("");
  const ticks = [0, 0.5, 1].map(f => y0 + f * (y1 - y0));
  return `<svg class="line" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" data-pts='${JSON.stringify(points.map(p => [X(+p.x), Y(p.y), p.x.toLocaleDateString(), fmtBytes(p.y)]))}'>
    ${ticks.map(t => `<line class="grid" x1="${P.l}" x2="${W - P.r}" y1="${Y(t)}" y2="${Y(t)}"/><text class="ax" x="${P.l - 6}" y="${Y(t) + 4}" text-anchor="end">${fmtBytes(t)}</text>`).join("")}
    <path class="area" d="${d}L${X(x1)},${Y(0)}L${X(x0)},${Y(0)}Z"/><path class="ln" d="${d}"/>
    <text class="ax" x="${P.l}" y="${H - 4}">${points[0].x.toLocaleDateString()}</text><text class="ax" x="${W - P.r}" y="${H - 4}" text-anchor="end">${points[points.length - 1].x.toLocaleDateString()}</text>
    <line class="xh hidden" y1="${P.t}" y2="${H - P.b}"/><circle class="dot hidden" r="4.5"/></svg>`;
}

export function statusChip(b: FoundBackup) {
  if (!b.status) return `<span class="small muted">changed ${ago(b.last)}</span>`;
  const [ic, word] = ({ good: ["✓", "Up to date"], warning: ["!", "Getting old"], serious: ["✕", "Overdue"] } as const)[b.status];
  return `<span class="chipst ${b.status}"><b>${ic}</b>${word} · last ${ago(b.last)}</span>`;
}

export const BACKUP_ICON: Record<string, string> = { "Time Machine": "🕘", "Windows File History": "🪟", "Windows system image": "🪟", "iPhone / iPad": "📱", "Carbon Copy Cloner": "🧬", "Folder backup": "🗂️" };

/** The endings "Installers and disk images" counts (INSTALLER_EXT in analytics.py), so its link shows the files its number is of */
const INSTALLERS = ".dmg,.pkg,.exe,.msi,.iso,.appimage,.deb,.rpm";

export async function viewAnalytics() {
  const here = onPage("analytics");
  if (!here()) return;
  renderNav("analytics");
  view().innerHTML = `<div class="empty">Crunching numbers…</div>`;
  const a = await api<Analytics>("/api/analytics");
  if (!here()) return;
  const ix = a.index, v = a.volume, t = ix.totals;
  const disk = v && v.disk;
  const hero = disk ? (() => { const used = pct(disk.used, disk.total);
      return `<div class="card viz hero"><div class="row wrap" style="justify-content:space-between;align-items:flex-end;gap:12px">
        <div><div class="muted small">Used on this NAS</div><div class="hero-n">${fmtBytes(disk.used)}</div>
          <div class="muted">of ${fmtBytes(disk.total)} · <b>${fmtBytes(disk.free)}</b> free</div></div>
        <div class="small muted" style="text-align:right">${a.running ? "Measuring now…" : `Measured ${ago(v.at)}${v.seconds ? ` in ${Math.round(v.seconds / 60) || "<1"} min` : ""}`}<br>
          <button class="sm" data-act="anScan" ${a.running ? "disabled" : ""}>Measure again</button></div></div>
        <div class="meter ${used > 90 ? "serious" : used > 80 ? "warning" : ""}" tabindex="0" data-tip="${used.toFixed(1)}% used"><i style="width:${used}%"></i></div>
        ${used > 80 ? `<div class="small" style="margin-top:6px"><span class="chipst ${used > 90 ? "serious" : "warning"}"><b>!</b>${used > 90 ? "Almost full" : "Getting full"}</span></div>` : ""}
        <h3 style="margin:18px 0 8px">What's using the space</h3>${segbar(v.groups, disk)}
        ${!v.whole_volume ? `<div class="small muted" style="margin-top:8px">Only your OneNAS folder is measured. Update OneNAS (it adds a read-only view of the whole volume) to include Immich, apps and backups stored elsewhere.</div>` : ""}
        ${v.truncated ? `<div class="small muted" style="margin-top:8px">The volume is very large, so this measurement stopped early; numbers are a lower bound.</div>` : ""}</div>`; })()
    : `<div class="card viz hero"><b>Measuring your NAS…</b><div class="small muted" style="margin-top:4px">The first full measurement runs in the background and can take a while on a big NAS. Indexed files are shown below in the meantime.</div>
        <button class="sm" style="margin-top:8px" data-act="anScan" ${a.running ? "disabled" : ""}>${a.running ? "Measuring…" : "Measure now"}</button></div>`;

  const c = ix.cleanup, extra = Number(c.duplicates.files), copies = `${extra.toLocaleString()} extra cop${extra === 1 ? "y" : "ies"}`;
  const tiles = [
    ["Indexed files", Number(t.files).toLocaleString(), fmtBytes(t.bytes)],
    ["Duplicates", fmtBytes(c.duplicates.bytes), copies, "#/dupes"],
    ["Recycle bin", v ? fmtBytes(v.recycle) : "–", v && v.recycle ? "See what's in it" : "deleted, not yet emptied", v && v.recycle ? "#/recycle" : ""],
    ["Backups", v ? String(v.backups.length) : "–", v && v.backups.length ? fmtBytes(v.backups.reduce((s: number, b) => s + b.bytes, 0)) : "none found"],
  ].map(([k, val, sub, href]) => `<div class="card stat"><div class="muted">${k}</div><div class="v">${val}</div><div class="muted small">${href ? `<a href="${href}">${sub}</a>` : sub}</div></div>`).join("");

  const backups = v && v.backups.length ? `<div class="card viz"><div class="viz-head"><div><b>Backups</b><div class="small muted">Found on the NAS. Scheduled backups older than ${a.backup_warn_days} days are flagged.</div></div></div>
      ${v.backups.map(b => `<div class="bk"><div class="bk-i">${BACKUP_ICON[b.kind] || "🗂️"}</div><div class="grow" style="min-width:0"><b>${esc(b.name)}</b> <span class="muted small">${esc(b.kind)}${b.snapshots ? ` · ${b.snapshots} backups kept` : ""}</span>
        <div class="small muted ellip" title="${esc(b.path)}">${esc(b.path)}</div></div><div style="text-align:right"><div><b>${fmtBytes(b.bytes)}</b></div>${statusChip(b)}</div></div>`).join("")}</div>`
    : v ? `<div class="card viz"><b>Backups</b><div class="small muted" style="margin-top:4px">No backups found on this NAS. Mac Time Machine, Windows File History, iPhone backups and folders named "Backup" show up here automatically. To back up a Mac: on the NAS, turn on Time Machine for a shared folder; on the Mac, System Settings → General → Time Machine → Add Backup Disk.</div></div>` : "";

  const cleanup: [bytes: number, title: string, sub: string, href: string, cta: string][] = ([
    [c.duplicates.bytes, "Duplicate files", `${copies} of ${extra === 1 ? "a file" : "files"} you already have`, "#/dupes", "Review duplicates"],
    [v ? v.recycle : 0, "Recycle bin", "Files deleted over the network but still taking space", "#/recycle", "See what's in it"],
    [c.installers.bytes, "Installers and disk images", `${Number(c.installers.files).toLocaleString()} .dmg, .exe, .iso and similar files`, "#/search?sort=largest&ext=" + encodeURIComponent(INSTALLERS), "Show them"],
    [c.big_videos.bytes, "Large videos (over 1 GB)", `${Number(c.big_videos.files).toLocaleString()} videos`, "#/search?kind=video&size_min=1024&sort=largest", "Show them"],
    [c.old.bytes, "Not changed in 5+ years", `${Number(c.old.files).toLocaleString()} files: good candidates for an archive drive`, "", ""],
    [v ? v.thumb_cache : 0, "Thumbnail caches", "Made by the NAS's own apps; safe, rebuilt if removed", "", ""],
  ] as [SqlNum, string, string, string, string][]).map(([b, ...rest]): [number, string, string, string, string] => [Number(b), ...rest])
    .filter(r => r[0] > 0).sort((x, y) => y[0] - x[0]);
  const cleanupCard = cleanup.length ? `<div class="card viz"><div class="viz-head"><div><b>Where you could free space</b><div class="small muted">Nothing is deleted from here; this just points the way.</div></div><a class="btn sm primary" href="#/cleanup">Make a clean-up plan</a></div>
    ${cleanup.map(([b, title, sub, href, cta]) => `<div class="bk"><div class="grow" style="min-width:0"><b>${title}</b><div class="small muted">${sub}</div></div><div style="text-align:right"><b>${fmtBytes(b)}</b>${href ? `<div class="small"><a href="${href}">${cta}</a></div>` : ""}</div></div>`).join("")}</div>` : "";

  const kinds = ix.kinds.filter(k => Number(k.bytes) > 0).map(k => ({ label: KIND_LABEL[k.kind ?? ""] || k.kind || "(none)", value: Number(k.bytes), text: fmtBytes(k.bytes), tip: `${KIND_LABEL[k.kind ?? ""] || k.kind || "(none)"}: ${fmtBytes(k.bytes)} in ${Number(k.files).toLocaleString()} files`, href: `#/search?kind=${encodeURIComponent(k.kind ?? "")}` }));
  const exts = ix.exts.map(e => ({ label: e.ext, value: Number(e.bytes), text: fmtBytes(e.bytes), tip: `${e.ext}: ${fmtBytes(e.bytes)} in ${Number(e.files).toLocaleString()} files` }));
  const volFolders = v ? v.folders.slice(0, 15) : null;
  const folders = (volFolders || ix.subfolders).map(f => ({ label: f.path, value: Number(f.bytes), text: fmtBytes(f.bytes), tip: `${f.path}: ${fmtBytes(f.bytes)} · ${Number(f.files).toLocaleString()} files` }));
  const years = ix.years.map(y => ({ label: String(y.year), value: Number(y.bytes), tip: `${y.year}: ${fmtBytes(y.bytes)} in ${Number(y.files).toLocaleString()} files` }));
  const cams = ix.cameras.map(k => ({ label: k.camera || "Unknown", value: Number(k.files), text: Number(k.files).toLocaleString(), tip: `${k.camera}: ${Number(k.files).toLocaleString()} photos${Number(k.raw) ? ` (${Number(k.raw).toLocaleString()} RAW)` : ""}, ${fmtBytes(k.bytes)}` }));
  const hist = ix.history.map(h => ({ x: new Date(h.day), y: Number(h.used) }));

  const H = (p: string) => hiddenPart("analytics.hidden", p);
  const fc = a.forecast;
  const forecast = !fc || fc.used == null ? "" : `<div class="card forecast"><div class="row">${icon("chart")}<b class="grow">${fc.days_left != null
      ? `At this rate the NAS is full in about ${fc.days_left.toLocaleString()} day${fc.days_left === 1 ? "" : "s"}${fc.full_on ? ` (around ${fmtDate(fc.full_on + "T00:00:00")})` : ""}`
      : fc.per_day != null ? "The NAS isn't filling up noticeably" : "When will it be full?"}</b></div>
    <div class="small muted">${fc.per_day != null ? `Growing about ${fmtBytes(Math.max(0, fc.per_day))} a day, over the last ${fc.days} daily measurements.` : `Needs two weeks of daily measurements (${fc.days} so far).`}${fc.days_left != null && fc.days_left < 60 ? " Time to free up space or add a drive: Free up space and Duplicates can help." : ""}</div></div>`;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Analytics</h2></div>
    ${H("forecast") ? "" : forecast}
    ${H("hero") ? "" : hero}${H("tiles") ? "" : `<div class="stats">${tiles}</div>`}
    <div class="vgrid">${H("backups") ? "" : backups}${H("cleanup") ? "" : cleanupCard}
      ${H("types") ? "" : vizCard("By file type", "Space used by each kind of file OneNAS has indexed", hbars(kinds), kinds.map(k => [esc(k.label), k.text]), ["Type", "Size"])}
      ${H("folders") ? "" : vizCard("Biggest folders", volFolders ? "Across the whole NAS" : "In your OneNAS folder", hbars(folders), folders.map(f => [esc(f.label), f.text]), ["Folder", "Size"])}
      ${H("exts") ? "" : vizCard("By file extension", "Top 15 by size", hbars(exts), exts.map(e => [esc(e.label), e.text]), ["Extension", "Size"])}
      ${years.length && !H("age") ? vizCard("By age", "Size of files by the year they were last changed", columns(years), years.map(y => [y.label, fmtBytes(y.value)]), ["Year", "Size"]) : ""}
      ${H("history") ? "" : vizCard("Used space over time", hist.length < 2 ? "Builds up as OneNAS measures once a day" : `${hist[0].x.toLocaleDateString()} to today`,
          hist.length >= 2 ? lineChart(hist) : `<div class="small muted" style="padding:20px 0">Check back tomorrow: the line starts once there are two days of measurements.</div>`,
          hist.length ? hist.map(h => [h.x.toLocaleDateString(), fmtBytes(h.y)]) : null, ["Day", "Used"])}
      ${cams.length && !H("cameras") ? vizCard("Cameras", "Photos with camera details, by camera", hbars(cams), cams.map(k => [esc(k.label), k.text]), ["Camera", "Photos"]) : ""}
      ${H("largest") ? "" : vizCard("Largest files", "", `<div class="lf">${ix.largest.map(f => `<a href="javascript:void 0" data-act="open" data-id="${f.id}" class="lf-r"><span class="ellip" title="${esc(f.path)}">${esc(f.name)}<span class="muted small"> · ${esc(dirOf(f.path) || "/")}</span></span><b>${fmtBytes(f.size)}</b></a>`).join("")}</div>`)}
    </div>`;
  wireViz();
  if (a.running) { clearTimeout(S.anPoll); S.anPoll = setTimeout(() => parseHash().route === "analytics" && viewAnalytics(), 15000); }
}

export function wireViz() {
  let tip = $maybe("#vtip"); if (!tip) { tip = document.createElement("div"); tip.id = "vtip"; tip.className = "vtip hidden"; document.body.appendChild(tip); }
  const show = (el: HTMLElement, x: number, y: number) => { const t = el.dataset.tip; if (!t) return; tip.textContent = t; tip.classList.remove("hidden");
    const r = tip.getBoundingClientRect(); tip.style.left = Math.min(innerWidth - r.width - 8, x + 12) + "px"; tip.style.top = Math.max(8, y - r.height - 12) + "px"; };
  view().querySelectorAll<HTMLElement>("[data-tip]").forEach(el => {
    el.onmousemove = e => show(el, e.clientX, e.clientY);
    el.onmouseleave = el.onblur = () => tip.classList.add("hidden");
    el.onfocus = () => { const r = el.getBoundingClientRect(); show(el, r.left + r.width / 2, r.top); };
  });
  view().querySelectorAll<SVGSVGElement>("svg.line").forEach(svg => {
    const pts = JSON.parse(svg.dataset.pts ?? "[]") as [x: number, y: number, day: string, used: string][];
    const xh = svg.querySelector(".xh"), dot = svg.querySelector(".dot"); if (!xh || !dot || !pts.length) return;
    svg.onmousemove = e => { const b = svg.getBoundingClientRect(), x = (e.clientX - b.left) / b.width * 600;
      const p = pts.reduce((m, q) => Math.abs(q[0] - x) < Math.abs(m[0] - x) ? q : m);
      xh.setAttribute("x1", String(p[0])); xh.setAttribute("x2", String(p[0])); dot.setAttribute("cx", String(p[0])); dot.setAttribute("cy", String(p[1]));
      xh.classList.remove("hidden"); dot.classList.remove("hidden"); tip.textContent = `${p[2]}: ${p[3]} used`; tip.classList.remove("hidden");
      tip.style.left = Math.min(innerWidth - 180, e.clientX + 12) + "px"; tip.style.top = (e.clientY - 40) + "px"; };
    svg.onmouseleave = () => { xh.classList.add("hidden"); dot.classList.add("hidden"); tip.classList.add("hidden"); };
  });
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  anScan: () => guard(async () => { await api("/api/analytics/scan", { method: "POST" }); toast("Measuring the NAS in the background. This page updates when it's done."); viewAnalytics(); }),
  vizTable: el => { const t = $("#" + el.dataset.t); t.classList.toggle("hidden"); el.classList.toggle("on", !t.classList.contains("hidden")); },
} satisfies Actions;
