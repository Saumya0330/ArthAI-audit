/**
 * End-to-end journey (FRONTEND_PLAN §13): login → wizard (new client from PAN) → upload Tally data →
 * acknowledge warnings → activate → books → run procedures → close a finding → mapping draft →
 * Form 3CD → review → export. Runs serially against a seeded backend (user auditor@dev.local).
 */
import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import path from "node:path";
import { fileURLToPath } from "node:url";

const EMAIL = process.env.E2E_EMAIL ?? "auditor@dev.local";
const FIXTURE = path.join(path.dirname(fileURLToPath(import.meta.url)), "fixtures", "tally-practice-2025-26.xml");
// A fresh, format-valid synthetic firm PAN per run (4th letter F).
const PAN = `AABF${String.fromCharCode(65 + Math.floor(Math.random() * 26))}${String(Math.floor(1000 + Math.random() * 8999))}K`;

test.describe.configure({ mode: "serial" });

let page: Page;
let engagementUrl = "";

test.beforeAll(async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  page = await context.newPage();
});

test("login", async () => {
  await page.goto("/login");
  await page.locator("#email").fill(EMAIL);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/Good (morning|afternoon|evening)/);
});

test("wizard creates a client and engagement from a PAN", async () => {
  await page.goto("/engagements/new");
  await page.locator("#wz-pan").fill(PAN);
  await expect(page.getByText("Valid PAN")).toBeVisible();
  await page.getByRole("radiogroup").getByText("Partnership firm").click();
  await page.locator("[data-continue]").click();
  await page.locator("#name").fill(`E2E Traders ${PAN.slice(-5)}`);
  await page.locator("#line1").fill("1 Test Road");
  await page.locator("#state_code").selectOption("27");
  await page.locator("[data-continue]").click();
  await page.getByRole("radio", { name: "Unregistered" }).click();
  await page.locator("[data-continue]").click();
  await page.locator("[data-continue]").click(); // create engagement for the default FY
  await expect(page.getByText("Engagement team and materiality")).toBeVisible();
  // Profile: the minimum the readiness gate needs.
  await page
    .getByRole("group", { name: "Accounts audited under another law?" })
    .getByRole("radio", { name: "No", exact: true })
    .click();
  await page.locator("select").filter({ hasText: "Profession" }).first().selectOption("business");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Profile saved").last()).toBeVisible();
  // Two partners sharing 50:50.
  for (const [name, pan] of [
    ["Partner One", "ABCPA1234A"],
    ["Partner Two", "ABCPB1234B"],
  ]) {
    await page.getByRole("button", { name: "Add member" }).first().click();
    await page.locator("#m-name").fill(name);
    await page.locator("#m-pan").fill(pan);
    await page.locator("#m-share").fill("50");
    await page.getByRole("dialog").getByRole("button", { name: "Add member" }).click();
    await expect(page.getByText("Member added").last()).toBeVisible();
  }
  await page.getByRole("button", { name: "Continue to Tally data" }).click();
  await page.locator('input[type="file"]').setInputFiles(FIXTURE);
  await page.getByRole("button", { name: "Upload and check" }).click();
  await expect(page.getByRole("button", { name: "Activate and open engagement" })).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Activate and open engagement" }).click();
  await page.waitForURL(/\/e\/[0-9a-f-]+$/);
  engagementUrl = page.url();
  await expect(page.getByText("Audit journey")).toBeVisible();
});

test("acknowledge data warnings", async () => {
  await page.goto(`${engagementUrl}/data`);
  await page.getByRole("button", { name: "View report" }).first().click();
  const selectAll = page.getByRole("checkbox", { name: "Select all rows" });
  if (await selectAll.isEnabled()) {
    await selectAll.click();
    const bulk = page.getByRole("button", { name: /Disposition \d+ selected/ });
    if (await bulk.count()) {
      await bulk.click();
      await page.getByRole("button", { name: "Save disposition" }).click();
    }
  }
  await expect(page.getByText("is the data used for the audit")).toBeVisible();
});

test("books: running balance agrees with the trial balance", async () => {
  await page.goto(`${engagementUrl}/books/ledgers`);
  await page.getByRole("row").nth(1).click();
  await expect(page.getByRole("img", { name: "Running balance agrees with the trial balance" })).toBeVisible();
});

test("run M4 procedures and close a finding", async () => {
  await page.goto(`${engagementUrl}/procedures/opening`);
  await page.getByRole("button", { name: "Run opening balances" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Run procedures" }).click();
  await expect(page.getByText("Run finished", { exact: true })).toBeVisible({ timeout: 60_000 });
  await page.goto(`${engagementUrl}/findings`);
  await page.getByRole("row").nth(1).click();
  await page.getByRole("button", { name: "Start investigating" }).click();
  await page.locator("form").getByRole("button", { name: "Start investigating" }).click();
  await page.getByRole("button", { name: "Close finding" }).first().click();
  await page.locator("#f-conclusion").selectOption("no_exception");
  await page.locator("#f-note").fill("Checked; no exception.");
  await page.locator("form").getByRole("button", { name: "Close finding" }).click();
  await expect(page.getByText("Finding closed")).toBeVisible();
});

test("mapping: start a draft", async () => {
  await page.goto(`${engagementUrl}/mapping`);
  await page
    .getByRole("button", { name: /Start mapping|Create draft/ })
    .first()
    .click();
  await expect(page.getByRole("button", { name: "Entries", exact: true })).toBeVisible();
});

test("pages open without errors", async () => {
  for (const p of [
    "",
    "setup/profile",
    "inputs",
    "statements/bs",
    "tax/gst/data",
    "tax/tds/overview",
    "tax/form3cd",
    "review",
    "exports",
    "runs",
  ]) {
    await page.goto(`${engagementUrl}/${p}`);
    await expect(page.locator("main").first()).toBeVisible();
    await expect(page.getByText("This page failed to load")).toHaveCount(0);
  }
});

test("accessibility: no serious violations on key pages", async () => {
  for (const p of ["/", "/engagements", `${engagementUrl.replace(/^https?:\/\/[^/]+/, "")}`]) {
    await page.goto(p);
    await page.waitForLoadState("networkidle");
    const r = await new AxeBuilder({ page } as unknown as ConstructorParameters<typeof AxeBuilder>[0])
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    const serious = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(serious.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  }
});
