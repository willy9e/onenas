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
// Add-ons (../../addons/<id>/web/index.ts → ../../addons/<id>/web.js). Their imports of
// "@core/<module>" read the running page's modules (window.OneNAS.mods, set in main.ts) instead of
// bundling copies, so an add-on shares the page's state, menu and buttons.
const core = {
  name: "onenas-core",
  setup(b) {
    b.onResolve({ filter: /^@core\// }, a => ({ path: a.path.slice(6), namespace: "core" }));
    b.onLoad({ filter: /.*/, namespace: "core" }, a => ({ contents: `module.exports = window.OneNAS.mods[${JSON.stringify(a.path)}];`, loader: "js" }));
  },
};
const addonsRoot = "../../addons";
const addons = fs.existsSync(addonsRoot) ? fs.readdirSync(addonsRoot).filter(d => fs.existsSync(`${addonsRoot}/${d}/web/index.ts`)) : [];
const addonOpts = addons.map(id => ({
  ...opts, entryPoints: [`${addonsRoot}/${id}/web/index.ts`], outdir: undefined, outfile: `${addonsRoot}/${id}/web.js`,
  sourcemap: false, plugins: [core],
  banner: { js: `/* OneNAS add-on "${id}": built from addons/${id}/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */` },
}));

if (process.argv.includes("--watch")) {
  for (const o of [opts, ...addonOpts]) await (await esbuild.context(o)).watch();
} else {
  for (const o of [opts, ...addonOpts]) await esbuild.build(o);
}
