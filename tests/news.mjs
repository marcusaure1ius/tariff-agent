import { chromium } from "playwright";
import assert from "node:assert/strict";
import { choose } from "./select-helper.mjs";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({ reducedMotion: "reduce" });
page.setDefaultTimeout(7500);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
try {
  await page.goto("http://127.0.0.1:8731/#news");
  const stories = page.locator(".newsPage .story");
  const story = stories.filter({ hasText: "исламский эквайринг" });
  await story.waitFor();
  assert.equal(await story.locator("time").innerText(), "7 декабря 2026");
  assert.match(await story.locator("p").innerText(), /Для получения услуги/);
  assert.doesNotMatch(
    await story.locator("a").innerText(),
    /Для получения услуги/,
  );
  const items = await stories
    .locator("time")
    .evaluateAll((nodes) => nodes.map((el) => Date.parse(el.dateTime)));
  assert.deepEqual(
    items,
    [...items].sort((a, b) => b - a),
  );
  assert.equal(await stories.locator("details").count(), 0);
  assert.doesNotMatch(
    await page.locator(".newsPage").innerText(),
    /Jev|Правила ·|Уверенность \d+%/,
  );
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 890 });
    await page.screenshot({ path: "/tmp/ta-news-" + width + ".png" });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
  }
  await choose(page, "Тематика", "Вся лента");
  await page.locator(".newsPage .story").last().waitFor();
  assert.doesNotMatch(
    await page.locator(".newsPage").innerText(),
    /Jev отложен|Дата не указана/,
  );
  assert.deepEqual(errors, []);
  console.log("Лента ММБ", items.length, "Вся лента", await stories.count());
} finally {
  await browser.close();
}
