// Add-ons in the browser: an installed add-on's web.js (built from addons/<id>/web) calls
// OneNAS.register with its menu entries, pages, buttons and the cards it adds to core pages.
// Its imports of core modules (@core/dom, …) are read from window.OneNAS.mods, so it shares this
// page's state instead of bundling a copy (see app/web/build.mjs).
import type { ActEl, Actions, Item, Params } from "./types";

export type Page = (params: Params, rest?: string) => unknown;

export interface AddonWeb {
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
  /** Command palette entries [label, icon, run], and when one shows if that isn't for everyone who may change things */
  palette?: [string, string, () => void, (() => boolean)?][];
  /** Icons it uses that the core doesn't have (SVG path data) */
  icons?: Record<string, string>;
}

export const ADDONS: AddonWeb[] = [];
export const XA: Actions = {};
const XCHANGE: Record<string, (el: ActEl) => void> = {};
export const XICONS: Record<string, string> = {};

export function register(x: AddonWeb) {
  if (ADDONS.some(e => e.id === x.id)) return;
  ADDONS.push(x);
  Object.assign(XA, x.actions ?? {});
  Object.assign(XCHANGE, x.change ?? {});
  Object.assign(XICONS, x.icons ?? {});
}

export const hasAddon = (id: string) => ADDONS.some(e => e.id === id);
export const addonChange = (act: string, el: ActEl) => { const fn = XCHANGE[act]; if (fn) fn(el); };
export const addonPages = (): Record<string, Page> => Object.assign({}, ...ADDONS.map(x => x.pages ?? {}));
export const addonNav = (): [string, string, string][] => ADDONS.flatMap(x => x.nav ?? []);
export const addonRoles = (role: "viewer" | "editor"): string[] => ADDONS.flatMap(x => x.roles?.[role] ?? []);
/** What an add-on's `roles` call an account (router.ts's addonRole): "editor" for one that may organize files; null for one that opens no add-on pages */
export type AddonRole = "owner" | "editor" | "viewer" | null;
/** The add-ons' buttons in a file's details, for whoever can open the add-on's pages (router.ts's mayOpen): the owner, and
 *  the kinds of account its `roles` name. For anyone else the button would only lead to a page, or a no, that turns them away. */
export const addonDrawer = (it: Item, role: AddonRole) => ADDONS
  .filter(x => role === "owner" || (role && x.roles?.[role]?.length))
  .map(x => { try { return x.drawer?.(it) ?? ""; } catch { return ""; } }).join("");
export const addonPalette = () => ADDONS.flatMap(x => x.palette ?? []).filter(([, , , when]) => !when || when());
/** The add-ons' cards on Home, for whoever can open the add-on's pages, as with their buttons above: anyone else's card was asked for each
 *  time Home opened, and the NAS refused it. */
export async function addonHome(hidden: string[] = [], role: AddonRole = "owner"): Promise<string> {
  const parts = await Promise.all(ADDONS.filter(x => !hidden.includes(x.id) && (role === "owner" || (role && x.roles?.[role]?.length)))
    .map(x => x.home ? x.home().catch(() => "") : Promise.resolve("")));
  return parts.join("");
}

/** Load each installed add-on's web.js, in order, before the first page is drawn. */
export async function loadAddons(list: { id: string; version: string }[] | undefined) {
  // All at once, run in list order (async = false): the browser fetches them side by side
  // instead of one after another, and keeps each until its ?v= changes.
  await Promise.all((list ?? []).map(x => new Promise<void>(done => {
    const s = document.createElement("script");
    s.async = false;
    s.src = `/addons/${encodeURIComponent(x.id)}/web.js?v=${encodeURIComponent(x.version)}`;
    s.onload = () => done(); s.onerror = () => { console.warn(`add-on ${x.id} didn't load`); done(); };
    document.head.appendChild(s);
  })));
}
