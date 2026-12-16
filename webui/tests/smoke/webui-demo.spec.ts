import { expect, test, type Page } from "@playwright/test";

import { responsiveBreakpoints } from "../../src/responsive";
import { touchTargetSizePx } from "../../src/touchTargets";

const demoBasePath = process.env.PLAYWRIGHT_WEBUI_DEMO_BASE_PATH ?? "";
const browserFailures = new WeakMap<Page, string[]>();

test.skip(
  process.env.PLAYWRIGHT_WEBUI_DEMO !== "true",
  "demo smoke tests require the static demo Vite server",
);

test.beforeEach(({ page }) => {
  const failures: string[] = [];
  browserFailures.set(page, failures);

  page.on("pageerror", (error) => {
    failures.push(`page error: ${error.message}`);
  });

  page.on("console", (message) => {
    if (message.type() === "error") {
      failures.push(`console error: ${message.text()}`);
    }
  });

  page.on("requestfailed", (request) => {
    const url = request.url();
    if (/^https?:\/\//i.test(url)) {
      failures.push(
        `request failed: ${request.method()} ${url}: ${
          request.failure()?.errorText ?? "unknown failure"
        }`,
      );
    }
  });
});

test.afterEach(({ page }) => {
  expect(browserFailures.get(page) ?? []).toEqual([]);
});

function demoRoute(path: string) {
  return `${demoBasePath}${path}`;
}

async function expectTouchTargetHeight(page: Page, buttonName: string) {
  const button = page
    .getByRole("button", { name: buttonName, exact: true })
    .first();
  await expect(button).toBeVisible();
  await button.scrollIntoViewIfNeeded();
  const box = await button.boundingBox();
  if (box === null) {
    throw new Error(`Expected "${buttonName}" button to have a bounding box`);
  }
  expect(box.height).toBeGreaterThanOrEqual(touchTargetSizePx);
  expect(box.width).toBeGreaterThanOrEqual(touchTargetSizePx);
}

async function expectNoHorizontalOverflow(page: Page, viewportWidth: number) {
  await expect
    .poll(() =>
      page.evaluate(() => ({
        innerWidth: window.innerWidth,
        hasHorizontalOverflow:
          document.documentElement.scrollWidth > window.innerWidth,
      })),
    )
    .toEqual({ innerWidth: viewportWidth, hasHorizontalOverflow: false });
}

test("static demo renders current pending state in read-only mode", async ({
  page,
}) => {
  await page.goto(demoRoute("/#/pending"));

  await expect(
    page.getByRole("heading", {
      name: "Pending updates",
      exact: true,
      level: 1,
    }),
  ).toBeVisible();
  await expect(page.getByText("8 pending updates")).toBeVisible();
  await expect(page.getByText("Read-only", { exact: true })).toBeVisible();
  await expect(page.getByText("3 pending lines need review:")).toBeVisible();
  const snoozedPanel = page
    .locator("article")
    .filter({ hasText: "Snoozed pending entries" });
  await expect(snoozedPanel).toBeVisible();
  await snoozedPanel.getByText("Details", { exact: true }).click();
  await expect(snoozedPanel.getByText("media / radarr").first()).toBeVisible();
  await expect(
    snoozedPanel.getByText(
      "lscr.io/linuxserver/radarr:5.21.1 -> lscr.io/linuxserver/radarr:5.23.0",
    ),
  ).toBeVisible();
  await expect(
    snoozedPanel.getByText("No matching pending update row."),
  ).toBeVisible();
  await expect(
    page.getByTitle("ghcr.io/home-assistant/home-assistant:2026.5.1").first(),
  ).toBeVisible();
  await expect(
    page.getByText("1 verified high/critical release update", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Release advisory: critical", { exact: true }).first(),
  ).toBeVisible();

  await page.getByRole("button", { name: /Review home plan/ }).click();
  await expect(page.getByRole("heading", { name: "Apply blocked" })).toBeVisible();
  const applyButton = page
    .getByRole("dialog")
    .getByRole("button", { name: /Apply 1 update/ });
  await expect(applyButton).toBeDisabled();
  const close = page.getByRole("dialog").getByRole("button", { name: "Close", exact: true });
  await close.focus();
  await expect(close).toBeFocused();

  const readOnlyGuidance = page.getByRole("dialog").getByText(
    "Read-only mode is active. The public static demo is read-only. Run WUDup locally to apply changes.",
    { exact: true },
  );
  await expect(readOnlyGuidance).toHaveCount(1);
  await expect(readOnlyGuidance).toBeVisible();
  await expect(page.getByText("8 pending updates")).toBeVisible();
});

test("changelog uses native fetch and recovers from failed or unavailable notes", async ({ page }) => {
  let releaseRequests = 0;
  let changelogRequests = 0;
  await page.route("https://api.github.com/repos/**/releases/tags/*", async (route) => {
    releaseRequests += 1;
    // Exercise a runtime failure without replacing the browser's native fetch.
    const body = releaseRequests === 1
      ? "invalid JSON"
      : JSON.stringify({
          body: releaseRequests === 2 ? "No changelog here." : "[changelog](CHANGELOG.md)",
        });
    await route.fulfill({ contentType: "application/json", body });
  });
  await page.route("https://raw.githubusercontent.com/**", async (route) => {
    changelogRequests += 1;
    await route.fulfill({
      contentType: "text/plain",
      body: "## [2026.5.3]\n\n- Controlled browser changelog notes\n\n## [2026.5.1]\n\n- Older notes",
    });
  });
  await page.goto(demoRoute("/#/pending"));
  const stack = page.locator("article").filter({
    has: page.getByLabel("Details for home", { exact: true }),
  });
  // Release source links live in the release notes dialog, not on the queue row.
  await expect(stack.getByRole("link", { name: "GitHub release", exact: true })).toHaveCount(0);

  await stack.getByRole("button", { name: /^Release notes for/ }).click();
  const panel = page.getByRole("dialog", { name: "Release notes", exact: true });
  const fallbackLink = panel.getByRole("link", { name: "GitHub release", exact: true });
  const releaseUrl = await fallbackLink.getAttribute("href");
  expect(releaseUrl).toMatch(/^https:\/\/github\.com\/.+\/releases\/tag\//);
  expect(releaseRequests).toBe(0);
  await panel.getByRole("button", { name: "Read changelog", exact: true }).click();
  await expect(panel.getByRole("status").filter({ hasText: "Could not load notes." })).toBeVisible();
  await expect(fallbackLink).toHaveAttribute("href", releaseUrl!);
  await expect(fallbackLink).toHaveAttribute("target", "_blank");
  await expect(fallbackLink).toHaveAttribute("rel", "noopener noreferrer");
  await expect(panel).not.toContainText("valid JSON");
  await expect(panel).not.toContainText("Illegal invocation");

  await panel.getByRole("button", { name: "Retry changelog", exact: true }).click();
  await expect(panel.getByText("This release does not link to a changelog. Open the GitHub release for notes.")).toBeVisible();
  await expect(fallbackLink).toBeVisible();

  await panel.getByRole("button", { name: "Read changelog", exact: true }).click();
  await expect(panel.getByRole("heading", { name: "Changelog notes" })).toBeVisible();
  await expect(panel.getByText("Controlled browser changelog notes", { exact: false })).toBeVisible();
  await expect(panel).not.toContainText("Older notes");
  await expect(panel.locator(".release-changelog-problem")).toHaveCount(0);
  expect(releaseRequests).toBe(3);
  expect(changelogRequests).toBe(1);
});

test("static demo renders seeded audit log records", async ({ page }) => {
  await page.goto(demoRoute("/#/audit"));

  await expect(page.getByRole("heading", { name: "History", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: "All runs" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Audit log" })).toBeVisible();
  await expect(page.getByRole("link", { name: "#6" })).toBeVisible();
  await expect(page.getByText("Settings changed")).toBeVisible();
  await expect(page.getByText("webui_preferences")).toBeVisible();
  await expect(page.getByText("media/radarr")).toBeVisible();
  await expect(page.getByText("admin")).toBeVisible();
});

test("static demo renders retag review fixtures", async ({ page }) => {
  await page.goto(demoRoute("/#/retags"));

  await expect(page.getByRole("heading", { name: "Retags", level: 1 })).toBeVisible();
  await expect(page.getByText("Compose service tracking")).toBeVisible();
  await expect(page.getByText("media/wudup")).toBeVisible();
  await expect(page.getByText("Retag available").first()).toBeVisible();
  await expect(page.getByText("home/home-assistant")).toBeVisible();
  await expect(
    page.getByText(
      "Static demo mode is read-only. Preview stays available; apply is disabled.",
    ).first(),
  ).toBeVisible();
  const serviceRow = page
    .getByRole("row")
    .filter({ hasText: "media/wudup" });
  await expect(
    serviceRow.getByRole("radio", { name: "Retag" }),
  ).toBeEnabled();
  await serviceRow
    .getByRole("button", { name: "Retag media/wudup" })
    .click();
  await expect(
    page.getByRole("button", { name: "Preview retag changes" }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Preview retag changes" }).click();
  await expect(
    page.getByRole("heading", { name: "Review retag preview" }),
  ).toBeVisible();
  await expect(page.getByText("1 service ready to retag.")).toBeVisible();
  await expect(page.getByText("Selected tag", { exact: true })).toBeVisible();
  await expect(
    page
      .getByLabel("Review retag preview")
      .getByRole("button", { name: "Apply selected retags" }),
  ).toBeDisabled();
});

test("container sample explains exact tags without implying a WUD outage", async ({ page }) => {
  await page.goto(demoRoute("/#/containers"));

  await expect(page.getByText("This sample shows Compose services and tracking filters. WUD observations are not included.")).toBeVisible();
  await expect(page.getByText("Static demo has no WUD container inventory.")).toHaveCount(0);
  await expect(page.getByText("WUD status unknown")).toHaveCount(0);
  await page.getByRole("button", { name: "Inspect media/wudup" }).click();
  const details = page.getByLabel("Selected container details");
  await expect(details.getByText("Review tracking")).toBeVisible();
  await expect(details.getByText("Tracks this exact tag; same-tag updates depend on WUD digest watching.")).toBeVisible();
  await details.getByText("More examples and tag tests", { exact: true }).click();
  await expect(details.getByText("Matches only the tag “latest”", { exact: false })).toBeVisible();
  await expect(details.getByText("This is already the current filter; there is no label change to preview.")).toBeVisible();
  await expect(details.getByRole("button", { name: "Preview repair" })).toBeDisabled();
  await details.getByRole("textbox", { name: "Test another tag (optional)", exact: true }).fill("latest-trivy");
  await expect(details.getByText("This tag does not match the proposed filter.")).toBeVisible();
});

test("static demo mobile layout stays within the viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(demoRoute("/#/"));
  await expect(page.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();
  await expect(page.getByLabel("System status")).toBeVisible();
  await expectNoHorizontalOverflow(page, 390);

  await page.goto(demoRoute("/#/pending"));

  await expect(
    page.getByRole("heading", {
      name: "Pending updates",
      exact: true,
      level: 1,
    }),
  ).toBeVisible();
  await expect(page.getByRole("checkbox", { name: /Select stack data/ })).toBeVisible();
  const selfUpdate = page.getByLabel("WUDup self-update", { exact: true });
  const selfUpdateSummary = selfUpdate.locator("summary");
  await expect(selfUpdate).toHaveJSProperty("open", false);
  await selfUpdateSummary.focus();
  await page.keyboard.press("Enter");
  await expect(selfUpdate).toHaveJSProperty("open", true);
  await expectTouchTargetHeight(page, "Pull image");
  await selfUpdateSummary.focus();
  await page.keyboard.press("Enter");
  await expect(selfUpdate).toHaveJSProperty("open", false);
  await expectNoHorizontalOverflow(page, 390);
  await expect(page.getByRole("button", { name: "Review selected (0)", exact: true })).toBeDisabled();
  await expect(page.locator(".stack-card").first()).toBeInViewport();
  await page.locator(".stack-card").last().scrollIntoViewIfNeeded();
  await expect(page.getByRole("region", { name: "Review updates", exact: true })).toBeInViewport();
  await page.getByRole("button", { name: "Review data plan", exact: true }).click();
  const closeReview = page.getByRole("dialog").getByRole("button", { name: "Close", exact: true });
  await expect(closeReview).toBeInViewport();
  await expect(page.getByRole("dialog").getByRole("button", { name: /Apply 1 update/ })).toBeDisabled();
  await closeReview.focus();
  await expect(closeReview).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeHidden();


  await page.goto(demoRoute("/#/doctor"));
  await expect(page.getByRole("heading", { name: "Doctor", level: 1 })).toBeVisible();
  await expectTouchTargetHeight(page, "Refresh");

  await page.goto(demoRoute("/#/settings"));
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(
    page.getByText(
      "The public static demo is read-only. Run WUDup locally to apply changes.",
    ).first(),
  ).toBeVisible();
  await expect(page.getByText("Retag digest pins", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("combobox", {
      name: "Release notification message grouping",
      exact: true,
    }),
  ).toHaveAttribute(
    "aria-describedby",
    "release-notification-summary-help release-notification-per-container-help",
  );
  await expectTouchTargetHeight(page, "Download support bundle");
  await expectTouchTargetHeight(page, "Copy");

  await page.goto(demoRoute("/#/retags"));
  await expect(page.getByRole("heading", { name: "Retags", level: 1 })).toBeVisible();
  await expectTouchTargetHeight(page, "Preview retag changes");
  await expectTouchTargetHeight(page, "Retag media/wudup");
  const retagChoiceGroup = page.locator(".retag-card .n-radio-group").first();
  const retagChoiceButtons = retagChoiceGroup.locator(".n-radio-button");
  await expect(retagChoiceGroup).toBeVisible();
  const keepBox = await retagChoiceButtons.nth(0).boundingBox();
  const retagBox = await retagChoiceButtons.nth(1).boundingBox();
  expect(keepBox?.height).toBeGreaterThanOrEqual(touchTargetSizePx);
  expect(retagBox?.height).toBeGreaterThanOrEqual(touchTargetSizePx);
  expect(keepBox?.y).toBe(retagBox?.y);
  await expectNoHorizontalOverflow(page, 390);

  for (const width of [
    320,
    responsiveBreakpoints.compact + 1,
    responsiveBreakpoints.dataCards,
  ]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(demoRoute("/#/retags"));
    await expect(page.locator(".retag-card").first()).toBeVisible();
    await expectNoHorizontalOverflow(page, width);
  }

  for (const width of [
    responsiveBreakpoints.dataCards + 1,
    responsiveBreakpoints.appShell + 1,
    1024,
  ]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(demoRoute("/#/retags"));
    await expect(page.locator(".retag-table-cell").first()).toBeVisible();
    await expectNoHorizontalOverflow(page, width);
  }

  await page.setViewportSize({ width: 320, height: 844 });
  await page.goto(demoRoute("/#/settings"));
  await expect(
    page.getByRole("button", { name: "Download support bundle" }),
  ).toBeVisible();
  await expectNoHorizontalOverflow(page, 320);
});

test("navigation bar keeps its height when a page is shorter than the screen", async ({
  page,
}) => {
  await page.setViewportSize({ width: 820, height: 1180 });
  for (const path of ["/#/audit", "/#/runs", "/#/containers"]) {
    await page.goto(demoRoute(path));
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const bar = await page.locator(".sidebar").boundingBox();
    const main = await page.locator(".main-panel").boundingBox();
    // One row of touch targets plus the bar's padding.
    expect(bar?.height).toBeLessThanOrEqual(touchTargetSizePx + 24);
    expect(main?.y).toBe(bar?.height);
  }
});

test("changing pages updates the browser title and moves focus to the new heading", async ({
  page,
}) => {
  await page.goto(demoRoute("/#/"));
  await expect(page).toHaveTitle("Dashboard - WUDup");
  await page.getByRole("link", { name: "Open pending updates" }).focus();
  await page.keyboard.press("Enter");

  const heading = page.getByRole("heading", { name: "Pending updates", level: 1 });
  await expect(page).toHaveTitle("Pending updates - WUDup");
  await expect(page.getByText("8 pending updates")).toBeVisible();
  await expect(heading).toBeFocused();
});

test("retag table shows every column in a 1440px window", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(demoRoute("/#/retags"));
  const table = page.locator(".n-data-table .n-scrollbar-container").first();
  await expect(page.getByLabel("Target tag for media/wudup")).toBeVisible();
  expect(
    await table.evaluate((element) => element.scrollWidth - element.clientWidth),
  ).toBeLessThanOrEqual(0);
});

test("closing a plan review returns focus to the button that opened it", async ({
  page,
}) => {
  await page.goto(demoRoute("/#/pending"));
  const review = page.getByRole("button", { name: "Review home plan" });
  await review.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(review).toBeFocused();
});
