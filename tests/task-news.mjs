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
