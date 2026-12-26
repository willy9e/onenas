// System check (#/check): tries each part of OneNAS for real, one after another, and says how to fix
// what doesn't work (selfcheck.py). The last run stays on the page until the next.
import type { Actions, CheckRow, SelfCheck } from "./types";
import { $$, $maybe, api, copyText, errText, esc, fmtDateTime, guard, icon, toast } from "./dom";
import { parseHash } from "./router";
import { onPage, view } from "./state";

const SAY: Record<string, [label: string, mark: string]> = { ok: ["Works", "✓"], warn: ["Look at this", "!"], fail: ["Doesn't work", "×"], off: ["Not set up", "–"] };
const DO: Record<string, string> = { dbCompact: "Compact" };           // a check whose fix is a button here, not a page to open
let d: SelfCheck | null = null, running = "", stop = false;

export async function viewCheck() {
  const here = onPage("check");
  d = await api<SelfCheck>("/api/selfcheck");
  if (!here()) return;
  draw();
}

function rowHTML(c: CheckRow) {
  const busy = running === c.key, st = SAY[c.state ?? ""];
  return `<div class="it ckrow ${busy ? "busy" : c.state ?? ""}" data-key="${c.key}"><span class="ckmark" aria-hidden="true">${busy ? icon("spin") : st?.[1] ?? ""}</span>
    <div class="grow"><div class="name">${esc(c.name)} <span class="small muted">${busy ? "Checking…" : st?.[0] ?? "Not checked yet"}</span></div>
      ${!busy && c.said ? `<div class="small">${esc(c.said)}</div>` : ""}
      ${!busy && c.fix ? `<div class="small ckfix"><b>${c.state === "off" ? "To use it:" : "What to do:"}</b> ${esc(c.fix)}</div>` : ""}</div>
    <div class="row">${!busy && c.link && (c.state !== "ok" || c.link.startsWith("act:")) ? (c.link.startsWith("act:") ? `<button class="sm" data-act="${esc(c.link.slice(4))}">${esc(DO[c.link.slice(4)] ?? "Do it")}</button>`
      : `<a class="btn sm" href="${esc(c.link)}">${c.state === "off" ? "Set it up" : "Open"}</a>`) : ""}<button class="sm ghost" data-act="ckOne" data-key="${c.key}" ${running ? "disabled" : ""}>${c.state ? "Again" : "Check"}</button></div></div>`;
}

function headHTML() {
  const cs = d?.checks ?? [], n = (s: string) => cs.filter(c => c.state === s).length, done = cs.filter(c => c.state).length, last = cs.map(c => c.at ?? "").sort().pop();
  if (running) return `<b>Checking ${cs.findIndex(c => c.key === running) + 1} of ${cs.length}</b> <span class="muted small">The AI can take a minute if its model has to load.</span>`;
  if (!done) return `<b>Not run yet</b> <span class="muted small">Takes about a minute. It sends one test alert, and changes nothing.</span>`;
  const bad = n("fail"), meh = n("warn");
  return `<b>${bad ? `${bad} thing${bad === 1 ? "" : "s"} ${bad === 1 ? "doesn't" : "don't"} work` : meh ? `Everything works, ${meh} thing${meh === 1 ? "" : "s"} to look at` : "Everything works"}</b>
    <span class="muted small">${n("ok")} working${n("off") ? `, ${n("off")} not set up` : ""}${last ? ` · last checked ${fmtDateTime(last)}` : ""}</span>`;
}

function draw() {
  if (!d) return;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">System check</h2><span class="right row" style="flex-wrap:wrap;justify-content:flex-end"><a class="btn" href="/api/diagnostics" download title="One text file to send along with a problem: versions, containers, what's indexed and what failed, the last scans, the drives, and the last warnings. No file contents, passwords or keys; it does name files that couldn't be read.">${icon("download")} Download diagnostics</a><button data-act="ckCopy">${icon("copy")} Copy report</button><button class="primary" data-act="ckAll" id="ckall">Check everything</button></span></div>
    <div class="card" id="ckhead" role="status">${headHTML()}</div><div class="list" id="cklist">${d.checks.map(rowHTML).join("")}</div>`;
}
function paint(key?: string) {
  if (!d || parseHash().route !== "check") return;
  const h = $maybe("#ckhead"); if (h) h.innerHTML = headHTML();
  const all = $maybe("#ckall"); if (all) all.textContent = running ? "Stop" : "Check everything";
  for (const c of d.checks) if (!key || c.key === key) { const el = $maybe(`.ckrow[data-key="${c.key}"]`); if (el) el.outerHTML = rowHTML(c); }
  $$<HTMLButtonElement>("[data-act=ckOne]").forEach(b => { b.disabled = !!running; });
}

async function one(key: string) {
  if (!d) return;
  running = key; paint(key);
  let r: CheckRow;
  try { r = await api<CheckRow>(`/api/selfcheck/${key}`, { method: "POST" }); }
  catch (e) { const c = d.checks.find(x => x.key === key)!; r = { ...c, state: "fail", said: `The check couldn't finish: ${errText(e)}`, fix: "", link: "" }; }
  d.checks = d.checks.map(c => c.key === key ? r : c);
  running = ""; paint(key);
}

export const actions = {
  ckAll: () => guard(async () => {
    if (running) { stop = true; toast("Stopping after this one"); return; }
    stop = false;
    for (const c of d?.checks ?? []) { if (stop || parseHash().route !== "check") break; await one(c.key); }
    paint();
  }),
  ckOne: el => guard(async () => { if (!running) { await one(el.dataset.key ?? ""); paint(); } }),
  dbCompact: el => guard(async () => {
    if (!confirm("Compact the database?\n\nIt gives the empty room in it back to the drive. Search and the lists pause for a few minutes while it runs. Nothing is lost.")) return;
    const label = el.textContent; el.disabled = true; el.textContent = "Compacting…";
    try { await api("/api/database/compact", { method: "POST" }); } catch (e) { el.disabled = false; el.textContent = label; throw e; }
    toast("Compacting. This page says when it's done.", 6000);
    for (let i = 0; i < 240 && parseHash().route === "check"; i++) {
      await new Promise(done => setTimeout(done, 5000));
      const r = await api<{ running: boolean; last: { before: number; after: number } | null }>("/api/database").catch(() => null);      // no answer: it's busy with it
      if (r && !r.running) { if (r.last) toast(`Done: ${(r.last.before / 1e9).toFixed(1)} GB is now ${(r.last.after / 1e9).toFixed(1)} GB`, 8000); break; }
    }
    if (parseHash().route === "check" && !running) { await one("database"); paint(); }
  }),
  ckCopy: () => {
    if (!d) return;
    const text = [`OneNAS ${d.version} system check`, navigator.userAgent, ...d.checks.map(c => `${(SAY[c.state ?? ""]?.[0] ?? "Not checked").padEnd(13)} ${c.name}: ${c.said}${c.seconds != null ? ` (${c.seconds}s)` : ""}`)].join("\n");
    void copyText(text, "Copied. It has no passwords or keys in it, but it may name other computers' addresses on your network.");
  },
} satisfies Actions;
