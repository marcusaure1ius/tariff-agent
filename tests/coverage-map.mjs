import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
import { choose } from "./select-helper.mjs";
import { blankCoverage, coverageView } from "../src/coverage.js";

const partial = {
  bank: "demo",
  bankName: "Образец",
  product: "tax",
  status: "failed",
  sources: [],
  complete: false,
  comparable: false,
  archive: {},
  notice: null,
};
for (const [state, n] of Object.entries({
  issue: 1,
  failed: 1,
  missing: 1,
  unknown: 0,
  eligible: 0,
  direct: 0,
  notice: 0,
  finished: 0,
  unfinished: 1,
})) {
  assert.equal(coverageView([partial], { ...blankCoverage, state }).count, n);
}

await offlineFixture(
  "tests/coverage-example.jsx",
  [1440, 390, 320, 768],
  async (page, width) => {
    const map = page.locator(".coverageMap");
    const search = map.getByRole("searchbox", { name: "Поиск банка" });
    const cells = map.locator("tbody td button");
    const stats = async (n, ...counts) => {
      await map.locator(".savCounts").waitFor();
      const values = await map.locator("[data-count] strong").allTextContents();
      assert.deepEqual(
        values,
        counts.map((x) => (n ? x + " из " + n : "—")),
      );
      assert.equal(
        await map.locator("tbody td button:not(.mutedCell)").count(),
        n,
      );
      assert.equal(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 1,
        ),
        true,
      );
    };
    await stats(20, 15, 9, 3, 6, 3);
    const cropped = () =>
      map.locator(".savFilters .select").evaluateAll((elements) =>
        elements.flatMap((el) =>
          Array.from(el.querySelectorAll("*"))
            .filter(
              (x) =>
                x.clientWidth &&
                x.scrollWidth > x.clientWidth + 1 &&
                getComputedStyle(x).textOverflow === "ellipsis",
            )
            .map((x) => [x.textContent, x.scrollWidth - x.clientWidth]),
        ),
      );
    assert.deepEqual(await cropped(), []);
    if (process.env.COVERAGE_PREVIEW === "yes")
      await page.screenshot({
        path: ".local/reports/coverage-" + width + ".png",
      });
    assert.equal(await cells.count(), 20);
    const older = cells.filter({ hasText: "Устарело" });
    assert.match(await older.locator("small").innerText(), /31 дек.*2025/);
    assert.match(await older.getAttribute("aria-label"), /2025.*02:15 МСК/);
    assert.doesNotMatch(
      await cells.first().locator("small").innerText(),
      /2026/,
    );
    if (width < 450) {
      const row = await cells.first().boundingBox();
      assert.ok(row.y + row.height <= page.viewportSize().height);
    }
    await search.fill("озерный");
    await stats(5, 5, 3, 1, 2, 0);
    await search.fill("севЕР БАНК");
    await stats(5, 3, 2, 0, 1, 1);
    await search.fill("нет совпадений");
    await stats(0, 0, 0, 0, 0, 0);
    await map.getByText("Очистить фильтры").click();
    await stats(20, 15, 9, 3, 6, 3);
    await choose(page, "Продукт", "Овернайт");
    await stats(4, 3, 1, 1, 1, 2);
    assert.equal(
      await map
        .locator(".savGrid")
        .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
      true,
    );
    await choose(page, "Статус", "Справочные условия");
    await stats(1, 1, 0, 1, 0, 1);
    assert.deepEqual(await cropped(), []);
    await cells.filter({ hasText: "Справочные условия" }).click();
    const panel = page.locator(".savPanel");
    await panel.getByText("Учебные условия без ставки.").waitFor();
    await panel.getByText("Открыть сценарий", { exact: true }).click();
    await page.locator(".plDesk").waitFor();
    await page.locator(".plTabs").getByText("Карта условий").click();
    await stats(1, 1, 0, 1, 0, 1);
    await choose(page, "Статус", "Ошибки проверки");
    await stats(2, 2, 0, 1, 0, 2);
    await choose(page, "Продукт", "Все продукты");
    await stats(3, 3, 0, 1, 0, 3);
    assert.equal(await cells.count(), 15);
    await map.getByText("Серые ячейки вне фильтра").waitFor();
    await choose(page, "Статус", "Нет прямого источника");
    await stats(5, 0, 0, 0, 0, 0);
    await map.getByText("Сбросить", { exact: true }).click();
    await stats(20, 15, 9, 3, 6, 3);
    await page.getByText("Источники Севера").click();
    await stats(5, 3, 2, 0, 1, 1);
    assert.equal(await search.inputValue(), "Север-Банк");
    await search.fill("");
    await stats(20, 15, 9, 3, 6, 3);
  },
);
