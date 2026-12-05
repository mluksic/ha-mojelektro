// Take the README screenshots of demo.html in light and dark mode.
// Run through scripts/screenshots, which provides Playwright in Docker.
import { chromium } from "playwright";

const browser = await chromium.launch();
for (const scheme of ["light", "dark"]) {
  const page = await browser.newPage({
    colorScheme: scheme,
    deviceScaleFactor: 2,
    viewport: { width: 900, height: 1000 },
  });
  page.on("pageerror", (err) => console.error(`[${scheme}] page error:`, err.message));
  // The cards show "now", so freeze the clock at the demo's moment.
  await page.clock.setFixedTime(new Date("2026-12-01T18:20:00+01:00"));
  await page.goto("file:///repo/docs/screenshots/demo.html");
  await page.waitForFunction(() => window.demoReady === true);
  await page.evaluate(() => document.fonts.ready);
  const path = `/out/cards-${scheme}.png`;
  await page.locator("#shot").screenshot({ path });
  console.log("wrote", path.replace("/out", "docs/images"));
}
await browser.close();
