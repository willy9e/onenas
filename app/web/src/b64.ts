// base64url, as WebAuthn (passkeys) uses it: shared by the sign-in page and Settings → Security
import type { B64 } from "./types";

export const b64u = (b: ArrayBuffer): B64 => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
export const unb64u = (s: B64) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), c => c.charCodeAt(0));
