// node e2e/shots.mjs <folder>: screenshots of the running demo on port 8799.
import { chromium } from "@playwright/test";

const out = process.argv[2];
const browser = await chromium.launch();
const pages = ["", "changes", "spending", "recurring", "fees", "label", "checks", "transactions", "accounts", "import", "settings"];
await Promise.all(
  [
    ["light", { width: 1280, height: 900 }],
    ["dark", { width: 1280, height: 900 }],
    ["mobile", { width: 390, height: 844 }],
  ].map(async ([name, viewport]) => {
    const page = await browser.newPage({
      viewport,
      colorScheme: name === "dark" ? "dark" : "light",
      reducedMotion: "reduce",
    });
    for (const path of pages) {
      await page.goto("http://127.0.0.1:8799/#/" + path);
      await page.waitForLoadState("networkidle");
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      if (wide > 0) console.log(`${name} /${path} overflows by ${wide}px`);
      await page.screenshot({ path: `${out}/${name}-${path || "overview"}.png`, fullPage: path !== "transactions" });
    }
  }),
);
await browser.close();
