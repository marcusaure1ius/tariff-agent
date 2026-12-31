import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";

await offlineFixture(
  "tests/news-search-example.jsx",
  [320, 390, 768, 1440],
  async (page, width) => {
    const search = page.getByRole("textbox", {
      name: "Поиск в архиве Market Watch",
    });
    const stats = page.locator(".newsMatchSummary");
    const records = page.locator(".newsPage .story");
    const query = async (text) => {
      await search.fill(text);
      await search.press("Enter");
    };
    const fits = async () =>
      assert.equal(
        await page.evaluate(() =>
          [
            document.documentElement,
            ...document.querySelectorAll(
              ".newsFilters, .newsSearch, .newsMatchSummary, .newsPage, .story",
            ),
          ].some((x) => x.scrollWidth > x.clientWidth + 2),
        ),
        false,
      );
    await search.waitFor();
    const assertInline = async () =>
      assert.ok(
        await page.evaluate(() => {
          const button = document
            .querySelector(".searchNewsSubmit")
            .getBoundingClientRect();
          const input = document
            .querySelector(".newsSearch input")
            .getBoundingClientRect();
          return (
            Math.abs(input.top - button.top) < 5 &&
            button.left > input.left &&
            input.width > 100
          );
        }),
      );
    await assertInline();
    const q = "Изменения в тарифах";
    await query("  " + q + " ");
    await stats.getByText("Тематика · 2", { exact: true }).waitFor();
    assert.equal(await records.count(), 0);
    assert.equal(await search.inputValue(), q);
    await assertInline();
    await fits();
    if (process.env.PREVIEW)
      await page.screenshot({
        path: ".local/reports/news-search-" + width + ".png",
        fullPage: true,
      });
    await stats
      .getByRole("button", { name: "Показать все совпадения" })
      .click();
    await records.getByText("Совпадение в заголовке").waitFor();
    assert.equal(await search.inputValue(), q);
    assert.equal(await stats.getByRole("button").count(), 0);
    await page
      .getByRole("button", { name: "Показать ещё", exact: true })
      .click();
    await page.getByText("Совпадение в описании").waitFor();
    assert.equal(await records.count(), 2);
    await fits();
    await query("пусто");
    await stats
      .getByText(/в сохранённых публикациях такой фразы нет/i)
      .waitFor();
    assert.equal(await records.count(), 0);
    await query("старая версия");
    await page
      .getByRole("alert")
      .filter({ hasText: "не поддерживает поиск" })
      .waitFor();
    assert.equal(await records.count(), 0);
    await query("задержка");
    await query("пусто");
    await stats
      .getByText(/в сохранённых публикациях такой фразы нет/i)
      .waitFor();
    await page.waitForTimeout(160);
    assert.equal(await records.count(), 0);
    await query("д".repeat(160));
    await stats.getByText(/во всей ленте/).waitFor();
    await fits();
    await search.press("Escape");
    await records.getByText("Условия обслуживания", { exact: true }).waitFor();
    assert.equal(await stats.count(), 0);
    assert.equal(await search.inputValue(), "");
    await search.fill("незавершённый запрос");
    await page.getByRole("button", { name: "Сбросить", exact: true }).click();
    assert.equal(await search.inputValue(), "");
    await fits();
  },
);
