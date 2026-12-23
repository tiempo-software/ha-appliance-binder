import { defineConfig } from "vitest/config";

// Unit tests for the pure functions: formatting, error text, task lines.
// The Lit components themselves are checked in a browser against a running
// Home Assistant (see docs/development.md).
export default defineConfig({
  test: {
    include: ["src/**/*.test.ts"],
  },
});
