FIXES = {
"src/dom.ts": [
("export const tgt = (e: Event) => e.target as HTMLInputElement;", """export const tgt = (e: Event) => e.target as HTMLInputElement;

/** A value the page needs at this point: a clear error (shown by guard) instead of a crash if it's missing. */
export function need<T>(v: T | null | undefined, what = "That"): T {
  if (v === null || v === undefined) throw new Error(`${what} isn't loaded yet. Reload the page and try again.`);
  return v;
}"""),
],
"src/appearance.ts": [
('const a = ls("accent"); return HEX.test(a || "") ? a.toLowerCase() : OLD_THEMES[ls("theme")] || ACCENTS[0][1]; };',
 'const a = ls("accent"); return a && HEX.test(a) ? a.toLowerCase() : OLD_THEMES[ls("theme") ?? ""] || ACCENTS[0]![1]; };'),
('export function tameAccent(hex, dark) {', 'export function tameAccent(hex: string, dark: boolean) {'),
('const lin = c => (c /= 255)', 'const lin = (c: number) => (c /= 255)'),
("const meta = document.querySelector('meta[name=\"theme-color\"]');", "const meta = document.querySelector<HTMLMetaElement>('meta[name=\"theme-color\"]');"),
('export function appearanceHTML(full) {', 'export function appearanceHTML(full?: boolean) {'),
('!e.target.closest(".themepop") && !e.target.closest("#themeBtn")', '!tgt(e).closest(".themepop") && !tgt(e).closest("#themeBtn")'),
('setMode: el => { ls("mode", el.dataset.mode);', 'setMode: el => { ls("mode", el.dataset.mode ?? "auto");'),
('setAccent: el => { ls("accent", el.dataset.hex);', 'setAccent: el => { if (el.dataset.hex) ls("accent", el.dataset.hex);'),
],
"src/similar.ts": [
('const d = await api("/api/similar?limit=60"); S.sim = d.groups;',
 'const d = await api<{ groups: SimilarGroup[]; total: number; still_checking: number }>("/api/similar?limit=60"); S.sim = d.groups;'),
('simPick: el => { const g = S.sim[Number(el.dataset.g)]; g.best = Number(el.value); el.closest(".simrow").querySelectorAll(".simph").forEach(x => x.classList.toggle("best", x.querySelector("input").checked)); },',
 'simPick: el => { const g = need(S.sim?.[Number(el.dataset.g)]); g.best = Number(el.value); el.closest(".simrow")?.querySelectorAll(".simph").forEach(x => x.classList.toggle("best", !!x.querySelector("input")?.checked)); },'),
('simKeep: el => guard(async () => { const g = S.sim[Number(el.dataset.g)],', 'simKeep: el => guard(async () => { const g = need(S.sim?.[Number(el.dataset.g)]),'),
('const r = await api("/api/similar/keep",', 'const r = await api<{ trashed: number }>("/api/similar/keep",'),
('toast(`Kept one; ${r.trashed} in the Trash`); el.closest(".simg").remove(); }),', 'toast(`Kept one; ${r.trashed} in the Trash`); el.closest(".simg")?.remove(); }),'),
('simSkip: el => { el.closest(".simg").remove(); },', 'simSkip: el => { el.closest(".simg")?.remove(); },'),
],
}
