import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
await offlineFixture(
  "tests/edition-task-example.jsx",
  [320, 390, 768, 1440],
  async (page, width) => {
    const bank = page.getByLabel("Банк и дата перехода");
    const balance = page.getByLabel("Остаток в рублях");
    const plan = page.getByLabel("Пакет при открытии");
    const approve = page.getByRole("button", {
      name: "Подтвердить расписание",
    });
    const draft = page.getByRole("button", { name: "Сохранить черновик" });
    const noOverflow = async () =>
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth + 1,
        ),
        "ширина " + width,
      );
    const saved = async () =>
      JSON.parse(await page.locator("output").textContent());
    await bank.waitFor();
    assert.equal(await saved(), null);
    assert.equal(await bank.inputValue(), "psb");
    assert.equal(await balance.inputValue(), "");
    assert.equal(await plan.count(), 0);
    assert.equal(await page.locator("input[type=url]").count(), 0);
    assert.doesNotMatch(
      await page.locator("main").innerText(),
      /Срок в днях|Средства для размещения|Источники и инструменты/,
    );
    await noOverflow();
    await draft.click();
    let result = await saved();
    assert.equal(result.action, "draft");
    assert.equal(result.task.edition.amount, null);
    assert.equal(result.team, null);
    assert.deepEqual(result.task.sources, ["placement"]);
    for (const invalid of [
      "0",
      "-300",
      "10000",
      "1 500 000,00",
      "1,321",
      "75%",
      "50 000 000 000 000 001",
    ]) {
      await balance.fill(invalid);
      assert.ok((await draft.isDisabled()) && (await approve.isDisabled()));
      assert.ok(await page.getByRole("alert").isVisible());
    }
    await bank.selectOption("delo");
    await plan.selectOption("ДелоПро");
    await balance.fill("50 000 000");
    assert.ok(await approve.isDisabled());
    assert.match(await page.getByRole("alert").innerText(), /границе/);
    await balance.fill("2 000 000,55");
    await page.getByLabel("Владелец").selectOption("sample");
    await noOverflow();
    await approve.click();
    result = await saved();
    assert.equal(result.team, "sample");
    assert.equal(result.action, "confirm");
    assert.equal(result.task.condition.kind, "changed");
    assert.deepEqual(result.task.edition, {
      bank: "delo",
      effective: "2027-01-01",
      amount: "2000000.55",
      package: "ДелоПро",
    });
    assert.deepEqual(result.task.banks, ["delo"]);
    assert.match(
      result.task.title,
      /Делобанк.*01.01.2027.*ДелоПро.*2 000 000,55/,
    );
    await bank.selectOption("psb");
    await balance.fill("");
    await page.getByRole("button", { name: "По расписанию" }).click();
    await page.getByLabel("Уведомлять в Радаре").selectOption("always");
    await draft.click();
    result = await saved();
    assert.equal(result.task.edition.package, null);
    assert.equal(result.task.edition.amount, null);
    assert.equal(result.task.edition.bank, "psb");
    assert.equal(result.task.condition, null);
    assert.equal(result.task.when.kind, "weekly");
    assert.equal(result.task.notify, "always");
    await page.getByText("Открыть пример чата").click();
    const input = page.getByPlaceholder("Спросите о тарифах или новостях");
    const q = "Сравни редакции по накопительному счёту ПСБ с 11.01.2027";
    await input.fill(q);
    await page.getByRole("button", { name: "Спросить", exact: true }).click();
    const button = page.getByText("Сохранить личный черновик");
    await button.waitFor();
    assert.equal(await page.locator(".answerProof").count(), 2);
    assert.ok(await button.isEnabled());
    await input.fill("Другой вопрос");
    assert.ok(await button.isDisabled());
    await input.fill(q);
    await button.click();
    await input.waitFor({ state: "detached" });
    const response = await saved();
    assert.equal(response.path, "tasks?task=" + "a".repeat(32));
    assert.equal(response.collected.length, 1);
    assert.equal(response.collected[0].action, "draft");
    assert.equal(response.collected[0].task.edition.effective, "2027-01-11");
    await page.getByText("Открыть пример чата").click();
    const website = "Какие платежи на сайте Т-Банка по пакету «Тест»?";
    await input.fill(website);
    await page.getByRole("button", { name: "Спросить", exact: true }).click();
    await page.getByText(/учебная копия пакета/).waitFor();
    await page.getByText("Открыть копию в Радаре").click();
    const selector = page.getByRole("dialog").getByLabel("Пакет РКО");
    await selector.waitFor();
    assert.equal(await selector.inputValue(), "Тест");
    assert.equal(await page.locator(".pagePackages tbody").count(), 1);
    assert.match(await page.locator(".pagePackages").innerText(), /65 ₽/);
    assert.doesNotMatch(
      await page.locator(".pagePackages").innerText(),
      /75 ₽/,
    );
    await page.getByRole("button", { name: /Строка 4/ }).click();
    assert.equal(await page.locator(".termsText mark").textContent(), "65 ₽");
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Закрыть", exact: true })
      .click();
    await button.waitFor();
    assert.equal(await input.inputValue(), website);
    await input.fill("Новый вопрос");
    assert.ok(await button.isDisabled());
    await input.fill(website);
    await button.click();
    await input.waitFor({ state: "detached" });
    const savedWatch = await saved();
    assert.equal(savedWatch.collected.length, 2);
    assert.equal(savedWatch.collected[1].action, "draft");
    assert.equal(savedWatch.collected[1].task.query, "Тест · Платежи");
    assert.deepEqual(savedWatch.collected[1].task.sources, ["sites"]);
    await page.getByText("Открыть пример чата").click();
    await input.fill("Минимум овернайта Сбера без подписки?");
    await page.getByRole("button", { name: "Спросить", exact: true }).click();
    await button.waitFor();
    await page.getByText("Без платной подписки", { exact: true }).waitFor();
    await noOverflow();
    await button.click();
    const scope = page.getByLabel("За каким минимумом следить");
    await scope.waitFor();
    assert.equal(await scope.inputValue(), "Без платной подписки");
    const initial = (await saved()).collected;
    assert.equal(initial.length, 3);
    assert.equal(initial.at(-1).action, "draft");
    assert.equal(initial.at(-1).team, undefined);
    assert.deepEqual(initial.at(-1).task.products, ["overnight"]);
    assert.deepEqual(initial.at(-1).task.sources, ["sites"]);
    assert.doesNotMatch(
      await page.locator("main").innerText(),
      /Средства для размещения|Срок в днях/,
    );
    for (const value of ["СберБизнес Прайм", "", "Без платной подписки"]) {
      await scope.selectOption(value);
      await noOverflow();
      await draft.click();
      const row = await saved();
      assert.equal(row.action, "draft");
      assert.equal(row.task.query, value);
      assert.equal(row.task.condition.kind, "changed");
      assert.deepEqual(row.task.banks, ["sber"]);
    }
    await page.getByText("Пример шкалы").click();
    const monthly = page.getByLabel("Переводы за месяц, ₽");
    const band = page.getByLabel("Следить за ставкой в диапазоне");
    const service = page.getByLabel("Услуга РКО");
    assert.ok(await band.isChecked());
    assert.equal(await monthly.inputValue(), "800000");
    await noOverflow();
    await band.uncheck();
    assert.equal(await monthly.count(), 0);
    await draft.click();
    assert.deepEqual((await saved()).task.condition.fee, {
      service: "person",
      plan: "Максимум",
    });
    await band.check();
    for (const value of [
      "",
      "0",
      "-4",
      "1,5",
      "8 00",
      "10 0000",
      "1 000 000 000 000",
      "3e5",
    ]) {
      await monthly.fill(value);
      assert.ok((await draft.isDisabled()) && (await approve.isDisabled()));
      assert.ok(await page.getByRole("alert").isVisible());
    }
    await monthly.fill("800 000");
    await noOverflow();
    await draft.click();
    assert.deepEqual((await saved()).task.condition.fee, {
      service: "person",
      plan: "Максимум",
      monthly_rub: 800000,
    });
    await service.selectOption("own");
    assert.equal(await monthly.count(), 0);
    assert.equal(await band.count(), 0);
    await draft.click();
    assert.deepEqual((await saved()).task.condition.fee, {
      service: "own",
      plan: "Максимум",
    });
    await service.selectOption("person");
    assert.ok(!(await band.isChecked()));
    await noOverflow();
  },
);
console.log(
  "Проверены личные и командные черновики на ширинах от 320 до 1440 пикселей.",
);
