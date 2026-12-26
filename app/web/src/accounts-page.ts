// Settings → Accounts: you, everybody else who can sign in, and one person's page. And "Your account", the page of
// one's own for everybody who doesn't run OneNAS.
import type { Account, Me, SignIn } from "./api-types";
import type { PasskeyState, ResetSetup, SecurityState } from "./state";
import type { Actions } from "./types";
import { pickFolder } from "./browse";
import { $, $$, $maybe, api, errText, esc, fmtDate, fmtDateTime, guard, icon, localDay, need, toast } from "./dom";
import { wireDrag } from "./menu-settings";
import { askAnyway } from "./prefs";
import { go, isOwner, parseHash, runsIt } from "./router";
import { askPassword, passkeysHTML, showCodes } from "./security";
import { SET_SUB, STEP_LABEL, WZ } from "./settings";
import { nameFor } from "./signin-name";
import { S, onPage, sameAddress, view } from "./state";

type Right = Me["rights"][number];
type Level = Account["level"];
export const LEVEL: Record<Me["level"], string> = { owner: "Owner", admin: "Admin", editor: "Editor", contributor: "Contributor", viewer: "Viewer" };
const LEVELS: [Level, string][] = [["viewer", "Opens and searches files. Changes nothing."], ["contributor", "Also adds files. Can't move or delete what's there."],
  ["editor", "Also organizes, edits, deletes and shares."], ["admin", "Runs OneNAS with you: settings, accounts, backups, updates. Only you can give this role."]];
/** The switches each role starts with, as in rights.py */
const STARTS: Record<Level, Right[]> = { viewer: ["ask"], contributor: ["add", "ask"], editor: ["add", "organize", "delete", "share", "ask", "addons"], admin: ["add", "organize", "delete", "share", "ask", "addons"] };
const SWITCHES: [Right, string, string][] = [["add", "Add files", "Upload, scan, and send from a phone"], ["organize", "Organize and edit", "Rename, move, tag, edit documents, and answer Review"],
  ["delete", "Delete", "Goes to the Trash, so it can be put back"], ["share", "Share", "Links that people without an account can open, and with others here"],
  ["ask", "Use Ask", "Answers come only from files they can open"], ["addons", "Open add-on pages", "Such as Taxes or Rentals"]];

const same = (a: Right[], b: Right[]) => a.length === b.length && a.every(r => b.includes(r));
/** A person's role in words: "Editor", or "Editor, changed" when a switch isn't as the role sets it */
const levelName = (u: Pick<Account, "level" | "rights">) => LEVEL[u.level] + (u.level !== "admin" && !same(u.rights, STARTS[u.level]) ? ", changed" : "");
const shown = (u: Pick<Account, "name" | "display">) => u.display || u.name;
const letter = (name: string) => [...name.trim()][0]?.toUpperCase() ?? "?";
const face = (name: string, big = false) => `<span class="av ${big ? "big" : ""}" aria-hidden="true">${esc(letter(name))}</span>`;
const row = (main: string, sub: string, side: string) => `<div class="acrow"><div class="grow">${main}${sub ? `<div class="small muted">${sub}</div>` : ""}</div>${side}</div>`;

// ---------------------------------------------------------------- you
interface Mine { me: Me; signins: SignIn[]; reset?: ResetSetup; codes?: number }
let mine: Mine | null = null;

export async function loadMine() {
  const [me, signins, pk, reset, sec] = await Promise.all([api<Me>("/api/me"), api<SignIn[]>("/api/me/sessions"), api<PasskeyState>("/api/passkeys").catch(() => undefined),
    isOwner() ? api<ResetSetup>("/api/reset/setup").catch(() => undefined) : undefined, isOwner() ? api<SecurityState>("/api/security").catch(() => undefined) : undefined]);
  S.pk = pk; mine = { me, signins, reset, codes: sec?.recovery_left };
}

export function youHTML(): string {
  if (!mine) return "";
  const { me, signins, reset, codes } = mine, n = signins.length, keys = S.pk?.passkeys.length ?? 0;
  return `<section class="card youcard" id="youbox"><div class="row">${face(me.name, true)}<div class="grow"><h3 style="margin:0">${esc(me.name)} <span class="chip">${LEVEL[me.level]}</span></h3>
      <div class="small muted">Signs in as ${esc(me.login || "owner")}${me.email ? ` · ${esc(me.email)}` : ""}</div></div><button class="sm" data-act="meEdit">Edit</button></div>
    ${row("Password", "", `<button class="sm" data-act="mePw">Change</button>`)}
    ${me.admin || me.twofa ? row(`Two-step sign-in <span class="chip ${me.twofa ? "" : "lock"}">${me.twofa ? "On" : "Off"}</span>`, me.twofa ? codes === undefined ? "" : `${codes} recovery code${codes === 1 ? "" : "s"} left` : me.owner ? "A code from an authenticator app on your phone, besides the password" : "You help run this OneNAS, so turning it on is a good idea", me.twofa
      ? `<button class="sm" data-act="me2faCodes">New recovery codes</button><button class="sm" data-act="me2faOff">Turn off</button>` : `<button class="sm" data-act="me2fa">Turn on</button>`) : ""}
    ${row(`Passkeys <span class="chip lock">${keys || "None"}</span>`, "", `<button class="sm" data-act="meKeys">Manage</button>`)}
    ${row(`Where you're signed in <span class="chip lock">${n}</span>`, "", `<button class="sm" data-act="meSignins">See all</button>`)}
    ${me.owner ? row("If you forget your password", reset?.email ? `A code goes to ${esc(reset.email)}` : "Email isn't set up yet, so you'd reset it on the NAS itself", `<a class="btn sm" href="#/settings/reset">${reset?.email ? "Change" : "Set up"}</a>`) : ""}</section>`;
}

/** What somebody may do, for their own page */
function mayHTML(me: Me): string {
  const words: Record<Right, string> = { add: "add files", organize: "organize and edit", delete: "delete", share: "share", ask: "use Ask", addons: "open add-on pages" };
  const list = (l: string[], w: string) => l.length < 2 ? l.join("") : `${l.slice(0, -1).join(", ")} ${w} ${l[l.length - 1]}`;
  const on = SWITCHES.filter(([r]) => me.rights.includes(r)).map(([r]) => words[r]), off = SWITCHES.filter(([r]) => !me.rights.includes(r)).map(([r]) => words[r]);
  return `<section class="card youcard"><h3 class="wsech">What you can do</h3>
    <p class="small">${me.admin ? "You run this OneNAS along with its owner." : `You can open and search ${me.folders.length ? list(me.folders.map(f => `<b>${esc(f)}</b>`), "and") : "every shared folder"}.${on.length ? ` There you can also ${list(on, "and")}.` : ""}`}</p>
    ${off.length ? `<p class="small muted">You can't ${list(off, "or")} there. Ask whoever runs OneNAS if you need it.</p>` : ""}
    ${me.home ? `<p class="small muted"><b>${esc(me.home)}</b> is your private folder. You can do everything there, and only you and whoever runs OneNAS can open it.</p>` : ""}</section>`;
}

/** "Your account" (#/me), for everybody who has no Settings. Whoever does finds it all on the Accounts page. */
export async function viewMe() {
  if (runsIt()) { location.replace("#/settings/accounts"); return; }
  const here = onPage("me"); await loadMine();
  if (!here()) return;
  S.prefTarget = null;
  const part = (p: string, inner: string) => `<section class="card" style="padding:18px;margin-bottom:16px"><h3 class="wsech">${STEP_LABEL[p]}</h3><p class="muted small wsecsub">${SET_SUB[p]}</p>${inner}</section>`;
  view().innerHTML = `<div style="max-width:640px"><h2>Your account</h2>${youHTML()}${mayHTML(need(mine).me)}
    ${part("menu", `<div id="ws-menu">${need(WZ["menu"])()}</div>`)}${part("uiopts", need(WZ["uiopts"])())}<button data-act="signOut">Sign out</button></div>`;
  wireDrag();
}

/** After a change of one's own details: the card, and the letter at the top */
async function mineAgain() {
  await loadMine(); if (S.cfg.me && mine) S.cfg.me = mine.me;
  const b = $maybe("#youbox"); if (b) b.outerHTML = youHTML();
  drawMe();
}
/** The round button at the top right with the first letter of one's name. Its menu is the way to Settings, one's own account and signing out */
export function drawMe(on?: boolean) {
  const b = $maybe("#meBtn"), me = S.cfg.me; if (!b) return;
  if (me) b.textContent = letter(me.name); else b.innerHTML = icon("gear");        // the NAS didn't say who this is: the menu is there all the same
  b.title = me ? `${me.name} · ${runsIt() ? "Settings and your account" : "Your account"}` : "Settings"; b.setAttribute("aria-label", b.title);
  if (on !== undefined) b.classList.toggle("on", on);
}
/** Closes it. Says whether it was open */
export function closeMe() {
  const m = $maybe(".mepop"); if (!m) return false;
  m.remove(); $("#meBtn").setAttribute("aria-expanded", "false"); return true;
}
function meMenu() {
  if (closeMe()) return;
  const me = S.cfg.me, m = document.createElement("div"), at = parseHash();
  const to = (href: string, ic: string, label: string, on: boolean) => `<a href="${href}" class="${on ? "on" : ""}">${icon(ic)}${label}</a>`;
  m.className = "mepop";
  m.innerHTML = `${me ? `<div class="mewho">${face(me.name)}<div><b>${esc(me.name)}</b><div class="small muted">${LEVEL[me.level]}</div></div></div>` : ""}
    ${runsIt() ? to("#/settings", "gear", "Settings", at.route === "settings" && at.rest !== "accounts") : ""}
    ${to(runsIt() ? "#/settings/accounts" : "#/me", "user", "Your account", at.route === "me" || at.rest === "accounts")}
    <button data-act="signOut">${icon("logout")}Sign out</button>`;
  $(".top-actions").appendChild(m); $("#meBtn").setAttribute("aria-expanded", "true");
}
document.addEventListener("click", e => { const t = e.target as Element; if (!t.closest("#meBtn") && (!t.closest(".mepop") || t.closest("a, button"))) closeMe(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && closeMe()) { e.stopPropagation(); $("#meBtn").focus(); } }, true);

/** A box with a form in it. `send` gets the form when it's sent: the box closes once that's done, and says what's wrong when it isn't */
function ask(title: string, inner: string, button: string, send: (f: HTMLFormElement) => Promise<unknown>) {
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<form class="modal" style="max-width:460px" novalidate><h3 style="margin-top:0;overflow-wrap:anywhere">${title}</h3>${inner}<div class="err small" role="alert"></div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button type="button" data-act="closeModal">${button ? "Cancel" : "Close"}</button>${button ? `<button class="primary">${button}</button>` : ""}</div></form>`;
  const f = $<HTMLFormElement>("form", bg);
  f.onsubmit = async e => {
    e.preventDefault(); const b = $maybe<HTMLButtonElement>("button.primary", f); if (!b || b.disabled) return;
    b.disabled = true; $(".err", f).textContent = "";
    try { await send(f); bg.remove(); } catch (err) { $(".err", f).textContent = errText(err); b.disabled = false; }
  };
  document.body.appendChild(bg); $maybe<HTMLInputElement>("input", bg)?.focus();
  return bg;
}
const val = (f: ParentNode, name: string) => $<HTMLInputElement>(`[name=${name}]`, f).value;
const newPw = `<div class="field"><label>New password</label><input name="p1" type="password" autocomplete="new-password" maxlength="128"><div class="small muted" style="margin-top:4px">At least 12 characters. A few unrelated words work well.</div></div>
  <div class="field"><label>Type it again</label><input name="p2" type="password" autocomplete="new-password" maxlength="128"></div>`;
const twice = (f: ParentNode) => { const p = val(f, "p1"); if (!p) throw new Error("Type a new password"); if (p !== val(f, "p2")) throw new Error("The two don't match"); return p; };

const signinsHTML = (list: SignIn[], act: string) => list.length ? list.map(x => row(`${esc(x.agent || "Unknown browser")}${x.current ? ' <span class="chip">this one</span>' : ""}`,
  `${esc(x.ip || "")} · signed in ${fmtDate(x.created)} · last used ${fmtDateTime(x.last_seen)}`, x.current || !act ? "" : `<button type="button" class="sm" data-act="${act}" data-id="${x.id}">Sign out</button>`)).join("")
  : `<p class="small muted">Not signed in anywhere.</p>`;

// ---------------------------------------------------------------- everybody
export function accountsHTML(): string {
  const list = S.accts ?? [];
  return `<div id="acctbox">${youHTML()}
    <div class="row" style="margin:22px 0 10px"><h3 class="wsech grow" style="margin:0">Other people</h3><a class="btn primary sm" href="#/settings/accounts?person=new">Add someone</a></div>
    ${list.length ? `<div class="card aclist">${list.map(u => `<a class="acrow" href="#/settings/accounts?person=${u.id}">${face(shown(u))}<div class="grow"><b>${esc(shown(u))}</b> <span class="chip">${levelName(u)}</span>${stateChip(u)}
      <div class="small muted">${u.level === "admin" || !u.folders.length ? "Everything" : esc(u.folders.join(", "))} · ${u.last_login ? `signed in ${fmtDate(u.last_login)}` : "hasn't signed in yet"}</div>${u.same_folder ? `<div class="small warnt">Shares a private folder with ${esc(u.same_folder.join(", "))}</div>` : ""}</div><span class="muted" aria-hidden="true">›</span></a>`).join("")}</div>`
      : `<p class="muted small">Nobody else yet. Give family or a friend their own sign-in, and choose what they can see and do.</p>`}</div>`;
}
const stateChip = (u: Account) => u.disabled ? ' <span class="chip lock">Off</span>' : u.ended ? ' <span class="chip lock">Ended</span>' : u.ends_on ? ` <span class="chip lock">Ends ${fmtDate(u.ends_on)}</span>` : "";

// ---------------------------------------------------------------- one person
/** What's on the page of the person that's open, as far as it's been filled in */
interface Draft { id: number | null; name: string; display: string; level: Level | null; rights: Right[]; folders: string[]; all: boolean | null; ends: string; p1: string; p2: string }
let draft: Draft | null = null, was = "", person: Account | null = null, signins: SignIn[] = [], sens = "";
const kept = (d: Draft) => JSON.stringify([d.level, [...d.rights].sort(), d.all ? [] : d.folders, d.ends]);

export async function loadPerson(p: string) {
  const list = await api<Account[]>("/api/accounts"); S.accts = list;
  signins = []; sens = ""; person = p === "new" ? null : list.find(u => u.id === Number(p)) ?? null;
  if (p !== "new" && !person) { draft = null; return; }
  const u = person;
  draft = { id: u?.id ?? null, name: u?.name ?? "", display: u?.display ?? "", level: u?.level ?? null, rights: u ? [...u.rights] : [], folders: [...(u?.folders ?? [])], all: u ? !u.folders.length : null, ends: u?.ends_on ?? "", p1: "", p2: "" };
  was = kept(draft);
  if (u && (u.level !== "admin" || isOwner())) [signins, sens] = await Promise.all([api<SignIn[]>(`/api/accounts/${u.id}/sessions`), api<{ locked: Record<string, unknown> }>(`/api/accounts/${u.id}/prefs`).then(r => String(r.locked["photos.sensitive"] ?? "")).catch(() => "")]);
}

export function personHTML(): string {
  const d = draft, u = person, back = `<a href="#/settings/accounts" class="small">‹ Accounts</a>`;
  if (!d) return `<div id="person">${back}<div class="empty">That account isn't there any more.</div></div>`;
  const who = u ? shown(u) : d.display.trim() || "they", shut = u?.level === "admin" && !isOwner();
  const head = u ? `<div class="row" style="margin:10px 0 18px">${face(who, true)}<div class="grow"><h2 style="margin:0">${esc(who)}${stateChip(u)}</h2><div class="small muted">Signs in as ${esc(u.name)} · ${u.last_login ? `last on ${fmtDateTime(u.last_login)}` : "hasn't signed in yet"}</div></div>${shut ? "" : `<button class="sm" data-act="acName">Edit</button>`}</div>`
    : `<h2 style="margin:10px 0 0">Add someone</h2><p class="muted small">They sign in on the same page as you, with their own name and password.</p>`;
  if (shut) return `<div id="person">${back}${head}<div class="note">${esc(who)} is an Admin. Only the owner can change an Admin's account.</div></div>`;
  const admin = d.level === "admin", levels = LEVELS.filter(([l]) => l !== "admin" || isOwner());
  return `<div id="person">${back}${head}
    ${u ? "" : `<div class="field"><label for="acDisplay">Their name</label><input id="acDisplay" data-ac="display" maxlength="60" autocomplete="off" value="${esc(d.display)}"></div>
      <div class="field"><label for="acLogin">Name they sign in with</label><input id="acLogin" data-ac="name" maxlength="40" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" value="${esc(d.name)}"></div>
      <div class="grid2"><div class="field"><label for="acP1">Password</label><input id="acP1" data-ac="p1" type="password" autocomplete="new-password" maxlength="128" value="${esc(d.p1)}"></div>
        <div class="field"><label for="acP2">Type it again</label><input id="acP2" data-ac="p2" type="password" autocomplete="new-password" maxlength="128" value="${esc(d.p2)}"></div></div>
      <p class="small muted" style="margin-top:-4px">At least 12 characters. Give it to them in person; they can change it once they're in.</p>`}
    ${admin ? "" : foldersHTML(d, u)}
    <h3 class="wsech">What ${u ? esc(who) : "they"} can do</h3>
    <div class="roles">${levels.map(([l, t]) => `<button type="button" class="role" data-act="acLevel" data-l="${l}" aria-pressed="${d.level === l}"><b>${LEVEL[l]}</b><span class="small muted">${t}</span></button>`).join("")}</div>
    ${admin ? `<div class="note"><b>Only for someone you fully trust.</b> An Admin sees everything, other people's private folders included. They can't change your account, open locked folders, or download or restore a backup.${u?.twofa ? "" : " Ask them to turn on two-step sign-in."}</div>`
      : d.level ? `<div class="card aclist">${SWITCHES.map(([r, l, t]) => `<label class="acrow"><span class="grow">${l}<span class="small muted" style="display:block">${t}</span></span><input type="checkbox" class="switch" role="switch" data-ac="right" value="${r}" ${d.rights.includes(r) ? "checked" : ""}></label>`).join("")}</div>
        <p class="small muted">${d.level !== null && !same(d.rights, STARTS[d.level]) ? `Changed from what ${LEVEL[d.level]} starts with. ` : ""}In their own private folder they can always add, change and delete.</p>` : ""}
    <h3 class="wsech">Limits</h3><div class="card aclist">
      ${admin || !u ? "" : `<label class="acrow"><span class="grow">Sensitive photos</span><select data-ac="sens"><option value="" ${sens ? "" : "selected"}>They choose</option><option value="blur" ${sens === "blur" ? "selected" : ""}>Always blurred</option><option value="hide" ${sens === "hide" ? "selected" : ""}>Always hidden</option></select></label>`}
      <label class="acrow"><span class="grow">Last day<span class="small muted" style="display:block">For a guest, a tenant or an accountant. Empty for no end.</span></span><input type="date" data-ac="ends" value="${esc(d.ends)}" ${u ? "" : `min="${localDay()}"`}></label></div>
    <div class="err small" id="acErr" role="alert"></div>
    <div class="row wrap" style="margin:14px 0 26px"><button class="primary" id="acSave" data-act="acSave" ${u && kept(d) === was ? "disabled" : ""}>${u ? "Save" : "Make account"}</button>${u ? `<span class="small muted">When what they can do or see changes, they sign in again.</span>` : `<a class="btn" href="#/settings/accounts">Cancel</a>`}</div>
    ${u ? `<h3 class="wsech">Where they're signed in</h3><div class="card aclist" id="acSignins">${signinsHTML(signins, "")}</div>
      <div class="row wrap" style="margin-top:20px"><button class="sm" data-act="acPw">Set a new password</button><button class="sm" data-act="acOut" ${signins.length ? "" : "disabled"}>Sign out everywhere</button>${u.twofa ? `<button class="sm" data-act="ac2fa">Turn off their two-step sign-in</button>` : ""}
        <a class="btn sm" href="#/settings/menu?account=${u.id}">Menu &amp; options</a><button class="sm" data-act="acOff">${u.disabled ? "Turn on again" : "Turn off for now"}</button><button class="sm danger" data-act="acDelete">Delete account</button></div>` : ""}</div>`;
}

function foldersHTML(d: Draft, u: Account | null): string {
  const pick = (on: boolean, act: string, title: string, text: string) => `<button type="button" class="role" data-act="${act}" aria-pressed="${on}"><b>${title}</b><span class="small muted">${text}</span></button>`;
  return `<h3 class="wsech">Which folders</h3><div class="roles two">${pick(d.all === true, "acAll", "Everything", "All folders, but nobody's private or locked ones.")}${pick(d.all === false, "acSome", "Only some folders", "Nothing outside them shows up, in search either.")}</div>
    ${d.all === false ? `<div class="card aclist">${d.folders.map((f, i) => row(esc(f), "", `<button type="button" class="sm" data-act="acDrop" data-i="${i}">Remove</button>`)).join("")}${row(u ? `${esc(shown(u))}'s private folder` : "Their private folder", "Always theirs to add to, change and delete", `<span class="chip lock">Always</span>`)}
      <div class="acrow"><button type="button" class="sm" data-act="acPick">${icon("plus")} Choose ${d.folders.length ? "another" : "a"} folder</button></div></div>` : ""}`;
}

/** Draws the person's page again, with the keyboard left where it was */
function redraw() {
  const box = $maybe("#person"); if (!box) return;
  const at = document.activeElement as HTMLElement | null, key = at?.dataset.act ? `[data-act="${at.dataset.act}"]${at.dataset.l ? `[data-l="${at.dataset.l}"]` : ""}` : "";
  box.outerHTML = personHTML(); wirePerson(); if (key) $maybe(`#person ${key}`)?.focus();
}

export function wirePerson() {
  const box = $maybe("#person"), d = draft; if (!box || !d) return;
  let own = !!d.name;
  $$<HTMLInputElement>("[data-ac]", box).forEach(el => {
    el.oninput = () => {
      const k = el.dataset.ac;
      if (k === "right") { const r = el.value as Right; d.rights = el.checked ? [...d.rights, r] : d.rights.filter(x => x !== r); redraw(); $maybe(`#person [data-ac=right][value=${r}]`)?.focus(); }
      else if (k === "ends") d.ends = el.value;
      else if (k === "sens") guard(async () => { await api(`/api/accounts/${d.id}/prefs`, { method: "PUT", body: { locked: { "photos.sensitive": el.value || null } } }); sens = el.value; toast("Saved"); });
      else if (k === "name") { d.name = el.value; own = !!el.value; }
      else if (k === "display") { d.display = el.value; if (!own) { d.name = nameFor(el.value); $<HTMLInputElement>("#acLogin").value = d.name; } }
      else if (k === "p1" || k === "p2") d[k] = el.value;
      const save = $maybe<HTMLButtonElement>("#acSave"); if (save && d.id) save.disabled = kept(d) === was;
    };
  });
}

const change = async (body: Record<string, unknown>, said: string) => { const u = need(person); await api(`/api/accounts/${u.id}`, { method: "PUT", body }); toast(said, 3500); await again(); };
const again = async () => { await loadPerson(String(need(person).id)); redraw(); };

// What this page's buttons and links do (see events.ts)
export const actions = {
  meMenu: () => meMenu(),
  meEdit: () => {
    const me = need(mine).me;
    ask("Your details", `<div class="field"><label>Your name</label><input name="name" maxlength="60" autocomplete="name" value="${me.name === "Owner" && !me.login ? "" : esc(me.name)}"></div>${me.owner
      ? `<div class="field"><label>Name you sign in with</label><input name="login" maxlength="40" autocomplete="username" autocapitalize="off" autocorrect="off" spellcheck="false" value="${esc(me.login)}"><div class="small muted" style="margin-top:4px">Just your password, or “owner”, works too.</div></div>
        <div class="field"><label>Email (optional)</label><input name="email" type="email" maxlength="254" autocomplete="email" value="${esc(me.email)}"></div>`
      : `<p class="small muted">You sign in as <b>${esc(me.login)}</b>. Whoever runs OneNAS can change that.</p>`}`, "Save", async f => {
      await api("/api/me", { method: "PUT", body: me.owner ? { name: val(f, "name"), login: val(f, "login"), email: val(f, "email") } : { name: val(f, "name") } }); toast("Saved"); await mineAgain(); });
  },
  mePw: () => { ask("Change your password", `<div class="field"><label>Current password</label><input name="p0" type="password" autocomplete="current-password"></div>${newPw}<p class="small muted">${need(mine).me.owner ? "Every other browser is signed out, other people's too." : "Your other browsers are signed out."}</p>`, "Change password", async f => {
    const pw = twice(f), owner = need(mine).me.owner;
    await api(owner ? "/api/settings/password" : "/api/me/password", { method: "POST", body: { current_password: val(f, "p0"), password: pw, confirm: pw } });
    toast(owner ? "Password changed. Every other browser is signed out." : "Password changed. Your other browsers are signed out.", 4000); await mineAgain(); }); },
  me2fa: () => guard(async () => {
    const pw = await askPassword("Turn on two-step sign-in"); if (!pw) return;
    const here = sameAddress("over"), r = await api<{ qr: string; secret: string }>("/api/me/2fa/start", { method: "POST", body: { password: pw } });
    if (!here()) return;
    ask("Scan this with your authenticator app", `<div class="qr">${r.qr || ""}</div><p class="small muted">Can't scan? Add an account by hand with this key: <code class="selectable">${esc(r.secret.replace(/(.{4})/g, "$1 ").trim())}</code></p>
      <div class="field"><label>Then type the 6-digit code it shows</label><input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="12" style="letter-spacing:.2em;font-size:18px"></div>`, "Turn on", async f => {
      const got = await api<{ recovery_codes: string[] }>("/api/me/2fa/confirm", { method: "POST", body: { code: val(f, "code") } }); showCodes(got.recovery_codes); toast("Two-step sign-in is on"); await mineAgain(); });
  }),
  me2faCodes: () => guard(async () => { const pw = await askPassword("Make new recovery codes? The old ones stop working."); if (!pw) return;
    showCodes((await api<{ recovery_codes: string[] }>("/api/me/2fa/recovery", { method: "POST", body: { password: pw } })).recovery_codes); await mineAgain(); }),
  me2faOff: () => guard(async () => { const pw = await askPassword("Turn off two-step sign-in? Signing in will need only your password."); if (!pw) return;
    await api("/api/me/2fa/disable", { method: "POST", body: { password: pw } }); toast("Two-step sign-in is off"); await mineAgain(); }),
  meKeys: () => { ask("Passkeys", passkeysHTML(), "", async () => {}); },
  meSignins: () => { const l = need(mine).signins; ask("Where you're signed in", signinsHTML(l, "meEnd") + (l.length > 1 ? `<button type="button" class="sm" data-act="meEnd" data-id="others" style="margin-top:12px">Sign out everywhere else</button>` : ""), "", async () => {}); },
  meEnd: el => guard(async () => { const r = await api<{ ended: number }>(`/api/me/sessions/${el.dataset.id}/end`, { method: "POST" }); toast(`Signed out ${r.ended}`); el.closest(".modal-bg")?.remove(); await mineAgain(); }),
  acLevel: el => { const d = need(draft); d.level = el.dataset.l as Level; d.rights = [...STARTS[d.level]]; if (d.level === "admin") { d.all = true; d.folders = []; } redraw(); },
  acAll: () => { need(draft).all = true; redraw(); },
  acSome: () => { need(draft).all = false; redraw(); },
  acDrop: el => { need(draft).folders.splice(Number(el.dataset.i), 1); redraw(); },
  acPick: () => guard(async () => { const d = need(draft), f = await pickFolder("Which folder may they open?"); if (f === null || d !== draft) return;
    if (!f) { toast("Pick a folder. For all of them, choose Everything."); return; }
    if (!d.folders.includes(f)) d.folders.push(f); redraw(); }),
  acSave: el => guard(async () => {
    const d = need(draft), say = (m: string) => { $("#acErr").textContent = m; };
    say("");
    if (!d.id && !d.display.trim()) return say("Fill in their name");
    if (!d.id && d.p1 !== d.p2) return say("The two passwords don't match");
    if (d.all === null) return say("Choose which folders they can see");
    if (!d.all && !d.folders.length) return say("Choose at least one folder, or Everything");
    if (!d.level) return say("Choose what they can do");
    // Asked also where only deleting is: it can be taken back, but not what they've seen by then
    if (d.id && d.level === "admin" && person?.level !== "admin" && !askAnyway(`Make ${shown(need(person))} an Admin? They'll see everything, private folders included, and run OneNAS with you.`)) return;
    const body = { level: d.level, rights: d.rights, folders: d.all ? [] : d.folders, everything: d.all, ends_on: d.ends || null };
    el.disabled = true;
    const here = sameAddress();
    try {
      if (d.id) { await api(`/api/accounts/${d.id}`, { method: "PUT", body }); toast("Saved"); await again(); return; }
      const made = await api<Account>("/api/accounts", { method: "POST", body: { ...body, name: d.name.trim(), display: d.display.trim() === d.name.trim() ? "" : d.display, password: d.p1 } });
      toast(`Account made. ${shown(made)} signs in as ${made.name}.`, 5000); draft = null; if (here()) go("settings", {}, "accounts");
    } catch (e) { say(errText(e)); el.disabled = false; }
  }),
  acName: () => { const u = need(person); ask(`${esc(shown(u))}'s names`, `<div class="field"><label>Name shown</label><input name="display" maxlength="60" autocomplete="off" value="${esc(shown(u))}"></div>
    <div class="field"><label>Name they sign in with</label><input name="name" maxlength="40" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" value="${esc(u.name)}"><div class="small muted" style="margin-top:4px">Their private folder gets this name too.</div></div>`, "Save", async f => {
    const name = val(f, "name").trim(), display = val(f, "display").trim(); await change({ name, display: display === name ? "" : display }, "Saved"); }); },
  acPw: () => { const u = need(person); ask(`A new password for ${esc(shown(u))}`, `${newPw}<p class="small muted">They're signed out everywhere, and sign in with the new one.</p>`, "Set password", async f => { await change({ password: twice(f) }, "Password set"); }); },
  acOut: () => guard(async () => { const u = need(person); if (!confirm(`Sign ${shown(u)} out everywhere? They can sign in again.`)) return; await api(`/api/accounts/${u.id}/signout`, { method: "POST" }); toast("Signed out"); await again(); }),
  // Asked also where only deleting is: nobody but they can turn it on again
  ac2fa: () => guard(async () => { if (!askAnyway("Turn off their two-step sign-in? Do this when they lost their phone and their recovery codes. They then sign in with just the password.")) return; await change({ twofa: false }, "Two-step sign-in is off for them"); }),
  acOff: () => guard(async () => { const u = need(person); if (!u.disabled && !confirm(`Turn off ${shown(u)}'s account? They're signed out, and links they made stop working until you turn it on again. Nothing is deleted.`)) return;
    await change({ disabled: !u.disabled }, u.disabled ? "Turned on" : "Turned off"); }),
  acDelete: () => guard(async () => { const u = need(person); if (!confirm(`Delete ${shown(u)}'s account? They're signed out everywhere, and the links they made stop working. Their files stay on the NAS.`)) return;
    const here = sameAddress(); await api(`/api/accounts/${u.id}`, { method: "DELETE" }); toast("Account deleted"); if (here()) go("settings", {}, "accounts"); }),
} satisfies Actions;
