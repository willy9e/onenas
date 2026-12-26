// What a browser forgets once nobody is signed in on it: after Sign out here, after being signed out from
// somewhere else, and after a sign-in that ran out. This file uses nothing else of the app, so the sign-in
// page (a small bundle of its own) can use it too.

// What someone left in this browser for themselves, and the next person to sign in here shouldn't find: the
// recent searches, the saved signature and the last name typed in Rename. (How the app looks here, its colours,
// layouts and sizes, stays.)
const THEIRS = ["recentSearches", "sign", "renamePattern"];

/** Whether this page has forgotten already. An answer in Ask may still be arriving then: some browsers break it off as
 *  the page is left, and Ask would keep the conversation once more (ask.ts). */
export let forgotten = false;

/** When this browser last forgot, for the pages that were opened before (leaveNothing, below). Not by a name with
 *  "onenas." in front: those are choices, which a settings file carries (browserPrefs in security.ts). */
const lastOut = () => { try { return localStorage.getItem("onenas-signed-out"); } catch { return null; } };
const opened = lastOut();

/** Forget what this browser kept for whoever was signed in: the Ask conversation, the recent searches and the
 *  signature, the files kept offline, and the last copies of the binder and the settings (static/sw.js would go
 *  on serving them when there's no connection). */
export async function signedOut() {
  forgotten = true;
  // by both names: ls() in dom.ts still reads the ones from before 0.1.0 ("hub."), so an old one would come back
  try { sessionStorage.removeItem("onenas.chat"); for (const k of THEIRS) { localStorage.removeItem("onenas." + k); localStorage.removeItem("hub." + k); }
    localStorage.setItem("onenas-signed-out", String(Date.now())); } catch { /* storage is blocked: nothing was kept */ }
  try { await caches.delete("onenas-offline"); await caches.delete("onenas-pages-v1"); } catch { /* none, or not over HTTPS */ }
  navigator.serviceWorker?.controller?.postMessage("signed-out");
}

// Back, after signing out. The NAS asks browsers not to keep the app's page (NOT_KEPT in api.py), but Safari does all the
// same over plain http, and shows it again just as it was: with the pictures of whoever signed out, also to who has signed
// in since. So a page that's over is put away empty, and loads anew when somebody comes back to it: this one once it has
// forgotten, one that was left before another page did, and the sign-in page, with what was typed in it.
const over = () => forgotten || lastOut() !== opened || location.pathname === "/login";
const leaveNothing = (e: PageTransitionEvent) => {
  if (!e.persisted || !over()) return;
  document.body.replaceChildren();
  if (e.type === "pageshow") location.reload();
};
window.addEventListener("pagehide", leaveNothing); window.addEventListener("pageshow", leaveNothing);

// Another tab that was open while somebody signed out in this one is over too. It loads anew once it's looked at, for
// whoever is signed in by then: it went on showing what it had. (Not the sign-in page: somebody may be typing there.)
const lookedAt = () => { if (!document.hidden && !forgotten && lastOut() !== opened && location.pathname !== "/login") location.reload(); };
document.addEventListener("visibilitychange", lookedAt); window.addEventListener("focus", lookedAt);

/** A request was turned away (401): on to the sign-in page, taking along the page this happened on, so that
 *  signing in comes back to it. When it's the NAS that says nobody is signed in (needs_password: false, api.py's
 *  Guard), this browser forgets first. Something in front of the NAS that wants a sign-in of its own doesn't say it:
 *  whoever is signed in to OneNAS still is, and nothing is forgotten. "true" isn't enough either: that is also what a NAS
 *  that has just started says when it couldn't read its settings yet (the sign-in page asks again, and forgets if so). */
export async function toSignIn(r: Response) {
  const d = (await r.json().catch(() => null)) as { needs_password?: unknown } | null;
  if (d?.needs_password === false) await signedOut();
  location.href = "/login" + (location.hash.startsWith("#/") ? location.hash : "");
}
