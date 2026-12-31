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
await page.getByRole("combobox", { name: "Compare", exact: true }).selectOption("Demo Card B ••5544");
await page.getByText(/compared with 1 Nov/i).waitFor();
await shot("statements");
await page.getByRole("button", { name: /show transactions for Spending, Dec 2026/ }).last().click();
await page.getByText("Paid with", { exact: true }).waitFor();
await shot("paid-with", false);
await page.goto(url + "import");
await page.reload();
await page.getByLabel("Statement files").setInputFiles([
  file("card.csv", "Date,Description,Amount,Dr/Cr\n03/01/2027,LANTERN CAFE,840.00,Dr\n05/01/2027,PAYMENT RECEIVED,500.00,Cr\n"),
  file("odd-columns.csv", "Bank of Nowhere,,\nWhen,What,Money\n04/01/2027,SHOP,-150.00\n"),
  file("scan.jpg", "x"),
]);
const forms = page.locator("section[aria-label]");
await forms.nth(0).getByLabel("Account").selectOption("Demo Card B ••5544");
await forms.nth(0).getByLabel("Previous due").fill("500");
await forms.nth(0).getByLabel("Total due").fill("900");
for (const i of [0, 1, 2]) await forms.nth(i).getByRole("button", { name: "Check file" }).click();
await page.waitForTimeout(500);
await shot("import");
await page.setViewportSize({ width: 390, height: 844 });
await shot("import-mobile");
await page.goto(url + "settings");
await page.reload();
await page.getByLabel("Type DELETE ALL DATA").fill("DELETE ALL DATA");
await page.getByRole("button", { name: "Delete all data" }).click();
await page.getByRole("heading", { name: "See what changed, and why" }).waitFor();
await shot("first-run");
await browser.close();
