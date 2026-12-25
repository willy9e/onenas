// Document editor: ONLYOFFICE in a page of OneNAS (its server runs on the NAS; see docedit.py)
import type { Actions, Item, Params } from "@core/types";
import { $maybe, api, esc, guard, icon, toast } from "@core/dom";
import { canManage } from "@core/browse";
import { meRole } from "@core/router";
import { onPage, sameAddress, view } from "@core/state";

interface Status { running: boolean; applied: boolean; waiting: boolean; pulling: boolean; error: string | null }
interface Opened { config: Record<string, unknown>; api: string; editable: boolean; convert_to: string | null }
interface DocsAPI { DocEditor: new (id: string, cfg: Record<string, unknown>) => { destroyEditor(): void } }

const WORD = ["docx", "doc", "docm", "dotx", "dot", "odt", "ott", "rtf", "txt", "epub"];
const CELL = ["xlsx", "xls", "xlsm", "xltx", "xlt", "ods", "ots", "csv"];
const SLIDE = ["pptx", "ppt", "pptm", "potx", "pot", "odp", "otp", "ppsx", "pps"];
const PDF = ["pdf", "djvu", "xps", "oxps"];
const OPENS = new Set([...WORD, ...CELL, ...SLIDE, ...PDF]);
const ext = (it: Item) => (it.ext ?? "").replace(".", "").toLowerCase();
let editor: { destroyEditor(): void } | null = null;

/** The Edit (or View) button in a file's details */
export function drawerButton(it: Item): string {
  if (!OPENS.has(ext(it))) return "";
  return `<button data-act="docOpen" data-id="${it.id}">${icon("pen")} ${canManage() ? "Edit" : "Open in editor"}</button>`;
}

function loadScript(src: string): Promise<void> {
  if ((window as unknown as { DocsAPI?: DocsAPI }).DocsAPI) return Promise.resolve();
  return new Promise((ok, no) => {
    const s = document.createElement("script"); s.src = src;
    s.onload = () => ok(); s.onerror = () => no(new Error("The editor didn't load"));
    document.head.appendChild(s);
  });
}

function waiting(st: Status): string {
  const owner = meRole() === "owner";
  const what = st.error ? `<p class="err">The editor couldn't be started:</p><pre class="small">${esc(st.error)}</pre>${owner ? `<button class="primary sm" data-act="docRetry">Try again</button>` : ""}`
    : st.pulling ? `<p>Downloading the editor (about 1.5 GB, once). This takes a few minutes; the page opens the file when it's ready.</p>`
    : st.applied || st.waiting ? `<p>The editor is starting. That takes a minute the first time.</p>`
    : `<p>The editor isn't running.</p>${owner ? `<button class="primary sm" data-act="docRetry">Start it</button>` : `<p class="muted small">Ask the owner to check the Document editor add-on.</p>`}`;
  return `<div class="card" style="padding:20px;max-width:640px">${what}</div>`;
}

export async function viewEdit(_params: Params, rest?: string) {
  const here = onPage("edit"), id = Number(rest);
  if (editor) { try { editor.destroyEditor(); } catch { /* already gone */ } editor = null; }
  const back = `<button class="sm ghost" onclick="history.back()">${icon("back")} Back</button>`;
  const st = await api<Status>("/api/docedit/status").catch((): Status => ({ running: false, applied: false, waiting: false, pulling: false, error: null }));
  if (!here()) return;
  if (!st.running) {
    view().innerHTML = `<div class="toolbar">${back}<h2 style="margin:0">Document editor</h2></div>${waiting(st)}`;
    const t = setTimeout(() => { if (location.hash.startsWith(`#/edit/${id}`)) viewEdit(_params, rest); }, 8000);
    window.addEventListener("hashchange", () => clearTimeout(t), { once: true });
    return;
  }
  const o = await api<Opened>(`/api/docedit/config/${id}`);
  if (!here()) return;
  const doc = o.config.document as { title: string };
  view().innerHTML = `<div class="toolbar" style="margin-bottom:8px">${back}<b class="grow" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(doc.title)}</b>
      ${!o.editable && o.convert_to && canManage() ? `<button class="sm" data-act="docConvert" data-id="${id}">Save a copy as .${o.convert_to} to edit</button>` : ""}
      ${o.editable ? `<span class="muted small">Saves to the NAS as you go; the file as it was is kept in its earlier versions.</span>` : `<span class="muted small">Read only</span>`}</div>
    <div style="height:calc(100dvh - 150px);min-height:420px;border-radius:10px;overflow:hidden;border:1px solid var(--line)"><div id="ooEditor"></div></div>`;
  await loadScript(o.api);
  if (!here()) return;                          // left while the editor's own program loaded: none is started in the page opened since
  const D = (window as unknown as { DocsAPI: DocsAPI }).DocsAPI;
  const mobile = matchMedia("(max-width: 820px)").matches;
  editor = new D.DocEditor("ooEditor", { ...o.config, width: "100%", height: "100%", type: mobile ? "mobile" : "desktop" });
  window.addEventListener("hashchange", () => { try { editor?.destroyEditor(); } catch { /* gone */ } editor = null; }, { once: true });
}

export const actions: Actions = {
  docOpen: el => { location.hash = `#/edit/${el.dataset.id}`; },
  docRetry: () => guard(async () => { await api("/api/docedit/start", { method: "POST" }); toast("Asked the NAS to start the editor"); }),
  docConvert: el => guard(async () => {
    const here = sameAddress(), r = await api<{ id: number; path: string }>(`/api/docedit/convert/${el.dataset.id}`, { method: "POST" });
    toast(`Saved ${r.path}`); if (here()) location.hash = `#/edit/${r.id}`;
  }),
};

export const isOpen = () => !!$maybe("#ooEditor");
