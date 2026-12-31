import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
await offlineFixture(
  "tests/book-gap-example.jsx",
  [320, 390, 768, 1440],
  async (page) => {
    const buttons = page.locator("button.gapButton");
    const modal = page.locator("dialog");
    const open = async (i) => {
      await buttons.nth(i).click();
      await modal.waitFor();
      const w = await modal.evaluate((el) =>
        [el, ...el.querySelectorAll(".sheet,.bookGapNote")].map(
          (item) => item.scrollWidth - item.clientWidth,
        ),
      );
      assert.ok(
        w.every((v) => v <= 1),
        String(w),
      );
      const text = (await modal.innerText()).replace(/\s+/g, " ");
      assert.doesNotMatch(text, /Invalid Date|undefined|NaN|null/);
      return text;
    };
    const close = async () => {
      await modal.getByRole("button", { name: "Закрыть" }).click();
      await modal.waitFor({ state: "detached" });
    };
    await buttons.first().waitFor();
    assert.equal(await buttons.count(), 9);
    assert.match(
      await buttons.first().getAttribute("aria-label"),
      /Нет свежей проверки/,
    );
    assert.match(await open(0), /Последний обход банка был 30\.12\.2026/);
    await modal.getByRole("button", { name: "Источники банка" }).click();
    assert.equal(await page.locator("output").innerText(), "sources demo");
    assert.match(await open(1), /подтверждения/);
    await close();
    assert.match(await open(2), /только за текущий день/);
    await close();
    for (const i of [3, 6, 7, 8]) {
      assert.match(await open(i), /Нет ставки/);
      assert.equal(await modal.locator(".bookGapNote").count(), 0);
      await close();
    }
    assert.match(await open(4), /Спор/);
    await close();
    assert.match(await open(5), /Нет в пакете/);
    await close();
  },
);
