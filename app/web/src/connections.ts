import type { ConnectionsState } from "./state";
import type { Actions, TestResult } from "./types";
import { ago } from "./analytics";
import { $, $maybe, api, errText, esc, guard, need, toast } from "./dom";
import { A } from "./events";
import { V } from "./settings";
import { S, sameAddress } from "./state";

export const NOTIFY_HELP: Record<string, string> = {
  off: "",
  ntfy: 'Free, no account needed. Install the <a href="https://ntfy.sh" target="_blank" rel="noopener">ntfy</a> app on your phone, subscribe to a hard-to-guess topic name, and put <code>https://ntfy.sh/that-topic</code> below (or your own ntfy server).',
  pushover: 'Create an application at <a href="https://pushover.net" target="_blank" rel="noopener">pushover.net</a>. Its API token goes in Token; your user key goes in User / chat.',
  telegram: 'Message <b>@BotFather</b> in Telegram to create a bot and get its token. Send your bot a message, then put your chat id in User / chat (message <b>@userinfobot</b> to see it).',
  webhook: 'OneNAS POSTs JSON <code>{title, message, event, url}</code> to this address. A Home Assistant webhook automation works well here.',
};

export const EVENTS = [["due", "Things coming due"], ["review", "Files waiting in Review or the inbox"], ["backup", "Trouble with backups: one is overdue, didn't go off-site, or can't be restored"], ["disk", "Trouble with the disks: almost full, a drive that's failing, damaged files, or many files changed at once"], ["update", "A OneNAS update is out"], ["signin", "Someone signs in from a new browser, or keeps typing a wrong password"]];

export function alertsHTML() {
  const p = V("notify_provider") || "off", tok = V("notify_token").set, ev = V("notify_events") || [];
  return `<p class="muted small">Get alerts on your phone, plus one short summary a day. Nothing is sent when there's nothing to say.</p>
    <div class="field"><label>Send notifications with</label><select data-k="notify_provider" onchange="document.querySelectorAll('[data-for]').forEach(e=>e.classList.toggle('hidden',!e.dataset.for.split(' ').includes(this.value)));document.getElementById('nhelp').innerHTML=NOTIFY_HELP[this.value]">
      ${[["off", "Off"], ["ntfy", "ntfy (free phone app)"], ["pushover", "Pushover"], ["telegram", "Telegram"], ["webhook", "Webhook (Home Assistant, Discord, …)"]].map(([v, l]) => `<option value="${v}" ${p === v ? "selected" : ""}>${l}</option>`).join("")}</select>
      <div class="small muted" id="nhelp" style="margin-top:6px">${NOTIFY_HELP[p]}</div></div>
    <div class="grid2">
      <div class="field ${["ntfy", "webhook"].includes(p) ? "" : "hidden"}" data-for="ntfy webhook"><label>Topic or webhook URL</label><input data-k="notify_url" value="${esc(V("notify_url") || "")}" placeholder="https://ntfy.sh/my-nas-8f3k2"></div>
      <div class="field ${["ntfy", "pushover", "telegram"].includes(p) ? "" : "hidden"}" data-for="ntfy pushover telegram"><label>Token / API key</label><input type="password" data-k="notify_token" autocomplete="off" placeholder="${tok ? "Saved. Leave blank to keep it" : ""}"></div>
      <div class="field ${["pushover", "telegram"].includes(p) ? "" : "hidden"}" data-for="pushover telegram"><label>User key / chat id</label><input data-k="notify_user" value="${esc(V("notify_user") || "")}"></div>
    </div>
    <h4 style="margin:18px 0 6px">Also send the same alerts to</h4>
    <p class="small muted" style="margin-top:0">Any you fill in get every alert too, besides the one above: on two phones, say, or on your phone and by email.</p>
    <div class="grid2">
      <div class="field"><label>ntfy topic URL</label><input data-k="ntfy_url" value="${esc(V("ntfy_url") || "")}" placeholder="https://ntfy.sh/my-nas-8f3k2"></div>
      <div class="field"><label>ntfy access token (if the topic has one)</label><input type="password" data-k="ntfy_token" autocomplete="off" placeholder="${V("ntfy_token")?.set ? "Saved. Leave blank to keep" : ""}"></div>
      <div class="field"><label>Pushover application token</label><input type="password" data-k="pushover_token" autocomplete="off" placeholder="${V("pushover_token")?.set ? "Saved. Leave blank to keep" : ""}"></div>
      <div class="field"><label>Pushover user key</label><input type="password" data-k="pushover_user" autocomplete="off" placeholder="${V("pushover_user")?.set ? "Saved. Leave blank to keep" : ""}"></div>
      <div class="field span2"><label>Email address (sent with the email account in Settings → Accounts → Password reset by email)</label><input type="email" data-k="notify_email" value="${esc(V("notify_email") || "")}" placeholder="you@example.com"></div>
    </div>
    <div class="field"><label>Tell me about</label><div class="checks" data-k="notify_events" data-list="checks">${EVENTS.map(([k, l]) => `<label class="chk"><input type="checkbox" value="${k}" ${ev.includes(k) ? "checked" : ""}> ${l}</label>`).join("")}</div></div>
    <div class="grid2"><div class="field"><label>Daily summary at (hour, 0–23, NAS time)</label><input type="number" min="0" max="23" data-k="notify_digest_hour" data-num="1" value="${V("notify_digest_hour") ?? 8}"></div>
      <div class="field"><label>"Coming due" means within (days)</label><input type="number" min="1" max="90" data-k="notify_due_days" data-num="1" value="${V("notify_due_days") ?? 7}"></div></div>
    <div class="field"><label>Address you open OneNAS at (for tap-to-open links)</label><input data-k="onenas_url" value="${esc(V("onenas_url") || "")}" placeholder="${esc(location.origin)}"></div>
    <div class="row wrap"><button data-act="notifyTest">Send a test</button><span id="ntMsg" class="small">${S.conn && S.conn.notify_error ? `<span class="err">Last error: ${esc(S.conn.notify_error)}</span>` : ""}</span></div>
    <h4 style="margin:22px 0 6px">Weekly email</h4>
    <p class="small muted" style="margin-top:0">Monday morning: new files, what got filed, what's waiting in Review, what's coming up in the next two weeks, backups, drives and free space. It's sent with the email account in Settings → Accounts → Password reset by email → Password reset by email.</p>
    <label class="row" style="gap:8px"><input type="checkbox" data-k="weekly_email" ${V("weekly_email") ? "checked" : ""}> Send me the weekly email</label>
    <div class="field" style="margin-top:8px"><label>Send it to</label><input data-k="weekly_email_to" type="email" value="${esc(V("weekly_email_to") || "")}" placeholder="Leave blank for the recovery address"></div>
    <div class="row wrap"><button class="sm" data-act="weeklyPreview">Preview</button><button class="sm" data-act="weeklySend">Send one now</button></div><pre id="wkPrev" class="small wkprev" hidden></pre>`;
}

export function copyBox(id: string, text: string, rotate?: string) {
  return `<div class="copybox"><input readonly id="${id}" value="${esc(text)}" onclick="this.select()"><button class="sm" data-act="copyText" data-t="${id}">Copy</button>${rotate ? `<button class="sm ghost" data-act="rotate" data-which="${rotate}" title="Make a new private link; the old one stops working">New link</button>` : ""}</div>`;
}

export function connectHTML() {
  const c: Partial<ConnectionsState> = S.conn || {}, key = V("transcribe_key").set, tr = c.transcripts || {};
  return `<h3 style="margin-top:0">Calendar feed</h3>
    <p class="muted small">Everything in Coming up (lease ends, renewals, bills due) as a calendar you subscribe to. iPhone/Mac: Settings → Calendar → Accounts → Add Subscribed Calendar. Google Calendar: Other calendars → From URL. The link is private: anyone who has it can see these dates.</p>
    ${copyBox("calurl", c.calendar_url || "", "calendar")}
    <h3>Home Assistant</h3>
    <p class="muted small">Adds sensors for Review, the inbox, things due, disk space and overdue backups. Paste this into <code>configuration.yaml</code> and restart Home Assistant. For instant events, point Alerts at a Home Assistant webhook.</p>
    ${copyBox("haurl", c.ha_url || "", "ha")}
    <details style="margin-top:8px"><summary class="small">Home Assistant YAML</summary><pre class="yaml" id="hayaml">${esc(c.ha_yaml || "")}</pre><button class="sm" data-act="copyText" data-t="hayaml">Copy YAML</button></details>
    <h3>Speech to text</h3>
    <p class="muted small">Voice memos, recorded calls and (optionally) videos get a transcript you can search and ask about. Use any OpenAI-compatible speech-to-text server, for example <a href="https://github.com/speaches-ai/speaches" target="_blank" rel="noopener">speaches</a> or whisper.cpp's server on a computer with a good CPU or GPU, or OpenAI itself. Music is skipped.</p>
    <div class="grid2"><div class="field"><label>Server address (ending in /v1)</label><input data-k="transcribe_url" value="${esc(V("transcribe_url") || "")}" placeholder="http://192.168.1.20:8000/v1"></div>
      <div class="field"><label>Model</label><input data-k="transcribe_model" value="${esc(V("transcribe_model") || "whisper-1")}"></div>
      <div class="field"><label>API key (if the server needs one)</label><input type="password" data-k="transcribe_key" autocomplete="off" placeholder="${key ? "Saved. Leave blank to keep it" : ""}"></div>
      <div class="field"><label>Transcribe</label><select data-k="transcribe_scope">${[["audio", "Audio recordings"], ["audio+video", "Audio and videos (not in photo folders)"], ["off", "Nothing"]].map(([v, l]) => `<option value="${v}" ${(V("transcribe_scope") || "audio") === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label>Longest recording to transcribe (minutes)</label><input type="number" min="1" max="600" data-k="transcribe_max_min" data-num="1" value="${V("transcribe_max_min") ?? 120}"></div></div>
    <div class="row wrap"><button data-act="sttTest">Test connection</button><span id="sttMsg" class="small"></span></div>
    <div class="small muted" style="margin-top:6px">${tr.done || 0} transcribed${tr.waiting ? ` · ${tr.waiting} waiting` : ""}${tr.failed ? ` · ${tr.failed} failed` : ""}</div>
    <h3>Photo descriptions</h3>
    <p class="muted small">Your vision model writes a sentence about each Immich photo ("water stain on a ceiling near a light fixture"), so you can find photos by what's in them. Descriptions are kept in OneNAS; Immich isn't changed. It works newest first, a few at a time, when the AI is free.</p>
    <div class="field"><label>Describe photos</label><select data-k="photo_captions" data-bool="1"><option value="true" ${V("photo_captions") ? "selected" : ""}>On</option><option value="false" ${V("photo_captions") ? "" : "selected"}>Off</option></select>
      <div class="small muted" style="margin-top:4px">${(c.captions || 0).toLocaleString()} photos described so far.</div></div>`;
}

export function cloudHTML() {
  const c: Partial<ConnectionsState> = S.conn || {};
  const list = (c.cloud || []).map(d => { const st = d.status;
    return `<div class="bk"><div class="bk-i">☁️</div><div class="grow" style="min-width:0"><b>${esc(d.name)}</b> <span class="muted small">${esc(d.label)}${d.folder ? " · /" + esc(d.folder) : ""} → ${esc(d.dest)}</span>
      <div class="small ${st && !st.ok && !st.cut ? "err" : "muted"}">${st?.cut ? `The last copy was cut short when OneNAS was restarted, and begins again by itself. Until that one is through, a file that was on its way can be here only in part` : st ? (st.ok ? `Last copy ${ago(st.at)}: ${st.copied} new or changed file${st.copied === 1 ? "" : "s"}${st.more ? ". That isn't all of it yet: the next copy goes on with the rest" : ""}${st.part?.length ? `. Only a part of ${esc(st.part.join(", "))} is here until then` : ""}` : `Last copy failed: ${esc(st.error || "")}`) : "Not copied yet"}</div></div>
      <div class="row" style="gap:6px"><button class="sm" data-act="cloudTest" data-n="${esc(d.name)}">Test</button><button class="sm ghost" data-act="cloudRemove" data-n="${esc(d.name)}">Remove</button></div></div>`; }).join("");
  return `<p class="muted small">Copy Google Drive, Dropbox or OneDrive onto the NAS so it's searched, filed and backed up with everything else. It's one-way: files are added and updated on the NAS, and nothing is ever deleted (on the NAS or in the cloud). Google Drive is connected read-only.</p>
    ${!c.has_rclone ? '<div class="note small err">rclone isn\'t in this OneNAS image yet. Update OneNAS, then come back.</div>' : ""}
    ${list || '<div class="small muted">No cloud drives yet.</div>'}
    ${(c.cloud || []).length ? `<div class="row wrap" style="margin-top:8px"><button class="sm" data-act="cloudSync" ${c.cloud_running ? "disabled" : ""}>${c.cloud_running ? "Copying…" : "Copy now"}</button>
      <span class="small muted">Copies every</span><input type="number" min="1" max="168" data-k="cloud_interval_hours" data-num="1" value="${V("cloud_interval_hours") ?? 6}" style="width:70px"><span class="small muted">hours</span></div>` : ""}
    <h3>Add a cloud drive</h3>
    <ol class="small steps-ol"><li>On any computer with a web browser, install <a href="https://rclone.org/install/" target="_blank" rel="noopener">rclone</a> (Mac: <code>brew install rclone</code>; Windows: <code>winget install Rclone.Rclone</code>).</li>
      <li>In a terminal run <code>rclone authorize "drive"</code> (or <code>"dropbox"</code>, or <code>"onedrive"</code>) and sign in when the browser opens.</li>
      <li>Copy the token it prints (it starts with <code>{</code>) and paste it below.</li></ol>
    <div class="grid2"><div class="field"><label>Name</label><input id="cdName" placeholder="Google Drive"></div>
      <div class="field"><label>Service</label><select id="cdType"><option value="drive">Google Drive</option><option value="dropbox">Dropbox</option><option value="onedrive">OneDrive</option></select></div>
      <div class="field"><label>Only this folder in the cloud (optional)</label><input id="cdFolder" placeholder="everything"></div>
      <div class="field"><label>Into this NAS folder</label><input id="cdDest" placeholder="Cloud/&lt;name&gt;"></div></div>
    <div class="field"><label>Token from rclone</label><textarea id="cdTok" rows="3" placeholder='{"access_token":"…","token_type":"Bearer",…}' autocomplete="off" spellcheck="false"></textarea></div>
    <div class="row wrap"><button class="primary" data-act="cloudAdd">Add cloud drive</button><span id="cdMsg" class="small"></span></div>`;
}

/** A test that couldn't be asked for, because the NAS refused it or didn't answer, is one that failed. It's said where the
 *  answer would have gone, instead of "Testing…" staying there. */
export const failed = (e: unknown): TestResult => ({ ok: false, message: errText(e) });

/** A test's answer, beside its button. Some take a minute: when another page is open by then, it comes as a message. */
const answer = (t: TestResult, where: string) => {
  const at = $maybe(where);
  // "Sent to one place, not sent to the other" gets no tick: the tick is all that many would read
  if (at) at.innerHTML = t.ok && !t.failed?.length ? `✓ ${esc(t.message)}` : `<span class="err">${esc(t.message)}</span>`;
  else toast(t.ok ? t.message : `The test failed: ${t.message}`, 5000);
};

// What this page's buttons and links do (see events.ts)
export const actions = {
  testMail: () => guard(async () => {
    const g = (k: string) => $<HTMLInputElement>(`[data-k="${k}"]`).value.trim();
    $("#mailMsg").innerHTML = '<span class="muted">Testing…</span>';
    const t = await api<TestResult>("/api/setup/test", { method: "POST", body: { service: "mail", host: g("mail_host"), port: Number(g("mail_port")) || 993, user: g("mail_user"), token: $<HTMLInputElement>('[data-k="mail_password"]').value, folder: g("mail_folder") } }).catch(failed);
    answer(t, "#mailMsg");
  }),
  vision: () => guard(async () => { await api(`/api/items/${need(S.current, "The file").id}/vision`, { method: "POST" }); toast("Queued: the AI will read this file next."); }),
  testSvc: el => guard(async () => {
    const svc = el.dataset.svc, pre = "immich";
    const tok = $<HTMLInputElement>('[data-k="immich_api_key"]').value.trim();
    $("#svcMsg").innerHTML = '<span class="muted">Testing…</span>';
    const t = await api<TestResult>("/api/setup/test", { method: "POST", body: { service: svc, url: $<HTMLInputElement>(`[data-k="${pre}_url"]`).value.trim(), token: tok } }).catch(failed);
    answer(t, "#svcMsg");
  }),
  notifyTest: () => guard(async () => { await A.wzSaveQuiet(); const at = $maybe("#ntMsg"); if (at) at.innerHTML = '<span class="muted">Sending…</span>'; const t = await api<TestResult>("/api/notify/test", { method: "POST" }).catch(failed); answer(t, "#ntMsg"); }),
  sttTest: () => guard(async () => { const g = (k: string) => $<HTMLInputElement>(`[data-k="${k}"]`).value.trim(); $("#sttMsg").innerHTML = '<span class="muted">Testing… (a first run can take a minute while the server loads its model)</span>';
    const t = await api<TestResult>("/api/transcribe/test", { method: "POST", body: { url: g("transcribe_url"), model: g("transcribe_model"), key: $<HTMLInputElement>('[data-k="transcribe_key"]').value } }).catch(failed);
    answer(t, "#sttMsg"); }),
  cloudTest: el => guard(async () => { const t = await api<TestResult>(`/api/cloud/${encodeURIComponent(el.dataset.n ?? "")}/test`, { method: "POST" }); toast(t.ok ? t.message : "Failed: " + t.message, 5000); }),
  calSub: () => guard(async () => {
    const here = sameAddress("over"), c = await api<ConnectionsState>("/api/connections"), url = c.calendar_url, web = url.replace(/^https?:/, "webcal:");
    if (!here()) return;
    const local = /\/\/(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|[^/]*\.local\b|[^/.:]+[:/])/.test(url);
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal" style="max-width:520px"><h3 style="margin-top:0">Add Coming up to your calendar</h3>
      <p class="muted small">Your calendar app checks OneNAS for new dates by itself, every few hours. The link has a private key in it, so share it only with people who may see these dates.</p>
      <div class="col" style="gap:8px;margin:14px 0">
        <a class="btn primary" href="${esc(web)}">Open in Apple Calendar (Mac, iPhone, iPad)</a>
        <button data-act="copyText" data-v="${esc(url)}">Copy the link, for Outlook, Thunderbird or anything else</button>
        <a class="btn" href="https://calendar.google.com/calendar/r?cid=${encodeURIComponent(web)}" target="_blank" rel="noopener">Add to Google Calendar</a></div>
      ${local ? `<p class="small warn-note">Google and Outlook.com fetch the calendar from their own servers, so they can only use it if OneNAS is reachable from the internet. On your home network or Tailscale, use Apple Calendar or a desktop app instead.</p>` : ""}
      <p class="small muted">A new private link can be made in Settings → Connections.</p>
      <div class="row" style="justify-content:flex-end"><button data-act="closeModal">Done</button></div></div>`;
    bg.onclick = e => { if (e.target === bg) bg.remove(); };
    document.body.appendChild(bg);
  }),
  weeklyPreview: () => guard(async () => { const r = await api<{ text: string }>("/api/weekly/preview"); const p = $maybe("#wkPrev"); if (p) { p.textContent = r.text; p.hidden = false; } }),
  weeklySend: () => guard(async () => { await api("/api/weekly/send", { method: "POST" }); toast("Sent. Check your inbox (and spam)."); }),
} satisfies Actions;
