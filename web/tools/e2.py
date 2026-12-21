FIXES = {
"src/appearance.ts": [("export const OLD_THEMES = {", "export const OLD_THEMES: Record<string, string> = {")],
"src/deadlines.ts": [
("export const dlRow = r => {", "export const dlRow = (r: Item) => {"),
("export function calendarHTML(events) {", "export function calendarHTML(events: Item[]) {"),
("const key = d =>", "const key = (d: Date) =>"),
("const today = key(now), by = {};", "const today = key(now), by: Record<string, Item[]> = {};"),
("events.forEach(r => (by[r.expires] = by[r.expires] || []).push(r));", "events.forEach(r => { if (r.expires) (by[r.expires] = by[r.expires] || []).push(r); });"),
('${ev.slice(0, 2).map(r => `<a href="javascript:void 0" class="calev ${r.days_left < 0 ? "past" : r.days_left <= 30 ? "soon" : ""}"',
 '${ev.slice(0, 2).map(r => `<a href="javascript:void 0" class="calev ${(r.days_left ?? 0) < 0 ? "past" : (r.days_left ?? 0) <= 30 ? "soon" : ""}"'),
("const inMonth = events.filter(r => r.expires.startsWith(", "const inMonth = events.filter(r => (r.expires ?? \"\").startsWith("),
('const [rows, cal] = await Promise.all([api("/api/deadlines?days=" + days), api("/api/deadlines?days=730&past=365")]);',
 'const [rows, cal] = await Promise.all([api<Item[]>("/api/deadlines?days=" + days), api<Item[]>("/api/deadlines?days=730&past=365")]);'),
('const groups = [["Ended or overdue", r => r.days_left < 0], ["Next 30 days", r => r.days_left >= 0 && r.days_left <= 30],\n    ["31–90 days", r => r.days_left > 30 && r.days_left <= 90], ["Later", r => r.days_left > 90]];',
 'const left = (r: Item) => r.days_left ?? 0;\n  const groups: [string, (r: Item) => boolean][] = [["Ended or overdue", r => left(r) < 0], ["Next 30 days", r => left(r) >= 0 && left(r) <= 30],\n    ["31–90 days", r => left(r) > 30 && left(r) <= 90], ["Later", r => left(r) > 90]];'),
],
}
