// Where tsc says .value/.checked/... doesn't exist on HTMLElement and the object is a $(...) or
// $maybe(...) lookup, say which element it is: $<HTMLInputElement>(...). Run until nothing changes.
import { execSync } from "node:child_process";
import fs from "node:fs";

const KIND = { value: "HTMLInputElement", checked: "HTMLInputElement", files: "HTMLInputElement", disabled: "HTMLInputElement",
  select: "HTMLInputElement", selectionStart: "HTMLInputElement", indeterminate: "HTMLInputElement", type: "HTMLInputElement",
  name: "HTMLInputElement", placeholder: "HTMLInputElement", requestSubmit: "HTMLFormElement", reset: "HTMLFormElement",
  elements: "HTMLFormElement", play: "HTMLMediaElement", pause: "HTMLMediaElement", currentTime: "HTMLMediaElement",
  duration: "HTMLMediaElement", paused: "HTMLMediaElement", src: "HTMLMediaElement", volume: "HTMLMediaElement", muted: "HTMLMediaElement",
  open: "HTMLDetailsElement", getContext: "HTMLCanvasElement", width: "HTMLCanvasElement", height: "HTMLCanvasElement",
  showModal: "HTMLDialogElement", close: "HTMLDialogElement", options: "HTMLSelectElement", selectedIndex: "HTMLSelectElement",
  href: "HTMLAnchorElement", content: "HTMLMetaElement", rows: "HTMLTextAreaElement" };
let out = "";
try { execSync("npx tsc --noEmit -p .", { encoding: "utf8" }); } catch (e) { out = e.stdout; }
const byFile = new Map();
for (const line of out.split("\n")) {
  const m = line.match(/^src\/([\w-]+)\.ts\((\d+),(\d+)\): error TS2339: Property '(\w+)' does not exist on type '(HTMLElement|Element)'/);
  if (!m || !KIND[m[4]]) continue;
  (byFile.get(m[1]) || byFile.set(m[1], []).get(m[1])).push([Number(m[2]), Number(m[3]), KIND[m[4]]]);
}
let n = 0;
for (const [mod, errs] of byFile) {
  const p = `src/${mod}.ts`, lines = fs.readFileSync(p, "utf8").split("\n");
  errs.sort((a, b) => b[0] - a[0] || b[1] - a[1]);          // right to left, so columns stay right
  for (const [ln, col, kind] of errs) {
    const l = lines[ln - 1];
    let i = col - 2;                                          // the "." before the property
    while (i >= 0 && l[i] === "?") i--;                       // "?."
    if (l[i] === ".") i--;
    if (l[i] !== ")") continue;
    let depth = 0;
    for (; i >= 0; i--) { if (l[i] === ")") depth++; else if (l[i] === "(") { depth--; if (depth === 0) break; } }
    const head = l.slice(0, i);
    const mm = head.match(/(\$maybe|\$)$/);
    if (!mm) continue;
    lines[ln - 1] = head + `<${kind}>` + l.slice(i);
    n++;
  }
  fs.writeFileSync(p, lines.join("\n"));
}
console.log(`${n} lookup(s) typed`);
