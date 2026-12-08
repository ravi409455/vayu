import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { signIn, submittedJob, tomorrow } from "./api";

// J6: Admin builds a report (columns, a header, a filter), downloads it for chosen dates as Excel,
// and the list then says when it was last taken (REQUIREMENTS 5.6)
test("J6: Admin builds a report and downloads it", async ({ page }) => {
  await submittedJob({ bookingId: "J6-1", door: "dent", photo: true, odometer: 100 });
  await signIn(page, "admin");
  await page.goto("/reports");
  await page.getByRole("button", { name: "New report" }).click();
  await page.getByPlaceholder("e.g. Monthly expert pay").fill("J6 bookings");
  await page.getByLabel("Search questions").fill("Booking ID");
  await page.getByRole("button", { name: "+ Booking ID" }).click();
  await page.getByLabel("Header for Booking ID").fill("ID");
  await page.getByLabel("Search questions").fill("Stage");
  await page.getByRole("button", { name: "+ Stage" }).click();
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Report saved.")).toBeVisible();

  await page.goto("/reports");
  const row = page.getByRole("row", { name: /J6 bookings/ });
  await expect(row).toContainText("Never");
  await row.getByRole("button", { name: "Download" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Custom" }).click();
  await dialog.getByLabel("From").fill(tomorrow());
  await dialog.getByLabel("To").fill(tomorrow());
  await expect(dialog.getByRole("status")).toHaveText(/\d+ bookings?/);
  const [file] = await Promise.all([page.waitForEvent("download"), dialog.getByRole("link", { name: /Download Excel/ }).click()]);
  expect(file.suggestedFilename()).toMatch(/^J6 bookings_.*\.xlsx$/);
  const bytes = readFileSync((await file.path())!);
  expect(bytes.subarray(0, 2).toString()).toBe("PK"); // an .xlsx is a zip
  await expect(row).not.toContainText("Never", { timeout: 10_000 });
});
