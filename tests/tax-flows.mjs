import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
await offlineFixture(
  "tests/tax-flows-example.jsx",
  [320, 390, 768, 1440],
  async (page, width) => {
    const add = page.getByRole("button", {
      name: "Добавить операцию",
      exact: true,
    });
    const tax = page.getByRole("checkbox", { name: "Налоговая копилка" });
    const open = page.getByLabel("Остаток на расчётном счёте");
    const draft = page.getByRole("button", { name: "Сохранить черновик" });
    const go = page.getByRole("button", { name: /Подтвердить и запустить/ });
    const saved = async () =>
      JSON.parse(await page.locator("output").textContent());
    const row = (n) =>
      page.getByRole("group", { name: "Операция " + n, exact: true });
    const fits = async () => {
      const deltas = await page
        .locator("html, .taskEditor,.taskMovement,.taxPlan")
        .evaluateAll((xs) => xs.map((x) => x.scrollWidth - x.clientWidth));
      assert(
        deltas.length > 2 && deltas.every((d) => d <= 1),
        width + " · " + deltas,
      );
    };
    await add.waitFor();
    assert.equal(await saved(), null);
    assert.match(
      await page.locator(".taskCash").innerText(),
      /Начальный остаток/,
    );
    await add.click();
    await open.fill("0");
    await draft.click();
    assert.equal(await saved(), null);
    await row(1).getByLabel("Сумма").fill("120000.25");
    await add.click();
    await row(2).getByLabel("Вид операции").selectOption("expense");
    await row(2).getByLabel("Сумма").fill("90000");
    await row(2).getByRole("button", { name: "Сдвинуть выше" }).click();
    assert.equal(
      await row(1).getByLabel("Вид операции").inputValue(),
      "expense",
    );
    await row(2).getByRole("button", { name: "Сдвинуть выше" }).click();
    await row(2).getByLabel("Дней с начала").fill("31");
    assert.ok((await draft.isDisabled()) && (await go.isDisabled()));
    await row(2).getByLabel("Дней с начала").fill("3");
    await page.getByLabel("Дата расчёта").fill("2026-12-31");
    assert.match(await row(2).innerText(), /03\.01\.2027/);
    await fits();
    await tax.uncheck();
    assert.ok((await draft.isDisabled()) && (await go.isDisabled()));
    assert.equal(await page.locator(".taskMovement").count(), 2);
    await tax.check();
    await page
      .locator("summary", { hasText: "Источники и инструменты" })
      .click();
    await page
      .getByRole("checkbox", { name: "Публикации", exact: true })
      .check();
    assert.ok((await draft.isDisabled()) && (await go.isDisabled()));
    await page
      .getByRole("checkbox", { name: "Расчёт накоплений", exact: true })
      .check();
    await draft.click();
    const snapshot = await saved();
    assert.equal(snapshot?.action, "draft");
    assert.equal(snapshot.team, "team");
    assert.equal(snapshot.task.terms.amount, "0");
    assert.deepEqual(snapshot.task.terms.tax_flows, [
      { offset: 0, kind: "sales", amount: "120000.25" },
      { offset: 3, kind: "expense", amount: "90000" },
    ]);
    await page.locator(".taxPlan summary").click();
    const plan = (await page.locator(".taxPlan").innerText()).replace(
      /\s+/g,
      " ",
    );
    assert.match(plan, /31\.12\.2026 · Выручка · 120 000,25 RUB/);
    assert.match(plan, /03\.01\.2027 · Расход · 90 000 RUB/);
    await fits();
    await row(1).getByRole("button", { name: "Удалить операцию" }).click();
    assert.equal(
      await row(1).getByLabel("Вид операции").inputValue(),
      "expense",
    );
    await row(1).getByRole("button", { name: "Удалить операцию" }).click();
    assert.equal(await open.getAttribute("min"), "0.01");
    await draft.click();
    assert.deepEqual(await saved(), snapshot);
  },
);
