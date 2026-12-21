// Adds imports tsc says are missing ("Cannot find name 'X'") from whichever src module exports X,
// and drops named imports tsc says are unused. Run until it reports nothing to do.
import { execSync } from "node:child_process";
import fs from "node:fs";

const files = fs.readdirSync("src").filter(f => f.endsWith(".ts"));
const exporter = new Map(), typeOnly = new Set();
for (const f of files) {
  const s = fs.readFileSync(`src/${f}`, "utf8");
  for (const m of s.matchAll(/^export (?:async )?(const|function|let|class|interface|type)\s+([A-Za-z_$][\w$]*)/gm)) {
    exporter.set(m[2], f.replace(/\.ts$/, ""));
    if (m[1] === "interface" || m[1] === "type") typeOnly.add(m[2]);
  }
}
let out = "";
try { execSync("npx tsc --noEmit -p .", { encoding: "utf8" }); } catch (e) { out = e.stdout; }
const missing = new Map(), unused = new Map();
for (const line of out.split("\n")) {
  let m = line.match(/^src\/([\w-]+)\.ts\(\d+,\d+\): error TS2304: Cannot find name '([\w$]+)'/);
  if (m) { (missing.get(m[1]) || missing.set(m[1], new Set()).get(m[1])).add(m[2]); continue; }
  m = line.match(/^src\/([\w-]+)\.ts\((\d+),\d+\): error TS6133: '([\w$]+)' is declared but its value is never read/);
  if (m) (unused.get(m[1]) || unused.set(m[1], []).get(m[1])).push([Number(m[2]), m[3]]);
  m = line.match(/^src\/([\w-]+)\.ts\((\d+),\d+\): error TS6192: All imports in import declaration are unused/);
  if (m) (unused.get(m[1]) || unused.set(m[1], []).get(m[1])).push([Number(m[2]), "*"]);
}
let changed = 0;
for (const [mod, names] of missing) {
  const p = `src/${mod}.ts`;
  let s = fs.readFileSync(p, "utf8");
  for (const n of names) {
    const from = exporter.get(n);
    if (!from || from === mod) { console.log(`${mod}: no module exports ${n}`); continue; }
    const kw = typeOnly.has(n) ? "import type" : "import";
    const rx = new RegExp(`^${kw} \\{([^}]*)\\} from "\\./${from}";`, "m");
    if (rx.test(s)) s = s.replace(rx, (_, list) => `${kw} { ${[...list.split(",").map(x => x.trim()).filter(Boolean), n].sort().join(", ")} } from "./${from}";`);
    else s = `${kw} { ${n} } from "./${from}";\n` + s;
    changed++;
  }
  fs.writeFileSync(p, s);
}
for (const [mod, list] of unused) {
  const p = `src/${mod}.ts`;
  const lines = fs.readFileSync(p, "utf8").split("\n");
  for (const [ln, name] of list) {
    const l = lines[ln - 1];
    if (!/^import /.test(l)) continue;
    if (name === "*") { lines[ln - 1] = ""; changed++; continue; }
    lines[ln - 1] = l.replace(/\{([^}]*)\}/, (_, inner) => {
      const keep = inner.split(",").map(x => x.trim()).filter(x => x && x !== name);
      return `{ ${keep.join(", ")} }`;
    });
    if (/\{\s*\}/.test(lines[ln - 1])) lines[ln - 1] = "";
    changed++;
  }
  fs.writeFileSync(p, lines.filter((l, i) => l !== "" || !/^import /.test(fs.readFileSync(p, "utf8").split("\n")[i] || "")).join("\n").replace(/^\n+/, ""));
}
console.log(`${changed} import change(s)`);
