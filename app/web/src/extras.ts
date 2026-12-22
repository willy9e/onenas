// Extras in the browser: an installed extra's web.js (built from plugins/<id>/web) calls
// OneNAS.register with its menu entries, pages, buttons and the cards it adds to core pages.
// Its imports of core modules (@core/dom, …) are read from window.OneNAS.mods, so it shares this
// page's state instead of bundling a copy (see app/web/build.mjs).
import type { ActEl, Actions, Item, Params } from "./types";

export type Page = (params: Params, rest?: string) => unknown;

export interface ExtraWeb {
  id: string;
  /** Menu entries [route, label, icon], shown after Coming up */
  nav?: [string, string, string][];
  /** Which of its routes viewers and editors see (the owner sees all) */
  roles?: { viewer?: string[]; editor?: string[] };
  pages?: Record<string, Page>;
  /** What its data-act buttons and links do */
  actions?: Actions;
  /** What its data-act selects and inputs do when they change */
  change?: Record<string, (el: ActEl) => void>;
  /** A card on Home (empty text for none) */
  home?: () => Promise<string>;
  /** Buttons in a file's details */
  drawer?: (it: Item) => string;
  /** Command palette entries [label, icon, run] */
  palette?: [string, string, () => void][];
  /** Icons it uses that the core doesn't have (SVG path data) */
  icons?: Record<string, string>;
}

export const EXTRAS: ExtraWeb[] = [];
export const XA: Actions = {};
const XCHANGE: Record<string, (el: ActEl) => void> = {};
export const XICONS: Record<string, string> = {};

export function register(x: ExtraWeb) {
  if (EXTRAS.some(e => e.id === x.id)) return;
  EXTRAS.push(x);
  Object.assign(XA, x.actions ?? {});
  Object.assign(XCHANGE, x.change ?? {});
  Object.assign(XICONS, x.icons ?? {});
}

export const hasExtra = (id: string) => EXTRAS.some(e => e.id === id);
export const extraChange = (act: string, el: ActEl) => { const fn = XCHANGE[act]; if (fn) fn(el); };
export const extraPages = (): Record<string, Page> => Object.assign({}, ...EXTRAS.map(x => x.pages ?? {}));
export const extraNav = (): [string, string, string][] => EXTRAS.flatMap(x => x.nav ?? []);
export const extraRoles = (role: "viewer" | "editor"): string[] => EXTRAS.flatMap(x => x.roles?.[role] ?? []);
export const extraDrawer = (it: Item) => EXTRAS.map(x => { try { return x.drawer?.(it) ?? ""; } catch { return ""; } }).join("");
export const extraPalette = (): [string, string, () => void][] => EXTRAS.flatMap(x => x.palette ?? []);
export async function extraHome(hidden: string[] = []): Promise<string> {
  const parts = await Promise.all(EXTRAS.filter(x => !hidden.includes(x.id)).map(x => x.home ? x.home().catch(() => "") : Promise.resolve("")));
  return parts.join("");
}

/** Load each installed extra's web.js, in order, before the first page is drawn. */
export async function loadExtras(list: { id: string; version: string }[] | undefined) {
  // All at once, run in list order (async = false): the browser fetches them side by side
  // instead of one after another, and keeps each until its ?v= changes.
  await Promise.all((list ?? []).map(x => new Promise<void>(done => {
    const s = document.createElement("script");
    s.async = false;
    s.src = `/extras/${encodeURIComponent(x.id)}/web.js?v=${encodeURIComponent(x.version)}`;
    s.onload = () => done(); s.onerror = () => { console.warn(`extra ${x.id} didn't load`); done(); };
    document.head.appendChild(s);
  })));
}
