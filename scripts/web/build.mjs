// Development only. Wheels include the generated module, without Node or CDN access.
import { build } from "esbuild";
import { copyFile, mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const out = fileURLToPath(new URL("../../angysync/web/vendor/", import.meta.url));
await mkdir(out, { recursive: true });
await build({
  stdin: { contents: 'export {sha256} from "@noble/hashes/sha2.js"', resolveDir: process.cwd() },
  bundle: true,
  format: "esm",
  target: "es2022",
  outfile: out + "sha256.js",
  banner: { js: "// Generated from @noble/hashes via scripts/web. MIT, see noble-LICENSE.txt" },
});
await copyFile("./node_modules/@noble/hashes/LICENSE", out + "noble-LICENSE.txt");
