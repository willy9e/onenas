import type { Actions, AskApplied, AskChunk, AskPlan, AskTotals, AskUndone, ChatMsg, Params } from "./types";
import { hasAddon } from "./addons";
import { pickFolder } from "./browse";
import { $, api, errText, esc, fmtDate, guard, icon, isPhone, need, noAnswer, toast } from "./dom";
import { money } from "./items";
import { nasTile } from "./photos";
import { go, meRole, parseHash } from "./router";
import { S, view } from "./state";
import { pref } from "./prefs";
import { forgotten, toSignIn } from "./signed-out";

S.chat = [];
// Ask's options: keep the conversation in this browser between visits. The folder it was about comes back with it: the
// address says one too ("Only in <folder>"), and any other than this one starts a new conversation (viewAsk)
try { if (pref("ask.keep")) { S.chat = JSON.parse(sessionStorage.getItem("onenas.chat") || "[]") as ChatMsg[]; S.askFolder = S.chat.find(m => m.folder)?.folder; } } catch { S.chat = []; }
// A kept conversation in which no question names a folder was about everything, and goes on being that: the usual folder
// (Ask's options) is for a new conversation, not for this one
if (S.chat.length && S.askFolder === undefined) S.askFolder = "";
const keepChat = () => { if (forgotten) return; try { if (pref("ask.keep")) sessionStorage.setItem("onenas.chat", JSON.stringify(S.chat.filter(m => !m.pending).slice(-40))); else sessionStorage.removeItem("onenas.chat"); } catch { /* full or blocked */ } };

/** A picture was marked as sensitive, or isn't any more. An answer keeps its photos as they came, for as long as the
 *  conversation is kept: without this it went on showing the picture uncovered. */
export function markInChat(id: number, on: boolean) {
  const here = S.chat.flatMap(m => m.photos ?? []).filter(p => p.id === id);
  if (!here.length) return;
  for (const p of here) p.sensitive = on;
  keepChat();
}
/** The photos of an answer, without those the account hides: the NAS sends no picture of one, but the browser may still have it */
const photosOf = (m: ChatMsg) => (m.photos ?? []).filter(p => !p.sensitive || pref("photos.sensitive") !== "hide");

export const EXAMPLES = ["When does my car insurance renew?", "How much did I pay for electricity last year?", "Which warranties expire in the next 3 months?", "Find the manual for the dishwasher", "Show me photos with a dog in them", "Move all 2024 Duke bills into Bills/Duke"];

export async function viewAsk(params: Params = {}) {
  if (!hasAddon("ai")) {
    const own = meRole() === "owner";
    view().innerHTML = `<div class="empty"><b>Ask needs the AI add-on</b><p>It answers questions from your own files, with links to them. ${own ? "It runs on this NAS or on another computer on your network." : "The owner of this NAS can add it."}</p>${own ? '<a class="btn primary" href="#/addons">Open Add-ons</a>' : ""}</div>`;
    return;
  }
  if (params.folder === undefined && S.askFolder === undefined && pref("ask.scope")) S.askFolder = pref("ask.scope");
  if (!pref("ask.keep") && params.folder === undefined && !S.asking) S.chat = S.chat.length && S.askVisited ? [] : S.chat;
  S.askVisited = true;
  if (params.folder !== undefined && params.folder !== S.askFolder) { S.askFolder = params.folder || ""; S.chat = []; keepChat(); }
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

const VERB: Record<string, string> = { move: "Move", tag: "Tag", category: "Set the category of" };

/** A change's card. Once Undo was pressed: how many files it put back so far, how many it couldn't, and why not the
 *  first of those. (A card this browser kept from an older OneNAS has no `folder` and no `failed`, whatever the types say.) */
interface Card extends ChatMsg { back?: number; stuck?: number; stuckWhy?: string }

/** The cards whose change is being made right now. They say so however often they're drawn meanwhile: pressed again, a card
 *  would find nothing left to change, and have no Undo for what it did */
const working = new Set<ChatMsg>();

/** Under a change Undo couldn't take back whole (a moved file's old place is taken by now, or the file is gone) */
function stuckHTML(m: Card) {
  const back = m.back ?? 0, left = m.stuck ?? 0, all = back + left;
  if (!left) return "";
  const said = back ? `${back.toLocaleString()} of ${all.toLocaleString()} put back. The other ${left === 1 ? "one" : left.toLocaleString()} couldn't be`
    : all === 1 ? "The file couldn't be put back" : `None of the ${all.toLocaleString()} files could be put back`;
  return `<div class="warnt small" style="margin-top:8px">${said}: ${esc(m.stuckWhy ?? "")}.</div>`;
}

/** A change Ask would make, with the files it found, to approve (or a note of what was done) */
export function actionHTML(m: Card, i: number) {
  const a = m.action; if (!a) return "";
  if (m.applied) return `<div>${esc(m.applied.message)}.${m.applied.errors.length ? ` <span class="warnt small">${(m.applied.failed ?? m.applied.errors.length).toLocaleString()} couldn't: ${esc(m.applied.errors[0])}</span>` : ""}
      ${m.undone ? `<div class="muted small">Undone.</div>` : m.applied.action_id ? `${stuckHTML(m)}<div style="margin-top:8px"><button class="sm" data-act="askUndo" data-i="${i}">${m.stuck ? "Undo the rest" : "Undo"}</button></div>` : ""}</div>`;
  const where = a.folder ? ` in <b>${esc(a.folder)}</b>` : "";       // "Only in ..." was chosen: the change stays there too
  if (!a.count) return `<div>Nothing to change${where}: no files match “${esc(a.what)}”${a.kind === "move" ? ` outside ${esc(a.target)}` : ""}.</div>`;
  const off = working.has(m) ? " disabled" : "";
  const what = a.kind === "move" ? `into <b>${esc(a.target)}</b>` : a.kind === "tag" ? `as <b>${esc(a.target)}</b>` : `to <b>${esc(a.target)}</b>`;
  return `<div>${VERB[a.kind]} <b>${a.count.toLocaleString()}</b> file${a.count === 1 ? "" : "s"}${where} matching “${esc(a.what)}” ${what}?${a.too_many ? ` <span class="muted small">(the first ${a.count.toLocaleString()}; ask again for the rest)</span>` : ""}</div>
    <div class="list small" style="margin:8px 0;max-height:260px;overflow:auto">${a.items.map(x => `<div class="it" data-act="open" data-id="${x.id}"><div class="grow"><div class="path">${esc(x.path)}${a.kind === "move" ? ` → <b>${esc(x.to)}</b>` : ""}</div></div></div>`).join("")}
      ${a.count > a.items.length ? `<div class="muted">…and ${(a.count - a.items.length).toLocaleString()} more</div>` : ""}</div>
    <div class="row"><button class="primary sm" data-act="askApply" data-i="${i}"${off}>${off ? "Working…" : `${VERB[a.kind]} ${a.count.toLocaleString()}`}</button><button class="sm" data-act="askCancel" data-i="${i}"${off}>Cancel</button>
      <span class="muted small">${a.kind === "move" ? "You can undo it here or in History." : "You can undo it here."}</span></div>`;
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
  // the time it's of: the years the question named, and the days it meant by "yesterday", "in May" or "in the last three years"
  const when = [...(t.years.length ? [`in ${t.years.join(", ")}`] : []), ...(t.days ?? []).map(([a, b]) => a === b ? `on ${fmtDate(a)}` : `from ${fmtDate(a)} to ${fmtDate(b)}`)].join(" and ");
  if (!t.n) return `<div class="asktot muted small">No documents with an amount mention ${esc(t.words.join(" and "))}${when && " " + when}.</div>`;
  const yrs = Object.entries(t.by_year);
  return `<details class="asktot"><summary><b>${money(t.sum)}</b> across ${t.n.toLocaleString()} document${t.n === 1 ? "" : "s"} mentioning ${esc(t.words.join(" and "))}${when && " " + when}${t.capped ? " (first 500)" : ""}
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
  log.innerHTML = S.chat.map((m, i) => m.role === "user" ? `<div class="msg me">${esc(m.content)}</div>`
    : m.action ? `<div class="msg ai">${actionHTML(m, i)}</div>` : `<div class="msg ai">${fmtAnswer(m)}${photosOf(m).length ? `<div class="pgrid askpics">${photosOf(m).map(nasTile).join("")}</div>` : ""}${m.totals ? totalsHTML(m.totals) : ""}${m.sources && m.sources.length ? srcsHTML(m) : ""}</div>`).join("")
    + `<div class="row" style="justify-content:center"><button class="sm ghost" data-act="askClear">New conversation</button></div>`;
  // a grid of photos is read from its top, where the best matches are; anything else from its end
  if (S.chat[S.chat.length - 1]?.photos?.length) [...log.querySelectorAll(".msg.me")].pop()?.scrollIntoView({ block: "start" });
  else window.scrollTo(0, document.body.scrollHeight);
}

const srcsHTML = (m: ChatMsg) => {
  const list = `<div class="srcs">${(m.sources ?? []).map(s => `<a href="javascript:void 0" class="src" data-act="open" data-id="${s.id}"><b>${s.n}</b> ${esc(s.title)}</a>`).join("")}</div>`;
  return pref("ask.sources") === "folded" ? `<details class="srcfold"><summary class="small muted">${(m.sources ?? []).length} sources</summary>${list}</details>` : list;
};

export async function sendAsk(text: string) {
  const asked: ChatMsg = { role: "user", content: text, folder: S.askFolder || undefined };
  // "move all 2024 Duke bills into Bills/Duke": a change to files, shown first (ask_actions.py)
  if (["owner", "editor"].includes(meRole()) && pref("ask.changes") !== "off") {
    const p = await api<AskPlan>("/api/ask/plan", { method: "POST", body: { text, folder: S.askFolder || undefined } }).catch((e: unknown) => ({ action: null, error: errText(e) }));
    if (p.action || "error" in p) {             // an error here means it was a change OneNAS can't make as asked
      S.chat.push(asked);
      S.chat.push(p.action ? { role: "assistant", content: "", action: p.action, request: text } : { role: "assistant", content: "", error: String((p as { error: string }).error) });
      keepChat(); renderChat(); return;
    }
  }
  S.chat.push(asked);
  const a: ChatMsg = { role: "assistant", content: "", sources: [], pending: true };
  const history = S.chat.filter(m => !m.error).map(({ role, content }) => ({ role, content }));
  S.chat.push(a); S.asking = true; renderChat();
  try {
    const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages: history, folder: S.askFolder || undefined, length: pref("ask.length") }) }).catch(noAnswer);
    if (r.status === 401) { await toSignIn(r); return; }
    if (!r.ok) a.error = ((await r.json().catch(() => ({}))) as { detail?: string }).detail || r.statusText;
    else {
      const rd = need(r.body, "The answer").getReader(), dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done } = await rd.read().catch(noAnswer); if (done) break;      // it can also break off halfway: writing one takes a while
        buf += dec.decode(value, { stream: true }); let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, i); buf = buf.slice(i + 1); if (!line.trim()) continue;
          const d = JSON.parse(line) as AskChunk;
          if (d.sources) a.sources = d.sources; if (d.photos) a.photos = d.photos; if (d.totals) a.totals = d.totals; if (d.t) a.content += d.t; if (d.error) a.error = d.error;
          if (parseHash().route === "ask") renderChat();
        }
      }
    }
  } catch (e) { a.error = errText(e); }
  a.pending = false; S.asking = false; keepChat(); if (parseHash().route === "ask") renderChat();
}

// What this page's buttons and links do (see events.ts)
export const actions = {
  askEx: el => sendAsk(el.textContent),
  askApply: el => guard(async () => {
    const m: Card | undefined = S.chat[Number(el.dataset.i)]; if (!m?.action || working.has(m)) return;
    working.add(m); renderChat();
    try { m.applied = await api<AskApplied>("/api/ask/apply", { method: "POST", body: { text: m.request, ids: m.action.ids, folder: m.action.folder ?? undefined, day: m.action.day } }); }
    finally { working.delete(m); keepChat(); renderChat(); }
  }),
  askCancel: el => { const i = Number(el.dataset.i); S.chat.splice(i - 1, 2); keepChat(); renderChat(); },
  askUndo: el => guard(async () => {
    const m: Card | undefined = S.chat[Number(el.dataset.i)]; if (!m?.applied?.action_id) return;
    el.disabled = true;                         // a second click would find the files back already and call them stuck
    try {
      const r = await api<AskUndone>(`/api/ask/actions/${m.applied.action_id}/undo`, { method: "POST" });
      const stuck = r.skipped;                  // moved files that couldn't go back: Undo stays for them
      m.back = (m.back ?? 0) + r.undone; m.stuck = stuck.length; m.stuckWhy = stuck[0]?.reason;
      m.undone = !stuck.length;
      // a tag or category somebody changed by hand since isn't taken back, and isn't counted
      const kept = m.action?.kind === "move" ? 0 : m.applied.done - r.undone;
      toast(`Put back ${r.undone} file${r.undone === 1 ? "" : "s"}` + (kept > 0 ? `. ${kept === 1 ? "One was" : `${kept.toLocaleString()} were`} changed since and stay${kept === 1 ? "s" : ""} as ${kept === 1 ? "it is" : "they are"}.` : ""), kept > 0 ? 6000 : undefined);
    } finally { keepChat(); renderChat(); }
  }),
  askClear: () => { S.chat = []; keepChat(); renderChat(); },
  askAll: () => { S.askFolder = ""; S.chat = []; keepChat(); go("ask"); },
  askPick: () => guard(async () => { const f = await pickFolder("Ask about which folder?"); if (f === null) return; go("ask", { folder: f }); }),
  askHere: el => go("ask", { folder: el.dataset.path }),
} satisfies Actions;
