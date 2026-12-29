import assert from "node:assert/strict";
import { chromium } from "playwright";
import { pathToFileURL } from "node:url";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.setDefaultTimeout(3500);
try {
  for (const [width, height] of [
    [1400, 920],
    [390, 840],
  ]) {
    await page.setViewportSize({ width, height });
    await page.goto(
      process.env.BOARD_URL || pathToFileURL("planning/index.html").href,
    );
    await page.locator(".focus").waitFor();
    if (process.env.PREVIEW)
      await page.screenshot({ path: ".local/reports/board-" + width + ".png" });
    for (const view of ["map", "board", "releases", "overview"]) {
      await page.locator("nav [data-view=" + view + "]").click();
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        view + " " + width,
      );
      if (view === "map") {
        assert.equal(await page.locator(".road details").count(), 7);
        await page.locator("#version").selectOption("0.6.0");
        await page.locator("#epic").selectOption("MON");
        await page.locator('button.row[data-id="MON-014"]').click();
        await page.locator('dialog[open] button[data-id="MON-007"]').click();
        await page
          .getByRole("dialog")
          .getByText(/MON-007 ·/)
          .waitFor();
        await page.keyboard.press("Escape");
      }
      if (view === "board") {
        assert.equal(await page.locator(".card").count(), 49);
        if (process.env.PREVIEW)
          await page.screenshot({
            path: ".local/reports/kanban-" + width + ".png",
          });
        await page.locator("#q").fill("SAV-005");
        await page.locator(".card").click();
        await page
          .locator("dialog h2")
          .filter({ hasText: "налоговую копилку" })
          .waitFor();
        await page.getByRole("button", { name: "Закрыть" }).click();
        await page.locator("[data-clear]").click();
      }
      if (view === "releases") {
        assert.equal(await page.locator("section.panel").count(), 7);
        await page
          .locator(".subhead .pill")
          .first()
          .evaluate((el) => el.append(" · " + "f".repeat(80)));
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "Длинная версия " + width,
        );
      }
    }
    console.log(width, "OK");
  }
  assert.deepEqual(errors, []);
} finally {
  if (errors.length) console.log(errors);
  await browser.close();
}
