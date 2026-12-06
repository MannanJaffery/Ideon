import { expect, test, type Page } from "@playwright/test";

const unique = () => `student${Date.now()}${Math.floor(Math.random() * 1000)}@example.com`;
const PASSWORD = "correct-horse-1";

async function signUp(page: Page, email = unique()) {
  await page.goto("/signup");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  return email;
}

async function validateIdea(page: Page, title: string, text: string) {
  await page.goto("/validate");
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Description").fill(text);
  await page.getByRole("button", { name: "Validate idea" }).click();
}

test("sign up -> profile -> validate -> challenge -> what-if -> compare", async ({ page }) => {
  // sign up lands on onboarding profile
  await signUp(page);
  await expect(page).toHaveURL(/\/profile/);
  await expect(page.getByText(/set up your profile first/i)).toBeVisible();

  // fill and save the profile
  await page.getByLabel("Skills").fill("Python,React,");
  await expect(page.getByTestId("total-hours")).toHaveText("80");
  await page.getByLabel("Hours per week").fill("12");
  await expect(page.getByTestId("total-hours")).toHaveText("96");
  await page.getByRole("button", { name: /save and continue/i }).click();
  await expect(page).toHaveURL(/\/discover/);

  // validate idea #1, watch the live run
  await validateIdea(page, "Study-group matcher", "A web app that matches first-year students into small study groups by course and schedule, starting with one campus.");
  const panel = page.getByTestId("live-run-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("run-event").first()).toBeVisible();
  await expect(panel.getByTestId("run-status")).toHaveText("Completed");
  await expect(panel.getByText(/cache hit/i).first()).toBeVisible();

  // verdict card
  const card = page.getByTestId("verdict-card");
  await expect(card).toBeVisible();
  await expect(card.getByTestId("version-badge")).toHaveText("v1");
  await expect(card.getByTestId("dimension-row")).toHaveCount(6);
  await expect(card.getByTestId("gate-evidence")).toContainText("Pass");

  // evidence drawer
  await card.getByRole("button", { name: /hackernews/i }).first().click();
  await expect(page.getByTestId("evidence-drawer")).toContainText(/study partners/i);
  await page.keyboard.press("Escape");

  // challenge a claim -> removed (penalty) -> v2
  await card.getByRole("button", { name: /challenge demand pain claim/i }).click();
  const dlg = page.getByTestId("challenge-dialog");
  await dlg.getByLabel("Claim to verify").fill("This is an unsupported claim about huge demand.");
  await dlg.getByRole("button", { name: "Run challenge" }).click();
  await expect(dlg.getByTestId("challenge-outcome")).toHaveAttribute("data-outcome", "removed");
  await dlg.getByRole("button", { name: "Close" }).first().click();
  await expect(page.getByTestId("version-badge")).toHaveText("v2");

  // what-if -> v3, then diff
  await page.getByRole("button", { name: /^Apply:/ }).first().click();
  await expect(page.getByTestId("version-badge")).toHaveText("v3");
  await page.getByRole("button", { name: /compare v2 vs v3/i }).click();
  await expect(page.getByTestId("version-diff")).toBeVisible();

  // validate idea #2 so there is something to compare
  await validateIdea(page, "Campus lost-and-found", "A mobile web app where students post found items and a vision model matches them to lost-item reports on campus.");
  await expect(page.getByTestId("verdict-card")).toBeVisible();

  // history -> select both -> compare
  await page.getByRole("link", { name: "History" }).click();
  await expect(page.getByTestId("idea-row")).toHaveCount(2);
  await page.locator("[data-testid=idea-row] input[type=checkbox]").nth(0).check();
  await page.locator("[data-testid=idea-row] input[type=checkbox]").nth(1).check();
  await page.locator('main a[href*="compare?a="]').click();
  await expect(page.getByTestId("compare-view")).toBeVisible();
  await expect(page.getByTestId("compare-row")).toHaveCount(6);
  await expect(page.getByTestId("compare-summary")).toContainText(/leads overall|tied/i);
});

test("clarifying question and approval dialogs drive a run to completion", async ({ page }) => {
  await signUp(page);
  await page.waitForURL(/\/profile/);
  await page.getByLabel("Skills").fill("SQL,");
  await page.getByRole("button", { name: /save and continue/i }).click();
  await expect(page).toHaveURL(/\/discover/);

  await validateIdea(page, "Tutor marketplace", "A marketplace pairing peer tutors with students for exam prep, paid per session. [clarify] [approve]");
  const clarify = page.getByTestId("clarify-dialog");
  await expect(clarify).toBeVisible();
  await clarify.getByRole("radio", { name: "Final-year students" }).check();
  await clarify.getByRole("button", { name: "Send answer" }).click();

  const approval = page.getByTestId("approval-dialog");
  await expect(approval).toBeVisible();
  await expect(approval.getByTestId("approval-cost")).toHaveText("$0.0800");
  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByTestId("verdict-card")).toBeVisible();
});

test("declining an expensive search ends the run gracefully", async ({ page }) => {
  await signUp(page);
  await page.waitForURL(/\/profile/);
  await page.getByLabel("Skills").fill("SQL,");
  await page.getByRole("button", { name: /save and continue/i }).click();
  await validateIdea(page, "Deep search idea", "An idea that needs a deeper search to find enough evidence in the knowledge base. [approve]");
  await page.getByTestId("approval-dialog").getByRole("button", { name: "Decline" }).click();
  await expect(page.getByText(/expensive search declined/i)).toBeVisible();
  await expect(page.getByTestId("verdict-card")).toHaveCount(0);
});

test("an INSUFFICIENT_EVIDENCE verdict explains what was missing", async ({ page }) => {
  await signUp(page);
  await page.waitForURL(/\/profile/);
  await page.getByLabel("Skills").fill("SQL,");
  await page.getByRole("button", { name: /save and continue/i }).click();
  await validateIdea(page, "Obscure idea", "A very niche idea about something almost nobody discusses online yet. [insufficient]");
  await expect(page.getByTestId("insufficient-evidence")).toContainText(/not enough evidence/i);
  await expect(page.getByTestId("insufficient-evidence")).toContainText(/what was missing/i);
});

test("auth: bad credentials show an inline error; wrong route redirects to sign in", async ({ page }) => {
  await page.goto("/history");
  await expect(page).toHaveURL(/\/signin/);
  await page.getByLabel("Email").fill("nobody@example.com");
  await page.getByLabel("Password", { exact: true }).fill("whatever123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText(/incorrect email or password/i);
});
