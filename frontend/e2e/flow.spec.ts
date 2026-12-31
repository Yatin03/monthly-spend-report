import { expect, test } from "@playwright/test";

const JANUARY = `Date,Narration,Withdrawal Amt.,Deposit Amt.,Closing Balance
01/01/2027,SALARY ACME LABS,,"90,000.00","95,000.00"
09/01/2027,LANTERN BOOKS 221,"1,250.50",,"93,749.50"
`;

test("from what changed, to its transactions, to importing and correcting", async ({ page }) => {
  const outside: string[] = [];
  const problems: string[] = [];
  page.on("request", (r) => {
    if (!r.url().startsWith("http://127.0.0.1:8799/")) outside.push(r.url());
  });
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  page.on("pageerror", (e) => problems.push(e.message));

  // The hero opens into merchants, then into transactions. Keyboard only.
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("You spent");
  await page.getByRole("combobox", { name: "Month", exact: true }).selectOption("2026-11");
  const step = page.getByRole("list", { name: "Changes by category" }).getByRole("button").first();
  await step.focus();
  await page.keyboard.press("Enter");
  await expect(step).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("after refunds");
  await expect(dialog.getByRole("listitem").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  // Any earlier month, then two statements of one card.
  const compare = page.getByRole("group", { name: "What to compare" });
  await compare.getByRole("combobox", { name: "Compare with" }).selectOption("2026-08");
  await expect(page.getByText(/compared with Aug 2026/)).toBeVisible();
  await compare.getByRole("combobox", { name: "Compare", exact: true }).selectOption("Demo Card B ••5544");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("with Demo Card B ••5544");
  await expect(page.getByText(/compared with 1 Nov to 30 Nov 2026/)).toBeVisible();
  await expect(page.getByText("Not verified: 1 Dec to 31 Dec 2026")).toBeVisible();

  // The biggest category opens to show which card paid.
  const most = page.getByRole("region", { name: "Where you spent the most in Nov" });
  await most.getByRole("button", { name: /show transactions for Groceries/ }).click();
  await expect(dialog).toContainText("Paid with Demo Card A ••9876");
  await page.keyboard.press("Escape");
  const paid = page.getByRole("region", { name: "Which card or account paid in Nov" });
  await expect(paid.getByRole("listitem")).toHaveCount(3);
  await page.getByRole("button", { name: /show transactions for Spending, Nov 2026/ }).last().click();
  await dialog.getByRole("button", { name: /Spending, Nov 2026, Demo Card B/ }).click();
  await expect(dialog.getByRole("heading", { name: "Spending, Nov 2026, Demo Card B" })).toBeVisible();
  await page.keyboard.press("Escape");

  // Hiding amounts leaves no rupee figure on the page.
  await page.getByRole("button", { name: "Hide amounts" }).click();
  await expect(page.locator("main")).not.toContainText(/₹\d/);
  await page.getByRole("button", { name: "Hide amounts" }).click();

  // Nothing is saved until the review is accepted.
  await page.getByRole("link", { name: "Import", exact: true }).click();
  await page
    .getByLabel("Statement files")
    .setInputFiles({ name: "jan.csv", mimeType: "text/csv", buffer: Buffer.from(JANUARY) });
  await page.getByRole("button", { name: "Check file" }).click();
  await expect(page.getByText("Verified: the statement adds up")).toBeVisible();
  await page.getByRole("button", { name: "use the full month" }).click();
  await expect(page.getByText("1 Jan 2027 to 31 Jan 2027")).toBeVisible();
  await page.getByRole("button", { name: "Save statement" }).click();
  await expect(page.getByText("Saved 1 statement")).toBeVisible();

  // Correct a category from the transactions list.
  await page.getByRole("link", { name: "Transactions" }).click();
  await page.getByLabel("Search").fill("lantern books");
  await expect(page.getByText("1 found")).toBeVisible();
  await page.getByRole("button", { name: /^Edit LANTERN BOOKS/ }).click();
  await page.getByRole("combobox", { name: "Category" }).last().fill("Books");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "LANTERN BOOKS" })).toContainText(
    "Books",
  );

  // Three accounts have no January statement, so the month is labelled and not compared.
  await page.getByRole("link", { name: "What changed" }).click();
  await compare.getByRole("combobox", { name: "Compare", exact: true }).selectOption("");
  await page
    .getByRole("combobox", { name: "Month", exact: true })
    .selectOption({ label: "Jan 2027 (partial)" });
  await expect(page.getByText("These months cannot be compared yet")).toBeVisible();

  expect(outside).toEqual([]);
  expect(problems).toEqual([]);
});
