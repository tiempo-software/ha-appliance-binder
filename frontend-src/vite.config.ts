import { defineConfig } from "vite";
import { resolve } from "node:path";

// Builds one ES module that Home Assistant loads as the custom panel.
// PDF.js' worker, cmaps and standard fonts are copied next to it by
// copy-assets.mjs, because the worker must be a separate file.
export default defineConfig({
  build: {
    outDir: resolve(import.meta.dirname, "../custom_components/appliance_binder/frontend"),
    emptyOutDir: true,
    target: "es2022",
    sourcemap: false,
    minify: true,
    lib: {
      entry: resolve(import.meta.dirname, "src/panel.ts"),
      formats: ["es"],
      fileName: () => "appliance-binder-panel.js",
    },
    rolldownOptions: {
      output: { codeSplitting: false },
    },
  },
});
