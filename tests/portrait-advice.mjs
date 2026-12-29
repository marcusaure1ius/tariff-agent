import assert from "node:assert/strict";
import { chromium } from "playwright";
import { choose } from "./select-helper.mjs";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({ viewport: { width: 1440, height: 980 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.setDefaultTimeout(7500);
const tab = (name) => page.getByRole("button", { name, exact: true }).click();
const summary = page.locator(".portraitBrief");
const stories = summary.locator(".briefStory");
const parse = (t) => Number(t.replace(/[\s₽]/g, "").replace(",", "."));
try {
  await page.goto("http://127.0.0.1:8731/#profiles");
  let wins = 0,
    parity = 0,
    leads = 0;
  for (const segment of ["ИП", "Юридические лица"]) {
    await tab(segment);
    for (let i = 0; i < 6; i++) {
      const toggle = summary.locator(".briefHeader button");
      if ((await toggle.getAttribute("aria-expanded")) === "false")
        await toggle.click();
      assert.equal(await stories.count(), 6);
      const item = stories.nth(i);
      const advice = item.locator(".portraitAdvice");
      await advice.waitFor();
      assert.doesNotMatch(await advice.innerText(), /Обновите|Не удалось/);
      if (!(await advice.locator("button").count())) {
        assert.match(await advice.innerText(), /Снижать цену/);
        leads++;
        continue;
      }
      await advice.locator("summary").first().click();
      assert.ok((await advice.locator(".feeCompare").count()) > 0);
      const after = parse(
        (await advice.locator("p b").last().innerText()).split("/")[0],
      );
      await advice.locator("button").click();
      const cells = page.locator("tr.origin td");
      const actual = parse(await cells.nth(2).locator("b").innerText());
      const target = parse((await cells.nth(4).innerText()).split("\n")[0]);
      assert.equal(actual, after);
      if (target === 0) {
        assert.equal(actual, 0);
        parity++;
      } else {
        assert.ok(actual < target);
        wins++;
      }
      await tab("Сравнение");
    }
  }
  assert.deepEqual([leads, wins, parity], [3, 7, 2]);
  await choose(page, "Банки в сравнении", "Альфа и конкурент");
  await choose(page, "Банк для портрета", "Сбер");
  await summary
    .locator(".portraitAdvice small")
    .filter({ hasText: "Предварительная" })
    .first()
    .waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(
    await page.evaluate(() => document.body.scrollWidth > innerWidth),
    false,
  );
  assert.deepEqual(errors, []);
  console.log("Портреты", { leads, wins, parity });
} finally {
  await browser.close();
}
