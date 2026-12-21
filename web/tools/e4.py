FIXES = {
"src/ask.ts": [
('const f = $("#askform"), q = $("#askq");', 'const f = $<HTMLFormElement>("#askform"), q = $<HTMLTextAreaElement>("#askq");'),
("export function fmtAnswer(m) {", "export function fmtAnswer(m: ChatMsg) {"),
("(x, n) => { const s = (m.sources || []).find(s => s.n == n);", "(x: string, n: string) => { const s = (m.sources || []).find(s => s.n === Number(n));"),
("export function totalsHTML(t) {", "export function totalsHTML(t: AskTotals) {"),
("export async function sendAsk(text) {", "export async function sendAsk(text: string) {"),
('const a = { role: "assistant", content: "", sources: [], pending: true };', 'const a: ChatMsg = { role: "assistant", content: "", sources: [], pending: true };'),
("if (!r.ok) a.error = (await r.json().catch(() => ({}))).detail || r.statusText;", "if (!r.ok) a.error = ((await r.json().catch(() => ({}))) as { detail?: string }).detail || r.statusText;"),
("const rd = r.body.getReader(), dec = new TextDecoder();", "const rd = need(r.body, \"The answer\").getReader(), dec = new TextDecoder();"),
("const d = JSON.parse(line);", "const d = JSON.parse(line) as AskChunk;"),
("} catch (e) { a.error = e.message; }", "} catch (e) { a.error = errText(e); }"),
],
}
