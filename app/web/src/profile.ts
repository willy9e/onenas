// "Finish your account": asked of an owner whose OneNAS is from before the owner had a name (or was set up by an app from then).
// Once, after signing in, before any other page. It changes nothing about how they sign in today.
import type { Me } from "./api-types";
import { $, api, errText, esc } from "./dom";
import { S, view } from "./state";
import type { Actions } from "./types";
import { suggestName } from "./signin-name";

const LATER = "onenas.profileLater";        // until the next sign-in: signing in opens OneNAS in a page of its own
const later = () => { try { return sessionStorage.getItem(LATER) === "1"; } catch { return false; } };

/** Whether it's still to be asked. Not without the NAS: the answer couldn't be saved */
export const asksProfile = () => S.cfg.me?.needs_profile === true && navigator.onLine && !later();

let then: () => unknown = () => {};

export function viewProfile(next: () => unknown) {
  then = next;
  if (document.querySelector("#prform")) return;              // somebody is typing in it already
  const me = S.cfg.me;
  document.body.classList.add("alone");
  view().innerHTML = `<form class="card door" id="prform" novalidate><h2>Finish your account</h2>
    <p class="muted">You're signed in, and this is asked once. OneNAS now has a proper account for you, the owner.</p>
    <div class="field"><label for="prName">Your name</label><input id="prName" maxlength="60" autocomplete="name" value="${me?.name && me.name !== "Owner" ? esc(me.name) : ""}"></div>
    <div class="field"><label for="prLogin">Name you sign in with</label><input id="prLogin" maxlength="40" autocomplete="username" autocapitalize="off" autocorrect="off" spellcheck="false" value="${esc(me?.login ?? "")}"></div>
    <div class="field"><label for="prEmail">Email <span class="muted">(optional)</span></label><input id="prEmail" type="email" maxlength="254" autocomplete="email" value="${esc(me?.email ?? "")}">
      <div class="small muted" style="margin-top:4px">For resetting your password, once OneNAS can send email. It stays on this NAS.</div></div>
    <div class="note small"><b>Your password stays the same.</b> You can still sign in with just your password, as you do today. Your passkeys and signed-in devices keep working.</div>
    <div class="err small" id="prErr" role="alert"></div>
    <button class="primary" id="prSave" style="width:100%">Save</button>
    <p class="small" id="prLater" style="text-align:center" hidden><a href="javascript:void 0" data-act="profileLater">Continue for now</a>. You'll be asked again when you next sign in.</p></form>`;
  const name = $<HTMLInputElement>("#prName");
  suggestName(name, $<HTMLInputElement>("#prLogin"));
  $<HTMLFormElement>("#prform").onsubmit = async e => {
    e.preventDefault();
    const save = $<HTMLButtonElement>("#prSave"); save.disabled = true; $("#prErr").textContent = "";
    try {
      const saved = await api<Me>("/api/me", { method: "PUT", body: { name: name.value, login: $<HTMLInputElement>("#prLogin").value, email: $<HTMLInputElement>("#prEmail").value } });
      if (S.cfg.me) S.cfg.me = saved;
      done();
    } catch (err) { $("#prErr").textContent = errText(err); $("#prLater").hidden = false; save.disabled = false; }
  };
  name.focus();
}

function done() { document.body.classList.remove("alone"); then(); }

export const actions = {
  profileLater: () => { try { sessionStorage.setItem(LATER, "1"); } catch { if (S.cfg.me) S.cfg.me.needs_profile = false; } done(); },
} satisfies Actions;
