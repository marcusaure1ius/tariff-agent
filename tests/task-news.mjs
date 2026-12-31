import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";

await offlineFixture(
  "tests/task-news-example.jsx",
  [320, 390, 768, 1440],
  async (page, width) => {
    const mode = (name) => page.locator('[data-mode="' + name + '"]');
    const button = (name) =>
      mode(name).getByRole("button", { name: "Только новые публикации" });
    const fits = async () =>
      assert.ok(
        await page.evaluate(() =>
          [
            document.documentElement,
            ...document.querySelectorAll(
              ".taskNews,.taskDelivery, .taskDelivery section,.rsSource",
            ),
          ].every((x) => x.scrollWidth <= x.clientWidth + 2),
        ),
      );
    await button("brief").waitFor();
    await fits();
    for (const name of ["brief", "report", "table", "many"]) {
      const box = mode(name);
      const toggle = button(name);
      assert.equal(await toggle.getAttribute("aria-pressed"), "false");
      const n = name === "many" ? 12 : 3;
      if (name === "many") assert.match(await box.innerText(), /12 из 17/);
      else {
        assert.match(await box.innerText(), /Ведение счёта/);
        assert.match(await box.innerText(), /Изменения в тарифах/);
        assert.equal(
          await box.locator(".rsDiscovery").count(),
          name === "table" ? 3 : 1,
        );
      }
      await toggle.focus();
      await page.keyboard.press("Enter");
      assert.equal(await toggle.getAttribute("aria-pressed"), "true");
      assert.equal(await box.locator(".rsDiscovery").count(), n);
      assert.doesNotMatch(await box.innerText(), /Ведение счёта|Уже знакомая/);
      assert.equal(await box.locator('a[href*="/press/"]').count(), n);
      if (name !== "table") {
        assert.match(await box.innerText(), /Опубликовано 15 дек/);
        assert.match(await box.innerText(), /Дата публикации неизвестна/);
        if (process.env.PREVIEW && name === "report")
          await box.screenshot({
            path: ".local/reports/news-task-" + width + ".png",
          });
      } else {
        assert.equal(await box.locator("tbody tr").count(), 3);
        assert.match(await box.innerText(), /2026-12-15/);
      }
      await fits();
      await page.keyboard.press("Space");
      assert.equal(await toggle.getAttribute("aria-pressed"), "false");
      if (name !== "many") assert.match(await box.innerText(), /Ведение счёта/);
    }
    assert.equal(await button("seen").count(), 0);
    assert.equal(await mode("seen").locator(".rsDiscovery").count(), 0);
    assert.match(await mode("seen").innerText(), /Уже знакомая/);
    for (const name of ["quote-brief", "quote-report", "quote-table"]) {
      const box = mode(name);
      const qFilter = box.getByRole("button", {
        name: "Только изменения расчёта",
      });
      await qFilter.waitFor();
      const deltas = box.locator(".rsQuoteMovement");
      assert.equal(await deltas.count(), name === "quote-table" ? 3 : 1);
      await qFilter.focus();
      await page.keyboard.press("Enter");
      assert.equal(await qFilter.getAttribute("aria-pressed"), "true");
      assert.equal(await deltas.count(), 3);
      const text = (await box.innerText())
        .replaceAll("\u00a0", " ")
        .replace(/\s+/gu, " ");
      for (const needle of [
        "10,5 % → 11 %",
        "1 064,05 ₽ → 1 115,25 ₽",
        "Место 2 → 1",
        "Впервые в сравнении задания",
        "7 % – 8,05 %",
        "1 240 CNY",
        "0 ₽ → 785 621 203 900,15 ₽",
      ])
        assert.ok(text.includes(needle), needle + " in " + text);
      assert.doesNotMatch(
        text,
        /Без изменений|С сайта|Уже знакомая|Изменения в тарифах/,
      );
      assert.equal(await box.locator("a[href*='/term/']").count(), 3);
      if (process.env.PREVIEW && name === "quote-report")
        await box.screenshot({
          path: ".local/reports/quotes-" + width + ".png",
        });
      await fits();
      await button(name).click();
      assert.equal(await deltas.count(), 0);
      assert.equal(await qFilter.getAttribute("aria-pressed"), "false");
      assert.equal(await button(name).getAttribute("aria-pressed"), "true");
      await button(name).click();
      assert.equal(await deltas.count(), name === "quote-table" ? 3 : 1);
      await fits();
    }
    for (const kind of ["rko-brief", "rko-table", "rko-report"]) {
      const box = mode(kind);
      const first = box.getByRole("button", {
        name: "Только новые изменения РКО",
      });
      const urls = box.locator('a[href^="/api/file/"]');
      await first.waitFor();
      assert.equal(
        await box.locator(".newRko").count(),
        kind === "rko-table" ? 14 : 1,
      );
      assert.equal(await urls.count(), kind === "rko-table" ? 28 : 2);
      assert.match(await box.innerText(), /Изменений РКО на сверке · 2/);
      await first.focus();
      await page.keyboard.press("Enter");
      assert.equal(await first.getAttribute("aria-pressed"), "true");
      assert.equal(await box.locator(".newRko").count(), 14);
      assert.equal(await urls.count(), 28);
      assert.equal(
        await urls.first().getAttribute("href"),
        "/api/file/" + "a".repeat(32) + "#page=5",
      );
      assert.equal(
        await urls.nth(1).getAttribute("href"),
        "/api/file/" + "b".repeat(32) + "#page=8",
      );
      assert.match(await box.innerText(), /Регионы · Казань, Омск/);
      assert.match(await box.innerText(), /Дата начала · 1 янв/);
      const primary = box
        .locator(kind === "rko-table" ? "tbody tr" : ".rsSource")
        .first();
      assert.equal(
        ((await primary.innerText()).match(/1 янв/g) || []).length,
        1,
      );
      assert.doesNotMatch(
        await box.innerText(),
        /Изменения в тарифах|Уже знакомая/,
      );
      if (process.env.PREVIEW && kind === "rko-report") {
        await box
          .locator(".rsSource")
          .first()
          .screenshot({ path: ".local/reports/rko-event-" + width + ".png" });
      }
      await fits();
      await button(kind).click();
      assert.equal(await first.getAttribute("aria-pressed"), "false");
      assert.equal(await urls.count(), 0);
      await fits();
    }
    for (const kind of ["active-brief", "active-table", "active-report"]) {
      const box = mode(kind);
      const toggle = box.getByRole("button", {
        name: "Только изменения действующих условий",
      });
      await toggle.waitFor();
      const rows = box.locator(".rateMovement");
      assert.equal(await rows.count(), kind === "active-table" ? 15 : 1);
      assert.equal(
        await box
          .locator('a[href*="invalid/../"],a[href*="/api/file/.."]')
          .count(),
        0,
      );
      assert.match(
        await box.innerText(),
        /Нет подтверждённых условий РКО · Второй банк/,
      );
      assert.match(await box.innerText(), /Не удалось повторно проверить · 2/);
      await toggle.focus();
      await page.keyboard.press("Space");
      assert.equal(await toggle.getAttribute("aria-pressed"), "true");
      assert.equal(await rows.count(), 15);
      assert.equal(await rows.locator("a").count(), 29);
      assert.match(await rows.first().innerText(), /20 ₽/);
      assert.match(await rows.first().innerText(), /25 ₽/);
      assert.match(
        await rows.nth(1).innerText(),
        /Ставка прежняя, условия изменились/,
      );
      assert.equal(await rows.nth(2).locator("a").count(), 1);
      assert.match(await rows.nth(2).innerText(), /Впервые в задании/);
      assert.match(await rows.last().innerText(), /Пакет 15/);
      assert.doesNotMatch(
        await box.innerText(),
        /Уже знакомая|Предварительный расчёт|Другой фрагмент|Пакет 18/,
      );
      assert.equal(
        await rows.first().locator("a").first().getAttribute("href"),
        "/api/file/" + "c".repeat(32) + "#page=19",
      );
      assert.equal(
        await rows.first().locator("a").last().getAttribute("href"),
        "/api/file/" + "d".repeat(32) + "#page=42",
      );
      if (process.env.PREVIEW && kind === "active-report")
        await box
          .locator(".rsSource")
          .first()
          .screenshot({ path: ".local/reports/active-rate-" + width + ".png" });
      await fits();
      await button(kind).click();
      assert.equal(await toggle.getAttribute("aria-pressed"), "false");
      assert.equal(await rows.count(), 0);
    }
    const bulk = mode("quote-bulk");
    await bulk.getByText(/Нет подтверждённого расчёта · Сбер/).waitFor();
    await bulk
      .getByRole("button", { name: "Только изменения расчёта" })
      .click();
    assert.equal(await bulk.locator(".rsQuoteMovement").count(), 20);
    await bulk.getByText("Вариант 20", { exact: true }).waitFor();
    assert.equal(await bulk.locator("a[href*='/term/']").count(), 20);
    await fits();
  },
);
