// Builds OneNAS's browser code: src/main.ts → app/onenas/static/app.js, src/login.ts → login.js.
// One bundle each, no framework, readable output (the NAS serves it as is). `--watch` rebuilds on save.
import * as esbuild from "esbuild";

const out = "../app/onenas/static";
const opts = {
  entryPoints: { app: "src/main.ts", login: "src/login.ts", theme: "src/theme-early.ts" },
  outdir: out,
  bundle: true,
  format: "iife",
  target: ["es2020", "safari15"],
  sourcemap: "linked",
  legalComments: "none",
  logLevel: "info",
  charset: "utf8",
  banner: { js: "/* OneNAS: built from web/src by esbuild. Edit the .ts files, not this. */" },
};
if (process.argv.includes("--watch")) {
  const ctx = await esbuild.context(opts);
  await ctx.watch();
} else {
  await esbuild.build(opts);
}
