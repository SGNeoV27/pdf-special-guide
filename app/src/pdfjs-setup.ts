// PDF.js setup. Must be imported before the viewer components, which read
// the library from globalThis.pdfjsLib when they load.
import * as pdfjsLib from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl;
(globalThis as unknown as { pdfjsLib: typeof pdfjsLib }).pdfjsLib = pdfjsLib;

/** Where the files copied by scripts/copy-pdfjs-assets.mjs are served. */
export const PDFJS_ASSETS = {
  cMapUrl: "/pdfjs/cmaps/",
  cMapPacked: true,
  standardFontDataUrl: "/pdfjs/standard_fonts/",
  wasmUrl: "/pdfjs/wasm/",
  iccUrl: "/pdfjs/iccs/",
  // Never run code generated from a document.
  isEvalSupported: false,
  enableXfa: false,
};

export { pdfjsLib };
