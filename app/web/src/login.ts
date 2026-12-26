// The sign-in page (login.html): sign in, make the owner's account, two-step codes, passkeys, and password reset by email.
// Kept apart from the app so it loads fast and works before anyone is signed in.
import { b64u, unb64u } from "./b64";
import { signedOut } from "./signed-out";
import { suggestName } from "./signin-name";
import type { RequestOptionsJSON } from "./types";

/** /api/auth/state */
interface AuthState { needs_password?: boolean; signed_in?: boolean; accounts?: boolean; named?: boolean; passkeys?: boolean }
/** What a failed request says (FastAPI puts the reason in detail) */
interface Reply { detail?: string; needs_code?: boolean; needs_twofa?: boolean; sent_to?: string; message?: string }

const el = <E extends HTMLElement = HTMLElement>(id: string): E => {
  const e = document.getElementById(id);
  if (!e) throw new Error(`The sign-in page is missing #${id}`);
  return e as E;
};
const field = (id: string) => el<HTMLInputElement>(id);
const say = (msg: string) => { el("e").textContent = msg; };
const reply = async (r: Response): Promise<Reply> => (await r.json().catch(() => ({}))) as Reply;
const postJSON = (url: string, body?: unknown) =>
  fetch(url, { method: "POST", ...(body === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }) });

(async function () {
  let st: AuthState = {}, creating = false;
  // The page a link was for, or where the person was when their sign-in ran out (the browser brings the part
  // after # along to this page): it opens once they're signed in. Only a page of the app.
  const back = location.hash.startsWith("#/") ? location.hash : "";
  try {
    const r = await fetch("/api/auth/state");
    st = (await r.json()) as AuthState; creating = !!st.needs_password;
    if (st.signed_in) location.replace("/" + back);      // in this page's place, or Back would come here and be sent on each time
    // The NAS itself says nobody is signed in here (signed out from somewhere else, or the sign-in ran out):
    // this browser forgets what it kept. Not when the NAS can't be reached, or answers anything else, nor when it says
    // there's no password yet: it also says that for a moment after a start, before it could read its settings.
    else if (r.ok && !creating && st.signed_in === false) await signedOut();
  } catch { /* shown as a sign-in */ }
  if (!creating && (st.accounts || st.named)) el("namebox").hidden = false;
  let resetting = false, sent = false;
  const go = el<HTMLButtonElement>("go");

  if (!creating) el("forgot").hidden = false;
  el("forgot").onclick = () => {
    resetting = true; el("signin").hidden = true; el("pk").hidden = true; el("forgot").hidden = true; el("back").hidden = false;
    el("reset").hidden = false; say(""); go.textContent = "Email me a code";
  };
  el("back").onclick = () => location.reload();
  // The box asks a phone for its number pad, for the code of every day. A recovery code has letters, which that doesn't.
  // Another box takes its place: a phone may keep the keyboard it has for one that's left and entered again at once.
  el("letters").onclick = () => {
    const old = field("code");
    if (old.inputMode === "text") { old.focus(); return; }
    const c = old.cloneNode() as HTMLInputElement;
    c.inputMode = "text"; c.placeholder = "3f9a-0c12-b7e4"; c.value = "";
    old.replaceWith(c); c.focus();
  };

  async function resetStep() {
    say("");
    if (!sent) {
      const r = await postJSON("/api/reset/request"), d = await reply(r);
      if (!r.ok) { say(d.detail || "Couldn't send a code"); return; }
      sent = true;
      el("rsInfo").textContent = d.sent_to ? `A code is on its way to ${d.sent_to}. It works for 15 minutes; check spam if it isn't there in a minute.` : d.message ?? "";
      el("rsStep2").hidden = false; el("rsTwofa").hidden = !d.needs_twofa; go.textContent = "Reset password"; field("rc").focus(); return;
    }
    if (field("rp1").value !== field("rp2").value) { say("The new passwords don't match"); return; }
    const r = await postJSON("/api/reset/finish", { code: field("rc").value, second: field("r2").value.trim() || undefined, password: field("rp1").value, confirm: field("rp2").value });
    const d = await reply(r);
    if (r.ok) { location.href = "/" + back; return; }
    if (d.needs_twofa) { el("rsTwofa").hidden = false; field("r2").focus(); }
    say(d.detail || "That didn't work");
  }

  // Sign in with a passkey
  if (!creating && st.passkeys && window.PublicKeyCredential) el("pk").hidden = false;
  el("pk").onclick = async () => {
    say("");
    try {
      const s0 = (await (await postJSON("/api/passkeys/login/start")).json()) as { handle: string; options: RequestOptionsJSON }, o = s0.options;
      const publicKey: PublicKeyCredentialRequestOptions = { ...o, challenge: unb64u(o.challenge), allowCredentials: o.allowCredentials?.map(c => ({ ...c, id: unb64u(c.id) })) };
      const c = await navigator.credentials.get({ publicKey }) as PublicKeyCredential | null;
      if (!c) return;
      const r0 = c.response as AuthenticatorAssertionResponse;
      const credential = { id: c.id, rawId: b64u(c.rawId), type: c.type, clientExtensionResults: {}, response: { clientDataJSON: b64u(r0.clientDataJSON),
        authenticatorData: b64u(r0.authenticatorData), signature: b64u(r0.signature), userHandle: r0.userHandle ? b64u(r0.userHandle) : null } };
      const r = await postJSON("/api/passkeys/login/finish", { handle: s0.handle, credential });
      if (r.ok) { location.href = "/" + back; return; }
      say((await reply(r)).detail || "That passkey didn't work");
    } catch (err) { if (!(err instanceof DOMException && err.name === "NotAllowedError")) say("Couldn't use a passkey here"); }
  };

  el(creating ? "create" : "signin").hidden = false;
  if (creating) { go.textContent = "Create account and continue"; document.title = "Create your account · OneNAS"; suggestName(field("on"), field("ol")); field("on").focus(); } else field("pw").focus();

  // Quick hints while typing. The server checks the same rules (and a list of common passwords).
  const weak = (p: string) => {
    const n = [...p].length;                                   // as the server counts: an emoji is one character, and .length says two
    return n < 12 ? `${12 - n} more character(s)` :
      new Set(p).size < 6 ? "Use more different characters" :
      n < 16 && [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter(r => r.test(p)).length < 3 ? "Mix upper and lower case, numbers and symbols, or use 16+ characters" : "";
  };
  field("n1").oninput = () => { el("hint").textContent = weak(field("n1").value) || "Looks good"; };

  el<HTMLFormElement>("f").onsubmit = async e => {
    e.preventDefault(); say("");
    if (resetting) { go.disabled = true; try { await resetStep(); } catch { say("Couldn't reach OneNAS"); } go.disabled = false; return; }
    let url = "/api/login";
    let body: Record<string, string | undefined> = { password: field("pw").value, code: field("code").value.trim() || undefined, name: field("nm").value.trim() || undefined };
    if (creating) {
      const p1 = field("n1").value, p2 = field("n2").value;
      if (!field("on").value.trim()) { say("Fill in your name"); field("on").focus(); return; }
      if (!field("ol").value.trim()) { say("Fill in the name you'll sign in with"); field("ol").focus(); return; }
      if (weak(p1)) { say(weak(p1)); return; }
      if (p1 !== p2) { say("The passwords don't match"); return; }
      url = "/api/setup/password"; body = { password: p1, confirm: p2, name: field("on").value, login: field("ol").value, email: field("oe").value };
    }
    go.disabled = true;
    try {
      const r = await postJSON(url, body);
      if (r.ok) { location.href = creating ? "/#/setup" : "/" + back; return; }
      const d = await reply(r), m = d.detail || (r.status === 401 ? "Wrong password" : "Something went wrong");
      if (d.needs_code) {          // the password was right: now the second step
        const first = el("codebox").hidden;
        el("codebox").hidden = false;
        const pwField = field("pw").closest<HTMLElement>(".field"); if (pwField) pwField.hidden = true;
        field("code").focus(); go.textContent = "Verify"; go.disabled = false;
        if (first) return;           // just asking for the code, not an error yet
      }
      if (r.status === 409) { location.reload(); return; }
      say(m);
    } catch { say("Couldn't reach OneNAS"); }
    go.disabled = false;
  };
})();
