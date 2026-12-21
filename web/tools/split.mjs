// One-off: split app/onenas/static/app.js into ES modules under web/src/, with imports and exports
// worked out from what each top-level declaration uses. Actions (the big event-delegation object)
// go to the module whose functions they call most.
import fs from "node:fs";
import * as acorn from "acorn";
import * as walk from "acorn-walk";

const SRC = process.argv[2], OUT = process.argv[3];
const code = fs.readFileSync(SRC, "utf8");
const ast = acorn.parse(code, { ecmaVersion: "latest", sourceType: "script", locations: true });

// [first line, module]: a section starts a module; later ranges override
const RANGES = [
  [1, "dom"], [83, "state"], [87, "router"], [184, "items"], [238, "search"], [332, "browse"], [396, "trash"], [410, "taxes"],
  [426, "inventory"], [458, "similar"], [471, "browse"], [493, "photos"], [743, "preview"], [813, "items"], [835, "review"],
  [958, "review"], [982, "review"], [1034, "status"], [1123, "analytics"], [1264, "ask"], [1333, "home"], [1366, "security"],
  [1400, "scan"], [1457, "security"], [1613, "music"], [1749, "properties"], [1858, "deadlines"], [1906, "settings"],
  [2125, "settings"], [2152, "connections"], [2231, "updates"], [2325, "appearance"], [2406, "events"], [3001, "rename"],
  [3044, "palette"], [3103, "main"],
];
const modOf = line => { let m = "dom"; for (const [l, n] of RANGES) if (line >= l) m = n; return m; };

const decls = new Map();     // name -> module
const stmts = [];            // {mod, start, end, names, node}
for (const st of ast.body) {
  let names = [];
  if (st.type === "FunctionDeclaration") names = [st.id.name];
  if (st.type === "VariableDeclaration") names = st.declarations.map(d => d.id.name);
  if (st.type === "ClassDeclaration") names = [st.id.name];
  stmts.push({ mod: modOf(st.loc.start.line), start: st.start, end: st.end, names, node: st });
  names.forEach(n => decls.set(n, modOf(st.loc.start.line)));
}

function refs(node) {
  const out = new Set();
  walk.fullAncestor(node, (n, _s, anc) => {
    if (n.type !== "Identifier") return;
    const p = anc[anc.length - 2];
    if (p && p.type === "MemberExpression" && p.property === n && !p.computed) return;
    if (p && p.type === "Property" && p.key === n && !p.computed && !p.shorthand) return;
    if (p && p.type === "MethodDefinition" && p.key === n) return;
    out.add(n.name);
  });
  return out;
}

// The actions object: hand each entry to a module
const CORE = new Set(["guard", "api", "toast", "$", "$$", "esc", "S", "icon", "render", "go", "A", "fmtDate", "fmtBytes", "money", "askPassword",
  "closePreview", "parseHash", "view", "ls", "confirmDanger"]);
const actionsFor = new Map();
const aStmt = stmts.find(s => s.names.includes("A"));
const obj = aStmt.node.declarations[0].init;
for (const prop of obj.properties) {
  const used = refs(prop.value);
  const score = new Map();
  for (const u of used) {
    if (CORE.has(u) || !decls.has(u)) continue;
    const m = decls.get(u);
    if (m === "dom" || m === "state" || m === "router" || m === "events") continue;
    score.set(m, (score.get(m) || 0) + 1);
  }
  const key = prop.key.name || prop.key.value;
  const PREFIX = [[/^(pl|mu)[A-Z]/, "music"], [/^scan[A-Z]/, "scan"], [/^(pwChange|myPw|tf|pk|rs|acct|link|off|cfg|sh[A-Z]|wz|signOut)/, "security"],
    [/^unit|^prop/, "properties"], [/^(weekly|notifyTest|sttTest|cloudTest|testSvc|testMail|calSub|vision)/, "connections"], [/^ask/, "ask"],
    [/^(inv|iv)[A-Z]/, "inventory"], [/^sim[A-Z]/, "similar"], [/^(fs|lock|unlock|cd$|searchHere|layout)/, "browse"], [/^tr[A-Z]/, "trash"],
    [/^(exactSearch|year|clearFilters|runSaved|detect)$/, "search"], [/^(rv|addExclude)/, "review"], [/^vizTable/, "analytics"], [/^homeGroup/, "home"]];
  const hit = PREFIX.find(([rx]) => rx.test(key));
  if (hit) { if (!actionsFor.has(hit[1])) actionsFor.set(hit[1], []); actionsFor.get(hit[1]).push(code.slice(prop.start, prop.end)); continue; }
  let best = "events", n = 0;
  for (const [m, c] of score) if (c > n) { best = m; n = c; }
  if (!actionsFor.has(best)) actionsFor.set(best, []);
  actionsFor.get(best).push(code.slice(prop.start, prop.end));
}

const mods = new Map();
for (const s of stmts) {
  if (s === aStmt) continue;
  if (!mods.has(s.mod)) mods.set(s.mod, []);
  mods.get(s.mod).push(s);
}
for (const m of actionsFor.keys()) if (!mods.has(m)) mods.set(m, []);

fs.mkdirSync(OUT, { recursive: true });
const order = [...new Set(RANGES.map(r => r[1]))].filter(m => mods.has(m));
for (const m of order) {
  const list = mods.get(m);
  let body = list.map(s => {
    // keep the comment lines just above each statement
    let from = s.start;
    const before = code.slice(0, s.start);
    const lines = before.split("\n");
    let i = lines.length - 2, keep = [];
    while (i >= 0 && /^\s*\/\//.test(lines[i]) && !/^\/\/ -{10,}/.test(lines[i])) { keep.unshift(lines[i]); i--; }
    const exp = s.names.length ? "export " : "";
    return (keep.length ? keep.join("\n") + "\n" : "") + exp + code.slice(from, s.end);
  }).join("\n\n");
  const acts = actionsFor.get(m) || [];
  if (acts.length) body += `\n\n// What this page's buttons and links do (see events.ts)\nexport const actions = {\n  ${acts.join(",\n  ")},\n};\n`;
  const used = refs(acorn.parse(body.replace(/^export /gm, ""), { ecmaVersion: "latest", sourceType: "module" }));
  const own = new Set(list.flatMap(s => s.names));
  const imports = new Map();
  for (const u of used) {
    if (own.has(u) || !decls.has(u)) continue;
    const from = u === "A" ? "events" : decls.get(u);
    if (from === m) continue;
    if (!imports.has(from)) imports.set(from, []);
    imports.get(from).push(u);
  }
  const head = [...imports].sort().map(([f, ns]) => `import { ${ns.sort().join(", ")} } from "./${f}";`).join("\n");
  fs.writeFileSync(`${OUT}/${m}.ts`, (head ? head + "\n\n" : "") + body.trim() + "\n");
}
// events.ts: the actions object is every module's actions together
const withActs = order.filter(m => actionsFor.has(m) && m !== "events");
let ev = fs.readFileSync(`${OUT}/events.ts`, "utf8");
ev = withActs.map(m => `import { actions as ${m}Actions } from "./${m}";`).join("\n") + "\n" + ev;
ev = ev.replace("export const actions = {", `export const A = {\n  ${withActs.map(m => `...${m}Actions`).join(", ")},`);
fs.writeFileSync(`${OUT}/events.ts`, ev);
console.log(order.map(m => `${m}: ${(mods.get(m) || []).length} decls, ${(actionsFor.get(m) || []).length} actions`).join("\n"));
