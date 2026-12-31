import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";

await offlineFixture(
  "tests/live-sweep-example.jsx",
  [320, 390, 820, 1440],
  async (page, width) => {
    const monitor = page.getByRole("region", { name: "Состояние мониторинга" });
    const panel = page.locator("dialog");
    const status = monitor.getByRole("progressbar");
    const click = (name) =>
      page.getByRole("button", { name, exact: true }).click();
    const show = async () => {
      await click("Работа агента");
      await panel.waitFor();
      const text = await panel.innerText();
      assert.doesNotMatch(text, /Последняя отметка задания/);
      assert.equal(
        await panel
          .locator(".sweepProgress")
          .evaluateAll((nodes) =>
            nodes.every((node) => node.scrollWidth <= node.clientWidth + 1),
          ),
        true,
      );
      await page.keyboard.press("Escape");
      await panel.waitFor({ state: "detached" });
      return text;
    };
    const baseline = await monitor.innerText();
    assert.match(baseline, /8 из 23/);
    assert.match(baseline, /Обход идёт 26 мин/);
    assert.match(baseline, /1 ч 1 мин и завершился с пропусками/);
    assert.match(baseline, /Загрузка из этого источника с/);
    assert.match(baseline, /Шаг 7 .*34 с/);
    assert.doesNotMatch(baseline, /1 из 2\b|41 из 47/);
    assert.equal(await status.getAttribute("max"), "23");
    assert.equal(await status.getAttribute("value"), "8");
    assert.equal(
      await monitor
        .locator(".sweepProgress")
        .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
      true,
    );
    assert.equal(
      await page.evaluate(() => document.documentElement.scrollWidth),
      width,
    );
    const details = await show();
    assert.match(details, /41 из 47/);
    assert.match(details, /Ошибки\s*2/);
    assert.match(details, /Отложено\s*1/);
    assert.match(details, /Без отметки\s*3/);
    await click("Первые секунды");
    assert.equal(await status.getAttribute("value"), "0");
    assert.match(await show(), /после первой завершённой проверки/);
    assert.doesNotMatch(await monitor.innerText(), /прошлый обход/i);
    await click("Подведение итогов");
    assert.match(await show(), /Все банки и ленты обработаны/);
    await click("Частичный архив");
    const partial = await show();
    assert.match(partial, /нет полной разбивки/);
    assert.doesNotMatch(partial, /Обход идёт|41 из 47/);
    await click("Старая версия");
    assert.equal(await status.count(), 0);
    assert.match(await monitor.innerText(), /1 из 2\b/);
    await click("Нет связи");
    assert.equal(await status.count(), 0);
    assert.doesNotMatch(await monitor.innerText(), /Шаг 7|8 из 23|1 из 2\b/);
    assert.match(await show(), /Не удалось обновить список заданий/);
    await click("Завершено");
    assert.equal(await status.count(), 0);
    const idle = await show();
    assert.match(idle, /Активных заданий нет/);
    assert.doesNotMatch(idle, /Шаг 7|Сбор документов|41 из 47/);
  },
);
