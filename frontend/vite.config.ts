import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "../src/monthly_spend_report/static", // shipped inside the Python package
    emptyOutDir: true,
    assetsInlineLimit: 0, // the page's security policy allows files, not data: fonts
  },
  test: { include: ["src/**/*.test.{ts,tsx}"] },
});
