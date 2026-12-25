// The Recycle bin page: the NAS's own recycle folders as last measured, and what's inside them. Look and open only.
import type { Actions, BinFile, BinFolder, BinListing, Params, RecyclePage } from "./types";
import { $$, api, dirOf, esc, fmtBytes, fmtDate, guard, icon, toast } from "./dom";
import { ago } from "./analytics";
import { parseHash, renderNav } from "./router";
import { S, onPage, sameAddress, view } from "./state";

const count = (n: number) => `${n.toLocaleString()} file${n === 1 ? "" : "s"}`;
const query = (folder: string, path: string) => `folder=${encodeURIComponent(folder)}&path=${encodeURIComponent(path)}`;
const inside = (folder: string, path = "") => `#/recycle?${query(folder, path)}`;

/** One file: a link that opens it in a new tab (kinds a browser can't show download), or plain text when it can't be opened */
function row(folder: string, opens: boolean, f: BinFile, sub: string) {
  const body = `<span title="${esc(f.path)}"><span class="ellip">${esc(f.path.split("/").pop())}</span>${sub ? `<span class="ellip muted small">${esc(sub)}</span>` : ""}</span>
    <span class="binf-n"><b>${fmtBytes(f.bytes)}</b><span class="muted small">${f.changed > 0 ? fmtDate(f.changed * 1000) : "no date"}</span></span>`;
  return opens && !f.path.includes("\ufffd") ? `<a class="lf-r binf" target="_blank" rel="noopener" href="/api/recycle/file?${query(folder, f.path)}">${body}</a>` : `<div class="lf-r binf">${body}</div>`;
}

const list = (title: string, b: BinFolder, rows: BinFile[]) => `<div><h3>${title}</h3>${rows.length
  ? `<div class="lf">${rows.map(f => row(b.path, b.opens, f, dirOf(f.path) || "Top of the recycle folder")).join("")}</div>` : `<div class="small muted">Nothing to list.</div>`}</div>`;

const folder = (b: BinFolder, open: boolean) => `<details class="card bin" data-bin="${esc(b.path)}" ${open ? "open" : ""}><summary class="row"><b class="grow binp">${esc(b.path)}</b>
    <span class="muted small">${count(b.files)} · <b>${fmtBytes(b.bytes)}</b></span></summary>
    ${b.opens ? `<p style="margin:10px 0 0"><a class="btn sm" href="${inside(b.path)}">Look through all of it</a></p>`
      : `<p class="small muted" style="margin:10px 0 0">OneNAS can't open these files: it can only open what's in your main folder and the drives added in <a href="#/settings/drives">Settings → Drives & folders</a>.</p>`}
    <div class="bincols">${list("Largest files", b, b.largest)}${list("Oldest files", b, b.oldest)}</div></details>`;

export async function viewRecycle(params: Params = {}) {
  const here = onPage("recycle");
  if (!here()) return;
  renderNav("analytics");
  if (params.folder) return viewInside(String(params.folder), String(params.path ?? ""), here);
  const r = await api<RecyclePage>("/api/analytics/recycle"), b = r.bin;
  if (!here()) return;
  const drawn = $$<HTMLDetailsElement>(".bin"), opened = new Set(drawn.filter(d => d.open).map(d => d.dataset.bin));   // drawn again while measuring: keep what's open
  const where = b?.root ? `<b>${esc(b.root)}</b>` : "your OneNAS folder";
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Recycle bin</h2>${b ? `<span class="muted">${fmtBytes(b.bytes)} in ${count(b.files)}</span>` : ""}
      <span class="right row"><a class="btn sm" href="#/analytics">Analytics</a><button class="sm" data-act="rbScan" ${r.running ? "disabled" : ""}>${r.running ? "Measuring…" : "Measure again"}</button></span></div>
    <p class="muted small">Files deleted outside OneNAS, over the network or in your NAS's own file app, can wait in a recycle folder and still take space.
      Nothing can be changed here: to put files back or empty a recycle folder, use your NAS's file app. Things deleted in OneNAS are in <a href="#/trash">its own Trash</a>.</p>
    ${b ? `<p class="muted small">Measured ${ago(b.at)}, in ${where}. Other volumes and drives aren't included. Dates are when a file was last changed, not when it was deleted.
      ${b.truncated ? "The measurement stopped early because there is so much to go through, so some files may be missing." : ""}</p>
      ${b.folders.length ? b.folders.map((f, i) => folder(f, drawn.length ? opened.has(f.path) : i === 0)).join("") : `<div class="empty">No files in any recycle folder here.</div>`}
      ${b.count > b.folders.length ? `<p class="small muted">Showing the ${b.folders.length} largest of ${b.count.toLocaleString()} recycle folders.</p>` : ""}`
    : `<div class="empty">${r.running ? "Measuring your NAS. This can take a while on a big one; the page updates by itself." : "Nothing measured yet. Press Measure again to look through the recycle folders."}</div>`}`;
  if (r.running) { clearTimeout(S.anPoll); S.anPoll = setTimeout(() => { const h = parseHash(); if (h.route === "recycle" && !h.params.folder) guard(() => viewRecycle()); }, 15000); }
}

/** One folder inside a recycle folder, as it is on the disk now */
async function viewInside(top: string, path: string, here: () => boolean) {
  const d = await api<BinListing>(`/api/recycle/list?${query(top, path)}`);
  if (!here()) return;
  const parts = path ? path.split("/") : [];
  const crumbs = [`<a href="#/recycle">Recycle bin</a>`, ...[top, ...parts].map((p, i) => i === parts.length ? `<b>${esc(p)}</b>` : `<a href="${inside(top, parts.slice(0, i).join("/"))}">${esc(p)}</a>`)];
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">${esc(parts.length ? parts[parts.length - 1] : "Recycle bin")}</h2></div>
    <p class="small binp">${crumbs.join(` <span class="muted">›</span> `)}</p>
    <div class="card"><div class="lf">
      ${d.folders.map(f => f.opens ? `<a class="lf-r binf" href="${inside(top, f.path)}"><span class="ellip">${icon("folder")} ${esc(f.name)}</span></a>` : `<div class="lf-r binf"><span class="ellip">${icon("folder")} ${esc(f.name)}</span></div>`).join("")}
      ${d.files.map(f => row(top, f.opens, f, "")).join("")}
      ${d.folders.length + d.files.length ? "" : `<div class="empty">Nothing to show in this folder.</div>`}</div></div>
    ${d.more ? `<p class="small muted">${d.more.toLocaleString()} more aren't shown.</p>` : ""}
    <p class="small muted">Files are listed largest first and open in a new tab; kinds your browser can't show are downloaded. Nothing here changes them.</p>`;
}

export const actions = {
  rbScan: () => guard(async () => {
    const here = sameAddress();
    await api("/api/analytics/scan", { method: "POST" });
    toast("Measuring the NAS in the background. This page updates when it's done.");
    if (here()) await viewRecycle();
  }),
} satisfies Actions;
