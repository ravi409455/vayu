import { expect, test } from "@playwright/test";
import { apiAs, json, signIn, submittedJob, waitForReport } from "./api";

// J4: edit an answer -> ratings recalculate (an override is kept) -> regenerate -> download; stale save -> 409 dialog
test("J4: Ops review a completed inspection", async ({ page }) => {
  const id = await submittedJob({ bookingId: "J4-1", door: "dent", photo: true, odometer: 100 });
  const first = await waitForReport(id);
  expect(first.revision).toBe(1);
  await signIn(page, "ops");
  await page.goto(`/booking/${id}`);

  // override the Exterior rating (Ratings tab), then edit an answer: the override stays
  await page.getByRole("tab", { name: "Ratings" }).click();
  await expect(page.getByText("Suggested").first()).toBeVisible();
  await page.getByRole("radiogroup", { name: "Exterior rating" }).getByRole("radio", { name: "2", exact: true }).click();
  await expect(page.getByText("Overridden").first()).toBeVisible();
  await page.getByRole("tab", { name: "Inspection" }).click();
  await page.locator("section.sheet", { hasText: "Odometer" }).getByRole("button", { name: "Edit", exact: true }).click(); // read first, edit one section
  await page.getByLabel("Odometer").fill("150");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("status").filter({ hasText: "recalculated" })).toBeVisible();
  await page.getByRole("tab", { name: "Ratings" }).click();
  await expect(page.getByRole("radiogroup", { name: "Exterior rating" }).getByRole("radio", { name: "2", exact: true })).toHaveAttribute(
    "aria-checked",
    "true",
  );

  // changes do not touch the PDF (F-219): it says it is out of date and keeps revision 1
  const ops = await apiAs("ops");
  const stale = await json(await ops.get(`bookings/${id}/report`));
  expect(stale.revision).toBe(1);
  expect(stale.out_of_date).toBe(true);
  await expect(page.getByText("PDF out of date")).toBeVisible();
  await page.getByRole("tab", { name: "Report" }).click();
  await page.getByRole("button", { name: /^Out of date/ }).click();
  await expect(page.getByRole("dialog", { name: /since this PDF/ })).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await expect(page.getByText(/Revision 1/)).toBeVisible();

  // Regenerate (one press, one request) makes revision 2, and it is no longer out of date
  await page.getByRole("button", { name: "Regenerate" }).click();
  await expect.poll(async () => (await json(await ops.get(`bookings/${id}/report`))).revision, { timeout: 30_000 }).toBe(2);
  await expect(page.getByText(/Revision 2/)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("button", { name: /^Out of date/ })).toBeHidden();
  expect((await json(await ops.get(`bookings/${id}/report`))).out_of_date).toBe(false);
  await expect(page.getByRole("link", { name: /Download PDF/ })).toBeVisible();
  const pdf = await page.request.get((await waitForReport(id)).url);
  expect((await pdf.body()).subarray(0, 4).toString()).toBe("%PDF");
});

test("J4b: someone else saved first: the dialog names them and retries only my change", async ({ page }) => {
  const id = await submittedJob({ bookingId: "J4-2", odometer: 10 });
  await signIn(page, "ops");
  await page.goto(`/booking/${id}`);
  await page.getByRole("tab", { name: "Inspection" }).click();
  await page.locator("section.sheet", { hasText: "Odometer" }).getByRole("button", { name: "Edit", exact: true }).click();
  await expect(page.getByLabel("Odometer")).toHaveValue("10");
  // an Admin edits a different field meanwhile
  const admin = await apiAs("admin");
  const insps = await json(await admin.get(`bookings/${id}/inspections`));
  const insp = (insps.results ?? insps)[0];
  await json(
    await admin.patch(`inspections/${insp.id}`, {
      data: { row_version: insp.row_version, answers: { inspection: { remarks: "Admin wrote this" } } },
    }),
  );
  await page.getByLabel("Odometer").fill("99");
  await page.getByRole("button", { name: "Save changes" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Asha Admin changed this");
  await expect(dialog).toContainText("remarks");
  await dialog.getByRole("button", { name: /Save only my 1 change/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Saved" })).toBeVisible();
  const after = await json(await admin.get(`bookings/${id}/inspections`));
  const answers = (after.results ?? after)[0].answers.inspection;
  expect(answers.odometer).toBe(99); // mine was applied
  expect(answers.remarks).toBe("Admin wrote this"); // theirs was not overwritten
});
