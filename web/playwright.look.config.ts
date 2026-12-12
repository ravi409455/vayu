import { defineConfig } from "@playwright/test";

// The sanity test's look sheet (docs/sanity-test.md, LOOK-*): signs in on a running Vayu
// (staging by default) as Admin and Ops and saves every main page in light and dark at 1280
// and 1440 wide into look-out/index.html. Run by scripts/sanity.sh, which makes the two logins.
export default defineConfig({
  testDir: "e2e-look",
  timeout: 15 * 60_000,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: process.env.LOOK_URL ?? "https://vayu-staging.carcid.in", screenshot: "off" },
});
