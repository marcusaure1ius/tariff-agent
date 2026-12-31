// Build only the synthetic fixture and run it in an offline browser.
import { build } from "vite";
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { resolve } from "node:path";
const result = await build({
  configFile: false,
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  logLevel: "error",
  publicDir: false,
  build: {
    write: false,
    lib: {
      entry: resolve("tests/site-example.jsx"),
      name: "Office",
      formats: ["iife"],
    },
  },
});
const output = (Array.isArray(result) ? result : [result]).flatMap(
  (res) => res.output,
);
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM,
  headless: true,
});
try {
  for (const width of [390, 320, 1440]) {
    const ctx = await browser.newContext({
      viewport: { width, height: 860 },
      offline: true,
    });
    const page = await ctx.newPage();
    page.setDefaultTimeout(1800);
    const issues = [];
    page.on("pageerror", (e) => {
      console.log(e.message);
      issues.push(e.message);
    });
    page.on("request", (req) =>
      issues.push("network: " + req.url().slice(0, 30)),
    );
    await page.setContent(
      '<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="connect-src \'none\';img-src data:;font-src data:;"></head><body><div id="root"></div></body></html>',
    );
    for (const e of output)
      if (e.fileName.endsWith(".css"))
        await page.addStyleTag({ content: e.source });
    await page.addScriptTag({
      content: output.find((e) => e.type === "chunk").code,
    });

    await page.locator(".webNote").first().waitFor();
    await page
      .getByRole("button", { name: "Все изменения на сайтах банков" })
      .click();
    const q = page.getByLabel("Поиск по изменениям сайтов");
    for (const [phrase, part] of [
      ["«Универсальный» 30 дней", "12,03% → 11,02%"],
      ["Универсальный+ на 30 дней", "11,02% → 12,03%"],
      ["Универсальный 45 дней", ""],
      ["Универсальный+ 90 дней", ""],
      ["банк 45-89", "11,32% → 11,25%"],
      ["Универсальный+ 11.25", "11,32% → 11,25%"],
    ]) {
      await q.fill(phrase);
      assert.equal(await page.locator(".webNote").count(), part ? 1 : 0);
      if (part)
        assert.ok(
          (await page.locator(".webAmounts").innerText()).includes(part),
        );
    }
    await page.locator(".webNote").click();
    const grid = page.getByLabel("По срокам депозита");
    await grid.waitFor();
    assert.equal(await grid.locator("article").count(), 3);
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth > innerWidth + 1,
      ),
      false,
    );
    await page.locator("dialog").evaluate((e) =>
      Promise.all(
        e
          .getAnimations({ subtree: true })
          .filter((x) => x.effect.getTiming().iterations !== Infinity)
          .map((a) => a.finished),
      ),
    );
    const first = grid.locator("article").first();
    await first.locator(".pageSearchHit").waitFor();
    assert.match(await first.innerText(), /Универсальный\+ · 45–89 дней/);
    assert.equal(await grid.locator(".pageSearchHit").count(), 1);
    assert.equal(
      await page
        .locator("dialog")
        .evaluate((e) => e.scrollWidth > e.clientWidth + 2),
      false,
    );
    await page.getByRole("button", { name: /Предыдущая редакция/ }).click();
    await page.getByText("Учебный пример 11,02%").waitFor();
    const panel = page.locator("dialog");
    await panel.getByText(/Прежний заголовок страницы — «Вклады»/).waitFor();
    await panel
      .getByText(/В прошлый раз сохранились только фрагменты/)
      .waitFor();
    await panel.getByText(/Сохранённый текст совпадает/).waitFor();
    assert.equal(await panel.getByText(/Изменился порядок строк/).count(), 0);
    await panel.getByRole("button", { name: /Предыдущая редакция/ }).click();
    await panel.getByText(/Предыдущую копию не удалось прочитать/).waitFor();
    await panel.getByText("Сохранённые фрагменты").waitFor();
    await panel.getByText("Учебный пример 11,02%").waitFor();
    assert.equal(
      await panel.getByRole("button", { name: /Предыдущая редакция/ }).count(),
      0,
    );
    assert.equal(await panel.locator(".currentText, .priorText").count(), 0);
    await panel.getByRole("button", { name: "К новой редакции" }).click();
    await panel.getByText(/Сохранённый текст совпадает/).waitFor();
    await page.getByRole("button", { name: "К новой редакции" }).click();
    await grid.waitFor();
    await page
      .locator("dialog")
      .getByRole("button", { name: "Закрыть" })
      .click();
    await page.getByText(/Сроки подачи заявки по городам/).click();
    const rules = page.locator(".plConditions");
    await page.getByText(/в тексте документа указаны разные даты/).waitFor();
    assert.equal(await rules.locator("dl").isVisible(), false);
    await rules.getByText("Как работает размещение").click();
    await rules.getByText(/особым временем расчёта/).waitFor();
    assert.deepEqual(await rules.locator("dt").allTextContents(), [
      "Филиал",
      "Сумма",
    ]);
    assert.equal(
      await rules.evaluate((el) => el.scrollWidth > el.clientWidth + 2),
      false,
    );
    await rules.getByText("Как работает размещение").click();
    assert.equal(await rules.locator("dl").isVisible(), false);
    const search = page.getByLabel("Город подачи заявки");
    const rows = page.locator(".plSubmission tbody tr");
    assert.equal(await rows.count(), 8);
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth > innerWidth + 1,
      ),
      false,
    );
    assert.equal(
      await page
        .locator(".plScroll")
        .evaluate((e) => e.scrollWidth > e.clientWidth + 2),
      false,
    );

    for (const [place, expected] of [
      ["орёл", "17:30"],
      ["Санкт Петер", "17:30"],
      ["Иркутск", "21:40"],
      ["кЫзыл", ""],
    ]) {
      await search.fill(place);
      assert.equal(await rows.count(), expected ? 1 : 0);
      if (expected)
        assert.equal(await rows.locator("td").last().innerText(), expected);
      else
        assert.match(
          await page.locator(".plSubmission").getByRole("status").innerText(),
          /такого города нет/,
        );
    }
    await page.getByRole("button", { name: "Задать вопрос" }).click();
    await panel.getByRole("button", { name: /Какая ставка у Точки/ }).click();
    await panel.getByText(/Модель не вызывалась/).waitFor();
    await panel.getByText(/Учебный пример · 30 дней/).waitFor();
    assert.equal(
      await panel
        .getByRole("link", { name: /Ставки по срокам/ })
        .getAttribute("href"),
      "https://example.invalid/demo",
    );
    await panel.getByRole("button", { name: "Открыть копию в Радаре" }).click();
    await grid.waitFor();
    await panel.getByRole("button", { name: "Закрыть" }).click();
    await panel.getByText(/Учебный пример · 30 дней/).waitFor();
    const question = panel.getByPlaceholder("Спросите о тарифах или новостях");
    await question.fill(
      "До скольки принимают заявки на депозит Райффайзенбанка в Иркутске?",
    );
    await panel.getByText(/Предыдущий ответ на вопрос/).waitFor();
    await panel.getByRole("button", { name: "Спросить", exact: true }).click();
    await panel.getByText(/Учебное время приёма/).waitFor();
    assert.equal(
      await panel
        .getByRole("link", { name: /Срок подачи заявки/ })
        .getAttribute("href"),
      "https://example.invalid/sheet.pdf",
    );
    assert.equal(
      await panel.getByText(/Открыть копию в Радаре|Предыдущий ответ/).count(),
      0,
    );
    assert.equal(
      await panel.evaluate((e) => e.scrollWidth > e.clientWidth + 2),
      false,
    );
    await panel
      .getByRole("button", { name: /Источники и статус проверки/ })
      .click();
    await page.getByText("sources/demo").waitFor();
    assert.equal(await page.locator("dialog").count(), 0);
    assert.deepEqual(issues, []);
    console.log(width, "passed without network");
    await ctx.close();
  }
} finally {
  await browser.close();
}
