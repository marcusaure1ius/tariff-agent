import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
await offlineFixture(
  "tests/rko-lines-example.jsx",
  [320, 390, 768, 1440],
  async (page, width) => {
    const plan = page.getByLabel("Пакет РКО");
    const table = page.getByRole("table");
    const excerpt = page.locator(".termsText");
    const mark = excerpt.locator("mark");
    const navigation = page.getByRole("button", {
      name: "Переключить редакцию",
    });
    const visible = async () =>
      assert.ok(
        await page.evaluate(
          () =>
            document.documentElement.scrollWidth <= window.innerWidth + 1 &&
            Array.from(document.querySelectorAll("table,pre")).every(
              (e) => e.scrollWidth <= e.clientWidth + 1,
            ),
        ),
        String(width),
      );
    await plan.waitFor();
    const raw = await excerpt.textContent();
    assert.equal(await table.count(), 2);
    const values = page.locator(".pageQuotedValue");
    assert.equal(await values.count(), 12);
    assert.ok(
      await values.evaluateAll((nodes) =>
        nodes.every(
          (n) =>
            n.offsetHeight < parseFloat(getComputedStyle(n).lineHeight) * 1.5,
        ),
      ),
    );
    await visible();
    await plan.selectOption("Профессиональный");
    assert.equal(await table.count(), 1);
    assert.doesNotMatch(await table.innerText(), /250 000/);
    const jump = page.getByRole("button", { name: /Строки 65–67/ });
    await jump.focus();
    await page.keyboard.press("Enter");
    await mark.waitFor();
    assert.equal(
      await mark.textContent(),
      raw.split("\n").slice(64, 67).join("\n"),
    );
    assert.equal(await excerpt.textContent(), raw);
    assert.ok(
      await mark.evaluate((e) => {
        const r = e.getBoundingClientRect(),
          p = e.parentElement.getBoundingClientRect();
        return (
          document.activeElement === e &&
          r.bottom <= Math.min(p.bottom, innerHeight) + 1 &&
          r.top >= Math.max(p.top, 0) - 1
        );
      }),
    );
    await visible();
    await page.getByRole("button", { name: "К таблице" }).click();
    assert.ok(await jump.evaluate((e) => document.activeElement === e));
    assert.equal(await mark.count(), 0);
    assert.equal(await plan.inputValue(), "Профессиональный");
    await plan.selectOption("");
    await page.getByRole("button", { name: /Строки 2–3/ }).click();
    assert.equal(
      await mark.textContent(),
      raw.split("\n").slice(1, 3).join("\n"),
    );
    await navigation.click();
    assert.equal(await excerpt.textContent(), "Без проверенного блока");
    assert.equal(await table.count(), 0);
    assert.equal(await plan.count(), 0);
    await navigation.click();
    assert.equal(await plan.inputValue(), "");
    assert.equal(await table.count(), 2);
    assert.equal(await mark.count(), 0);
    await visible();
    const chosen = async () =>
      JSON.parse(await page.locator("output").textContent());
    await page.getByRole("button", { name: "Открыть пакет в архиве" }).click();
    assert.deepEqual(await chosen(), {
      type: "official",
      id: "8".repeat(32),
      initialPlan: "Профессиональный",
    });
    assert.equal(await plan.inputValue(), "Профессиональный");
    assert.equal(await table.count(), 1);
    await jump.click();
    assert.equal(
      await mark.textContent(),
      raw.split("\n").slice(64, 67).join("\n"),
    );
    await page.getByRole("button", { name: "Сравнить редакции" }).click();
    assert.deepEqual(await chosen(), { type: "official", id: "8".repeat(32) });
    assert.equal(await plan.inputValue(), "");
    assert.equal(await table.count(), 2);
    assert.equal(await mark.count(), 0);
    await visible();
  },
);
console.log(
  "РКО · 4 ширины, фильтр, две ссылки, три строки, возврат и смена редакции",
);
