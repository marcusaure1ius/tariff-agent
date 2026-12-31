import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";

await offlineFixture(
  "tests/site-example.jsx",
  [390, 320, 1440],
  async (page) => {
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
    for (const [phrase, amount] of [
      ["айДепозит 750 тыс. ₽ на 21 день", "8,71% → 8,76%"],
      ["айДепозит 1 миллион 21 день", "Совпадений 2"],
      ["айДепозит 1 000 000,01 ₽ на 21 день", "8,84% → 8,87%"],
      ["айДепозит 2,1 млн 21 день", "8,84% → 8,87%"],
      ["айДепозит 499 999,99 ₽ на 21 день", ""],
      ["айДепозит 500 000 ₽ на 31 день", ""],
      ["айДепозит 200 тыс. ₽ на 45 дней", ""],
      ["айДепозит 2 млн ₽ на сутки", ""],
      ["айДепозит от 2 млн ₽ на 45 дней", ""],
      ["айДепозит на 750 тыс. ₽ на 21дн.", "8,71% → 8,76%"],
      ["айДепозит на 2 млн ₽ на 45 суток", "9,14% → 9,27%"],
      ["айДепозит 2 млн ₽ на 45 дней", "9,14% → 9,27%"],
    ]) {
      await q.fill(phrase);
      assert.equal(
        await page.locator(".webNote").count(),
        amount ? 1 : 0,
        phrase,
      );
      if (amount)
        assert.ok(
          (await page.locator(".webAmounts").innerText()).includes(amount),
          phrase,
        );
    }
    await page.locator(".webNote").click();
    await grid.waitFor();
    const chosen = grid.locator("article").first();
    await chosen.locator(".pageSearchHit").waitFor();
    assert.match(
      await chosen.innerText(),
      /айДепозит · 31–90 дней · 1–10 млн ₽/,
    );
    assert.equal(await grid.locator("article").count(), 3);
    assert.equal(
      await panel.evaluate((el) => el.scrollWidth > el.clientWidth + 2),
      false,
    );
    await panel.getByRole("button", { name: "Закрыть" }).click();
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
    await panel.getByRole("button", { name: /Какая ставка у Точки/ }).waitFor();
    const saved = await panel
      .getByRole("button", { name: /айДепозиту/ })
      .innerText();
    await panel.getByRole("button", { name: /налоговая копилка/ }).click();
    await panel
      .getByText(/Отчисления зависят от предстоящих платежей/)
      .waitFor();
    assert.equal(await panel.getByRole("link").count(), 2);
    assert.equal(await panel.getByText(/Открыть копию в Радаре/).count(), 1);
    await panel.getByText(/Модель не вызывалась/).waitFor();
    await panel.getByText(/Открыть копию в Радаре/).click();
    await grid.waitFor();
    await panel.getByRole("button", { name: "Закрыть" }).click();
    await panel.getByText(/Отчисления зависят/).waitFor();
    const edit = panel.getByPlaceholder("Спросите о тарифах или новостях");
    await edit.fill("Ставка по накопительному счёту тестового банка?");
    await panel.getByRole("button", { name: "Спросить", exact: true }).click();
    const proof = panel.locator("details.answerProof");
    await proof.locator("summary").waitFor();
    assert.equal(await proof.locator("blockquote").first().isVisible(), false);
    await proof.locator("summary").focus();
    await page.keyboard.press("Enter");
    await proof.locator("blockquote").first().waitFor();
    assert.equal(await proof.locator("blockquote").count(), 2);
    assert.match(await proof.innerText(), /Таблица входящих остатков/);
    assert.match(await proof.innerText(), /<em>Сноска<\/em>/);
    assert.match(await proof.innerText(), /годовых…/);
    assert.equal(await proof.locator("em").count(), 0);
    assert.equal(
      await proof.evaluate((e) => e.scrollWidth > e.clientWidth + 1),
      false,
    );
    await edit.fill(saved);
    await panel.getByText(/Предыдущий ответ/).waitFor();
    await panel.getByRole("button", { name: "Спросить", exact: true }).click();
    await panel.getByText(/Учебная сумма · 750 000/).waitFor();
    assert.equal(await panel.locator("details.answerProof").count(), 0);
    await panel
      .getByRole("link", { name: /айДепозит · ставки по суммам/ })
      .waitFor();
    assert.equal(await panel.getByText(/Открыть копию в Радаре/).count(), 1);
    const byName = panel.getByPlaceholder("Спросите о тарифах или новостях");
    await byName.fill("Какая ставка у Точки по «Универсальному+» на 30 дней?");
    await panel.getByRole("button", { name: "Спросить", exact: true }).click();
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
  },
);
