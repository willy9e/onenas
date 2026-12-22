// Builds OneNAS's browser code: src/main.ts → app/onenas/static/app.js (from app/web), src/login.ts → login.js.
// One bundle each, no framework, minified (the .js.map next to it maps back to the .ts). `--watch` rebuilds on save.
import * as esbuild from "esbuild";
import fs from "node:fs";

const out = "../onenas/static";
const opts = {
  entryPoints: { app: "src/main.ts", login: "src/login.ts", theme: "src/theme-early.ts" },
  outdir: out,
  bundle: true,
  format: "iife",
  target: ["es2020", "safari15"],
  sourcemap: "linked",
  minify: true,                      // the browser gets the small copy; the .map file points back to the .ts
  legalComments: "none",
  logLevel: "info",
  charset: "utf8",
  banner: { js: "/* OneNAS: built from app/web/src by esbuild. Edit the .ts files, not this. */" },
};
// Extras (../../plugins/<id>/web/index.ts → ../../plugins/<id>/web.js). Their imports of
// "@core/<module>" read the running page's modules (window.OneNAS.mods, set in main.ts) instead of
// bundling copies, so an extra shares the page's state, menu and buttons.
const core = {
  name: "onenas-core",
  setup(b) {
    b.onResolve({ filter: /^@core\// }, a => ({ path: a.path.slice(6), namespace: "core" }));
    b.onLoad({ filter: /.*/, namespace: "core" }, a => ({ contents: `module.exports = window.OneNAS.mods[${JSON.stringify(a.path)}];`, loader: "js" }));
  },
};
const extrasRoot = "../../plugins";
const extras = fs.existsSync(extrasRoot) ? fs.readdirSync(extrasRoot).filter(d => fs.existsSync(`${extrasRoot}/${d}/web/index.ts`)) : [];
const extraOpts = extras.map(id => ({
  ...opts, entryPoints: [`${extrasRoot}/${id}/web/index.ts`], outdir: undefined, outfile: `${extrasRoot}/${id}/web.js`,
  sourcemap: false, plugins: [core],
  banner: { js: `/* OneNAS extra "${id}": built from plugins/${id}/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */` },
}));

if (process.argv.includes("--watch")) {
  for (const o of [opts, ...extraOpts]) await (await esbuild.context(o)).watch();
} else {
  for (const o of [opts, ...extraOpts]) await esbuild.build(o);
}
