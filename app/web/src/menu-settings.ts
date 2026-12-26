// Settings → Personalize → Menu: what the menu shows, in what order and groups, which pages share one item, the
// phone's tab bar, the start page, badges and the sidebar. The owner can do the same for another
// account (?account=<id>) and lock items off for it.
import type { Actions } from "./types";
import type { PrefValues } from "./prefs-types";
import { PREF_DEFAULTS } from "./prefs-types";
import { addonNav } from "./addons";
import { $$, $maybe, api, esc, guard, icon, toast } from "./dom";
import { EVERYTHING, type Who, GROUP_LABEL, GROUPS, limited, MERGE_TAB, MERGES, NAV, navAll, navListed, opens, parseHash, runsIt, usualGroup } from "./router";
import { type Field, fieldHTML, inTurn, pref, sectionHTML, setFormOpens, setPrefs } from "./prefs";
import { drawPart } from "./settings";
import { S } from "./state";

interface PrefsReply { prefs: PrefValues; locked: Record<string, unknown>; name: string }
const yes = (on: string, off: string): [string, string][] => [["true", on], ["false", off]];
const cur = <K extends keyof PrefValues>(k: K): PrefValues[K] => (S.prefTarget ? (S.prefTarget.prefs[k] ?? PREF_DEFAULTS[k]) : pref(k)) as PrefValues[K];

/** Load the account the owner is editing (or this account) */
export async function loadTarget(account: string | undefined) {
  if (!account) { S.prefTarget = null; return; }
  const r = await api<PrefsReply>(`/api/accounts/${encodeURIComponent(account)}/prefs`);
  // The owner may have gone on to another page while this was on its way: there, a change is the owner's own
  const now = parseHash();
  if (now.route === "settings" && now.params.account === account) S.prefTarget = { id: Number(account), name: r.name, prefs: r.prefs, locked: r.locked };
}

/** Another page, or another account's options (`next`), is about to take the form's place (router.ts). What's still being
 *  typed in it is saved first, to the account it's about: leaving a box is what saves it. The form stays on screen until
 *  the next page has loaded, or for good if that fails, and takes no more changes: they'd go to the wrong account. */
export function leaveTarget(next: string | undefined) {
  if (!S.prefTarget && !next) return;
  $$("#ws-menu, #ws-pages").forEach(form => {
    if (form.contains(document.activeElement)) (document.activeElement as HTMLElement).blur();
    form.inert = true;
  });
  S.prefTarget = null;
}

function whoBar() {
  if (!runsIt()) return "";
  const accts = S.accts ?? [];
  if (!accts.length) return "";
  const t = S.prefTarget;
  return `<div class="row wrap whobar"><span class="small muted">Options for</span><select data-prefwho="1" aria-label="Whose options">
      <option value="">You</option>${accts.map(a => `<option value="${a.id}" ${t?.id === a.id ? "selected" : ""}>${esc(a.display || a.name)}</option>`).join("")}</select>
    ${t ? `<span class="small muted">You're changing ${esc(t.name)}'s menu and options. They can change them too, except what you lock.</span>` : ""}</div>`;
}

/** What kind of account the form is about: the one the owner is setting up (the list of accounts comes with the form;
 *  without it, nothing is left out), or whoever is signed in */
const formWho = (): Who => {
  const t = S.prefTarget, a = t ? (S.accts ?? []).find(x => x.id === t.id) : S.cfg.me;
  return a ? { admin: "admin" in a ? a.admin : a.level === "admin", rights: a.rights, folders: a.folders } : EVERYTHING;
};
setFormOpens(page => opens(formWho(), page));          // for the options that are about a page (prefs.ts), like Home's cards

/** The pages the form is about: the ones that account can open. Another one as a phone tab wouldn't show for it, and
 *  as the start page would land it on Home. */
const pages = () => { const who = formWho(); return navAll().filter(n => opens(who, n[0])); };
/** Those of them that the menu lists: the box for Search is on every page, but it can be one of the phone's tabs */
const listed = () => { const who = formWho(); return navListed().filter(n => opens(who, n[0])); };

/** The items in their order (the account being edited's, as this page has it) */
function rows(order = cur("menu.order"), all = listed()) {
  const pos = (r: string) => { const i = order.indexOf(r); return i < 0 ? 1000 : i; };
  return all.map((it, i) => [it, i] as const).sort((a, b) => pos(a[0][0]) - pos(b[0][0]) || a[1] - b[1]).map(x => x[0]);
}

export function menuHTML() {
  const hidden = new Set(cur("menu.hidden")), t = S.prefTarget;
  const locked = new Set((t?.locked["menu.hidden"] as string[] | undefined) ?? (S.cfg.ui_locked?.["menu.hidden"] as string[] | undefined) ?? []);
  // the group of an item that account hasn't moved is the usual one, as in its menu: not the one it has in the menu of whoever is looking
  const groups = cur("menu.groups"), gof = cur("menu.group_of");
  const all = pages(), has = (r: string) => all.some(a => a[0] === r);
  // The menu of an account that doesn't run OneNAS, whoever is looking at it: what means nothing to that account is left out
  const less = !formWho().admin;
  const sets = MERGES.map(([k, label, , members]) => [k, label, less ? members.filter(has) : members] as const).filter(m => m[2].length > 1);
  // a tab of which item, going by the same sets: a page that's alone of its set for this account has an item of its own
  const merged = new Map<string, string>();
  for (const [k, label, members] of sets) if (cur(k)) members.slice(1).forEach(m => merged.set(m, label));
  // A tab's choices are the pages there are. A saved tab that isn't one of them (Ask, one of the usual four, without
  // the AI add-on) is shown as what it is, so it is kept when another tab changes, and not as the list's first page.
  const there = navAll();
  const away = (r: string) => `${there.find(n => n[0] === r)?.[1] ?? NAV.find(n => n[0] === r)?.[1] ?? MERGE_TAB[r] ?? r.charAt(0).toUpperCase() + r.slice(1)} (${there.some(n => n[0] === r) ? "not for this account" : "not on this OneNAS"})`;
  // The start page that's saved stays a choice, so the box shows it and any other can be picked. One that isn't a page of this account's is
  // marked as a tab is, and the page OneNAS opens on in its place is said beside it (router.ts's render): every account comes with Home, and
  // the box said just "Home" for one kept to some folders, which always lands on Browse.
  const start = cur("menu.start"), lands = limited(formWho()) ? "browse" : "home";
  const starts = there.filter(a => ["home", "search", "browse", "photos", "deadlines", "review", "status"].includes(a[0]) && (has(a[0]) || a[0] === start)).map((a): [string, string] => [a[0], has(a[0]) ? a[1] : away(a[0])]);
  const sel = (i: number, v: string) => `<select data-menutab="${i}" aria-label="Tab ${i + 1}">${has(v) ? "" : `<option value="${esc(v)}" selected>${esc(away(v))}</option>`}${all.map(([r, l]) => `<option value="${r}" ${r === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const F = (f: Field) => fieldHTML(f);
  return `${whoBar()}
    <h3>Items</h3><p class="small muted">Untick to hide, use the arrows or drag to reorder.${t ? " “Lock off” hides it for them for good: they can't turn it back on." : ""}</p>
    <div class="menuitems" id="menuitems">${rows().map(([r, label, ic]) => {
      const lk = locked.has(r);
      return `<div class="menuitem" draggable="true" data-r="${r}"><span class="grip" aria-hidden="true">⋮⋮</span>
        <label class="grow row">${t || !lk ? `<input type="checkbox" data-menushow="${r}" ${hidden.has(r) ? "" : "checked"} ${lk && !t ? "disabled" : ""}>` : ""}${icon(ic)} ${esc(label)}
          ${merged.has(r) ? `<span class="small muted">· a tab in ${esc(merged.get(r))}</span>` : ""}${lk && !t ? '<span class="chip lock">off, set by the owner</span>' : ""}</label>
        ${groups ? `<select data-menugroup="${r}" aria-label="Group for ${esc(label)}">${GROUPS.map(g => `<option ${((gof[r] && GROUPS.includes(gof[r])) ? gof[r] : usualGroup(r, cur("addons.group"))) === g ? "selected" : ""} value="${g}">${GROUP_LABEL[g]}</option>`).join("")}</select>` : ""}
        ${t ? `<label class="small row"><input type="checkbox" data-menulock="${r}" ${lk ? "checked" : ""}> Lock off</label>` : ""}
        <button class="x" data-act="menuUp" data-r="${r}" aria-label="Move ${esc(label)} up">↑</button><button class="x" data-act="menuDown" data-r="${r}" aria-label="Move ${esc(label)} down">↓</button></div>`;
    }).join("")}</div>
    <div class="row"><button class="sm ghost" data-act="menuDefaults">Back to the usual menu</button></div>
    <h3>Groups and merged pages</h3>
    ${F({ k: "menu.groups", label: "Headings", opts: yes("Group the menu under headings (Files, Media, Add-ons); click one to fold it", "One plain list") })}
    ${!less || addonNav().some(n => has(n[0])) ? F({ k: "addons.group", label: "Add-ons' pages", opts: yes("Together, under “Add-ons”", "Mixed in with the rest") }) : ""}
    ${sets.length ? `<div class="field"><label>Pages that share one menu item, as tabs at the top</label><div class="chips">${sets.map(([k, label, members]) =>
      `<label class="chip check"><input type="checkbox" data-pref="${k}" ${cur(k) ? "checked" : ""}> ${esc(label)}: ${members.map(m => esc(all.find(a => a[0] === m)?.[1] ?? MERGE_TAB[m] ?? m)).join(" + ")}</label>`).join("")}</div></div>` : ""}
    <h3>Start page, phone and badges</h3>
    ${F({ k: "menu.start", label: "Open OneNAS on", opts: starts, help: has(start) ? "" : `OneNAS opens on ${there.find(n => n[0] === lands)?.[1] ?? lands} instead.` })}
    <div class="field"><label>The phone's tab bar (4 tabs, then More)</label><div class="row wrap">${cur("menu.tabs").map((v, i) => sel(i, v)).join("")}</div>
      <div class="small muted" style="margin-top:4px">A tab whose page is hidden above, or isn't there, leaves its place to the next page of the menu.</div></div>
    ${!less || has("review") ? F({ k: "menu.badge_review", label: "Review's count", opts: yes("Show it", "Hide it") }) : ""}
    ${!less || has("review") ? F({ k: "menu.badge_review_min", label: "Only show Review's count from", unit: "waiting (0: always)" }) : ""}
    ${!less || has("deadlines") ? F({ k: "menu.badge_due", label: "Coming up's count", opts: [["month", "Due in the next 30 days"], ["week", "Due in the next 7 days"], ["overdue", "Overdue only"], ["off", "No count"]] }) : ""}
    <h3>Sidebar</h3>
    ${!limited(formWho()) ? F({ k: "menu.saved", label: "Saved searches", opts: [["show", "Under the menu"], ["top", "Above the menu"], ["hide", "Hidden"]] }) : ""}
    ${!less ? F({ k: "menu.foot", label: "Storage and backup card at the bottom", opts: yes("Show it", "Just what's running and the status line") }) : ""}
    ${F({ k: "menu.compact", label: "Sidebar width", opts: yes("Icons only (names when you point at one)", "Icons and names") })}`;
}

/** Settings → Personalize → Pages (with the account selector) */
export const pagesWrapHTML = (inner: string) => `${whoBar()}${inner}`;

/** The Menu form again, as things are now. A save may end after its page was left: whatever is open then (Pages, with a
 *  number half typed) has nothing to do with it, and stays as it is. */
async function redraw() {
  if (!$maybe("#ws-menu")) return;
  drawPart("menu", menuHTML);
  wireDrag();
}

/** One change to one of the menu's lists, made in the list as the NAS has it now. The one this page has is from when it was opened: another tab or the
 *  phone may have changed it since, and saving it whole took that back. The form is drawn again when it doesn't show what is there: the NAS had something
 *  else than this page (or `again`: the change moves things about), or this couldn't be saved. */
function changeList<K extends keyof PrefValues>(k: K, change: (now: PrefValues[K], locked: Record<string, unknown>) => PrefValues[K], again = false) {
  const t = S.prefTarget ?? null;
  return inTurn(async () => {
    const shown = JSON.stringify(t ? t.prefs : S.cfg.ui);
    let stale = true;
    try {
      const r = await api<PrefsReply>(t ? `/api/accounts/${t.id}/prefs` : "/api/prefs");
      await setPrefs({ [k]: change(r.prefs[k], r.locked) } as Partial<PrefValues>, t);
      stale = again || JSON.stringify(r.prefs) !== shown;
    } finally { if (stale) await redraw(); }
  });
}

/** Another order: `change` gets every item, as the NAS has them in order now */
function reorder(change: (order: string[]) => string[]) {
  const items = listed();                    // of the account this form is about, which may have been left by the time it's saved
  return guard(() => changeList("menu.order", now => change(rows(now, items).map(x => x[0])), true));
}

function move(r: string, by: number) {
  const list = rows(), to = list.findIndex(x => x[0] === r) + by;
  if (to < 0 || to >= list.length) return;
  return reorder(order => {
    const i = order.indexOf(r), j = i + by;
    if (i >= 0 && j >= 0 && j < order.length) [order[i], order[j]] = [order[j], order[i]];
    return order;
  });
}

export function wireDrag() {
  const box = $maybe("#menuitems"); if (!box) return;
  let dragging: string | null = null;
  $$(".menuitem", box).forEach(el => {
    el.addEventListener("dragstart", () => { dragging = el.dataset.r ?? null; el.classList.add("dragging"); });
    el.addEventListener("dragend", () => el.classList.remove("dragging"));
    el.addEventListener("dragover", e => { e.preventDefault(); });
    el.addEventListener("drop", e => {
      e.preventDefault();
      const to = el.dataset.r, r = dragging; if (!r || !to || r === to) return;
      reorder(order => { const rest = order.filter(x => x !== r); rest.splice(rest.indexOf(to), 0, r); return rest; });
    });
  });
}

document.addEventListener("change", e => {
  const el = e.target as HTMLInputElement;
  if (el.dataset.prefwho) { location.hash = `#/settings/${el.closest("#ws-pages") ? "pages" : "menu"}${el.value ? `?account=${el.value}` : ""}`; return; }
  if (el.dataset.menushow) {
    const r = el.dataset.menushow, show = el.checked, own = !S.prefTarget;       // read now: the row may be drawn again before its turn to be saved
    guard(async () => {
      await changeList("menu.hidden", (now, locked) => {
        // One's own list arrives with the pages the owner locked off in it. Those aren't this account's choice
        // and aren't sent back as one, or they'd stay hidden after the owner lifts the lock.
        const lockedOff = own ? (locked["menu.hidden"] as string[] | undefined) ?? [] : [];
        const h = new Set(now.filter(x => !lockedOff.includes(x)));
        if (show) h.delete(r); else h.add(r);
        return [...h];
      });
      toast("Saved", 1200);
    });
  } else if (el.dataset.menugroup) {
    const r = el.dataset.menugroup, group = el.value;
    guard(async () => { await changeList("menu.group_of", now => ({ ...now, [r]: group })); toast("Saved", 1200); });
  } else if (el.dataset.menutab !== undefined) {
    // Only the place that was touched changes, starting from the four that are saved: reading all four boxes back
    // saved whatever a box happened to show. A page that already has a place swaps with the one that was here.
    const at = Number(el.dataset.menutab), page = el.value;
    // The boxes wait until these four are saved: until then they don't show what the next choice would change
    $$<HTMLSelectElement>("select[data-menutab]").forEach(s => { s.disabled = true; });
    guard(async () => {
      await changeList("menu.tabs", saved => {
        const tabs = [...(saved.length === 4 ? saved : PREF_DEFAULTS["menu.tabs"])], other = tabs.indexOf(page);
        if (other >= 0) tabs[other] = tabs[at];
        tabs[at] = page;
        return tabs;
      }, true);
      toast("Saved", 1200);
    });
  } else if (el.dataset.menulock && S.prefTarget) {
    const t = S.prefTarget, page = el.dataset.menulock, on = el.checked;       // read now: the row is drawn again before the save is through
    lockSave(async () => {
      try {
        const r = await api<PrefsReply>(`/api/accounts/${t.id}/prefs`, { method: "PUT", body: on ? { lock_pages: [page] } : { unlock_pages: [page] } });
        t.locked = r.locked; toast(on ? "Locked off for them" : "Unlocked", 1500);
      } finally { await redraw(); }             // also when it couldn't be saved: the ticks show what holds
    });
  } else if (el.dataset.lockpref && S.prefTarget) {
    const t = S.prefTarget, k = el.dataset.lockpref, v = el.value || null;
    lockSave(async () => {
      try {
        const r = await api<PrefsReply>(`/api/accounts/${t.id}/prefs`, { method: "PUT", body: { locked: { [k]: v } } });
        t.locked = r.locked; toast("Saved", 1200);
      } finally { el.value = String(t.locked[k] ?? ""); }       // the box as well shows what holds
    });
  } else if (el.dataset.pref && el.closest("#ws-menu")) {
    setTimeout(() => guard(() => inTurn(redraw)), 400);       // headings or merges change what the list shows, once they're saved (prefs.ts)
  }
});

// The owner's locks. This page may have been open a while, and a lock may have been set since in
// another tab or on the phone: so a save names only the lock it changes (the NAS keeps the rest),
// and of the pages locked off only the one that was ticked: the NAS adds it to its own list or takes
// it off. The list read just before and sent back whole lost a page locked on another device in that
// moment. One save is through before the next begins, so the ticks are drawn from the latest answer.
function lockSave(save: () => Promise<void>) { guard(() => inTurn(save)); }

/** For the owner editing a child's account: lock the sensitive-photo setting */
export function lockSensitiveHTML() {
  const t = S.prefTarget; if (!t) return "";
  const v = String(t.locked["photos.sensitive"] ?? "");
  return `<div class="field"><label>Sensitive photos, locked for ${esc(t.name)}</label><select data-lockpref="photos.sensitive">
    <option value="" ${!v ? "selected" : ""}>Not locked: they choose</option><option value="blur" ${v === "blur" ? "selected" : ""}>Always blurred</option><option value="hide" ${v === "hide" ? "selected" : ""}>Always hidden (enforced by OneNAS)</option></select></div>`;
}

export const actions: Actions = {
  menuUp: el => { move(el.dataset.r ?? "", -1); },
  menuDown: el => { move(el.dataset.r ?? "", 1); },
  menuDefaults: () => guard(async () => {
    if (!confirm("Put the menu back the way it comes (order, hidden items, groups, merges)?")) return;
    const t = S.prefTarget ?? null;             // whose menu it is, now: its turn may come once this form was left, and then it would be one's own
    await inTurn(() => setPrefs({ "menu.order": [], "menu.hidden": [], "menu.group_of": {}, "menu.groups": true, "menu.collapsed": [], "menu.merge_files": true, "menu.merge_photos": true,
      "menu.merge_cleanup": true, "menu.merge_history": true, "menu.merge_system": true, "menu.merge_review": true, "addons.group": true }, t));
    await redraw();
  }),
};

export { sectionHTML };
