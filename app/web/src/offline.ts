// Offline: files kept on this phone or computer for when there's no connection (static/sw.js
// serves them then). The list of kept files lives in the browser's own storage, next to them.
// What was kept is cleared when nobody is signed in any more (signed-out.ts).
import type { Actions, Item } from "./types";
import { esc, fmtBytes, fmtDateTime, guard, icon, noAnswer, toast } from "./dom";
import { toSignIn } from "./signed-out";
import { S, onPage, view } from "./state";

const FILES = "onenas-offline";
const LIST = "/offline/list.json";
interface Kept { id: number; name: string; kind: string | null; size: number | null; at: string }

export const offlineReady = () => "serviceWorker" in navigator && "caches" in window && window.isSecureContext;

/** Start the service worker (once per page load); quiet when the browser can't (plain http). */
export function startOffline() {
  if (!offlineReady()) return;
  navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(e => console.warn("offline mode unavailable:", e));
}

async function list(): Promise<Kept[]> {
  try {
    const r = await (await caches.open(FILES)).match(LIST);
    return r ? await r.json() as Kept[] : [];
  } catch { return []; }
}

async function saveList(k: Kept[]) {
  const c = await caches.open(FILES);
  await c.put(LIST, new Response(JSON.stringify(k), { headers: { "Content-Type": "application/json" } }));
}

/** Keep these files on this device: the file and its thumbnail, fetched now. */
export async function keep(items: { id: number; name: string; kind?: string | null; size?: number | null }[]) {
  if (!offlineReady()) { toast("Keeping files offline needs OneNAS opened over HTTPS (the Remote access add-on sets that up)"); return; }
  const c = await caches.open(FILES), have = await list(), done: Kept[] = [];
  // Kept here and nowhere else: the browser's ordinary cache would keep a second copy, for weeks, that signing out
  // can't take away. (And what it has from before may be older than the file is now.)
  const get = (url: string) => fetch(url, { credentials: "same-origin", cache: "no-store" });
  // What was fetched has to be on the list, also when this stops halfway: what isn't there can't be removed again
  const listed = () => saveList([...have.filter(h => !done.some(d => d.id === h.id)), ...done]);
  // No answer at all (the NAS is restarting, the Wi-Fi dropped) stops this as a sign-in that ran out does, and so does a file that breaks off
  // halfway, or one there's no room for here. The connection is a TypeError to fetch and a NetworkError to Chrome's cache: it's said in OneNAS's words
  const stopped = async (e: unknown): Promise<never> => { await listed(); if (e instanceof Error && /^(Type|Network|Abort)Error$/.test(e.name)) noAnswer(); throw e; };
  for (const it of items) {
    const r = await get(`/api/file/${it.id}`).catch(stopped);
    if (r.status === 401) { await listed(); await toSignIn(r); return; }
    if (!r.ok) continue;
    await c.put(`/api/file/${it.id}`, r).catch(stopped);
    const t = await get(`/api/thumb/${it.id}`).catch(() => null);
    if (t?.ok) await c.put(`/api/thumb/${it.id}`, t).catch(() => { /* the file is here, and is on the list without its picture */ });
    done.push({ id: it.id, name: it.name, kind: it.kind ?? null, size: it.size ?? null, at: new Date().toISOString() });
  }
  await listed();
  toast(done.length === items.length ? `Kept ${done.length} offline on this device` : `Kept ${done.length} of ${items.length} offline`);
}

async function forget(id: number) {
  const c = await caches.open(FILES);
  await c.delete(`/api/file/${id}`); await c.delete(`/api/thumb/${id}`);
  await saveList((await list()).filter(k => k.id !== id));
}

export async function viewOffline() {
  const here = onPage("offline"), k = await list(), online = navigator.onLine;
  let used = "";
  try { const e = await navigator.storage?.estimate(); if (e?.usage) used = ` · ${fmtBytes(e.usage)} used on this device`; } catch { /* not told */ }
  if (!here()) return;
  view().innerHTML = `<div class="toolbar"><h2 style="margin:0">Offline</h2><span class="muted small">${online ? "Connected" : "No connection right now"}${used}</span></div>
    ${!offlineReady() ? `<div class="card" style="padding:14px">This browser can only keep files when OneNAS is opened over HTTPS (the Remote access add-on sets that up), or added to the home screen from there.</div>` : ""}
    <p class="muted small">Files kept here open without a connection, on this device only (each phone or computer keeps its own). Choose Keep offline in a file's details, or select several. The emergency binder (if you use it) is kept too, as it was the last time you opened it.</p>
    ${k.length ? `<div class="list">${k.map(x => `<div class="it row"><span class="tn">${icon(x.kind === "image" ? "photo" : "file")}</span>
        <a class="grow" href="/api/file/${x.id}" target="_blank" rel="noopener">${esc(x.name)}</a><span class="muted small">${x.size ? fmtBytes(x.size) + " · " : ""}kept ${fmtDateTime(x.at)}</span>
        <button class="sm ghost" data-act="offlineForget" data-id="${x.id}">Remove</button></div>`).join("")}</div>`
      : `<div class="empty">Nothing kept offline on this device yet.</div>`}`;
}

export const actions = {
  keepOffline: el => guard(() => keep([{ id: Number(el.dataset.id), name: el.dataset.name ?? "file", kind: S.current?.kind, size: S.current?.size }])),
  keepOfflineSel: () => guard(async () => {
    const ids = [...S.sel], items = ids.map(id => S.results.find(r => r.id === id) ?? S.byId.get(id)).filter((x): x is Item => !!x);
    await keep(items.length ? items : ids.map(id => ({ id, name: `file ${id}` })));
  }),
  offlineForget: el => guard(async () => { await forget(Number(el.dataset.id)); viewOffline(); }),
} satisfies Actions;
