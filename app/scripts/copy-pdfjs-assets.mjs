// Copies the files PDF.js loads at run time (fonts for PDFs that don't embed
// them, character maps, image decoders) into public/ so they ship with the app.
import { cpSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const pdfjs = dirname(require.resolve("pdfjs-dist/package.json"));
const out = join(dirname(fileURLToPath(import.meta.url)), "..", "public", "pdfjs");
mkdirSync(out, { recursive: true });
for (const dir of ["cmaps", "standard_fonts", "wasm", "iccs"]) {
  cpSync(join(pdfjs, dir), join(out, dir), { recursive: true });
}
console.log(`PDF.js assets copied to ${out}`);
