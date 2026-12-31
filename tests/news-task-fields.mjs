import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
await offlineFixture(
  "tests/news-fields-example.jsx",
  [320, 390, 768, 1440],
  async (page) => {
    const filter = page.getByLabel("Тематика публикаций");
    const phrase = page.getByLabel("Фраза в ленте");
    const save = page.getByRole("button", {
      name: "Сохранить черновик",
      exact: true,
    });
    await filter.waitFor();
    assert.equal(await filter.locator("option").count(), 10);
    assert.equal(await filter.inputValue(), "innovation");
    assert.equal(await phrase.inputValue(), "Расчёт налога");
    assert.equal(
      await page
        .getByText("Остаток на расчётном счёте", { exact: true })
        .count(),
      0,
    );
    assert.equal(
      await page.getByLabel("Фраза в документах", { exact: false }).count(),
      0,
    );
    await filter.selectOption("partnership");
    await phrase.fill("Отложенный платёж");
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 2,
      ),
      true,
    );
    await save.click();
    const read = async () =>
      JSON.parse(await page.locator("output").textContent());
    const item = await read();
    assert.equal(item.action, "draft");
    assert.equal(item.team, "team");
    assert.deepEqual(item.task.newsFilter, {
      topic: "partnership",
      phrase: "Отложенный платёж",
    });
    assert.deepEqual(item.task.banks, ["tbank"]);
    assert.deepEqual(item.task.sources, ["news"]);
    assert.equal(item.task.condition.kind, "news");
    await page
      .getByRole("button", { name: "Убрать фильтры Market Watch" })
      .click();
    await save.click();
    assert.equal((await read()).task.newsFilter, null);
    await page
      .getByRole("button", { name: "Настроить фильтры Market Watch" })
      .click();
    assert.equal(await filter.inputValue(), "all");
    assert.equal(await phrase.inputValue(), "");
  },
);
