import { chromium } from "playwright";
import assert from "node:assert/strict";
import { choose } from "./select-helper.mjs";

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({ reducedMotion: "reduce" });
page.setDefaultTimeout(6000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const overview = async () => {
  await page.goto("http://127.0.0.1:8731/#overview");
  await page.locator("button.costLine").first().waitFor();
};
const row = (bank) => page.locator('.bankComparison[data-bank="' + bank + '"]');
const filter = (choice) => choose(page, "Покрытие по услугам", choice);
try {
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 930 });
    await overview();
    assert.equal(await page.locator(".bankCoverage").count(), 0);
    assert.ok((await page.locator(".bankComparison").count()) >= 10);
    const header = row("alfa").locator("summary");
    const logo = header.locator(".logo img");
    const icons = await page
      .locator(".bankComparison .logo img")
      .evaluateAll((items) =>
        items.map((el) => [el.getAttribute("src"), el.naturalWidth]),
      );
    assert.equal(new Set(icons.map(([url]) => url)).size, 10);
    assert.ok(icons.every(([url, w]) => url.startsWith("/banks/") && w >= 32));
    const transform = (icon) =>
      icon.evaluate((el) => getComputedStyle(el).transform);
    const initialLogo = await transform(logo);
    await header.hover({ position: { x: 4, y: 22 } });
    const inset = await header.evaluate((el) => {
      const bounds = el.getBoundingClientRect();
      const parent = el.parentElement.getBoundingClientRect();
      return [parent.left - bounds.left, bounds.right - parent.right];
    });
    assert.deepEqual(inset, [10, 10]);
    await header.click({ position: { x: 4, y: 22 } });
    assert.equal(await transform(logo), initialLogo);
    assert.notEqual(await transform(header.locator(":scope > svg")), "none");
    await header.click();
    assert.equal(
      await row("alfa").locator(".coverageRatio").innerText(),
      "7 из 7",
    );
    assert.equal(
      await row("tbank").locator(".coverageRatio").innerText(),
      "5 из 7",
    );
    const revised = page
      .locator(".bankComparison")
      .filter({ hasText: "Нужна сверка" })
      .first();
    if (await revised.count()) {
      await revised.locator("summary").click();
      await revised.getByText("Открыть новую редакцию").first().click();
      await page
        .locator('dialog[open] a[href^="/api/file/"]')
        .first()
        .waitFor();
      await page.keyboard.press("Escape");
      await revised.locator("summary").click();
      console.log("Проверили переход к новой редакции");
    }
    await filter("ИП себе");
    assert.equal(await row("tbank").locator(".oneService").innerText(), "Да");
    assert.equal(await row("sber").locator(".oneService").innerText(), "Да");
    await row("tbank").locator("summary").click();
    await row("tbank").getByText("Можно сравнить", { exact: true }).waitFor();
    await page
      .locator(".comparisonCoverage")
      .evaluate((el) => el.scrollIntoView({ block: "start" }));
    await page.screenshot({ path: "/tmp/ta-coverage-" + width + ".png" });
    await filter("Все группы услуг");
    await row("tbank").getByText("Сопоставимы с Альфой").waitFor();
    await filter("Ставки на сегодня");
    await row("tbank").getByText("Сверенные ставки на сегодня").waitFor();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    await filter("7 услуг РКО");
    await row("tbank").getByText("Правила расчёта").click();
    await page
      .getByLabel("Банк в базе", { exact: true })
      .filter({ hasText: "Т-Банк" })
      .waitFor();
    await overview();
    await row("tbank").locator("summary").click();
    await row("tbank").getByText("Портреты ·").click();
    await page
      .getByLabel("Банк для портрета", { exact: true })
      .filter({ hasText: "Т-Банк" })
      .waitFor();
    await overview();
    await row("sber").locator("summary").click();
    await row("sber").getByText("Сравнить в матрице").click();
    await page
      .getByLabel("Конкурент", { exact: true })
      .filter({ hasText: "Сбер" })
      .waitFor();
    await overview();
    await row("psb").locator("summary").click();
    await row("psb").getByText("Источники банка").click();
    await page.locator("#source-psb[open]").waitFor();
    await page
      .locator(".bankCoverage .bankStatus")
      .filter({ hasText: "Сбер" })
      .click();
    await page.locator("#source-sber[open]").waitFor();
    assert.equal(await page.locator(".comparisonCoverage").count(), 0);
    console.log("Покрытие", width, "OK");
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
