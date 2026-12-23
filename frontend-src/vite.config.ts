import { defineConfig } from "vite";
import { resolve } from "node:path";

// Two ES modules, built one after the other (see package.json):
// - appliance-binder-panel.js, loaded only on the panel page. PDF.js' worker,
//   cmaps and standard fonts are copied next to it by copy-assets.mjs,
//   because the worker must be a separate file.
// - appliance-binder-card.js, loaded on every page as a dashboard card, so it
//   must stay small and must not import the panel.
const entries = {
  panel: "appliance-binder-panel.js",
  card: "appliance-binder-card.js",
} as const;
const entry = (process.env.AB_ENTRY ?? "panel") as keyof typeof entries;

export default defineConfig({
  build: {
    outDir: resolve(import.meta.dirname, "../custom_components/appliance_binder/frontend"),
    emptyOutDir: entry === "panel",
    target: "es2022",
    sourcemap: false,
    minify: true,
    lib: {
      entry: resolve(import.meta.dirname, `src/${entry}.ts`),
      formats: ["es"],
      fileName: () => entries[entry],
    },
    rolldownOptions: {
      output: { codeSplitting: false },
    },
  },
});
