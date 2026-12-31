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
    await page.keyboard.press("Escape");
    await page.getByText("Задать вопрос").click();
    const textbox = page.getByPlaceholder("Спросите о тарифах или новостях");
    const q = "Сообщи, если ставка превысит 2,5 %";
    await textbox.fill(q);
    await page.getByRole("button", { name: "Спросить", exact: true }).click();
    await monthly.waitFor();
    assert.equal(await text(monthly.locator("caption")), "«Опытный» · п. 4.2");
    assert.equal(await monthly.locator(".selectedBand").count(), 1);
    assert.match(await text(rows.nth(1)), /Диапазон из вопроса 1,75 %/);
    await page.locator(".answerProof summary").click();
    assert.match(
      await text(page.locator(".answerProof")),
      /Учебная тарифная шкала/,
    );
    assert.match(await text(page.locator(".siteDraft")), /800 000 ₽ в месяц/);
    await fits(page);
    const save = page.getByRole("button", {
      name: "Сохранить личный черновик",
    });
    await textbox.fill(q + "?");
    assert.ok(await save.isDisabled());
    await textbox.fill(q);
    await save.click();
    await textbox.waitFor({ state: "detached" });
    const saved = JSON.parse(await page.locator("output").textContent());
    assert.equal(saved.submissions.length, 1);
    const [op] = saved.submissions;
    assert.equal(op.action, "draft");
    assert.equal(op.team, undefined);
    assert.equal(op.task.condition.fee.monthly_rub, 800000);
    assert.equal(op.task.condition.threshold, "2.5");
    assert.equal(saved.path, "tasks?task=" + "a".repeat(32));
    await page.getByText("Задать вопрос").click();
    await textbox.fill("Ставка по депозиту на 30 дней");
    await textbox.press("Enter");
    await page.locator(".answerProof summary").click();
    const links = page.locator(".answerProof a");
    assert.equal(await links.count(), 2);
    assert.equal(
      await links.first().getAttribute("href"),
      "/api/file/" + "b".repeat(32) + "#page=15",
    );
    assert.equal(
      await links.last().getAttribute("href"),
      "/api/file/" + "b".repeat(32) + "#page=14",
    );
    await fits(page);
    await textbox.fill("Ставка по депозиту, повреждён документ");
    await textbox.press("Enter");
    await links.first().waitFor({ state: "detached" });
    assert.equal(await page.locator(".answerProof blockquote").count(), 3);
    assert.equal(await page.locator(".siteDraft").count(), 0);
    await fits(page);
  },
);
