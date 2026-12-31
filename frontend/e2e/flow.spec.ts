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
  await expect(page.getByRole("heading", { name: /^You spent/ })).toBeVisible();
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
  await compare.getByRole("combobox", { name: "Compare", exact: true }).selectOption("Demo Card B");
  await expect(page.getByRole("heading", { name: /with Demo Card B$/ })).toBeVisible();
  await expect(page.getByText(/compared with 1 Nov to 30 Nov 2026/)).toBeVisible();
  await expect(page.getByText("Not verified: 1 Dec to 31 Dec 2026")).toBeVisible();

  // The biggest category opens to show which card paid.
  const most = page.getByRole("region", { name: "Where you spent the most" });
  await most.getByRole("button", { name: /show transactions for Groceries/ }).click();
  await expect(dialog).toContainText("Paid with Demo Card A");
  await page.keyboard.press("Escape");
  const paid = page.getByRole("region", { name: "Which card or account paid" });
  await expect(paid.getByRole("listitem")).toHaveCount(3);
  await page.getByRole("button", { name: /show transactions for Spending, Nov 2026/ }).last().click();
  await dialog.getByRole("button", { name: /Spending, Nov 2026, Demo Card B/ }).click();
  await expect(dialog.getByRole("heading", { name: "Spending, Nov 2026, Demo Card B" })).toBeVisible();
  await page.keyboard.press("Escape");

  // Quiet costs are called out, and a price rise says what it was before.
  const quiet = page.getByRole("region", { name: "Subscriptions, fees and hidden charges" });
  await expect(quiet).toContainText("Now ₹699.00 a month, up from ₹649.00 in Jun 2026");
  await quiet.getByRole("button", { name: /show transactions for Hidden charges/ }).click();
  await expect(dialog).toContainText("FOREX MARKUP");
  await page.keyboard.press("Escape");

  // The trend picks a month, and the key figures follow it.
  await page.getByRole("button", { name: /^Aug 2026, ₹/ }).click();
  await expect(page.getByRole("region", { name: "Aug 2026 in figures" })).toContainText("than Jul");
  await page.getByRole("button", { name: /^Nov 2026, ₹/ }).click();

  // The flow opens the transactions behind a band, and its list holds every amount.
  const flow = page.getByRole("region", { name: "Where your money went" });
  await flow.getByText("See every amount as a list").click();
  await expect(flow).toContainText("Left over");
  await flow.getByText("Account to category").click();
  await flow.getByRole("button", { name: /Demo Card A, Groceries, Nov 2026/ }).click();
  await expect(dialog).toContainText("after refunds");
  await page.keyboard.press("Escape");
  await flow.getByText("Category to merchant").click();
  await expect(flow.locator("svg path").first()).toBeVisible();
  // All of a row opens, not only its amount, and so does its slice. The biggest payment is first.
  await page.getByRole("link", { name: "Spending", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Spending in Nov 2026" })).toBeVisible();
  const box = page.getByRole("main").getByText("Uncategorised", { exact: true });
  await box.click({ force: true });
  await expect(dialog.getByRole("heading", { name: "Uncategorised, Nov 2026" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await page.getByRole("main").getByText("Groceries", { exact: true }).click({ force: true });
  await expect(dialog.getByRole("listitem").nth(1)).toBeVisible();
  const amounts = (await dialog.getByRole("listitem").allInnerTexts()).map((text) =>
    Number(/₹([\d,]+\.\d\d)/.exec(text)![1]!.replaceAll(",", "")),
  );
  expect(amounts).toEqual([...amounts].sort((a, b) => b - a));
  await page.keyboard.press("Escape");
  const slice = await page.locator('main circle[stroke="var(--muted)"]').evaluate((circle) => {
    const ring = circle.closest("svg")!.getBoundingClientRect();
    const size = parseFloat(circle.getAttribute("stroke-dasharray")!);
    const start = -parseFloat(circle.getAttribute("stroke-dashoffset")!);
    const angle = ((start + size / 2) / 100) * 2 * Math.PI; // clockwise from the top
    const reach = ring.width * 0.41;
    return {
      x: ring.x + ring.width / 2 + reach * Math.sin(angle),
      y: ring.y + ring.height / 2 - reach * Math.cos(angle),
    };
  });
  await page.mouse.click(slice.x, slice.y);
  await expect(dialog.getByRole("heading", { name: "Uncategorised, Nov 2026" })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Overview", exact: true }).click();
  // The pie says the same as the bars.
  const groceries = most.getByRole("button", { name: /show transactions for Groceries/ });
  const asPie = await groceries.textContent();
  await most.getByText("Bars", { exact: true }).click();
  await expect(groceries).toHaveText(asPie!);

  // One account: the figures, the chart and what they open all follow, on the same month.
  const only = page.getByRole("combobox", { name: "Account", exact: true });
  const trend = page.getByRole("region", { name: "Spending by month" });
  await expect(trend).toContainText("All accounts");
  const everything = await trend.getByRole("button", { name: /^Nov 2026/ }).getAttribute("aria-label");
  await only.selectOption("Demo Card B");
  await expect(trend).toContainText("Demo Card B");
  const bar = trend.getByRole("button", { name: /^Nov 2026/ });
  await expect(bar).not.toHaveAttribute("aria-label", everything!);
  await expect(bar).toHaveAttribute("aria-pressed", "true");
  const spent = (await bar.getAttribute("aria-label"))!.replace("Nov 2026, ", "");
  const figures = page.getByRole("region", { name: "Nov 2026 in figures" });
  await expect(figures).toContainText(spent);
  await figures.getByRole("button", { name: /Spending, Nov 2026/ }).click();
  await expect(dialog.getByRole("heading", { name: "Spending, Nov 2026, Demo Card B" })).toBeVisible();
  await expect(dialog).toContainText(`spending ${spent} after refunds`);
  await page.keyboard.press("Escape");
  await only.selectOption("");
  await expect(bar).toHaveAttribute("aria-label", everything!);

  // Hiding amounts leaves no rupee figure on the page.
  await page.getByRole("button", { name: "Hide amounts" }).click();
  await expect(page.locator("main")).not.toContainText(/₹\d/);
  await page.getByRole("button", { name: "Hide amounts" }).click();

  // Nothing is saved until the review is accepted.
  await page.getByRole("link", { name: "Import", exact: true }).click();
  await page
    .getByLabel("Statement files")
    .setInputFiles({ name: "jan.csv", mimeType: "text/csv", buffer: Buffer.from(JANUARY) });
  // It is read at once and names itself; the bank is unknown, so the name is corrected here.
  await expect(page.getByText("Verified: the statement adds up")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Bank account" })).toBeVisible();
  await page.getByText("Change the name, type or dates").click();
  await page.getByLabel("Or a saved account").selectOption("Demo Bank A");
  await page.getByRole("button", { name: "Update", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Demo Bank A" })).toBeVisible();
  await page.getByRole("button", { name: "use the full month" }).click();
  await expect(page.getByText("1 Jan 2027 to 31 Jan 2027")).toBeVisible();
  await page.getByRole("button", { name: "Save statement" }).click();
  await expect(page.getByText("Saved 1 statement")).toBeVisible();

  // Several files at once: what they do not say is asked once, then all are saved together.
  const month = (m: string) => ({
    name: `HDFC_50100123456789_${m}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from(`Date,Narration,Amount\n0${m}/02/2027,LANTERN TEA ${m},-${m}0.00\n`),
  });
  await page.getByLabel("Statement files").setInputFiles([month("1"), month("2"), month("3")]);
  await expect(page.getByText("Is this a bank account or a credit card?")).toHaveCount(3);
  const first = page.getByRole("region", { name: "HDFC_…_1.csv" });
  await first.getByLabel("Same for 2 other files").check();
  await first.getByRole("button", { name: "Bank account" }).click();
  await expect(page.getByText("3 files, 3 ready to save")).toBeVisible();
  await expect(page.getByRole("heading", { name: "HDFC Bank" })).toHaveCount(3);
  await expect(page.locator("body")).not.toContainText("6789");
  await page.getByRole("button", { name: "Save all 3" }).click();
  await expect(page.getByText("Saved 3 statements")).toBeVisible();

  // A locked PDF asks for its password, then its card number finds the saved card.
  await page.getByLabel("Statement files").setInputFiles("../tests/fixtures/demo_locked_card.pdf");
  const locked = page.getByRole("region", { name: "demo_locked_card.pdf" });
  await locked.getByLabel("PDF password").fill("nope");
  await page.keyboard.press("Enter");
  await expect(locked).toContainText("That password did not open this file");
  await locked.getByLabel("PDF password").fill("open sesame");
  await page.keyboard.press("Enter");
  await expect(locked.getByRole("heading", { name: "Demo Card A" })).toBeVisible();
  await expect(locked).toContainText("Verified: the statement adds up");
  await locked.getByRole("button", { name: "Remove" }).click();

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

  // Label by name: the biggest is first, one choice covers the name, and it can be undone.
  await page.getByRole("link", { name: "Label payments" }).click();
  const heading = page.getByRole("heading", { name: /without a category/ });
  await expect(heading).toContainText("5 payments without a category, ₹1,390.50 in total");
  const names = page.locator("main li");
  await expect(names).toHaveCount(3);
  await expect(names.nth(1)).toContainText("refunded");
  await expect(names.first()).toContainText("LANTERN VENTURES");
  await page.getByLabel("Category for LANTERN VENTURES").selectOption("Shopping");
  await expect(page.getByText("LANTERN VENTURES: 1 payment now in Shopping")).toBeVisible();
  await expect(names).toHaveCount(2);
  const tea = page.getByLabel("Category for LANTERN TEA", { exact: true });
  await expect(page.getByLabel("Category for ELECTRONICS MART")).toBeFocused();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(names).toHaveCount(3);
  await tea.selectOption("New category…");
  await page.getByLabel("New category for LANTERN TEA").fill("Tea");
  await page.keyboard.press("Enter");
  await expect(page.getByText("LANTERN TEA: 3 payments now in Tea")).toBeVisible();
  await expect(heading).toContainText("2 payments without a category, ₹1,330.50 in total");
  await expect(page.getByLabel("Category for LANTERN VENTURES").locator("option")).toContainText(["Tea"]);

  // Make a backup before the reset below.
  await page.getByRole("link", { name: "Settings" }).click();
  const backup = page.getByRole("region", { name: "Make a backup" });
  await backup.getByLabel(/^New password/).fill("lantern river");
  await backup.getByLabel("Same password again").fill("lantern rivet");
  await expect(backup).toContainText("The passwords are not the same yet.");
  await expect(backup.getByRole("button", { name: "Make a backup" })).toBeDisabled();
  await backup.getByLabel("Same password again").fill("lantern river");
  const [saved] = await Promise.all([
    page.waitForEvent("download"),
    backup.getByRole("button", { name: "Make a backup" }).click(),
  ]);
  expect(saved.suggestedFilename()).toMatch(/^monthly-spend-report-[\d-]+\.backup$/);
  await expect(backup).toContainText("The backup is ready.");

  // Reset one month: it says what goes, asks twice, and leaves the other months alone.
  await page.getByRole("link", { name: "Settings" }).click();
  const reset = page.getByRole("region", { name: "Reset a month" });
  await reset.getByLabel("Month to reset").selectOption("2027-02");
  await expect(reset).toContainText("3 transactions will be deleted.");
  await reset.getByRole("button", { name: "Reset Feb 2027" }).click();
  await reset.getByRole("button", { name: "Keep it" }).click();
  await reset.getByRole("button", { name: "Reset Feb 2027" }).click();
  await reset.getByRole("button", { name: "Yes, delete Feb 2027" }).click();
  await expect(reset).toContainText("Feb 2027 is reset. 3 transactions were deleted.");
  await expect(reset.getByLabel("Month to reset").locator("option").nth(1)).toHaveText("Jan 2027");
  await expect(page.getByText("LANTERN TEA is Tea")).toBeVisible();

  // The backup brings the month back, but only with the right password and a clear yes.
  const restore = page.getByRole("region", { name: "Restore a backup" });
  await restore.getByLabel("Backup file").setInputFiles(await saved.path());
  await restore.getByLabel("Its password").fill("not this one");
  await page.keyboard.press("Enter");
  await expect(restore.getByRole("alert")).toContainText("This password does not open the file.");
  expect(problems.splice(0)).toEqual([expect.stringContaining("400")]); // the browser logs it
  await restore.getByLabel("Its password").fill("lantern river");
  await restore.getByRole("button", { name: "Check this backup" }).click();
  await expect(restore).toContainText("In the backup:");
  await expect(reset.getByLabel("Month to reset").locator("option").nth(1)).toHaveText("Jan 2027");
  await restore.getByRole("button", { name: "Replace it with the backup" }).click();
  await expect(restore).toContainText(/Restored \d+ transactions from 5 accounts/);
  await expect(reset.getByLabel("Month to reset").locator("option").nth(1)).toHaveText("Feb 2027");

  expect(outside).toEqual([]);
  expect(problems).toEqual([]);
});
