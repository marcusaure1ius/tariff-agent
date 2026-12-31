import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
await offlineFixture(
  "tests/queue-example.jsx",
  [320, 390, 768, 1440],
  async (page) => {
    const dialog = page.getByRole("dialog");
    const status = page.locator(".queueState");
    const text = async (el) =>
      (await el.innerText()).replace(/\s+/g, " ").trim();
    const size = async () => {
      assert.doesNotMatch(await text(dialog), /undefined|null|NaN|Infinity/);
      assert.ok(
        await dialog.evaluate((e) =>
          [
            e,
            ...e.querySelectorAll(
              ".sheet,.queueState,.extractStats,.extractionResult",
            ),
          ].every((x) => x.scrollWidth <= x.clientWidth + 1),
        ),
      );
    };
    const show = async (name) => {
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name, exact: true }).click();
      await status.waitFor();
    };
    await dialog.waitFor();
    assert.match(await text(dialog), /в чате подключена языковая модель/);
    assert.match(await text(status), /выключен.*нет ключа Polza.ai/);
    assert.match(
      await text(status),
      /В очереди программы · 14 003. Вопросов эксперту · 3/,
    );
    assert.equal(await status.locator("dd").count(), 3);
    const cost = page.getByRole("button", { name: /Очередь и расходы/ });
    const run = page.getByRole("button", {
      name: "Запустить разбор документов",
    });
    await size();
    await cost.click();
    assert.ok(await run.isDisabled());
    assert.match(await text(dialog), /После трёх ошибок/);
    await size();
    for (const [name, expected, allowed] of [
      ["Включено", /берёт до 240/, true],
      ["Нет расписания", /Плановый разбор остановлен/, true],
      [
        "Без плановой обработки",
        /При плановых проверках модель пропускает разбор/,
        true,
      ],
      ["Задержка", /Сигнал обработчика задерживается/, true],
      ["Весь лимит потрачен", /Дневной лимит исчерпан/, false],
      ["Пользователь", /Разбор моделью включён/, null],
      ["Нет бюджета", /Расходы на разбор отключены/, false],
      ["Агент без модели", /Разбор моделью включён/, true],
      ["Пустая очередь", /В очереди программы · 0/, false],
    ]) {
      await show(name);
      await size();
      assert.match(await text(status), expected);
      assert.equal(await status.locator(".extractionResult").count(), 0);
      await cost.click();
      await dialog.getByText("Остаток лимита").waitFor();
      await size();
      const report = dialog.locator(".extractionResult");
      if (name === "Включено") {
        const data = await text(report);
        assert.match(data, /Последний разбор документов.*09:37 МСК/);
        assert.match(data, /Остались задания с повторными ошибками/);
        assert.match(data, /до разбора · 3. После · 1 \(отложено 1\)/);
        assert.match(
          data,
          /Попыток с учётом повторов · 5. Завершено полностью · 1/,
        );
        assert.match(
          data,
          /Новых строк с условиями · 2. Из них подтверждено автоматически · 1/,
        );
        assert.match(
          data,
          /Отправлено на повтор · 2.*Отложено после ошибок · 1.*Разобрано не полностью · 1/,
        );
        assert.doesNotMatch(data, /Разделено|Пропущено/);
      } else assert.equal(await report.count(), 0);
      if (allowed === null) assert.equal(await run.count(), 0);
      else assert.equal(await run.isEnabled(), allowed);
    }
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Страницы документа" }).click();
    const evidence = page.getByRole("region", { name: "Чтение PDF" });
    assert.match(await text(evidence), /Разобрано · 1\. Частично · 1 PDF/);
    await evidence
      .getByRole("button", { name: "Частично прочитано · 1" })
      .click();
    assert.equal(await evidence.locator("article").count(), 1);
    assert.match(await text(evidence), /Прочитано частично · Документ/);
    assert.match(await text(evidence), /до следующей проверки — 24/);
    assert.doesNotMatch(
      await text(evidence),
      /Нет разобранных документов|Не загружено|Не разобрано/,
    );
    assert.ok(
      await evidence.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    );
  },
);
