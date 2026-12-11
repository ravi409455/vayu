import { expect, test, type Browser, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";

const OUT = "look-out";
const WIDTHS = [1280, 1440];
const THEMES = ["light", "dark"] as const;
type Shot = { role: string; page: string; file: string; theme: string; width: number; sideways: boolean };
const shots: Shot[] = [];

function login(role: "ADMIN" | "OPS") {
  const user = process.env[`LOOK_${role}_USER`];
  const password = process.env[`LOOK_${role}_PASSWORD`];
  if (!user || !password) throw new Error(`LOOK_${role}_USER / LOOK_${role}_PASSWORD not set (scripts/sanity.sh sets them)`);
  return { user, password };
}

async function signIn(page: Page, role: "ADMIN" | "OPS") {
  const { user, password } = login(role);
  await page.goto("/login");
  await page.getByLabel("Username").fill(user);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((u) => !u.pathname.startsWith("/login"));
}

/** The first id a list gives (a booking, a form), so the detail pages show real data. */
async function firstId(page: Page, path: string): Promise<string | undefined> {
  const r = await page.request.get(`/api/v1/${path}`);
  if (!r.ok()) return undefined;
  const j = await r.json();
  const rows = Array.isArray(j) ? j : j.results;
  return rows?.[0]?.id?.toString();
}

async function sheet(browser: Browser, role: "ADMIN" | "OPS", pages: (b?: string, f?: string) => string[]) {
  for (const theme of THEMES) {
    for (const width of WIDTHS) {
      const ctx = await browser.newContext({ colorScheme: theme, viewport: { width, height: 900 } });
      const page = await ctx.newPage();
      await signIn(page, role);
      const list = pages(await firstId(page, "bookings?page_size=1"), await firstId(page, "forms"));
      for (const path of list) {
        await page.goto(path);
        await page.waitForLoadState("networkidle");
        const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
        const file = `${role.toLowerCase()}${path.replace(/[^a-z0-9]+/gi, "_")}-${theme}-${width}.png`;
        await page.screenshot({ path: `${OUT}/${file}`, fullPage: true });
        shots.push({ role, page: path, file, theme, width, sideways });
        expect.soft(sideways, `${role} ${path} ${theme} ${width}: no sideways scrolling`).toBe(false);
      }
      await ctx.close();
    }
  }
}

test.beforeAll(() => mkdirSync(OUT, { recursive: true }));

test("LOOK-ADMIN Admin pages, light and dark, 1280 and 1440", async ({ browser }) => {
  await sheet(browser, "ADMIN", (b, f) => [
    "/",
    "/bookings",
    ...(b ? [`/booking/${b}`] : []),
    "/dashboards",
    "/reports",
    "/users",
    "/roles",
    "/lists",
    "/settings",
    "/audit",
    "/library",
    "/pdf",
    "/integrations",
    "/notices",
    "/api-keys",
    "/forms",
    ...(f ? [`/forms/${f}`] : []),
    "/profile",
  ]);
});

test("LOOK-OPS Ops pages, light and dark, 1280 and 1440", async ({ browser }) => {
  await sheet(browser, "OPS", (b) => ["/today", "/bookings", ...(b ? [`/booking/${b}`] : []), "/problems", "/reports", "/profile"]);
});

test.afterAll(() => {
  // one row per page, one column per theme × width: flip through it, look for anything odd
  const rows = [...new Set(shots.map((s) => `${s.role} ${s.page}`))].map((key) => {
    const cells = shots.filter((s) => `${s.role} ${s.page}` === key);
    return `<tr><th>${key}</th>${cells
      .map(
        (s) =>
          `<td${s.sideways ? ' class="bad"' : ""}><a href="${s.file}"><img src="${s.file}" loading="lazy"></a><br>${s.theme} ${s.width}${s.sideways ? " · scrolls sideways" : ""}</td>`,
      )
      .join("")}</tr>`;
  });
  writeFileSync(
    `${OUT}/index.html`,
    `<!doctype html><meta charset="utf-8"><title>Vayu look sheet</title><style>body{font:14px system-ui;margin:16px}th{text-align:left;vertical-align:top;white-space:nowrap}td{vertical-align:top;padding:4px}img{width:300px;border:1px solid #ccc}.bad{background:#fdd}</style><h1>Vayu look sheet — ${new Date().toISOString().slice(0, 16)}</h1><table>${rows.join("")}</table>`,
  );
});
