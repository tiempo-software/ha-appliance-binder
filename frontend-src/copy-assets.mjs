// Copy the PDF.js runtime files the panel loads at run time.
import { cpSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const src = resolve(here, "node_modules/pdfjs-dist");
const out = resolve(here, "../custom_components/appliance_binder/frontend");

mkdirSync(resolve(out, "pdfjs"), { recursive: true });
cpSync(resolve(src, "build/pdf.worker.min.mjs"), resolve(out, "pdfjs/pdf.worker.min.mjs"));
cpSync(resolve(src, "cmaps"), resolve(out, "pdfjs/cmaps"), { recursive: true });
cpSync(resolve(src, "standard_fonts"), resolve(out, "pdfjs/standard_fonts"), { recursive: true });
cpSync(resolve(src, "LICENSE"), resolve(out, "pdfjs/LICENSE"));
console.log("copied pdf.js assets to", out);
