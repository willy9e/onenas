import type { Actions, AskChunk, AskTotals, ChatMsg, Params } from "./types";
import { pickFolder } from "./browse";
import { $, errText, esc, fmtDate, guard, icon, isPhone, need } from "./dom";
import { money } from "./items";
import { go, parseHash } from "./router";
import { S, view } from "./state";

S.chat = [];

export const EXAMPLES = ["When does my car insurance renew?", "How much did I pay for electricity last year?", "Which warranties expire in the next 3 months?", "Find the manual for the dishwasher"];

export async function viewAsk(params: Params = {}) {
  if (params.folder !== undefined && params.folder !== S.askFolder) { S.askFolder = params.folder || ""; S.chat = []; }
  const f0 = S.askFolder || "";
  view().innerHTML = `<div class="chat"><div class="askscope">${f0 ? `<span class="chip">${icon("folder")} Only in <b>${esc(f0)}</b> <a href="javascript:void 0" data-act="askAll" aria-label="Ask about everything">✕</a></span>`
      : `<a href="javascript:void 0" class="small muted" data-act="askPick">${icon("folder")} Ask about one folder…</a>`}</div><div id="chatlog" class="chatlog"></div>
    <form id="askform" class="askbar"><textarea id="askq" rows="1" placeholder="${f0 ? `Ask about ${esc(f0.split("/").pop())}…` : "Ask about your files…"}" enterkeyhint="send"></textarea><button class="primary">Ask</button></form></div>`;
  renderChat();
  const f = $<HTMLFormElement>("#askform"), q = $<HTMLTextAreaElement>("#askq");
  q.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); f.requestSubmit(); } };
  f.onsubmit = e => { e.preventDefault(); const t = q.value.trim(); if (!t || S.asking) return; q.value = ""; sendAsk(t); };
  if (!isPhone()) q.focus();
}

export function fmtAnswer(m: ChatMsg) {
  if (m.pending && !m.content && !m.error) return '<span class="muted">Searching your files…</span>';
  let h = esc(m.content || "").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>")
    .replace(/\[(\d+)\]/g, (x: string, n: string) => { const s = (m.sources || []).find(s => s.n === Number(n)); return s ? `<a href="javascript:void 0" class="cite" data-act="open" data-id="${s.id}">[${n}]</a>` : x; });
  if (m.error) h += `<div class="err small">${esc(m.error)}</div>`;
  return h;
}

// The total Ask worked out for a "how much" question, with every document it counted
export function totalsHTML(t: AskTotals) {
  if (!t.n) return `<div class="asktot muted small">No documents with an amount mention ${esc(t.words.join(" and "))}${t.years.length ? ` in ${t.years.join(", ")}` : ""}.</div>`;
  const yrs = Object.entries(t.by_year);
  return `<details class="asktot"><summary><b>${money(t.sum)}</b> across ${t.n.toLocaleString()} document${t.n === 1 ? "" : "s"} mentioning ${esc(t.words.join(" and "))}${t.years.length ? ` in ${t.years.join(", ")}` : ""}${t.capped ? " (first 500)" : ""}
      ${yrs.length > 1 ? `<span class="muted small"> · ${yrs.map(([y, v]) => `${y === "null" ? "no date" : y}: ${money(v)}`).join(" · ")}</span>` : ""}</summary>
    <table class="small">${t.items.map(i => `<tr><td>${i.date ? fmtDate(i.date + "T00:00:00") : ""}</td><td><a href="javascript:void 0" data-act="open" data-id="${i.id}">${esc(i.title)}</a></td><td class="num">${money(i.amount)}</td></tr>`).join("")}
    ${t.n > t.items.length ? `<tr><td colspan="3" class="muted">…and ${t.n - t.items.length} more</td></tr>` : ""}</table></details>`;
}

export function renderChat() {
  const log = $("#chatlog"); if (!log) return;
  if (!S.chat.length) {
    log.innerHTML = `<div class="empty"><h2>Ask your files</h2><p>Answers come only from your own indexed files, with links to the sources.</p>
      <div class="chips" style="justify-content:center;margin-top:12px">${EXAMPLES.map(x => `<button class="sm" data-act="askEx">${esc(x)}</button>`).join("")}</div></div>`;
    return;
  }
  log.innerHTML = S.chat.map(m => m.role === "user" ? `<div class="msg me">${esc(m.content)}</div>`
    : `<div class="msg ai">${fmtAnswer(m)}${m.totals ? totalsHTML(m.totals) : ""}${m.sources && m.sources.length ? `<div class="srcs">${m.sources.map(s => `<a href="javascript:void 0" class="src" data-act="open" data-id="${s.id}"><b>${s.n}</b> ${esc(s.title)}</a>`).join("")}</div>` : ""}</div>`).join("")
    + `<div class="row" style="justify-content:center"><button class="sm ghost" data-act="askClear">New conversation</button></div>`;
  window.scrollTo(0, document.body.scrollHeight);
}

export async function sendAsk(text: string) {
  S.chat.push({ role: "user", content: text });
  const a: ChatMsg = { role: "assistant", content: "", sources: [], pending: true };
  const history = S.chat.filter(m => !m.error).map(({ role, content }) => ({ role, content }));
  S.chat.push(a); S.asking = true; renderChat();
  try {
    const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages: history, folder: S.askFolder || undefined }) });
    if (r.status === 401) { location.href = "/login"; return; }
    if (!r.ok) a.error = ((await r.json().catch(() => ({}))) as { detail?: string }).detail || r.statusText;
    else {
      const rd = need(r.body, "The answer").getReader(), dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done } = await rd.read(); if (done) break;
        buf += dec.decode(value, { stream: true }); let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, i); buf = buf.slice(i + 1); if (!line.trim()) continue;
          const d = JSON.parse(line) as AskChunk;
          if (d.sources) a.sources = d.sources; if (d.totals) a.totals = d.totals; if (d.t) a.content += d.t; if (d.error) a.error = d.error;
          if (parseHash().route === "ask") renderChat();
        }
      }
    }
  } catch (e) { a.error = errText(e); }
  a.pending = false; S.asking = false; if (parseHash().route === "ask") renderChat();
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  askEx: el => sendAsk(el.textContent),
  askClear: () => { S.chat = []; renderChat(); },
  askAll: () => { S.askFolder = ""; S.chat = []; go("ask"); },
  askPick: () => guard(async () => { const f = await pickFolder("Ask about which folder?"); if (f === null) return; go("ask", { folder: f }); }),
  askHere: el => go("ask", { folder: el.dataset.path }),
} satisfies Actions;
