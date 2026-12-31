// node e2e/states.mjs <folder>: screenshots of states that need interaction. Empties the demo.
import { chromium } from "@playwright/test";

const out = process.argv[2];
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, reducedMotion: "reduce" });
page.setDefaultTimeout(5000);
const shot = (name, fullPage = true) => page.screenshot({ path: `${out}/state-${name}.png`, fullPage });
const file = (name, text) => ({ name, mimeType: "text/csv", buffer: Buffer.from(text) });
const url = "http://127.0.0.1:8799/#/";

await page.goto(url);
await page.getByRole("list", { name: "Changes by category" }).getByRole("button").first().click();
await page.screenshot({ path: `${out}/state-expanded.png` });
await page.getByRole("button", { name: /Spending, Nov 2026/ }).click();
await page.getByRole("button", { name: /^Edit/ }).first().click();
await page.getByRole("button", { name: "Split it" }).click();
await shot("drill-split", false);
await page.keyboard.press("Escape");
await page.getByRole("combobox", { name: "Compare", exact: true }).selectOption("Demo Card B");
await page.getByText(/compared with 1 Nov/i).waitFor();
await shot("statements");
await page.getByRole("button", { name: /show transactions for Spending, Dec 2026/ }).last().click();
await page.getByText("Paid with", { exact: true }).waitFor();
await shot("paid-with", false);
await page.goto(url + "import");
await page.reload();
const pdf = (name) => `../tests/fixtures/${name}.pdf`;
await page.getByLabel("Statement files").setInputFiles([pdf("demo_bank"), pdf("demo_locked_card")]);
const forms = page.locator("section[aria-label]");
await forms.nth(1).getByLabel("PDF password").fill("nope");
await page.keyboard.press("Enter");
await page.getByText("did not open").waitFor();
await page.getByLabel("Statement files").setInputFiles([
  file("spends 4321 5678 9012 3456.csv", "Date,Description,Amount\n03/01/2027,LANTERN CAFE,840.00\n"),
  file("odd-columns.csv", "Bank of Nowhere,,\nWhen,What,Money\n04/01/2027,SHOP,-150.00\n"),
  file("scan.jpg", "x"),
]);
await page.getByText("This file cannot be read").waitFor();
await page.getByText("Change the name, type or dates").first().click();
await shot("import");
await page.setViewportSize({ width: 390, height: 844 });
await shot("import-mobile");
await page.emulateMedia({ colorScheme: "dark" });
await page.reload();
await page.getByLabel("Statement files").setInputFiles([pdf("demo_bank"), pdf("demo_locked_card")]);
await page.getByLabel("PDF password").waitFor();
await shot("import-mobile-dark");
await page.goto(url + "settings");
await page.reload();
await page.getByLabel("Type DELETE ALL DATA").fill("DELETE ALL DATA");
await page.getByRole("button", { name: "Delete all data" }).click();
await page.getByRole("heading", { name: "See what changed, and why" }).waitFor();
await shot("first-run");
await browser.close();
