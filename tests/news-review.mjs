import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright";

// Only synthetic cards. Never open an expert's browser profile or their answers.
const temp = await mkdtemp(path.join(os.tmpdir(), "radar-press-"));
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
try {
  const filename = path.join(temp, "review.html");
  const packet = {
    version: 1,
    key: "e".repeat(64),
    labels: [
      "РКО",
      "Накопительный счёт",
      "Депозит",
      "Овернайт",
      "Налоговая копилка",
    ],
    articles: Array.from({ length: 11 }, (_, i) => ({
      id: "press-" + String(i).padStart(64, "0"),
      bank: "fixture",
      url: "https://example.org/news/" + i,
      text:
        "Новая услуга для бизнеса " +
        i +
        " </script><img src='https://example.org/invalid'>",
    })),
  };
  const template = await readFile("qa/labels/news_review.html", "utf8");
  await writeFile(
    filename,
    template.replace(
      "/*BATCH*/",
      JSON.stringify(packet).replaceAll("<", "\\u003c"),
    ),
  );
  for (const width of [1440, 390, 320]) {
    const context = await browser.newContext({
      viewport: { width, height: 880 },
      offline: true,
      locale: "ru-RU",
    });
    const page = await context.newPage();
    page.setDefaultTimeout(3500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.url().startsWith("http"))
        errors.push("Unexpected external request");
    });
    await page.goto(pathToFileURL(filename).href);
    const choices = page.locator("#choices button");
    const status = page.locator("#status");
    const proceed = page.locator("#proceed");
    // Check the confirmation and an independent reopen, then reload the
    // original tab too. Never write to browser storage from the test.
    async function persisted(file, packet, expected, count) {
      const label = "Проверено " + count;
      const prefix = path.basename(file) + " · " + width;
      assert.equal(
        await status.innerText(),
        label,
        prefix + " · до обновления",
      );
      assert.equal(
        await page.locator("#saved").textContent(),
        "Записано в этом браузере",
        prefix + " · подтверждение записи",
      );
      const check = await context.newPage();
      const failures = [];
      check.on("pageerror", (error) => failures.push(error.message));
      try {
        await check.goto(pathToFileURL(file).href);
        assert.equal(
          await check.locator("#status").innerText(),
          label,
          prefix + " · новая вкладка",
        );
        const [exported] = await Promise.all([
          check.waitForEvent("download"),
          check.locator("#export").click(),
        ]);
        assert.deepEqual(
          JSON.parse(await readFile(await exported.path(), "utf8")),
          { key: packet.key, version: 1, answers: expected },
          prefix + " · ответы из новой вкладки",
        );
        assert.deepEqual(failures, []);
      } finally {
        await check.close();
      }
      await page.bringToFront();
      await page.reload();
      assert.equal(
        await status.innerText(),
        label,
        prefix + " · после обновления",
      );
    }
    assert.equal(await choices.count(), 6);
    assert.equal(await page.locator("img").count(), 0);
    assert.equal(await page.locator("#trail button").count(), 10);
    assert(await proceed.isDisabled());
    await choices.nth(1).click();
    await choices.nth(4).click();
    await proceed.click();
    assert.equal(await status.innerText(), "Проверено 1 из 11");
    await page.locator("#later").click();
    await page.locator("#chunk").selectOption("1");
    assert.equal(await page.locator("#trail button").count(), 1);
    await choices.last().click();
    await proceed.click();
    await persisted(
      filename,
      packet,
      {
        [packet.articles[0].id]: "01001",
        [packet.articles[1].id]: "?",
        [packet.articles[10].id]: "00000",
      },
      "2 из 11",
    );
    assert.equal(
      await page
        .locator("#left")
        .innerText()
        .then((x) => x.trim()),
      "· Вопросов 1",
    );
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.locator("#export").click(),
    ]);
    const data = JSON.parse(await readFile(await download.path(), "utf8"));
    assert.deepEqual(data.answers, {
      [packet.articles[0].id]: "01001",
      [packet.articles[1].id]: "?",
      [packet.articles[10].id]: "00000",
    });
    const file = (payload) =>
      page.locator("#file").setInputFiles({
        name: "answers.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(payload)),
      });
    await file({ ...data, key: "another" });
    await page.getByText(/Не удалось открыть ответы/).waitFor();
    await file({ ...data, answers: { [packet.articles[0].id]: "00000" } });
    await page.getByText(/В файле есть другие ответы/).waitFor();
    await file({ ...data, answers: { [packet.articles[1].id]: "00001" } });
    await page.getByText(/Решения загружены/).waitFor();
    assert.equal(await status.innerText(), "Проверено 3 из 11");
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
    const bookFile = path.join(temp, "book.html");
    const phrase = "01.01.2027";
    const book = {
      version: 1,
      subject: "rko-passages",
      key: "f".repeat(64),
      labels: {
        date: [
          "Мало данных",
          "Начало",
          "Окончание",
          "Дата документа",
          "Другое",
        ],
        fee: ["Неясно", "Бесплатно", "В рублях", "В процентах", "По условиям"],
      },
      prompts: { date: "Что за дата?", fee: "Какова плата?" },
      pictures: {
        sample:
          "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
      },
      passages: ["date", "fee"].map((kind, i) => ({
        kind,
        id: "rko-" + i,
        left: "</script><img src=x> Условия с ",
        mark: i ? "плата за ведение счёта" : phrase,
        right: " по договору.",
        url: "https://example.org/book.pdf#page=6",
        document: "b".repeat(64),
        bank: "Проверка",
        page: 6,
        occurrences: 5,
        files: 2,
        picture: "sample",
        box: i ? null : [40, 20, 60, 23],
      })),
    };
    await writeFile(
      bookFile,
      template.replace(
        "/*BATCH*/",
        JSON.stringify(book).replaceAll("<", "\\u003c"),
      ),
    );
    await page.goto(pathToFileURL(bookFile).href);
    assert.equal(await choices.count(), 5);
    assert.equal(await page.locator("mark").textContent(), phrase);
    assert.equal(await page.locator("img").count(), 1);
    assert.equal(await status.innerText(), "Проверено 0 из 2");
    await page.locator("#preview").click();
    await page.locator("#indicator").waitFor();
    await page.locator("#zoom").click();
    await page.keyboard.press("Escape");
    await choices.nth(1).click();
    await choices.nth(0).click();
    assert.equal(
      await page.locator('#choices [aria-pressed="true"]').count(),
      1,
    );
    await proceed.click();
    assert.equal(await page.locator("#prompt").textContent(), "Какова плата?");
    await page.locator("#preview").click();
    await page.getByText(/Фраза встречается/).waitFor();
    assert(!(await page.locator("#indicator").isVisible()));
    await page.locator("#hide-viewer").click();
    await file({ key: book.key, version: 1, answers: { "rko-1": "01000" } });
    await page.getByText(/Не удалось открыть ответы/).waitFor();
    await choices.nth(4).click();
    await proceed.click();
    await persisted(bookFile, book, { "rko-0": "0", "rko-1": "4" }, "2 из 2");
    const [output] = await Promise.all([
      page.waitForEvent("download"),
      page.locator("#export").click(),
    ]);
    assert.deepEqual(JSON.parse(await readFile(await output.path(), "utf8")), {
      key: book.key,
      version: 1,
      answers: { "rko-0": "0", "rko-1": "4" },
    });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
    const sheetFile = path.join(temp, "sheet.html");
    const rows = {
      version: 1,
      subject: "rko-sheet-rows",
      key: "c".repeat(64),
      labels: {
        sheet: [
          "Недостаточно данных",
          "Бесплатно",
          "Фиксированная сумма в рублях",
          "Процент",
          "Есть условия или несколько вариантов",
        ],
      },
      prompts: { sheet: "Как в этой строке указана плата за пакет?" },
      passages: [
        ["", "", ""],
        ["500 ₽", "</script><img src=x>", "Плата за год"],
      ].map((values, i) => ({
        id: "sheet-row-" + i,
        kind: "sheet",
        bank: "ВТБ",
        sheet: "1_17",
        address: "D12:G12",
        row: 12,
        context: i ? "" : "Тестовый пакет",
        label: "Стоимость пакета услуг",
        values,
        document: "a".repeat(64),
        url: "https://example.org/archive.xlsx",
        occurrences: 42,
        files: 26,
      })),
    };
    await writeFile(
      sheetFile,
      template.replace(
        "/*BATCH*/",
        JSON.stringify(rows).replaceAll("<", "\\u003c"),
      ),
    );
    await page.goto(pathToFileURL(sheetFile).href);
    assert.equal(await status.innerText(), "Проверено 0 из 2");
    assert.equal(await page.locator("#text .blank").count(), 3);
    assert.deepEqual(await page.locator("#text dt").allTextContents(), [
      "D11",
      "D12",
      "E12",
      "F12",
      "G12",
    ]);
    assert.equal(await page.locator("#preview").isVisible(), false);
    assert.equal(
      await page.locator("#url").getAttribute("href"),
      rows.passages[0].url,
    );
    assert.match(
      await page.locator("#bank").innerText(),
      /лист 1_17 · D12:G12/,
    );
    await choices.first().click();
    await proceed.click();
    assert.equal(await page.locator("#text img").count(), 0);
    assert.deepEqual(
      await page.locator("#text .price").allTextContents(),
      rows.passages[1].values,
    );
    assert.equal(await page.locator("#text .context").count(), 0);
    await choices.last().click();
    await proceed.click();
    await persisted(
      sheetFile,
      rows,
      { "sheet-row-0": "0", "sheet-row-1": "4" },
      "2 из 2",
    );
    const [exported] = await Promise.all([
      page.waitForEvent("download"),
      page.locator("#export").click(),
    ]);
    assert.match(exported.suggestedFilename(), /^rko-sheets-/);
    assert.deepEqual(
      JSON.parse(await readFile(await exported.path(), "utf8")),
      {
        key: rows.key,
        version: 1,
        answers: { "sheet-row-0": "0", "sheet-row-1": "4" },
      },
    );
    await file({ key: book.key, version: 1, answers: {} });
    await page.getByText(/Не удалось открыть ответы/).waitFor();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    );
    const fragment = path.join(temp, "sample-" + width + ".html");
    const clauses = {
      version: 1,
      key: "2".repeat(64),
      subject: "rko-single-cell",
      labels: {
        fee: ["Неясно", "Без комиссии", "Сумма", "Процент", "По условию"],
        service: ["Неясно", "Ведение", "Снятие", "Перевод", "Другая услуга"],
      },
      prompts: { service: "Какая услуга?", fee: "Какую комиссию берёт банк?" },
      passages: ["service", "fee"].map((kind, i) => ({
        kind,
        id: "sample-" + i,
        document: "1".repeat(64),
        bank: "Банк",
        url: "https://example.org/archive.zip",
        part: 1,
        sheet: 4,
        cell: "B23",
        edition: "2022-09-01",
        occurrences: 2,
        files: 1,
        text: "Выдача наличных </script><img src=x>" + "д".repeat(250),
      })),
    };
    await writeFile(
      fragment,
      template.replace(
        "/*BATCH*/",
        JSON.stringify(clauses).replaceAll("<", "\\u003c"),
      ),
    );
    await page.goto(pathToFileURL(fragment).href);
    assert.equal(await status.innerText(), "Проверено 0 из 2");
    assert.equal(
      await page.locator("#prompt").innerText(),
      clauses.prompts.service,
    );
    assert.equal(
      await page.locator("#text").innerText(),
      clauses.passages[0].text,
    );
    assert.match(
      await page.locator("#bank").innerText(),
      /Файл 1 · Лист 4 · B23/,
    );
    assert.equal(await page.locator("#text img").count(), 0);
    assert.equal(await page.locator("#preview").isVisible(), false);
    await choices.nth(2).click();
    await proceed.click();
    assert.equal(
      await page.locator("#prompt").innerText(),
      clauses.prompts.fee,
    );
    await choices.nth(3).click();
    await proceed.click();
    await persisted(
      fragment,
      clauses,
      { "sample-0": "2", "sample-1": "3" },
      "2 из 2",
    );
    const [result] = await Promise.all([
      page.waitForEvent("download"),
      page.locator("#export").click(),
    ]);
    assert.match(result.suggestedFilename(), /^rko-cells-/);
    assert.deepEqual(
      JSON.parse(await readFile(await result.path(), "utf8")).answers,
      { "sample-0": "2", "sample-1": "3" },
    );
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
    await context.close();
    console.log("Экспертиза Market Watch и РКО", width, "OK");
  }
} finally {
  await browser.close();
  await rm(temp, { recursive: true, force: true });
}
