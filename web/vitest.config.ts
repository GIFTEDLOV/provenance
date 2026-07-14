import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import path from "path";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./vitest.setup.ts"],
    // Playwright owns e2e/; vitest must not try to collect those specs.
    exclude: ["node_modules/**", "e2e/**", ".next/**"],
  },
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
});
