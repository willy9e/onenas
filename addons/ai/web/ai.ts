// The AI page: run one on this NAS with one click, or use Ollama on another computer (addon_ai/models.py, local.py)
import type { Actions, ActEl } from "@core/types";
import { $, $maybe, api, esc, guard, icon, toast } from "@core/dom";
import { view } from "@core/state";

interface Values { ollama_url: string; ollama_model: string; embed_model: string; vision_model: string; vision_mode: string; filing_model?: string; ai_parallel?: number }
interface Speed { model: string; parallel: number; files: number; failed: number; seconds: number; per_minute: number }
interface Local { on: boolean; model: string; memory: number; enough: boolean; step: "" | "fetching" | "starting" | "model" | "search" | "ready" | "error"; pct: number | null; error: string | null }
interface State { values: Values; local: Local; answering: boolean; meaning: boolean; read: number; waiting: number }
interface Pull { status: string; pct: number; error: string | null; done: boolean }
const BIG = ["gemma4:26b", "nomic-embed-text"];
let S0: State;

const STEP: Record<string, string> = { fetching: "Downloading the program that runs it (about 3.5 GB, once)…", starting: "Starting it…", model: "Downloading the model (4.6 GB, once)…", search: "Downloading the part that searches by meaning…" };
function localHTML(l: Local): string {
  if (!l.on) return `<p class="small">A small model in a container of its own. OneNAS downloads it and sets it up (about 8 GB to download, 13 GB on disk). It uses about 5 GB of memory while it works and gives it back a few minutes later. It reads files in the background, roughly 15 to 30 seconds each, and an answer in Ask can take a minute or more. Checking photos for nudity starts off here, because looking at every photo would keep the NAS busy for days; you can turn it on in Settings.</p>
    ${l.enough ? "" : `<p class="warn-note small">This NAS has ${l.memory} GB of memory. The model needs a NAS with 8 GB or more, so it would be very slow here or not start. Another computer is the better choice.</p>`}
    <button class="primary" data-act="aiLocal" data-on="1">Run it on this NAS</button>`;
  const off = `<button class="sm" data-act="aiLocal">Turn off</button>`;
  if (l.step === "ready") return `<div class="row"><p class="grow" style="margin:0"><span class="chip">On</span> <span class="small">${esc(l.model)}, on this NAS</span></p>${off}</div>`;
  if (l.step === "error") return `<p class="err"><b>It couldn't be started.</b></p><p class="small err">${esc(l.error)}</p><div class="row"><button class="sm" data-act="aiRetry">Try again</button>${off}</div>`;
  return `<div class="row"><p class="grow small" style="margin:0"><span class="spin"></span> ${STEP[l.step] ?? "Setting it up…"}${l.pct != null ? ` ${l.pct}%` : ""}</p>${off}</div><p class="small muted">You can leave this page. Files keep being read by rules until it's ready.</p>`;
}

function ownHTML(v: Values): string {
  return `<p class="small">Faster, and it can use a bigger model: a Mac with Apple Silicon or a PC with a graphics card works best. Install <a href="https://ollama.com" target="_blank" rel="noopener">Ollama</a> there and let it listen on your network (<code>scripts/setup-ollama.sh</code> in OneNAS's repository does both).</p>
    <div class="field"><label for="aiUrl">Its address</label><div class="row"><input class="grow" id="aiUrl" value="${esc(v.ollama_url)}" placeholder="http://192.168.1.20:11434" spellcheck="false"><button data-act="aiTest">Test</button></div></div>
    <div id="aiMsg" class="small" style="margin-bottom:8px"></div><div id="aiModels"></div>
    <details class="small" style="margin-bottom:12px"><summary>Models</summary><div class="grid2" style="margin-top:10px">
      <div class="field"><label for="aiModel">For reading files and Ask</label><input id="aiModel" list="aiList" value="${esc(v.ollama_model)}"></div>
      <div class="field"><label for="aiVision">For scans and photos</label><input id="aiVision" list="aiList" value="${esc(v.vision_model)}" placeholder="the same one"></div>
      <div class="field"><label for="aiEmbed">For search by meaning (not needed when it's on in Smart features)</label><input id="aiEmbed" list="aiList" value="${esc(v.embed_model)}"></div>
      <div class="field"><label for="aiFiling">For reading and filing only (a smaller one is faster; Ask keeps the one above)</label><input id="aiFiling" list="aiList" value="${esc(v.filing_model ?? "")}" placeholder="the same one"></div>
      <div class="field"><label for="aiMany">Files given to it at once</label><select id="aiMany">${[1, 2, 3, 4].map(n => `<option value="${n}" ${(v.ai_parallel ?? 1) === n ? "selected" : ""}>${n}${n === 1 ? " (one after another)" : ""}</option>`).join("")}</select></div></div>
      <div class="row" style="margin-top:8px"><button data-act="aiSpeed">Measure speed</button><span class="muted">Reads 4 of your documents again without changing them, with what's typed above. A big model takes about a minute a line.</span></div>
      <div id="aiSpeed" style="margin-top:8px"></div><datalist id="aiList"></datalist></details>
    <button class="primary" data-act="aiSave">Save</button>`;
}

let timer = 0;
export async function viewAI() {
  clearTimeout(timer);
  const s = S0 = await api<State>("/api/ai");
  if (!location.hash.startsWith("#/ai")) return;
  const l = s.local, own = !!s.values.ollama_url && !(l.on && l.step === "ready"), v = own || !l.on ? s.values : { ...s.values, ollama_url: "" };
  view().innerHTML = `<div id="aipage" style="max-width:820px"><div class="toolbar"><h2 style="margin:0">AI</h2><span class="muted small">${!s.values.ollama_url ? "Not set up yet" : !s.answering ? '<span class="err">Not answering</span> <button class="sm" data-act="aiCheck">Check now</button>' : `${s.read ? `${s.read.toLocaleString()} files read` : "Nothing read yet"}${s.waiting ? `, ${s.waiting.toLocaleString()} to go` : ""}`}</span></div>
    <p class="muted">Summaries, better details and filing, hard scans, and <a href="#/ask">Ask</a>. Nothing leaves your network.</p>
    <div class="card" style="padding:16px 18px;margin-bottom:12px"><b>On this NAS</b><div style="margin-top:8px">${localHTML(l)}</div></div>
    <div class="card" style="padding:16px 18px;margin-bottom:12px"><div class="row"><b class="grow">On another computer (Ollama)</b>${own ? `<span class="chip">${s.answering ? "On" : "Not answering"}</span>` : ""}</div><div style="margin-top:8px">${ownHTML(v)}</div></div>
    <div class="field"><label for="aiScans">Read scans and photos of documents with the AI</label><select id="aiScans" data-act="aiScans"><option value="scans" ${s.values.vision_mode === "scans" ? "selected" : ""}>When normal text reading finds little</option><option value="off" ${s.values.vision_mode === "off" ? "selected" : ""}>Never</option></select></div>
    <p class="small muted">More for the AI: <a href="#/settings/general">what OneNAS should know about you</a>, <a href="#/settings/general">checking photos for nudity</a>, and photo descriptions in <a href="#/settings/connections">Connections</a>.</p></div>`;
  if (l.on && l.step !== "ready" && l.step !== "error") timer = window.setTimeout(() => { if ($maybe("#aipage")) viewAI().catch(() => {}); }, 3000);
}

async function pulls() {
  const st = await api<Record<string, Pull>>("/api/ai/pull").catch((): Record<string, Pull> => ({})), el = $maybe("#aiPulls"); if (!el) return;
  el.innerHTML = Object.entries(st).map(([m, p]) => `<div class="small">${esc(m)}: ${p.error ? `<span class="err">${esc(p.error)}</span>` : p.done ? "✓ downloaded" : `${esc(p.status)} ${p.pct}%`}</div>`).join("");
  if (Object.values(st).some(p => !p.done)) setTimeout(pulls, 2000);
}
const val = (id: string) => $<HTMLInputElement>(`#${id}`).value.trim();

export const change: Record<string, (el: ActEl) => void> = { aiScans: el => { guard(async () => { await api("/api/ai", { method: "PUT", body: { vision_mode: el.value } }); toast("Saved"); }); } };
export const actions: Actions = {
  aiLocal: el => guard(async () => {
    if (!el.dataset.on && !confirm("Turn off the AI on this NAS? What it already read stays. Its model stays downloaded, in case you turn it on again.")) return;
    if (el.dataset.on && S0.values.ollama_url && !confirm(`Use the AI on this NAS instead of ${S0.values.ollama_url}? You can switch back by turning it off.`)) return;
    await api("/api/ai/local", { method: "POST", body: { on: !!el.dataset.on } }); await viewAI();
  }),
  aiSpeed: el => guard(async () => {
    const main = val("aiModel") || "gemma4:26b", filing = val("aiFiling") || main, many = Math.max(2, Number(val("aiMany")) || 1), box = $("#aiSpeed");
    const runs: [string, number][] = [[filing, 1], [filing, many], ...(filing !== main ? [[main, 1] as [string, number]] : [])];
    const got: Speed[] = [];
    el.disabled = true; box.innerHTML = "";
    try {
      for (const [model, parallel] of runs) {
        box.insertAdjacentHTML("beforeend", `<div class="small" id="aiSpeedNow">${icon("spin")} ${esc(model)}, ${parallel} at a time…</div>`);
        const r = await api<Speed>("/api/ai/speed", { method: "POST", body: { model, parallel } });
        got.push(r);
        $("#aiSpeedNow").outerHTML = `<div class="small"><b>${r.per_minute} files a minute</b>: ${esc(r.model)}, ${r.parallel} at a time (${r.files} files in ${r.seconds} s${r.failed ? `, ${r.failed} failed` : ""})</div>`;
      }
      const best = got.reduce((a, b) => b.per_minute > a.per_minute * 1.15 ? b : a, got[0]!);
      box.insertAdjacentHTML("beforeend", `<div class="small" style="margin-top:6px">${best === got[0] ? "One at a time with this model is as fast as it gets here: giving it more at once doesn't help on that computer." : `Fastest: <b>${esc(best.model)}, ${best.parallel} at a time</b>. Set that above and Save to use it.`}</div>`);
    } catch (e) { $maybe("#aiSpeedNow")?.remove(); box.insertAdjacentHTML("beforeend", `<div class="small err">${esc(e instanceof Error ? e.message : String(e))}</div>`); }
    el.disabled = false;
  }),
  aiCheck: el => guard(async () => {
    el.disabled = true; el.textContent = "Checking…";
    try {
      const r = await api<{ ok: boolean; message: string }>("/api/ai/check", { method: "POST" });
      toast(r.message, 5000);
      if (r.ok) { await new Promise(done => setTimeout(done, 12000)); if ($maybe("#aipage")) await viewAI(); }
    } finally { el.disabled = false; el.textContent = "Check now"; }
  }),
  aiRetry: () => guard(async () => { await api("/api/ai/local", { method: "POST", body: { on: false } }); await api("/api/ai/local", { method: "POST", body: { on: true } }); await viewAI(); }),
  aiTest: () => guard(async () => {
    const url = val("aiUrl"); if (!url) return;
    $("#aiMsg").innerHTML = '<span class="muted">Testing…</span>';
    const t = await api<{ ok: boolean; message: string; models?: string[] }>("/api/ai/test", { method: "POST", body: { url } });
    const msg = $maybe("#aiMsg"); if (!msg) return;          // the test can take a while: another page may be open by now
    msg.innerHTML = t.ok ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`;
    if (!t.ok) return;
    const models = t.models ?? [], has = (m: string) => models.some(x => x === m || x === `${m}:latest`);
    $("#aiList").innerHTML = models.map(m => `<option value="${esc(m)}">`).join("");
    const missing = [...new Set([...BIG, val("aiModel"), val("aiEmbed")].filter(Boolean))].filter(m => !has(m) && !(S0.meaning && m === val("aiEmbed")));
    $("#aiModels").innerHTML = (missing.length ? `<div class="note small">Not downloaded on that computer yet: ${missing.map(m => `<b>${esc(m)}</b> <button class="sm" data-act="aiPull" data-m="${esc(m)}">Download</button>`).join(" ")}</div>` : `<div class="small">✓ The recommended models are there.</div>`) + '<div id="aiPulls"></div>';
  }),
  aiPull: el => guard(async () => { await api("/api/ai/pull", { method: "POST", body: { model: el.dataset.m, url: val("aiUrl") } }); el.disabled = true; el.textContent = "Downloading…"; pulls(); }),
  aiSave: () => guard(async () => {
    await api("/api/ai", { method: "PUT", body: { ollama_url: val("aiUrl"), ollama_model: val("aiModel") || "gemma4:26b", vision_model: val("aiVision"), embed_model: val("aiEmbed") || "nomic-embed-text", filing_model: val("aiFiling"), ai_parallel: Number(val("aiMany")) || 1 } });
    toast("Saved"); await viewAI();
  }),
};
