// @ts-nocheck
(async function () {
  const $ = id => document.getElementById(id);
  let creating = false;
  let st = {};
  try { st = await (await fetch("/api/auth/state")).json(); creating = st.needs_password; if (st.signed_in) location.href = "/"; } catch (e) {}
  if (!creating && st.accounts) $("namebox").hidden = false;
  let resetting = false, sent = false;
  if (!creating) $("forgot").hidden = false;
  $("forgot").onclick = () => { resetting = true; $("signin").hidden = true; $("pk").hidden = true; $("forgot").hidden = true; $("back").hidden = false;
    $("reset").hidden = false; $("e").textContent = ""; $("go").textContent = "Email me a code"; };
  $("back").onclick = () => location.reload();
  async function resetStep() {
    $("e").textContent = "";
    if (!sent) {
      const r = await fetch("/api/reset/request", { method: "POST" }), d = await r.json().catch(() => ({}));
      if (!r.ok) { $("e").textContent = d.detail || "Couldn't send a code"; return; }
      sent = true; $("rsInfo").textContent = d.sent_to ? `A code is on its way to ${d.sent_to}. It works for 15 minutes; check spam if it isn't there in a minute.` : d.message;
      $("rsStep2").hidden = false; $("rsTwofa").hidden = !d.needs_twofa; $("go").textContent = "Reset password"; $("rc").focus(); return;
    }
    if ($("rp1").value !== $("rp2").value) { $("e").textContent = "The new passwords don't match"; return; }
    const r = await fetch("/api/reset/finish", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: $("rc").value, second: $("r2").value.trim() || undefined, password: $("rp1").value, confirm: $("rp2").value }) });
    const d = await r.json().catch(() => ({}));
    if (r.ok) { location.href = "/"; return; }
    if (d.needs_twofa) { $("rsTwofa").hidden = false; $("r2").focus(); }
    $("e").textContent = d.detail || "That didn't work";
  }
  if (!creating && st.passkeys && window.PublicKeyCredential) $("pk").hidden = false;
  const b64u = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const unb64u = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), c => c.charCodeAt(0));
  $("pk").onclick = async () => {
    $("e").textContent = "";
    try {
      const s0 = await (await fetch("/api/passkeys/login/start", { method: "POST" })).json(), o = s0.options;
      o.challenge = unb64u(o.challenge);
      const c = await navigator.credentials.get({ publicKey: o }), r0 = c.response;
      const cred = { id: c.id, rawId: b64u(c.rawId), type: c.type, clientExtensionResults: {}, response: { clientDataJSON: b64u(r0.clientDataJSON),
        authenticatorData: b64u(r0.authenticatorData), signature: b64u(r0.signature), userHandle: r0.userHandle ? b64u(r0.userHandle) : null } };
      const r = await fetch("/api/passkeys/login/finish", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ handle: s0.handle, credential: cred }) });
      if (r.ok) { location.href = "/"; return; }
      $("e").textContent = (await r.json()).detail || "That passkey didn't work";
    } catch (err) { if (err && err.name !== "NotAllowedError") $("e").textContent = "Couldn't use a passkey here"; }
  };
  $(creating ? "create" : "signin").hidden = false;
  if (creating) { $("go").textContent = "Create password"; document.title = "Create your password · OneNAS"; $("n1").focus(); } else $("pw").focus();
  // Quick hints while typing. The server checks the same rules (and a list of common passwords).
  const weak = p => p.length < 12 ? `${12 - p.length} more character(s)` :
    new Set(p).size < 6 ? "Use more different characters" :
    p.length < 16 && [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter(r => r.test(p)).length < 3 ? "Mix upper and lower case, numbers and symbols, or use 16+ characters" : "";
  $("n1").oninput = () => { const w = weak($("n1").value); $("hint").textContent = w || "Looks good"; };
  $("f").onsubmit = async e => {
    e.preventDefault(); $("e").textContent = "";
    if (resetting) { $("go").disabled = true; try { await resetStep(); } catch (err) { $("e").textContent = "Couldn't reach OneNAS"; } $("go").disabled = false; return; }
    let url = "/api/login", body = { password: $("pw").value, code: $("code").value.trim() || undefined, name: $("nm").value.trim() || undefined };
    if (creating) {
      const p1 = $("n1").value, p2 = $("n2").value;
      if (weak(p1)) { $("e").textContent = weak(p1); return; }
      if (p1 !== p2) { $("e").textContent = "The passwords don't match"; return; }
      url = "/api/setup/password"; body = { password: p1, confirm: p2 };
    }
    $("go").disabled = true;
    try {
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (r.ok) { location.href = creating ? "/#/setup" : "/"; return; }
      let m = r.status === 401 ? "Wrong password" : "Something went wrong", d = {};
      try { d = await r.json(); m = d.detail || m; } catch (e) {}
      if (d.needs_code) {          // the password was right: now the second step
        const first = $("codebox").hidden;
        $("codebox").hidden = false; $("pw").closest(".field").hidden = true; $("code").focus();
        $("go").textContent = "Verify"; $("go").disabled = false;
        if (first) return;           // just asking for the code, not an error yet
      }
      if (r.status === 409) { location.reload(); return; }
      $("e").textContent = m;
    } catch (err) { $("e").textContent = "Couldn't reach OneNAS"; }
    $("go").disabled = false;
  };
})();
