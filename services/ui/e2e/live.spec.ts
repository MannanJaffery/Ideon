import { expect, test, type Page } from "@playwright/test";

/**
 * Happy path against the REAL stack (gateway + services + LLM). Run with `npm run e2e:live`.
 * Env: LIVE_WEB_URL (UI), LIVE_API_URL (gateway). Screenshots land in e2e/screenshots-live/.
 */
const API = process.env.LIVE_API_URL ?? "http://127.0.0.1:8000";
const PASSWORD = "correct-horse-1";
const SHOTS = "e2e/screenshots-live";
const email = `live${Date.now()}${Math.floor(Math.random() * 1000)}@example.com`;
const IDEA = {
  title: "Pull-request review dashboard for student dev teams",
  text: "A web dashboard that shows student software teams which pull requests are stuck, who owes a review, and how review load is spread, built on the GitHub API for capstone courses.",
};

test.beforeEach(async ({ page }) => {
  // public/env.js would otherwise reset the API base URL to its default
  await page.route("**/env.js", (route) =>
    route.fulfill({ contentType: "text/javascript", body: `window.__IDEON_CONFIG__ = { API_BASE_URL: ${JSON.stringify(API)} };` }),
  );
});

async function signIn(page: Page) {
  await page.goto("/signin");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/(discover|profile)/);
}

async function validate(page: Page, title: string, text: string) {
  await page.goto("/validate");
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Description").fill(text);
  await page.getByRole("button", { name: "Validate idea" }).click();
}

/** Answers clarifying questions / approves spend while waiting for the verdict. */
async function waitForVerdict(page: Page) {
  const card = page.getByTestId("verdict-card");
  const deadline = Date.now() + 240_000;
  while (Date.now() < deadline) {
    if (await card.isVisible()) return card;
    const dlg = page.getByRole("dialog");
    if (await dlg.isVisible().catch(() => false)) {
      const approve = dlg.getByRole("button", { name: /approve/i });
      if (await approve.count()) await approve.first().click();
      else {
        const opt = dlg.getByRole("radio").first();
        if (await opt.count()) await opt.click();
        else await dlg.getByRole("textbox").fill("Computer science students");
        await dlg.getByRole("button", { name: /send answer/i }).click();
      }
    }
    await page.waitForTimeout(1500);
  }
  throw new Error("verdict never appeared");
}

test.describe.serial("live stack happy path", () => {
  test("sign up, onboarding profile, logout, sign in, profile edit", async ({ page }) => {
    await page.goto("/signup");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByLabel("Confirm password").fill(PASSWORD);
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(page).toHaveURL(/\/profile/);
    await page.getByLabel("Skills").fill("Python,React,TypeScript,");
    await page.getByLabel("Hours per week").fill("12");
    await page.getByRole("button", { name: /save and continue/i }).click();
    await expect(page).toHaveURL(/\/discover/);

    await page.getByRole("button", { name: /sign out|log out/i }).click();
    await expect(page).toHaveURL(/\/signin/);
    await signIn(page);

    await page.goto("/profile");
    await expect(page.getByText("Profile v2")).toBeVisible();
    await page.getByLabel("Weeks available").fill("8");
    await expect(page.getByTestId("total-hours")).toHaveText("96");
    await page.getByRole("button", { name: /save profile/i }).click();
    await expect(page.getByText("Profile v3")).toBeVisible();
  });

  test("validate live, verdict card, evidence, challenge, cache hit", async ({ page }) => {
    await signIn(page);
    await validate(page, IDEA.title, IDEA.text);
    await expect(page.getByTestId("live-run-panel")).toBeVisible();
    await expect(page.getByTestId("run-event").first()).toBeVisible();
    const card = await waitForVerdict(page);
    await expect(page.getByTestId("run-status")).toHaveText("Completed");
    await expect(card.getByTestId("dimension-row")).toHaveCount(6);
    await expect(card.getByTestId("version-badge")).toHaveText("v1");
    await expect(card.getByTestId("thresholds")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/live-verdict.png` });

    await card.getByRole("button", { name: /github|hackernews|yc|producthunt|reddit/i }).first().click();
    const drawer = page.getByTestId("evidence-drawer");
    await expect(drawer).toBeVisible();
    await expect(drawer.getByRole("link", { name: /open original source/i })).toHaveAttribute("href", /^https?:\/\//);
    await page.keyboard.press("Escape");

    await card.getByRole("button", { name: /challenge demand pain claim/i }).click();
    const dlg = page.getByTestId("challenge-dialog");
    await dlg.getByLabel("Claim to verify").fill("Student teams complain that code reviews get stuck and nobody notices.");
    await dlg.getByRole("button", { name: "Run challenge" }).click();
    const outcome = dlg.getByText(/claim (removed|defended)/i);
    await expect(outcome).toBeVisible();
    const removed = /removed/i.test((await outcome.first().textContent()) ?? "");
    await page.keyboard.press("Escape");
    // a removed claim creates a penalised v2; a defended one leaves the verdict untouched
    await expect(page.getByTestId("version-badge")).toHaveText(removed ? "v2" : "v1");

    // repeat: identical idea is served from cache
    await validate(page, IDEA.title, IDEA.text);
    await expect(page.getByText(/served from cache/i).first()).toBeVisible();
  });

  test("history, compare, system and ops", async ({ page }) => {
    await signIn(page);
    await page.goto("/history");
    await expect(page.getByText(IDEA.title).first()).toBeVisible();
    await page.getByText(IDEA.title).first().click();
    await page.screenshot({ path: `${SHOTS}/live-history.png` });

    await page.goto("/system");
    await expect(page.getByText("All services operational")).toBeVisible();
    await page.getByRole("tab", { name: "Knowledge base" }).click();
    await expect(page.getByText("Cards by source")).toBeVisible();
    await page.getByRole("tab", { name: "AgentOps" }).click();
    await expect(page.getByText("Cost per verdict")).toBeVisible();
    await page.getByRole("tab", { name: "Prompts & rubrics" }).click();
    await page.screenshot({ path: `${SHOTS}/live-system.png` });
  });

  test("invalid token redirects to sign in", async ({ page }) => {
    await page.goto("/signin");
    await page.evaluate(() => localStorage.setItem("ideon.token", "garbage.token.value"));
    await page.goto("/history");
    await expect(page).toHaveURL(/\/signin/);
  });
});
