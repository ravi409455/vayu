import { expect, test } from "@playwright/test";
import { apiAs, json, signIn, submittedJob } from "./api";

// Check-in is the arrival; "Start inspection" starts the clock; the wrap-up ends it. Ops see the
// "Checked in" stage, the four times, and can correct the start time with a reason.

const ago = (min: number) => new Date(Date.now() - min * 60_000);
/** "2026-11-29T11:40" in India time, as a datetime-local input takes it. */
const istLocal = (d: Date) => new Date(d.getTime() + 5.5 * 3600_000).toISOString().slice(0, 16);

test("a checked-in booking waits as 'Checked in' until the expert taps Start inspection", async ({ page }) => {
  const id = await submittedJob({ bookingId: "E2E-CI1", stopAt: "checked_in" });
  await signIn(page, "ops");
  await page.goto("/bookings?view=checked_in&all=1");
  const row = page.getByRole("row", { name: /E2E-CI1/ });
  await expect(row).toContainText("Checked in");
  await page.goto(`/booking/${id}`);
  const timing = page.getByRole("region", { name: "Timing" });
  await expect(timing).toContainText("not yet"); // Started and Finished
  await expect(timing.getByRole("button", { name: "Correct time" })).toHaveCount(0);

  const expert = await apiAs("expert");
  await json(await expert.post(`bookings/${id}/begin`, { data: {} })); // the Start tap
  await page.goto("/bookings?view=in_progress&all=1");
  await expect(page.getByRole("row", { name: /E2E-CI1/ })).toContainText("In progress");
});

test("Ops correct the start time with a reason, and it shows in the history", async ({ page }) => {
  const id = await submittedJob({
    bookingId: "E2E-ST1",
    at: { arrived: ago(9).toISOString(), began: ago(8).toISOString(), ended: ago(1).toISOString() },
  });
  await signIn(page, "ops");
  await page.goto(`/booking/${id}`);
  const timing = page.getByRole("region", { name: "Timing" });
  await expect(timing).toContainText("waited 1 min");
  await expect(timing).toContainText("took 7 min");
  await expect(timing.getByText("Too quick", { exact: true })).toBeVisible();

  await timing.getByRole("button", { name: "Correct time" }).click();
  const dialog = page.getByRole("dialog", { name: "Correct the start time" });
  await dialog.getByLabel("Started at").fill(istLocal(ago(60))); // before the check-in: refused
  await dialog.getByLabel("Reason").fill("Tapped before the customer came");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog.getByRole("alert")).toContainText("after the check-in");
  await dialog.getByLabel("Started at").fill(istLocal(ago(5)));
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(timing).toContainText(/took [45] min/); // the input keeps whole minutes

  const ops = await apiAs("ops");
  const rows = await json(await ops.get(`bookings/${id}/activity`));
  const fixed = rows.find((r: { kind: string }) => r.kind === "start_corrected");
  expect(fixed.changes.reason).toBe("Tapped before the customer came");
});
