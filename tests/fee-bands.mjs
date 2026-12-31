import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
const text = async (el) => (await el.innerText()).replace(/\s+/g, " ").trim();
const fits = async (page) => {
  const widths = await page
    .locator("dialog, .sheet, .feeBands")
    .evaluateAll((els) => els.map((el) => el.scrollWidth - el.clientWidth));
  assert(widths.length >= 2 && widths.every((v) => v <= 1), String(widths));
};
await offlineFixture(
  "tests/fee-bands-example.jsx",
  [320, 390, 768, 1440],
  async (page) => {
    const monthly = page.getByRole("table", {
      name: "Комиссия за переводы по частям суммы",
    });
    await monthly.waitFor();
    const rows = monthly.locator("tbody tr");
    assert.equal(await rows.count(), 4);
    assert.equal(await text(rows.nth(0)), "До 450 000 0 %");
    assert.equal(await text(rows.nth(1)), "Свыше 450 000 до 1 500 000 1,75 %");
    assert.equal(await text(rows.nth(3)), "Свыше 6 000 000 9 %");
    await fits(page);
    await page.getByText("Как агент подтвердил условие").click();
    await page.getByText(/границы объединённых ячеек/).waitFor();
    for (const [name, n] of [
      ["Лимиты и связанные строки", 7],
      ["Сноски", 8],
    ]) {
      const trigger = page.locator("summary", { hasText: name });
      await trigger.focus();
      await page.keyboard.press("Enter");
      const source = page.getByRole("link", { name: "Стр. " + n, exact: true });
      await source.waitFor();
      assert.equal(
        await source.getAttribute("href"),
        "/api/file/sample#page=" + n,
      );
    }
    await fits(page);
    await page.getByRole("button", { name: "Закрыть" }).click();
    await page.getByRole("button", { name: "Пример 2" }).click();
    const generic = page.getByRole("table", { name: "Комиссии по диапазонам" });
    await generic.waitFor();
    assert.match(
      await text(generic),
      /При подключённой подписке 0,5 % · от 3 CNY · до 25 CNY/,
    );
    assert.match(await text(generic), /От 500 5 CNY/);
    assert.doesNotMatch(await text(generic), /месяц|₽|Свыше/);
    await fits(page);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Пример 3" }).click();
    await page.getByText("0,25 %", { exact: true }).waitFor();
    assert.equal(await page.getByRole("table").count(), 0);
    await fits(page);
    await page.keyboard.press("Escape");
    const history = page.locator(".line.change");
    const focus = page.locator(".findingRate");
    for (const card of [history, focus]) {
      assert.equal(await card.locator(".bandEdit").count(), 2);
      assert.match(
        await text(card),
        /Свыше 450 000 до 1 500 000 ₽ 1 % → 1,75 % \+0,75 п\. п\./,
      );
      assert.match(
        await text(card),
        /Свыше 6 000 000 ₽ 9,4 % → 9 % −0,4 п\. п\./,
      );
      assert.doesNotMatch(await text(card), /По условиям|undefined|NaN/);
      assert.ok(await card.evaluate((e) => e.scrollWidth <= e.clientWidth + 1));
    }
    assert.match(await text(history), /Казань, Омск/);
    const oldLink = page.getByRole("link", { name: /Прежняя редакция/ });
    assert.equal(
      await oldLink.getAttribute("href"),
      "/api/file/earlier#page=5",
    );
    await history.click();
    await monthly.waitFor();
    assert.equal(await rows.count(), 4);
    assert.match(await text(rows.nth(1)), /1 % → 1,75 % \+0,75 п\. п\./);
    assert.match(await text(rows.nth(3)), /9,4 % → 9 % −0,4 п\. п\./);
    assert.equal(await text(rows.nth(0)), "До 450 000 0 %");
    await fits(page);
    await page.keyboard.press("Escape");
    await focus.focus();
    await page.keyboard.press("Enter");
    await monthly.waitFor();
    await fits(page);
  },
);
