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
          [e, ...e.querySelectorAll(".sheet,.queueState,.extractStats")].every(
            (x) => x.scrollWidth <= x.clientWidth + 1,
          ),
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
      await cost.click();
      await dialog.getByText("Остаток лимита").waitFor();
      await size();
      if (allowed === null) assert.equal(await run.count(), 0);
      else assert.equal(await run.isEnabled(), allowed);
    }
  },
);
