FIXES = {
"src/router.ts": [
('export function go(route, params = {}, rest = "") {', 'export function go(route: string, params: Record<string, string | number | null | undefined> = {}, rest = "") {'),
('const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null)).toString();',
 'const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null).map(([k, v]) => [k, String(v)])).toString();'),
('export function setParams(patch) {', 'export function setParams(patch: Params) {'),
('${esc(S.cfg.me.name)}<a class="right small"', '${esc(S.cfg.me?.name)}<a class="right small"'),
('const d = await api("/api/sidebar").catch(() => null);', '''const d = await api<Sidebar>("/api/sidebar").catch(() => null);'''),
('export function renderNav(route) {', 'export function renderNav(route: string) {'),
('export const ROLE_NAV = {', 'export const ROLE_NAV: Record<"owner" | "viewer" | "editor" | "limited", string[]> = { owner: [],'),
("photos: p => view", "photos: (p: Params) => view"),
],
}
