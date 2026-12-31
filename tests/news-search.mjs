import assert from "node:assert/strict";
import { choose } from "./select-helper.mjs";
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
              ".newsFilters, .newsSearch, .newsMatchSummary, .newsPage, .story, .newsMonitor, .siteDraft",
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
    const monitor = page.locator(".newsMonitor");
    const preview = monitor.locator("summary");
    const save = monitor.getByRole("button", {
      name: "Сохранить личный черновик",
    });
    assert.equal(await monitor.count(), 0);
    await page.evaluate(() => window.previewDrafts());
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
    await preview.click();
    await monitor
      .getByText(/Проверки начнутся после подтверждения расписания/)
      .waitFor();
    assert.equal(await page.evaluate(() => window.drafts.length), 0);
    await preview.click();
    await query("старая версия");
    await page
      .getByRole("alert")
      .filter({ hasText: "не поддерживает поиск" })
      .waitFor();
    assert.equal(await records.count(), 0);
    assert.equal(await monitor.count(), 0);
    await query("задержка");
    await query("пусто");
    await stats
      .getByText(/в сохранённых публикациях такой фразы нет/i)
      .waitFor();
    await page.waitForTimeout(160);
    assert.equal(await records.count(), 0);
    await query("« — »");
    await stats.getByText(/во всей ленте/).waitFor();
    assert.equal(await monitor.count(), 0);
    await query("д".repeat(160));
    await stats.getByText(/во всей ленте/).waitFor();
    await preview.click();
    await monitor.getByText(/Фраза целиком/).waitFor();
    await fits();
    await search.press("Escape");
    await records.getByText("Условия обслуживания", { exact: true }).waitFor();
    assert.equal(await stats.count(), 0);
    assert.equal(await search.inputValue(), "");
    await search.fill("незавершённый запрос");
    await page.getByRole("button", { name: "Сбросить", exact: true }).click();
    assert.equal(await search.inputValue(), "");
    await fits();
    await choose(page, "Тематика", "Партнёрства");
    await choose(page, "Направление новости", "Срочные депозиты");
    await page.getByLabel("Банки", { exact: true }).click();
    await page.getByRole("option", { name: "ВТБ", exact: true }).click();
    if (width < 720)
      await page
        .getByRole("button", { name: "Применить", exact: true })
        .click();
    else await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "7 дней", exact: true }).click();
    await query("новый партнёр");
    await preview.click();
    await monitor.getByText(/Партнёрства · Срочные депозиты · ВТБ/).waitFor();
    await monitor.getByText(/без ограничения по дате/).waitFor();
    await fits();
    if (process.env.PREVIEW)
      await page.screenshot({
        path: ".local/reports/news-draft-" + width + ".png",
        fullPage: true,
      });
    await save.click();
    await monitor.getByRole("alert").waitFor();
    assert.deepEqual(await page.evaluate(() => window.opened), []);
    await save.click();
    await page.waitForFunction(() => window.opened.length === 1);
    const [one, two] = await page.evaluate(() => window.drafts);
    assert.deepEqual(one, two);
    assert.ok(one.requestId && one.requestId.length <= 64);
    assert.equal(one.action, "draft");
    assert.equal(one.team, undefined);
    assert.deepEqual(one.task, {
      title: "Market Watch · «новый партнёр»",
      goal: "Находи публикации и обновления по сохранённым фильтрам Market Watch.",
      banks: ["vtb"],
      products: ["deposit"],
      sources: ["news"],
      newsFilter: { phrase: "новый партнёр", topic: "partnership" },
      when: { kind: "event", interval: 60 },
      condition: { kind: "news" },
      steps: 1,
    });
    assert.deepEqual(await page.evaluate(() => window.opened), [
      "tasks?task=" + "a".repeat(32),
    ]);
    await query("другой запрос");
    await preview.click();
    await page.evaluate(() => {
      window.deferDraft = true;
    });
    await save.evaluate((b) => {
      b.click();
      b.click();
    });
    await page.waitForFunction(() => !!window.resolveDraft);
    await query("пусто");
    await stats
      .getByText(/в сохранённых публикациях такой фразы нет/i)
      .waitFor();
    await page.evaluate(() => window.resolveDraft());
    assert.equal(await page.evaluate(() => window.drafts.length), 3);
    assert.equal(await page.evaluate(() => window.opened.length), 1);
    assert.notEqual(
      await page.evaluate(() => window.drafts[2].requestId),
      one.requestId,
    );
  },
);
