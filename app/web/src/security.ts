import type { SettingKey } from "./settings-types";
import type { ActivityState, OffsiteState, PasskeyState, ResetSetup, SecurityState, ShareTarget } from "./state";
import type { Account, Actions, B64, CfgCount, ConfigPlan, CreationOptionsJSON, Me, Share } from "./types";
import { b64u, unb64u } from "./b64";
import { $, $maybe, api, errText, esc, fmtDate, fmtDateTime, guard, icon, need, noAnswer, toast } from "./dom";
import { go, meRole, parseHash, renderNav } from "./router";
import { followOffsite } from "./offfiles";
import { SET_SUB, STEP_LABEL, V, WZ, drawPart, settle, saveSettings, viewSettings, wzCollect } from "./settings";
import { wireDrag } from "./menu-settings";
import { signedOut, toSignIn } from "./signed-out";
import { S, onPage, sameAddress, view } from "./state";
import { saveDrivesIfChanged } from "./storage";

export const ACT_KINDS: [kinds: string, label: string][] = [["", "Everything"], ["signin,signin_failed,signout", "Sign-ins"], ["signin_failed", "Failed sign-ins"], ["security", "Security changes"],
  ["download", "Files opened"], ["edit", "Edits"], ["move", "Moves"], ["delete", "Deletions"], ["settings", "Settings"], ["system", "Updates & backups"]];

export const ACT_LABEL: Record<string, string> = { signin: "Signed in", signin_failed: "Failed sign-in", signout: "Signed out", security: "Security", download: "Opened", edit: "Edited", move: "Moved", delete: "Deleted", settings: "Settings", system: "System" };

export const actURL = () => `/api/activity?kind=${encodeURIComponent(S.act.kind)}&q=${encodeURIComponent(S.act.q)}&limit=100&offset=${S.act.offset}`;

export function actHTML() {
  const d = S.act.d || { rows: [], total: 0, failed_7d: 0 };
  return `<div id="actbox">${d.failed_7d ? `<p class="small warn-note">${d.failed_7d} failed sign-in${d.failed_7d === 1 ? "" : "s"} in the last 7 days. <a href="javascript:void 0" data-act="actFails">Show them</a></p>` : ""}
    <div class="toolbar"><select data-act="actKind" aria-label="Show">${ACT_KINDS.map(([k, l]) => `<option value="${k}" ${k === S.act.kind ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input type="search" data-act="actQ" placeholder="Filter by file, address or browser" value="${esc(S.act.q)}" maxlength="200" style="flex:1 1 220px;max-width:360px">
      <span class="muted small right">${d.total.toLocaleString()} event${d.total === 1 ? "" : "s"} · kept for a year</span></div>
    ${d.rows.length ? `<div class="card tablewrap acttab"><table class="small">${d.rows.map(r => `<tr class="${r.kind === "signin_failed" ? "bad" : ""}"><td class="nowrap">${fmtDateTime(r.at)}</td>
      <td><span class="chip ${r.kind === "signin_failed" ? "due over" : ""}">${ACT_LABEL[r.kind] || esc(r.kind)}</span></td><td class="wrap">${esc(r.detail)}</td><td class="muted nowrap">${esc(r.agent || "")}<br>${esc(r.ip || "")}</td></tr>`).join("")}</table></div>
      ${d.total > d.rows.length ? `<div class="row" style="justify-content:center"><button class="sm" data-act="actMore">Show older</button></div>` : ""}`
      : `<div class="empty small">Nothing yet.</div>`}</div>`;
}

/** Goes up each time the log is asked for anew, as Review's lists are (rvAsked in review.ts): two filters set one after the
 *  other ask twice, and the answer that came last was shown, which may be the first one's */
let actAsked = 0;
/** The one of them that's on the page: what "Show older" adds to */
let actShown = 0;

export async function actReload(more = false) {
  if (actShown !== actAsked) more = false;         // while another list is on its way "Show older" still stands under the one before it: that other one is asked for then
  const from = S.act.offset = more ? S.act.d?.rows.length ?? 0 : 0, n = more ? actAsked : ++actAsked, d = await api<NonNullable<ActivityState["d"]>>(actURL());
  if (n !== actAsked) return;
  if (more && S.act.d?.rows.length !== from) return;            // pressed twice: they're there already
  actShown = n;
  S.act.d = more ? { ...d, rows: [...(S.act.d?.rows ?? []), ...d.rows] } : d;
  const b = $("#actbox"); if (b) b.outerHTML = actHTML();
}

/** The newest of them for a page of Settings that's being drawn, with the filter as it stands */
export async function actLoad() {
  const act = S.act = { ...S.act, offset: 0 }, n = ++actAsked, d = await api<NonNullable<ActivityState["d"]>>(actURL());
  if (n === actAsked) { act.d = d; actShown = n; }          // else the filter was changed meanwhile, and that one's answer is on its way or here
}

export async function secReload() { S.sec = await api<SecurityState>("/api/security"); const a = $("#ws-twofa"), b = $("#ws-sessions");
  if (a) a.innerHTML = a.querySelector(".wsech") ? a.innerHTML.replace(/<div id="twofa">[\s\S]*$/, need(WZ["twofa"])()) : need(WZ["twofa"])();
  if (b) { const h = b.querySelector(".wsech")?.outerHTML || "", sub = b.querySelector(".wsecsub")?.outerHTML || ""; b.innerHTML = h + sub + need(WZ["sessions"])(); } }

/** Asks for the password again before something that matters, in a box that hides the letters and that a password
 *  manager can fill in. Gives the password, or null when the person backs out (Cancel, Escape, a click beside the box). */
export function askPassword(why: string): Promise<string | null> {
  return new Promise(res => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<form class="modal" style="max-width:440px"><h3 style="margin-top:0;overflow-wrap:anywhere">${esc(why)}</h3>
      <div class="field"><label>Your OneNAS password, to be sure it's you</label><input name="p" type="password" autocomplete="current-password" required></div>
      <div class="row" style="justify-content:flex-end"><button type="button" data-m="x">Cancel</button><button class="primary">Continue</button></div></form>`;
    const done = (pw: string | null) => { document.removeEventListener("keydown", key, true); bg.remove(); res(pw); };
    // Escape is caught here, ahead of the page's own (events.ts), which would take the box away and leave the question unanswered
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); done(null); } };
    document.addEventListener("keydown", key, true);
    $<HTMLFormElement>("form", bg).onsubmit = e => { e.preventDefault(); done($<HTMLInputElement>("input", bg).value); };
    bg.onclick = e => { if (e.target === bg || (e.target as HTMLElement).dataset.m) done(null); };
    document.body.appendChild(bg); $<HTMLInputElement>("input", bg).focus();
  });
}

export function showCodes(codes: string[]) {
  const bg = document.createElement("div"); bg.className = "modal-bg"; bg.dataset.once = "";      // Back doesn't take it away (main.ts)
  bg.innerHTML = `<div class="modal" style="max-width:460px"><h3 style="margin-top:0">Save your recovery codes</h3>
    <p class="small muted">If you lose your phone, each of these lets you sign in once. Keep them somewhere safe, like your password manager. They won't be shown again.</p>
    <pre class="codes">${codes.map(esc).join("\n")}</pre>
    <div class="row" style="justify-content:flex-end"><button data-act="copyText" data-v="${esc(codes.join("\n"))}">Copy</button><button class="primary" data-act="closeModal">I've saved them</button></div></div>`;
  document.body.appendChild(bg);
}

export async function viewMe() {
  const here = onPage("me"), me = await api<Me>("/api/me");
  S.pk = await api<PasskeyState>("/api/passkeys").catch(() => undefined);
  if (!here()) return;
  const what = me.owner ? "the owner" : me.folders.length ? `${(ROLE_LABEL[me.role] ?? me.role).toLowerCase()}, in ${me.folders.map(f => `<code>${esc(f)}</code>`).join(", ")}` : (ROLE_LABEL[me.role] ?? me.role).toLowerCase();
  // Settings is the owner's. Anyone else finds their own menu and the options for every page here, as Settings has them.
  S.prefTarget = null;
  const mine = (p: string, inner: string) => `<section class="card" style="padding:18px;margin-bottom:16px"><h3 class="wsech">${STEP_LABEL[p]}</h3><p class="muted small wsecsub">${SET_SUB[p]}</p>${inner}</section>`;
  const own = me.owner ? "" : mine("menu", `<div id="ws-menu">${need(WZ["menu"])()}</div>`) + mine("uiopts", need(WZ["uiopts"])());
  view().innerHTML = `<div style="max-width:640px"><h2>${esc(me.name)}</h2><p class="muted">Your account on this OneNAS: ${what}.</p>
    <section class="card" style="padding:18px;margin-bottom:16px"><h3 style="margin-top:0">Password</h3>
      <div class="field"><label>Current password</label><input id="mp0" type="password" autocomplete="current-password"></div>
      <div class="grid2"><div class="field"><label>New password (12+ characters)</label><input id="mp1" type="password" autocomplete="new-password"></div>
        <div class="field"><label>Type it again</label><input id="mp2" type="password" autocomplete="new-password"></div></div>
      <button class="primary sm" data-act="myPw">Change password</button></section>
    <section class="card" style="padding:18px;margin-bottom:16px"><h3 style="margin-top:0">Passkeys</h3>${passkeysHTML()}</section>
    ${own}<button data-act="signOut">Sign out</button></div>`;
  wireDrag();
}

/** A new or used passkey, as JSON the server can check (a registration or a sign-in, whichever the browser made) */
export function credJSON(c: PublicKeyCredential) {
  const r = c.response as AuthenticatorResponse & Partial<AuthenticatorAttestationResponse & AuthenticatorAssertionResponse>;
  const response: Record<string, B64 | string[]> = { clientDataJSON: b64u(r.clientDataJSON) };
  if (r.attestationObject) { response.attestationObject = b64u(r.attestationObject); if (r.getTransports) response.transports = r.getTransports(); }
  if (r.authenticatorData && r.signature) { response.authenticatorData = b64u(r.authenticatorData); response.signature = b64u(r.signature); if (r.userHandle) response.userHandle = b64u(r.userHandle); }
  return { id: c.id, rawId: b64u(c.rawId), type: c.type, clientExtensionResults: c.getClientExtensionResults ? c.getClientExtensionResults() : {}, response,
    ...(c.authenticatorAttachment ? { authenticatorAttachment: c.authenticatorAttachment } : {}) };
}

export function passkeysHTML() {
  const p: Pick<PasskeyState, "passkeys"> & Partial<PasskeyState> = S.pk || { passkeys: [] };
  const list = p.passkeys.length ? `<div class="list">${p.passkeys.map(k => `<div class="it"><div class="grow"><div class="name">${esc(k.name || "Passkey")}</div>
      <div class="path">for ${esc(k.rp_id)} · added ${fmtDate(k.created_at)}${k.last_used ? ` · last used ${fmtDate(k.last_used)}` : ""}</div></div>
      <button class="sm" data-act="pkRemove" data-id="${k.id}">Remove</button></div>`).join("")}</div>` : "";
  return `<div id="pkbox"><p class="small muted">Sign in with Face ID, Touch ID, Windows Hello or a security key instead of typing your password. A passkey also stands in for the two-step code.</p>
    ${list}${p.usable ? `<button class="primary sm" data-act="pkAdd" style="margin-top:10px">Add a passkey on this device</button>`
      : `<div class="card note small">Passkeys need OneNAS on an <b>https</b> address with a name. You're on <code>${esc(location.host)}</code>. ${meRole() === "owner" ? 'The <a href="#/addons">Remote access add-on</a> gives OneNAS one through Tailscale; open that address, then add a passkey there.' : "The owner can give it one with the Remote access add-on. Open that address then, and add a passkey there."} <a href="https://github.com/willy9e/onenas#away-from-home" target="_blank" rel="noopener">More about it</a></div>`}</div>`;
}

export async function pkReload() { S.pk = await api<PasskeyState>("/api/passkeys"); const b = $("#pkbox"); if (b) b.outerHTML = passkeysHTML(); }

export function resetHTML() {
  const r: Partial<ResetSetup> = S.rs || {}, sm: Partial<ResetSetup["smtp"]> = r.smtp || {};
  const saved = V("smtp_password").set;
  return `<div id="rsbox"><p class="small muted">If you forget your password, "Forgot password?" on the sign-in page emails a one-time code to the address below. ${r.twofa ? "Because two-step sign-in is on, a reset also needs your authenticator app or a recovery code." : "Turn on two-step sign-in too: then someone who gets into your email still can't reset it."} Every browser is signed out after a reset, and you're told by email${S.cfg.alerts ? " and on your phone" : ""}.</p>
    <div class="card" style="padding:14px 16px;margin-bottom:12px"><b class="small">Sending email</b>
      <p class="small muted" style="margin:4px 0 10px">Any email account can send the codes. Gmail, iCloud and Outlook need an <i>app password</i>, not your normal one.${V("mail_user") ? " Blank fields use your email-import account." : ""}</p>
      <div class="grid2"><div class="field"><label>Server</label><input data-k="smtp_host" value="${esc(V("smtp_host") || "")}" placeholder="${esc(sm.host || "smtp.gmail.com")}"></div>
        <div class="field"><label>Port</label><input data-k="smtp_port" value="${esc(V("smtp_port") || 587)}" placeholder="587"></div></div>
      <div class="grid2"><div class="field"><label>User name</label><input data-k="smtp_user" value="${esc(V("smtp_user") || "")}" placeholder="${esc(sm.user || "you@gmail.com")}" autocomplete="off"></div>
        <div class="field"><label>App password</label><input type="password" data-k="smtp_password" autocomplete="off" placeholder="${saved ? "Saved. Leave blank to keep it" : r.can_send ? "Using the email-import password" : "Paste it here"}"></div></div>
      <div class="field"><label>Send as (optional)</label><input data-k="smtp_from" value="${esc(V("smtp_from") || "")}" placeholder="${esc(sm.from || "same as the user name")}"></div>
      <button class="sm" data-act="wzSave">Save</button></div>
    ${r.email ? `<p><span class="chip">On</span> Reset codes go to <b>${esc(r.email)}</b>. <a href="javascript:void 0" data-act="rsRemove">Turn off</a></p>` : ""}
    <div class="field"><label>${r.email ? "Use a different address" : "Recovery email address"}</label><div class="row"><input id="rsEmail" type="email" placeholder="you@example.com" value="${esc(r.pending || "")}" autocomplete="email">
      <button class="sm ${r.email ? "" : "primary"}" data-act="rsSend" ${r.can_send ? "" : "disabled title='Set up sending email first'"}>Send a confirmation code</button></div>
      <div class="small muted" style="margin-top:4px">Pick one only you can read, ideally not the same account OneNAS sends from.</div></div>
    <div id="rsConfirm" ${r.pending ? "" : "hidden"} class="field"><label>Code from that email</label><div class="row"><input id="rsCode" inputmode="numeric" maxlength="12" placeholder="1234 5678" autocomplete="one-time-code"><button class="primary sm" data-act="rsConfirm">Confirm</button></div></div></div>`;
}

/** Password reset by email, as it stands now. The address and the code have gone to the NAS; what's typed for sending email stays until it's saved. */
export async function rsReload() { S.rs = await api<ResetSetup>("/api/reset/setup"); settle("#rsEmail, #rsCode"); drawPart("reset", resetHTML); }

export const ROLE_LABEL: Record<string, string> = { viewer: "Can look", editor: "Can look and file" };

export function accountsHTML() {
  const a = S.accts || [];
  return `<div id="acctbox"><p class="small muted">Give family or a friend their own sign-in. Everyone signs in at the same page with their name and password. Settings, security, updates, backups and the activity log stay yours.</p>
    ${a.length ? `<div class="list">${a.map(u => `<div class="it"><div class="tn">${icon("users")}</div><div class="grow"><div class="name">${esc(u.name)}${u.disabled ? ' <span class="chip">off</span>' : ""}</div>
      <div class="path">${ROLE_LABEL[u.role]}${u.folders.length ? ` · only ${u.folders.map(f => `<code>${esc(f)}</code>`).join(", ")}` : " · every folder"}${u.last_login ? ` · last signed in ${fmtDate(u.last_login)}` : " · hasn't signed in yet"}</div>
      ${u.same_folder ? `<div class="small warnt">Has the same private folder as ${esc(u.same_folder.join(", "))}, so each can open what the other keeps there. Give one of them another name: that one gets a new folder, and all that's in this one stays with the other.</div>` : ""}</div>
      <a class="btn sm" href="#/settings/menu?account=${u.id}">Menu &amp; options</a><button class="sm" data-act="acctEdit" data-id="${u.id}">Edit</button></div>`).join("")}</div>` : ""}
    <div id="acctform"></div>
    <button class="primary sm" data-act="acctNew" style="margin-top:10px">Add an account</button></div>`;
}

export function acctForm(acct: Account | null | undefined) {
  const f = $maybe("#acctform"); if (!f) return;
  const isNew = !acct, u: Pick<Account, "name" | "role" | "folders"> & Partial<Account> = acct || { name: "", role: "viewer", folders: [] };
  f.innerHTML = `<div class="card" style="padding:16px;margin-top:12px"><h4 style="margin-top:0">${isNew ? "New account" : `Edit ${esc(u.name)}`}</h4>
    <div class="grid2"><div class="field"><label>Name they sign in with</label><input id="acName" value="${esc(u.name)}" maxlength="40" autocomplete="off"></div>
      <div class="field"><label>What they can do</label><select id="acRole"><option value="viewer" ${u.role === "viewer" ? "selected" : ""}>Look at everything, change nothing</option>
        <option value="editor" ${u.role === "editor" ? "selected" : ""}>Look and file (Review, moves, renames, playlists)</option></select></div></div>
    <div class="field"><label>Folders (leave empty for all)</label><textarea id="acFolders" rows="2" placeholder="Photos/Family&#10;Documents/Shared">${esc(u.folders.join("\n"))}</textarea>
      <div class="small muted">One per line. With folders, they can only search, browse and open files inside them.</div></div>
    <div class="field"><label>${isNew ? "Password" : "New password (leave empty to keep it)"}</label><input id="acPw" type="password" autocomplete="new-password" maxlength="128">
      <div class="small muted">At least 12 characters. Give it to them in person or in a password manager; they can change it after signing in.</div></div>
    ${isNew ? "" : `<label class="row" style="gap:8px"><input type="checkbox" id="acOff" ${u.disabled ? "checked" : ""}> Turned off (can't sign in, and links they made don't open)</label>`}
    <div class="row" style="margin-top:12px">${isNew ? "" : `<button class="sm" data-act="acctDelete" data-id="${u.id}">Delete account</button>`}
      <span class="right row"><button class="sm" data-act="acctCancel">Cancel</button><button class="primary sm" data-act="acctSave" data-id="${isNew ? "" : u.id}">${isNew ? "Make account" : "Save"}</button></span></div></div>`;
  $("#acName").focus();
}

export async function acctReload() { S.accts = await api<Account[]>("/api/accounts"); const b = $("#acctbox"); if (b) b.outerHTML = accountsHTML(); }

export function linksHTML(list: Share[], compact: boolean) {
  const live = list.filter(x => x.live), old = list.filter(x => !x.live);
  const row = (x: Share) => `<div class="it"><div class="tn">${icon(x.is_dir ? "folder" : "link")}</div><div class="grow"><div class="name">${esc(x.path.split("/").pop())}${x.note ? ` <span class="muted small">· ${esc(x.note)}</span>` : ""}</div>
    <div class="path">${x.live ? (x.expires_at ? `until ${fmtDate(x.expires_at)}` : "no end date") : x.revoked_at ? `turned off ${fmtDate(x.revoked_at)}` : `ended ${fmtDate(x.expires_at)}`}
      · opened ${x.views} time${x.views === 1 ? "" : "s"}${x.download ? "" : " · view only"}${x.created_by ? ` · by ${esc(x.created_by)}` : ""}${compact ? "" : ` · <code>${esc(x.path)}</code>`}</div>${x.stopped ? `<div class="err small">${esc(x.stopped)}</div>` : ""}</div>
    ${x.url ? `<button class="sm" data-act="copyText" data-v="${esc(x.url)}">Copy link</button>` : ""}${x.live ? `<button class="sm" data-act="linkEnd" data-id="${x.id}">Turn off</button>` : ""}</div>`;
  return `<div id="linkbox">${compact ? "" : `<p class="small muted">Links that open one file or folder without signing in. Make one from a file's details (Share) or from a folder in Browse. Anyone with the link can see what it points to until it ends.</p>`}
    ${live.length ? `<div class="list">${live.map(row).join("")}</div>` : `<div class="muted small">${compact ? "" : "No links yet."}</div>`}
    ${old.length && !compact ? `<details style="margin-top:10px"><summary class="small muted">${old.length} ended</summary><div class="list">${old.slice(0, 50).map(row).join("")}</div></details>` : ""}</div>`;
}

export function shareDialog(target: ShareTarget) {
  const bg = document.createElement("div"); bg.className = "modal-bg";
  bg.innerHTML = `<div class="modal" style="max-width:460px"><h3 style="margin-top:0">Share ${esc(target.label)}</h3>
    <p class="small muted">Anyone with the link can ${target.path ? "see the files in this folder (and its folders)" : "see this file"} without signing in, until the link ends. ${accounts_owner() ? "You" : "The owner"} can turn it off any time in Settings → People &amp; sharing.</p>
    <div class="grid2"><div class="field"><label>Link works for</label><select id="shDays"><option value="1">1 day</option><option value="7" selected>7 days</option><option value="30">30 days</option><option value="365">1 year</option>${accounts_owner() ? `<option value="">No end date</option>` : ""}</select></div>
      <div class="field"><label>They can</label><select id="shDl"><option value="1">View and download</option><option value="0">View only</option></select></div></div>
    <div class="field"><label>Note for them (optional)</label><input id="shNote" maxlength="200" placeholder="Receipts for the driveway job"></div>
    <div id="shOut"></div>
    <div class="row" style="justify-content:flex-end"><button data-act="closeModal">Close</button><button class="primary" data-act="shMake">Make link</button></div></div>`;
  S.shTarget = target; document.body.appendChild(bg);
}

export const accounts_owner = () => !S.cfg.me || S.cfg.me.owner;

export const canShare = () => !S.cfg.me || S.cfg.me.owner || (S.cfg.me.role === "editor" && !S.cfg.me.folders.length);

/** How the newest backup's copy stands. Drawn again by itself while it's on its way (followOffsite) */
export function sendingHTML() {
  const st = S.off?.status;
  return `<div id="offst">${st ? `<div class="card note small ${st.state === "failed" ? "bad" : ""}" style="margin-bottom:12px">${st.state === "done" ? "✓ " : st.state === "failed" ? "✕ " : "… "}${esc(st.message)} · ${fmtDateTime(st.at)}${st.kept ? ` · ${st.kept} kept there` : ""}</div>` : ""}</div>`;
}

export function offsiteHTML() {
  const o: Partial<OffsiteState> = S.off || {}, k = V("offsite_kind") || "";
  const sec = (key: "offsite_secret" | "offsite_passphrase", lbl: string, ph: string) => `<div class="field"><label>${lbl}</label><input type="password" data-k="${key}" autocomplete="off" placeholder="${V(key).set ? "Saved. Leave blank to keep it" : ph}"></div>`;
  const txt = (key: SettingKey, lbl: string, ph: string, extra = "") => `<div class="field"><label>${lbl}</label><input data-k="${key}" value="${esc(V(key) ?? "")}" placeholder="${ph}" ${extra}></div>`;
  return `<div id="offbox"><p class="small muted">Also send each night's backup somewhere that isn't this NAS, so a fire, theft or a failed array doesn't take the backups with it. Everything is encrypted with your passphrase before it leaves, so the storage company can't read it.</p>
    ${sendingHTML()}
    <div class="field"><label>Send backups to</label><select data-k="offsite_kind" data-act="offKind"><option value="" ${!k ? "selected" : ""}>Nowhere (off)</option>
      <option value="s3" ${k === "s3" ? "selected" : ""}>${esc(o.kinds ? o.kinds.s3 : "S3")}</option><option value="sftp" ${k === "sftp" ? "selected" : ""}>${esc(o.kinds ? o.kinds.sftp : "SFTP")}</option></select></div>
    <div ${k === "s3" ? "" : "hidden"} id="offS3"><div class="grid2">${txt("offsite_endpoint", "Endpoint", "s3.us-west-004.backblazeb2.com")}${txt("offsite_region", "Region (if it asks)", "us-west-004")}</div>
      <div class="grid2">${txt("offsite_bucket", "Bucket", "my-onenas-backups")}${txt("offsite_path", "Folder in the bucket", "onenas")}</div>
      <div class="grid2">${txt("offsite_key_id", "Key ID", "keyID / access key", 'autocomplete="off"')}${sec("offsite_secret", "Secret key", "applicationKey / secret")}</div>
      <p class="small muted">Make a bucket just for this, and a key that can only reach that bucket.</p></div>
    <div ${k === "sftp" ? "" : "hidden"} id="offSftp"><div class="grid2">${txt("offsite_host", "Computer or NAS", "parents-nas.tailnet.ts.net")}${txt("offsite_port", "Port", "22")}</div>
      <div class="grid2">${txt("offsite_user", "User name", "backup")}${k === "sftp" ? sec("offsite_secret", "Password", "its SFTP password") : ""}</div>
      ${txt("offsite_path", "Folder there", "onenas-backups")}<p class="small muted">Another NAS at a friend's or family member's house works well, reached over Tailscale.</p></div>
    <div ${k ? "" : "hidden"} id="offCommon"><div class="grid2">${sec("offsite_passphrase", "Encryption passphrase (10+ characters)", "Keep it in your password manager")}${txt("offsite_keep", "Copies to keep there", "14", 'type="number" min="1" max="365"')}</div>
      <div class="card note small">Without the passphrase, the copies can't be opened, by anyone, you included. Save it in your password manager now.</div></div>
    <div class="row wrap" style="margin-top:12px"><button class="primary sm" data-act="wzSave">Save</button>${o.configured ? `<button class="sm" data-act="offTest">Test it</button><button class="sm" data-act="offSend">Send the newest backup now</button>` : ""}</div></div>`;
}

export const CFG_LABEL: Record<string, string> = { settings: "Settings", rules: "Filing rules", saved_searches: "Saved searches", properties: "Properties", playlists: "Playlists", review_views: "Review views", play_positions: "Places in audiobooks and podcasts" };

/** This browser's own choices (theme, layout…), which a settings file carries too */
export const browserPrefs = () => { const o: Record<string, string> = {}; try { for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k?.startsWith("onenas.")) o[k] = localStorage.getItem(k) ?? ""; } } catch { } return o; };

/** Goes up each time the NAS is asked what a settings file would do: for another file, for "Add" or "Replace". "Load it" loads the
 *  file picked last, the way that's ticked: only what was answered for that is shown, and nothing once it was cancelled */
let cfgAsked = 0;

export async function cfgPreview() {
  const box = $("#cfgPlan"), c = S.cfgFile, n = ++cfgAsked, late = () => n !== cfgAsked || S.cfgFile !== c; if (!box || !c) return;
  const body = { file: c.text, replace: c.replace, passphrase: c.phrase || undefined };
  let p: ConfigPlan;
  try { p = await api<ConfigPlan>("/api/config-backup/preview", { method: "POST", body }); }
  catch (e) { if (late()) return; box.innerHTML = `<div class="err small" style="margin-top:12px">${esc(errText(e))}</div>`; if (c.phrase) { c.phrase = ""; } return; }
  if (late()) return;
  c.plan = p;
  // Replace takes away what's here of a kind (v.here says how many), also when the file has none to put in its place
  const theHere = (n: number) => n === 1 ? "the one here" : `the ${n.toLocaleString()} here`;
  const row = (k: string, v: (CfgCount & Partial<ConfigPlan["settings"]>) | undefined) => v && (v.in_file || v.here || k === "settings") ? `<tr><td>${CFG_LABEL[k]}</td><td class="num">${v.in_file ?? ""}</td><td class="muted">${k === "settings" ? (v.in_file ? ((v.change ?? []).length ? `${v.change?.length} will change` : "same as now") : "none chosen (defaults)") + ((v.skipped ?? []).length ? `, ${v.skipped?.length} not used here` : "")
    : v.needs ? `needs the ${esc(v.needs)} add-on: not loaded`
    : v.here ? (v.in_file ? `${v.add ? `${v.add} ` : ""}replace${v.add === 1 ? "s" : ""} ${theHere(v.here)}` : `${theHere(v.here)} ${v.here === 1 ? "is" : "are"} removed`)
    : v.add !== undefined ? (v.add ? `${v.add} new` : "already here") : c.replace && k !== "play_positions" ? "replace what's here" : "added if missing"}</td></tr>` : "";
  box.innerHTML = `<div style="margin-top:16px;border-top:1px solid var(--line);padding-top:14px">
    <div class="small muted">${esc(c.name)} · made ${p.made ? fmtDateTime(p.made) : "?"}${p.onenas ? ` by OneNAS ${esc(p.onenas)}` : ""}</div>
    <table class="small cfgtab"><tr class="muted"><td></td><td class="num">In file</td><td></td></tr>${Object.keys(CFG_LABEL).map(k => row(k, (p as unknown as Record<string, CfgCount | undefined>)[k])).join("")}
      ${p.browser ? `<tr><td>Look and feel</td><td></td><td class="muted">this browser</td></tr>` : ""}</table>
    ${p.files_found.of ? `<div class="small muted">${p.files_found.found} of ${p.files_found.of} songs in playlists and audiobooks are on this NAS; the rest are skipped.</div>` : ""}
    ${p.has_secrets ? (p.secrets_opened ? `<div class="small" style="margin-top:8px">🔓 Passwords and keys will be loaded too.</div>`
      : `<div class="field" style="margin-top:10px"><label>This file has passwords and keys. Its passphrase, to load them too (optional):</label><div class="row"><input id="cfgOpen" type="password" maxlength="256"><button class="sm" data-act="cfgUnlock">Unlock</button></div></div>`) : ""}
    <div class="row wrap" style="margin-top:10px"><label class="row" style="gap:6px"><input type="radio" name="cfgMode" value="merge" ${c.replace ? "" : "checked"}> Add the file's rules, searches, properties and playlists to the ones here</label>
      <label class="row" style="gap:6px"><input type="radio" name="cfgMode" value="replace" ${c.replace ? "checked" : ""}> Replace rules, searches, properties and playlists with the file's</label></div>
    ${p.settings.in_file ? `<div class="small muted" style="margin-top:6px">Settings come from the file either way.</div>` : ""}
    <div class="row" style="justify-content:flex-end;margin-top:10px"><button class="sm" data-act="cfgCancel">Cancel</button><button class="primary sm" data-act="cfgLoad">Load it</button></div></div>`;
}

/** Checks the code from the authenticator app and turns two-step sign-in on */
export async function tfConfirm() {
  try {
    const r = await api<{ recovery_codes: string[] }>("/api/security/2fa/confirm", { method: "POST", body: { code: $<HTMLInputElement>("#tfcode").value } });
    $maybe(".modal-bg")?.remove(); showCodes(r.recovery_codes); toast("Two-step sign-in is on"); secReload(); actReload();
  } catch (e) { $("#tferr").textContent = errText(e); }
}

/** Empties boxes the NAS has taken what was in, if they're still there: another page may be open by the time it answers */
const emptied = (...boxes: string[]) => { for (const b of boxes) { const i = $maybe<HTMLInputElement>(b); if (i) i.value = ""; } };

// What this page's buttons and links do (see events.ts)
export const actions = {
  wzGo: el => go(parseHash().route, {}, el.dataset.to),
  wzSaveQuiet: () => saveSettings(wzCollect()),
  wzSave: el => guard(async () => {
    const here = sameAddress(), vals = wzCollect();
    const p0 = $maybe<HTMLInputElement>("#pw0")?.value || "", p1 = $maybe<HTMLInputElement>("#pw1")?.value || "", p2 = $maybe<HTMLInputElement>("#pw2")?.value || "";
    if (p1 && p1 !== p2) throw new Error("The new passwords don't match");
    if (p1 && !p0) throw new Error("Enter your current password to change it");
    await saveSettings(vals);
    await saveDrivesIfChanged();
    if (p1) { await api("/api/settings/password", { method: "POST", body: { current_password: p0, password: p1, confirm: p2 } }); emptied("#pw0", "#pw1", "#pw2"); toast("Password changed. Other browsers are signed out.", 4000); }
    S.cfg = await api("/api/config"); renderNav(parseHash().route);
    toast("Saved");
    // The setup goes on to its next step, but not from a page that was opened while this was being saved
    if (!el.dataset.next) viewSettings({}, S.step); else if (here()) go(parseHash().route, {}, el.dataset.next);
  }),
  wzLater: () => guard(async () => { const here = sameAddress(); await api("/api/setup/complete", { method: "POST" }); S.cfg = await api("/api/config"); if (here()) go("home"); }),
  wzFinish: () => guard(async () => { const here = sameAddress(); await api("/api/setup/complete", { method: "POST" }); S.cfg = await api("/api/config"); toast("Scanning started"); if (here()) go("status"); }),
  signOut: () => guard(async () => {
    await api("/api/logout", { method: "POST" });
    // The page this was pressed on isn't for whoever signs in next. Anything this page still asks the NAS is turned away
    // from now on, and would take its address along to the sign-in page (toSignIn).
    history.replaceState(null, "", "/");
    await signedOut(); location.href = "/login";
  }),
  pwChange: () => guard(async () => {
    const p0 = $<HTMLInputElement>("#pw0").value, p1 = $<HTMLInputElement>("#pw1").value, p2 = $<HTMLInputElement>("#pw2").value;
    if (!p0) throw new Error("Enter your current password");
    if (!p1) throw new Error("Enter a new password");
    if (p1 !== p2) throw new Error("The new passwords don't match");
    await api("/api/settings/password", { method: "POST", body: { current_password: p0, password: p1, confirm: p2 } });
    emptied("#pw0", "#pw1", "#pw2"); toast("Password changed. Other browsers are signed out.", 4000);
  }),
  rsSend: () => guard(async () => {
    const email = $<HTMLInputElement>("#rsEmail").value.trim(); if (!email) { $("#rsEmail").focus(); return; }
    const pw = await askPassword("Set the recovery email"); if (!pw) return;
    const r = await api<{ sent_to: string }>("/api/reset/email", { method: "POST", body: { email, password: pw } });
    await rsReload(); const c = $maybe("#rsConfirm"); if (c) { c.hidden = false; $("#rsCode", c).focus(); }
    toast(`Code sent to ${r.sent_to}. Check spam if it isn't there in a minute.`, 4500);
  }),
  rsConfirm: () => guard(async () => { const r = await api<{ email: string }>("/api/reset/email/confirm", { method: "POST", body: { code: $<HTMLInputElement>("#rsCode").value } });
    toast(`Password reset by email is on, to ${r.email}`, 4000); rsReload(); }),
  rsRemove: () => guard(async () => { const pw = await askPassword("Turn off password reset by email"); if (!pw) return;
    await api("/api/reset/email/remove", { method: "POST", body: { password: pw } }); toast("Password reset by email is off"); rsReload(); }),
  myPw: () => guard(async () => {
    if ($<HTMLInputElement>("#mp1").value !== $<HTMLInputElement>("#mp2").value) throw new Error("The new passwords don't match");
    await api("/api/me/password", { method: "POST", body: { current_password: $<HTMLInputElement>("#mp0").value, password: $<HTMLInputElement>("#mp1").value } });
    emptied("#mp0", "#mp1", "#mp2"); toast("Password changed. Your other browsers are signed out.", 4000);
  }),
  folderMenu: (el, e) => {
    e.stopPropagation(); document.querySelector(".popmenu")?.remove();
    const p = el.dataset.path, lk = !!el.dataset.locked, m = document.createElement("div"); m.className = "popmenu card";
    m.innerHTML = [lk ? "" : `<button data-act="fsRenameFolder" data-path="${esc(p)}">Rename</button>`, lk ? "" : `<button data-act="fsMoveFolder" data-path="${esc(p)}">Move to…</button>`,
      lk || !canShare() ? "" : `<button data-act="shareFolder" data-path="${esc(p)}">Share</button>`, lk ? "" : `<button data-act="askHere" data-path="${esc(p)}">Ask about it</button>`,
      meRole() === "owner" ? (lk ? `<button data-act="unlockFolder" data-path="${esc(p)}">Stop locking</button>` : `<button data-act="lockFolder" data-path="${esc(p)}">Lock folder…</button>`) : "",
      lk ? "" : `<button data-act="fsTrashFolder" data-path="${esc(p)}">Delete</button>`].join("");
    const b = el.getBoundingClientRect(); m.style.cssText = `position:fixed;top:${b.bottom + 4}px;left:${Math.min(b.left, innerWidth - 200)}px;z-index:60`;
    document.body.appendChild(m); setTimeout(() => addEventListener("click", () => m.remove(), { once: true }), 0);
  },
  shareItem: el => shareDialog({ item_id: Number(el.dataset.id), label: el.dataset.name ?? "this file" }),
  shareFolder: el => { const path = el.dataset.path ?? ""; shareDialog({ path, label: path.split("/").pop() || path }); },
  shMake: el => guard(async () => {
    const t = need(S.shTarget, "The share"), box = el.closest(".modal-bg"), d = $<HTMLInputElement>("#shDays").value;
    el.disabled = true;                  // pressed twice it made two links, of which only one was shown
    const r = await api<Share>("/api/shares", { method: "POST", body: { ...(t.item_id ? { item_id: t.item_id } : { path: t.path }), days: d ? Number(d) : null, download: $<HTMLInputElement>("#shDl").value === "1", note: $<HTMLInputElement>("#shNote").value } }).finally(() => { el.disabled = false; });
    const out = box?.isConnected ? $maybe("#shOut", box) : null;          // the box it was asked for in: another file's may be open by now, and this isn't the link to that
    if (!out) { toast(`The link was made. ${accounts_owner() ? "You find it" : "The owner finds it"} in Settings → People & sharing.`, 5000); return; }   // the box was closed meanwhile
    out.innerHTML = `<div class="field"><label>Link</label><div class="row"><input readonly value="${esc(r.url)}" id="shUrl" onfocus="this.select()"><button class="primary" data-act="copyText" data-v="${esc(r.url)}">Copy</button></div>
      <div class="small muted" style="margin-top:4px">${r.expires_at ? `Works until ${fmtDateTime(r.expires_at)}` : "Works until you turn it off"}. ${location.hostname.match(/^(\d+\.){3}\d+$|^100\.|\.ts\.net$/) ? "This address only works for people on your Tailscale network or home network" + (accounts_owner() ? ": set OneNAS's public address in Settings → Connections if you have one." : ". For others the owner has to give OneNAS a public address.") : ""}</div></div>`;
    el.remove();
    if (r.url && navigator.share && matchMedia("(pointer:coarse)").matches) navigator.share({ url: r.url }).catch(() => {});
  }),
  linkEnd: el => guard(async () => { if (!confirm("Turn off this link? It stops working right away.")) return;
    await api(`/api/shares/${el.dataset.id}/end`, { method: "POST" }); S.links = await api<Share[]>("/api/shares"); const b = $maybe("#linkbox"); if (b) b.outerHTML = linksHTML(S.links, false); toast("Link turned off"); }),
  pkAdd: () => guard(async () => {
    if (!window.PublicKeyCredential) throw new Error("This browser can't make passkeys");
    const pw = await askPassword("Add a passkey"); if (!pw) return;
    const st = await api<{ handle: string; options: CreationOptionsJSON }>("/api/passkeys/register/start", { method: "POST", body: { password: pw } }), o = st.options;
    const publicKey: PublicKeyCredentialCreationOptions = { ...o, challenge: unb64u(o.challenge), user: { ...o.user, id: unb64u(o.user.id) },
      excludeCredentials: (o.excludeCredentials || []).map(c => ({ ...c, id: unb64u(c.id) })) };
    const cred = await navigator.credentials.create({ publicKey }) as PublicKeyCredential | null;
    if (!cred) return;
    await api("/api/passkeys/register/finish", { method: "POST", body: { handle: st.handle, credential: credJSON(cred) } });
    toast("Passkey added. Next time, choose “Sign in with a passkey”."); pkReload();
  }),
  pkRemove: el => guard(async () => { if (!confirm("Remove this passkey? You can still sign in with your password.")) return; await api(`/api/passkeys/${el.dataset.id}`, { method: "DELETE" }); pkReload(); }),
  acctNew: () => acctForm(null),
  acctEdit: el => acctForm(S.accts.find(u => u.id === Number(el.dataset.id))),
  acctCancel: () => { $("#acctform").innerHTML = ""; },
  acctSave: el => guard(async () => {
    const body: { name: string; role: string; folders: string; password?: string; disabled?: boolean } = { name: $<HTMLInputElement>("#acName").value.trim(), role: $<HTMLInputElement>("#acRole").value, folders: $<HTMLInputElement>("#acFolders").value };
    if ($<HTMLInputElement>("#acPw").value) body.password = $<HTMLInputElement>("#acPw").value;
    if ($maybe("#acOff")) body.disabled = $<HTMLInputElement>("#acOff").checked;
    if (el.dataset.id) await api(`/api/accounts/${el.dataset.id}`, { method: "PUT", body });
    else await api("/api/accounts", { method: "POST", body });
    toast(el.dataset.id ? "Saved. They'll sign in again if their rights changed." : `Account made. ${body.name} signs in with their name and password.`, 4000); acctReload();
  }),
  acctDelete: el => guard(async () => { if (!confirm("Delete this account? They're signed out everywhere, and the links they made stop working.")) return;
    await api(`/api/accounts/${el.dataset.id}`, { method: "DELETE" }); acctReload(); }),
  offTest: el => guard(async () => {
    // "Testing…" stays on the button, which is off meanwhile: the test is three steps of up to two minutes each when the storage is slow. The
    // word went after a second and a half, with nothing to show that it was still going, and the button could be pressed again.
    const label = el.textContent; el.disabled = true; el.textContent = "Testing…";
    try { await api("/api/offsite/test", { method: "POST" }); }
    finally { el.disabled = false; el.textContent = label; }
    toast("It works: OneNAS wrote, read back and deleted a test file there, encrypted.");
  }),
  offSend: () => guard(async () => { await api("/api/offsite/send", { method: "POST" }).finally(() => followOffsite(true)); toast("Sending. This page shows how it went when it's done.", 3500); }),
  cfgExport: () => guard(async () => {
    const body: { browser: Record<string, string>; passphrase?: string; password?: string } = { browser: browserPrefs() };
    if ($<HTMLInputElement>("#cfgSecrets").checked) {
      const p1 = $<HTMLInputElement>("#cfgP1").value, p2 = $<HTMLInputElement>("#cfgP2").value;
      // Characters as the NAS counts them: an emoji is one, and .length says two
      if ([...p1].length < 8) { toast("Use a passphrase of at least 8 characters"); $("#cfgP1").focus(); return; }
      if (p1 !== p2) { toast("The passphrases don't match"); $("#cfgP2").focus(); return; }
      const pw = await askPassword("Include passwords and keys in the file"); if (!pw) return;
      Object.assign(body, { passphrase: p1, password: pw });
    }
    const r = await fetch("/api/config-backup/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(noAnswer);
    if (r.status === 401) { await toSignIn(r); return; }
    if (!r.ok) { let m = "Couldn't make the file"; try { m = ((await r.json()) as { detail?: string }).detail || m; } catch { } throw new Error(m); }
    const blob = await r.blob(), a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = (r.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "onenas-settings.json";
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    emptied("#cfgP1", "#cfgP2"); toast(body.passphrase ? "Downloaded. Keep the passphrase with it, somewhere else." : "Downloaded");
  }),
  cfgPick: () => $("#cfgFile").click(),
  cfgUnlock: () => { if (!S.cfgFile) return; S.cfgFile.phrase = $<HTMLInputElement>("#cfgOpen").value; cfgPreview(); },
  cfgCancel: () => { S.cfgFile = null; $("#cfgPlan").innerHTML = ""; },
  cfgLoad: () => guard(async () => {
    const c = S.cfgFile; if (!c) return;
    // Units and tenants aren't in the file: those of a property that it has too stay
    if (c.replace && !confirm("Replace your filing rules, saved searches, properties, playlists and Review views with the ones in this file?"
      + (c.plan?.properties.here ? " A property that isn't in the file is removed, with its units and tenants." : ""))) return;
    const pw = await askPassword("Load this settings file"); if (!pw) return;
    const r = await api<{ done: Record<string, number>; not_loaded?: Record<string, string>; browser: Record<string, string> | null }>("/api/config-backup/restore", { method: "POST", body: { file: c.text, replace: c.replace, passphrase: c.phrase || undefined, password: pw } });
    if (r.browser) for (const [k, v] of Object.entries(r.browser)) { try { if (k.startsWith("onenas.")) localStorage.setItem(k, v); } catch { } }
    // What the file has for an add-on that isn't added here stayed out. Said in a box to close: the page loads itself anew, and a toast would go with it
    const left = Object.entries(r.not_loaded ?? {}).map(([k, addon]) => `The file's ${(CFG_LABEL[k] ?? k).toLowerCase()} weren't loaded: they need the ${addon} add-on. Add it in Manage add-ons, then load the file again.`);
    S.cfgFile = null;
    if (left.length) { alert(`Settings loaded.\n\n${left.join("\n")}`); location.reload(); return; }
    toast("Settings loaded"); setTimeout(() => location.reload(), 700);
  }),
  tfStart: () => guard(async () => {
    const pw = await askPassword("Turn on two-step sign-in"); if (!pw) return;
    const here = sameAddress("over"), r = await api<{ qr: string; secret: string }>("/api/security/2fa/start", { method: "POST", body: { password: pw } });
    if (!here()) return;
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:460px"><h3 style="margin-top:0">Scan this with your authenticator app</h3>
      <div class="qr">${r.qr || ""}</div>
      <p class="small muted">Can't scan? Add an account by hand with this key: <code class="selectable">${esc(r.secret.replace(/(.{4})/g, "$1 ").trim())}</code></p>
      <div class="field"><label>Then type the 6-digit code it shows</label><input id="tfcode" inputmode="numeric" autocomplete="one-time-code" maxlength="12" style="letter-spacing:.2em;font-size:18px"></div>
      <div class="err small" id="tferr"></div>
      <div class="row" style="justify-content:flex-end"><button data-act="closeModal">Cancel</button><button class="primary" data-act="tfConfirm">Turn on</button></div></div>`;
    document.body.appendChild(bg); $("#tfcode").focus();
    $("#tfcode").onkeydown = e => { if (e.key === "Enter") tfConfirm(); };
  }),
  tfConfirm: () => tfConfirm(),
  tfRecovery: () => guard(async () => {
    const pw = await askPassword("Make new recovery codes? The old ones stop working."); if (!pw) return;
    const r = await api<{ recovery_codes: string[] }>("/api/security/2fa/recovery", { method: "POST", body: { password: pw } }); showCodes(r.recovery_codes); secReload(); actReload();
  }),
  tfOff: () => guard(async () => {
    const pw = await askPassword("Turn off two-step sign-in? Signing in will need only your password."); if (!pw) return;
    await api("/api/security/2fa/disable", { method: "POST", body: { password: pw } }); toast("Two-step sign-in is off"); secReload(); actReload();
  }),
  sesEnd: el => guard(async () => { await api(`/api/security/sessions/${el.dataset.id}/end`, { method: "POST" }); toast("Signed out"); secReload(); actReload(); }),
  sesOthers: () => guard(async () => { if (!confirm(`Sign out every other browser and phone?${S.sec?.sessions.some(x => x.who) ? " That signs out the other accounts too." : ""} They'll need the password again, and the browsers forget their offline files.`)) return;
    const r = await api<{ ended: number }>("/api/security/sessions/others/end", { method: "POST" }); toast(`Signed out ${r.ended}`); secReload(); actReload(); }),
  actMore: () => guard(() => actReload(true)),
  actFails: () => guard(async () => { S.act.kind = "signin_failed"; await actReload(); }),
} satisfies Actions;
