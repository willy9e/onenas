/* OneNAS: built from web/src by esbuild. Edit the .ts files, not this. */
"use strict";
(() => {
  // src/b64.ts
  var b64u = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  var unb64u = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));

  // src/login.ts
  var el = (id) => {
    const e = document.getElementById(id);
    if (!e) throw new Error(`The sign-in page is missing #${id}`);
    return e;
  };
  var field = (id) => el(id);
  var say = (msg) => {
    el("e").textContent = msg;
  };
  var reply = async (r) => await r.json().catch(() => ({}));
  var postJSON = (url, body) => fetch(url, { method: "POST", ...body === void 0 ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } });
  (async function() {
    let st = {}, creating = false;
    try {
      st = await (await fetch("/api/auth/state")).json();
      creating = !!st.needs_password;
      if (st.signed_in) location.href = "/";
    } catch {
    }
    if (!creating && st.accounts) el("namebox").hidden = false;
    let resetting = false, sent = false;
    const go = el("go");
    if (!creating) el("forgot").hidden = false;
    el("forgot").onclick = () => {
      resetting = true;
      el("signin").hidden = true;
      el("pk").hidden = true;
      el("forgot").hidden = true;
      el("back").hidden = false;
      el("reset").hidden = false;
      say("");
      go.textContent = "Email me a code";
    };
    el("back").onclick = () => location.reload();
    async function resetStep() {
      say("");
      if (!sent) {
        const r2 = await postJSON("/api/reset/request"), d2 = await reply(r2);
        if (!r2.ok) {
          say(d2.detail || "Couldn't send a code");
          return;
        }
        sent = true;
        el("rsInfo").textContent = d2.sent_to ? `A code is on its way to ${d2.sent_to}. It works for 15 minutes; check spam if it isn't there in a minute.` : d2.message ?? "";
        el("rsStep2").hidden = false;
        el("rsTwofa").hidden = !d2.needs_twofa;
        go.textContent = "Reset password";
        field("rc").focus();
        return;
      }
      if (field("rp1").value !== field("rp2").value) {
        say("The new passwords don't match");
        return;
      }
      const r = await postJSON("/api/reset/finish", { code: field("rc").value, second: field("r2").value.trim() || void 0, password: field("rp1").value, confirm: field("rp2").value });
      const d = await reply(r);
      if (r.ok) {
        location.href = "/";
        return;
      }
      if (d.needs_twofa) {
        el("rsTwofa").hidden = false;
        field("r2").focus();
      }
      say(d.detail || "That didn't work");
    }
    if (!creating && st.passkeys && window.PublicKeyCredential) el("pk").hidden = false;
    el("pk").onclick = async () => {
      say("");
      try {
        const s0 = await (await postJSON("/api/passkeys/login/start")).json(), o = s0.options;
        const publicKey = { ...o, challenge: unb64u(o.challenge), allowCredentials: o.allowCredentials?.map((c2) => ({ ...c2, id: unb64u(c2.id) })) };
        const c = await navigator.credentials.get({ publicKey });
        if (!c) return;
        const r0 = c.response;
        const credential = { id: c.id, rawId: b64u(c.rawId), type: c.type, clientExtensionResults: {}, response: {
          clientDataJSON: b64u(r0.clientDataJSON),
          authenticatorData: b64u(r0.authenticatorData),
          signature: b64u(r0.signature),
          userHandle: r0.userHandle ? b64u(r0.userHandle) : null
        } };
        const r = await postJSON("/api/passkeys/login/finish", { handle: s0.handle, credential });
        if (r.ok) {
          location.href = "/";
          return;
        }
        say((await reply(r)).detail || "That passkey didn't work");
      } catch (err) {
        if (!(err instanceof DOMException && err.name === "NotAllowedError")) say("Couldn't use a passkey here");
      }
    };
    el(creating ? "create" : "signin").hidden = false;
    if (creating) {
      go.textContent = "Create password";
      document.title = "Create your password · OneNAS";
      field("n1").focus();
    } else field("pw").focus();
    const weak = (p) => p.length < 12 ? `${12 - p.length} more character(s)` : new Set(p).size < 6 ? "Use more different characters" : p.length < 16 && [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(p)).length < 3 ? "Mix upper and lower case, numbers and symbols, or use 16+ characters" : "";
    field("n1").oninput = () => {
      el("hint").textContent = weak(field("n1").value) || "Looks good";
    };
    el("f").onsubmit = async (e) => {
      e.preventDefault();
      say("");
      if (resetting) {
        go.disabled = true;
        try {
          await resetStep();
        } catch {
          say("Couldn't reach OneNAS");
        }
        go.disabled = false;
        return;
      }
      let url = "/api/login";
      let body = { password: field("pw").value, code: field("code").value.trim() || void 0, name: field("nm").value.trim() || void 0 };
      if (creating) {
        const p1 = field("n1").value, p2 = field("n2").value;
        if (weak(p1)) {
          say(weak(p1));
          return;
        }
        if (p1 !== p2) {
          say("The passwords don't match");
          return;
        }
        url = "/api/setup/password";
        body = { password: p1, confirm: p2 };
      }
      go.disabled = true;
      try {
        const r = await postJSON(url, body);
        if (r.ok) {
          location.href = creating ? "/#/setup" : "/";
          return;
        }
        const d = await reply(r), m = d.detail || (r.status === 401 ? "Wrong password" : "Something went wrong");
        if (d.needs_code) {
          const first = el("codebox").hidden;
          el("codebox").hidden = false;
          const pwField = field("pw").closest(".field");
          if (pwField) pwField.hidden = true;
          field("code").focus();
          go.textContent = "Verify";
          go.disabled = false;
          if (first) return;
        }
        if (r.status === 409) {
          location.reload();
          return;
        }
        say(m);
      } catch {
        say("Couldn't reach OneNAS");
      }
      go.disabled = false;
    };
  })();
})();
//# sourceMappingURL=login.js.map
