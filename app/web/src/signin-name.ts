/** The name to sign in with that goes with a person's name: the first word of it, in small letters, without what a sign-in name can't have */
export const nameFor = (name: string) => (name.trim().split(/\s+/)[0] ?? "").normalize("NFKD").replace(/[^\p{L}\p{N}.-]/gu, "").toLowerCase().slice(0, 40);

/** Fills in the sign-in name while the person's name is typed, until somebody types one of their own there */
export function suggestName(name: HTMLInputElement, login: HTMLInputElement) {
  let own = !!login.value;
  name.addEventListener("input", () => { if (!own) login.value = nameFor(name.value); });
  login.addEventListener("input", () => { own = !!login.value; });
}
