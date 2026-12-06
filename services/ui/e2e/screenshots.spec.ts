import { expect, test } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Generates the README screenshots against the mock API: `npm run e2e:screenshots`.
const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), "screenshots");
const email = `shots${Date.now()}@example.com`;
const PASSWORD = "correct-horse-1";

test.use({ viewport: { width: 1200, height: 760 } });

test("capture screenshots of the main screens", async ({ page }) => {
  // toasts are transient noise in screenshots
  const shot = async (name: string, fullPage = false) => {
    await page.mouse.move(0, 0);
    await page.addStyleTag({ content: "[data-sonner-toaster]{display:none !important}" });
    await page.screenshot({ path: path.join(dir, `${name}.png`), fullPage, animations: "disabled" });
  };
  const top = (id: string) => page.getByTestId(id).evaluate((el) => {
      el.scrollIntoView({ block: "start" });
      window.scrollBy(0, -72); // clear the sticky top bar
    });

  await page.goto("/signin");
  await expect(page.getByRole("heading", { name: /welcome back/i })).toBeVisible();
  await shot("signin");

  await page.goto("/signup");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await shot("signup");
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();

  await expect(page.getByText("Total available hours")).toBeVisible();
  await page.getByLabel("Skills").fill("Python,React,Data analysis,");
  await page.getByLabel("Interests").fill("Education,");
  await shot("profile");
  await page.getByRole("button", { name: /save and continue/i }).click();

  await expect(page).toHaveURL(/\/discover/);
  await page.getByRole("button", { name: "Discover ideas" }).click();
  await expect(page.getByTestId("discover-results")).toBeVisible();
  await top("discover-results");
  await shot("discover");

  await page.goto("/validate");
  await page.getByLabel("Title").fill("Study-group matcher");
  await page.getByLabel("Description").fill("A web app that matches first-year students into small study groups by course, schedule and learning style, starting with one campus.");
  await page.getByRole("button", { name: "Validate idea" }).click();
  await expect(page.getByTestId("verdict-card")).toBeVisible();
  await top("live-run-panel");
  await shot("validate-live-run");
  await top("verdict-card");
  await page.waitForTimeout(400);
  await shot("validate-verdict");

  await page.goto("/validate");
  await page.getByLabel("Title").fill("Tutor marketplace");
  await page.getByLabel("Description").fill("A marketplace pairing peer tutors with students for exam prep, paid per session. [clarify]");
  await page.getByRole("button", { name: "Validate idea" }).click();
  await expect(page.getByTestId("clarify-dialog")).toBeVisible();
  await shot("validate-clarify");
  await page.getByTestId("clarify-dialog").getByRole("radio", { name: "Both" }).check();
  await page.getByTestId("clarify-dialog").getByRole("button", { name: "Send answer" }).click();
  await expect(page.getByTestId("verdict-card")).toBeVisible();

  await page.goto("/history");
  await expect(page.getByTestId("idea-row").first()).toBeVisible();
  await page.getByTestId("idea-row").first().getByRole("button").click();
  await expect(page.getByTestId("verdict-card")).toBeVisible();
  await shot("history");

  await page.goto("/system?tab=health");
  await expect(page.getByTestId("service-tile").first()).toBeVisible();
  await shot("system");
  await page.goto("/system?tab=kb");
  await expect(page.getByText("Cards by source")).toBeVisible();
  await page.waitForTimeout(500);
  await shot("system-kb");
});
