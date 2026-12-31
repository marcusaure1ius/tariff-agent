import {
  checkUbrCatalogue,
  checkAlfaFees,
  checkPsb,
  checkPsbArchive,
} from "./balance-grid.mjs";
import { choose } from "./select-helper.mjs";
// Real workbook on the test environment only. Never signs into a different origin.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "playwright";

const origin = "https://radar-test.aimolniya.ru";
const revision = process.argv[2];
assert.match(revision, /^[a-f0-9]{12}$/);
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({
  locale: "ru-RU",
  viewport: { width: 1480, height: 940 },
});
page.setDefaultTimeout(35000);
const errors = [];
page.on("pageerror", (err) => errors.push(err.message));
page.on("response", (r) => {
  if (r.status() >= 500)
    errors.push(r.status() + " " + new URL(r.url()).pathname);
});
const expectFit = async () =>
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  );
async function build() {
  const r = await page.request.get(origin + "/api/build", { maxRedirects: 0 });
  assert.equal(r.status(), 200);
  const build = await r.json();
  assert(build.test && build.commit === revision);
}
async function shot(id) {
  await page.locator("dialog[open]").evaluateAll(async (panels) => {
    await Promise.all(
      panels.flatMap((p) =>
        p.getAnimations().map((x) => x.finished.catch(() => {})),
      ),
    );
  });
  await page.screenshot({
    animations: "disabled",
    path: ".local/reports/package-" + id + "-" + revision + ".png",
    mask: [page.locator('[type="password"]')],
  });
}
try {
  await build();
  await page.goto(origin, { waitUntil: "domcontentloaded" });
  assert.equal(new URL(page.url()).origin, origin);
  const [name, password] = readFileSync(
    ".local/test-stage/access.txt",
    "utf8",
  ).split("\n");
  await page.locator("[name=username]").fill(name);
  await page.locator("[name=password]").fill(password);
  const compact = process.argv.includes("--packed")
    ? page.waitForResponse(
        (r) => r.url().endsWith("/api/state?view=desk") && r.status() === 200,
      )
    : null;
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  if (compact) {
    const response = await compact;
    assert.equal(
      await response.request().headerValue("x-radar-layout"),
      "desk-v2",
    );
    const data = await response.json();
    assert.equal(data.rowLayout, "desk-v2");
    let restored = 0;
    for (const doc of data.docs)
      for (const row of doc.rows) {
        if (!Number.isInteger(row)) continue;
        assert.equal(data.rows[row].doc, doc.id);
        assert(data.rows[row].approved);
        restored++;
      }
    assert(restored > 0);
    console.log("Ссылок на уже полученные строки ·", restored);
    const rows = data.rows.filter((r) => r.bank === "raif");
    assert.equal(rows.length, 552);
    assert.equal(rows.filter((r) => r.service === "person").length, 207);
    assert.equal(
      rows.filter((r) => ["monthly", "payment"].includes(r.service)).length,
      345,
    );
    // Two pairs of plan prices share their evidence. Group by clause text
    // separately from combinations of PDF page, service and plan.
    assert.equal(
      new Set(rows.map((x) => [x.loc, x.service, x.plan].join("|"))).size,
      16,
    );
    assert.equal(new Set(rows.map((x) => x.region)).size, 69);
    assert.equal(new Set(rows.map((x) => x.clauseRef)).size, 14);
    assert.equal(
      new Set(data.clauses.map((c) => JSON.stringify(c))).size,
      data.clauses.length,
    );
    assert(
      rows.every(
        (r) => !r.footnotes && data.clauses[r.clauseRef]?.footnotes.length,
      ),
    );
    console.log(
      "Общие цитаты ·",
      data.clauses.length,
      "· записей Райффайзенбанка",
      rows.length,
    );
  }
  await page.locator('a[href="#matrix"]').click();
  const input = page.locator("#rates input[type=date]");
  for (const [day, amount] of [
    ["2026-12-31", "540"],
    ["2027-01-01", "590"],
  ]) {
    await input.fill(day);
    const cell = page
      .locator('table.matrix[aria-busy="false"] tbody button')
      .filter({ hasText: "Деловой.Мобильный" })
      .filter({ hasText: "Базовая плата" })
      .filter({ hasText: amount })
      .first();
    await cell.waitFor();
    assert.match(await cell.innerText(), /1\s*₽/);
    if (day.startsWith("2027")) await shot("matrix");
    await cell.click();
    const dialog = page.locator("dialog[open]");
    const rules = dialog.locator(".package-discount");
    await rules.waitFor();
    const info = (await rules.innerText()).replace(/\s/g, "");
    for (const piece of [
      "600000",
      "100000",
      "150000",
      "5счетов",
      "процентовнаостаток",
    ])
      assert(info.includes(piece), piece);
    assert.match(await dialog.innerText(), /F7/);
    assert.equal(
      (await dialog.locator('a[href^="/api/file/"]').count()) > 0,
      true,
    );
    if (day.startsWith("2027")) {
      await rules.scrollIntoViewIfNeeded();
      await shot("detail");
      await page.setViewportSize({ width: 390, height: 844 });
      await rules.scrollIntoViewIfNeeded();
      await expectFit();
      await shot("phone");
      await page.setViewportSize({ width: 1480, height: 940 });
    }
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    console.log(day, "F7", amount, "льгота и документ OK");
  }
  if (process.argv.includes("--cities")) {
    await choose(page, "Банки в матрице", "Все банки");
    const cells = page
      .locator('table.matrix[aria-busy="false"] tbody button')
      .filter({ hasText: "Оптимум" })
      .filter({ hasText: "Полный месяц" });
    const payments = page
      .locator('table.matrix[aria-busy="false"] tbody button')
      .filter({ hasText: "Оптимум" })
      .filter({ hasText: "платежей в месяц" });
    const transfers = page
      .locator('table.matrix[aria-busy="false"] tbody button')
      .filter({ hasText: "Оптимум" })
      .filter({ hasText: "в месяц без комиссии" });
    for (const [city, fee, limit, rate, source] of [
      ["Москва", "2900", "60", "25", "5"],
      ["Казань", "1990", "100", "49", "9"],
    ]) {
      if (city !== "Москва") await choose(page, "Все регионы", city);
      const cell = cells.filter({ hasText: city });
      await cell.waitFor();
      assert.equal(await cells.count(), 1);
      assert((await cell.innerText()).replace(/\s/g, "").includes(fee + "₽"));
      assert.match(
        await payments.innerText(),
        new RegExp("^" + rate + "\\s*₽"),
      );
      assert(
        (await payments.innerText()).includes("Свыше " + limit + " платежей"),
      );
      await cell.click();
      const dialog = page.locator("dialog[open]");
      await dialog.locator(".price-basis").waitFor();
      assert((await dialog.innerText()).includes("Договор с 06.04.2022"));
      assert((await dialog.innerText()).includes("Без списаний и зачислений"));
      assert.equal(
        (await dialog.innerText()).split("Без списаний и зачислений").length,
        2,
      );
      assert(
        (await dialog.locator('a[href$="#page=' + source + '"]').count()) > 0,
      );
      if (city === "Казань") {
        await shot("city-fee");
        await page.setViewportSize({ width: 390, height: 844 });
        await expectFit();
        await shot("city-phone");
        await page.setViewportSize({ width: 1480, height: 940 });
      }
      await page.keyboard.press("Escape");
      await dialog.waitFor({ state: "hidden" });
      const transfer = transfers.filter({ hasText: city });
      await transfer.click();
      const scale = dialog.getByRole("table", {
        name: "Комиссия за переводы по частям суммы",
      });
      await scale.waitFor();
      assert.equal(await scale.locator("tbody tr").count(), 4);
      assert.match(await scale.innerText(), /2,5\s*%/);
      assert(
        (await dialog
          .locator('a[href$="#page=' + (Number(source) + 1) + '"]')
          .count()) > 0,
      );
      await page.keyboard.press("Escape");
      await dialog.waitFor({ state: "hidden" });
    }
    await choose(page, "Все регионы", "Все регионы");
    await cells.filter({ hasText: "и ещё" }).first().waitFor();
    assert.equal(await cells.count(), 2);
    assert.equal(await payments.count(), 2);
    assert.equal(await transfers.count(), 2);
    await cells.first().click();
    const dialog = page.locator("dialog[open]");
    const cities = dialog
      .locator("details")
      .filter({ hasText: "Регионы с одинаковой ставкой" });
    assert([34, 35].includes(await cities.locator("div.spread").count()));
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    console.log(
      "Москва и Казань · два набора цен и лимитов, ссылки на оригинал и группировка проверены",
    );
  }
  if (process.argv.includes("--vtb")) {
    await choose(page, "Банки в матрице", "Все банки");
    await input.fill("2026-12-28");
    for (const [place, fee, cellId, listed] of [
      ["Москва", "1680", "E140", false],
      ["Севастополь", "1160", "E794", true],
    ]) {
      await choose(page, "Все регионы", place);
      const packages = page
        .locator('table.matrix[aria-busy="false"] tbody button')
        .filter({ hasText: "Самое важное" })
        .filter({ hasText: "Базовая плата за полный месяц" });
      const match = packages.filter({
        hasText: listed
          ? "Зона «Юг» по регистрации"
          : "Вне зоны «Юг» по регистрации",
      });
      await match.waitFor();
      assert.equal(await packages.count(), 1);
      assert((await match.innerText()).replace(/\s/g, "").includes(fee + "₽"));
      await match.click();
      const dialog = page.locator("dialog[open]");
      await dialog.locator(".registration-scope summary").click();
      const scope = await dialog.locator(".registration-scope").innerText();
      assert(
        scope.includes(listed ? "Только при регистрации" : "За исключением"),
      );
      assert(scope.includes("Севастополь"));
      const detail = await dialog.innerText();
      assert(
        detail.includes("5%") &&
          detail.includes("50%") &&
          detail.includes(cellId),
      );
      const proof = dialog
        .locator("details.sourceContext")
        .filter({ hasText: "Как агент подтвердил условие" });
      await proof.locator("summary").click();
      assert((await proof.innerText()).includes("Действует с 28.12.2026"));
      assert.equal(
        await proof
          .locator(
            'a[href="https://www.vtb.ru/malyj-biznes/tarify-i-komissii/"]',
          )
          .count(),
        1,
      );
      await dialog.locator(".registration-scope").scrollIntoViewIfNeeded();
      await expectFit();
      if (listed) {
        await page.setViewportSize({ width: 390, height: 844 });
        await dialog.locator(".registration-scope").scrollIntoViewIfNeeded();
        await expectFit();
        await shot("vtb-phone");
        await page.setViewportSize({ width: 1480, height: 940 });
      } else await shot("vtb");
      await page.keyboard.press("Escape");
      await dialog.waitFor({ state: "hidden" });
    }
    await choose(page, "Все регионы", "Все регионы");
    console.log(
      "ВТБ · отбор по регистрации, базовая цена, скидка и второе подтверждение даты проверены",
    );
  }
  if (process.argv.includes("--ural")) {
    await choose(page, "Банки в матрице", "Все банки");
    await choose(page, "Все регионы", "Москва");
    for (const [day, prior] of [
      ["2026-11-29", true],
      ["2026-11-30", false],
    ]) {
      await input.fill(day);
      const row = page
        .locator('table.matrix[aria-busy="false"] tbody button')
        .filter({ hasText: "Удобный" })
        .filter({ hasText: "Свыше 10 платежей" });
      await row.waitFor();
      assert.equal(await row.count(), 1);
      assert((await row.innerText()).replace(/\s/g, "").includes("99₽"));
      await row.click();
      const d = page.locator("dialog[open]");
      const proof = d
        .locator("details.sourceContext")
        .filter({ hasText: "Как агент подтвердил условие" });
      await proof.locator("summary").click();
      const text = await d.innerText();
      assert(text.includes("E13") && text.includes("Титул.лист · G6"));
      assert(
        text.includes(
          prior
            ? "без отдельного исключения"
            : "Платежи через «Цифровую зарплату»",
        ),
      );
      assert.equal(text.includes("Предыдущая редакция в реестре банка"), prior);
      await expectFit();
      await shot(prior ? "ural-previous" : "ural-current");
      await page.keyboard.press("Escape");
      await d.waitFor({ state: "hidden" });
    }
    await choose(page, "Все регионы", "Все регионы");
    console.log(
      "Уралсиб · та же цена и изменившееся исключение подтверждены в обеих редакциях",
    );
  }
  if (process.argv.includes("--ubrr")) {
    const today = new Intl.DateTimeFormat("sv-SE", {
      timeZone: "Europe/Moscow",
    }).format(new Date());
    await choose(page, "Банки в матрице", "Все банки");
    await choose(page, "Все регионы", "Казань");
    await input.fill(today);
    const grid = page.locator('table.matrix[aria-busy="false"]');
    for (const [count, example, amount] of [
      [4, "Бизнес-Класс", "3600₽/мес."],
      [3, "Взлетай!", "84₽/платёж"],
    ]) {
      const gap = grid
        .locator('button.gapButton[aria-label^="УБРиР"]')
        .filter({ hasText: "В сборнике · " + count });
      await gap.click();
      const d = page.locator("dialog[open]");
      const panel = d.locator(".publicPackages");
      const details = panel.locator("details.sourceContext");
      await details.first().waitFor();
      assert.equal(await details.count(), count);
      const item = details.filter({ hasText: example }).first();
      await item.locator(":scope > summary").click();
      await item.locator(".bookPassages > summary").click();
      const summary = (await panel.innerText()).replace(/\s/g, "");
      assert(
        summary.includes(amount) &&
          summary.includes("Региондействиянеподтверждён") &&
          summary.includes("25.12.2026"),
      );
      assert(summary.includes(count === 4 ? "30000₽" : "Сверх10включённых"));
      assert((await item.locator('a[href^="/api/file/"]').count()) >= 4);
      await expectFit();
      if (count === 4) {
        await shot("ubrr");
        await page.setViewportSize({ width: 390, height: 844 });
        await expectFit();
        await shot("ubrr-phone");
        await page.setViewportSize({ width: 1480, height: 940 });
      }
      await page.keyboard.press("Escape");
      await d.waitFor({ state: "hidden" });
    }
    // Waiting for an idle table alone may see the previous date before React
    // has registered the replacement request. Check the response and the UI.
    const past = page.waitForResponse(
      (r) =>
        r.url().endsWith("/api/compare") &&
        r.request().method() === "POST" &&
        r.request().postDataJSON()?.as_of === "2026-12-24",
    );
    await input.fill("2026-12-24");
    const earlier = await past;
    assert.equal(earlier.status(), 200);
    const payload = await earlier.json();
    assert.equal(payload.asOf, "2026-12-24");
    assert(!payload.references?.ubrr);
    await grid.locator("tbody > tr").first().waitFor();
    assert.equal(await grid.getAttribute("data-as-of"), "2026-12-24");
    assert.equal(
      await grid
        .locator('button.gapButton[aria-label^="УБРиР"]')
        .filter({ hasText: "В сборнике" })
        .count(),
      0,
    );
    await choose(page, "Все регионы", "Все регионы");
    console.log(
      "УБРиР · 4 пакета и 3 платежа показаны отдельно от региональных ставок",
    );
  }
  if (process.argv.includes("--sber-table")) {
    const today = new Intl.DateTimeFormat("sv-SE", {
      timeZone: "Europe/Moscow",
    }).format(new Date());
    await choose(page, "Банки в матрице", "Все банки");
    await choose(page, "Все регионы", "Казань");
    await input.fill(today);
    const grid = page.locator(
      'table.matrix[aria-busy="false"][data-as-of="' + today + '"]',
    );
    for (const [service, fee, tag] of [
      ["Ведение счёта", "0или490₽/мес.", "monthly"],
      ["Платёж в другой банк", "199₽/платёж", "payment"],
    ]) {
      const gap = grid
        .locator('button.gapButton[aria-label^="Сбер · ' + service + '"]')
        .filter({ hasText: "В сборнике · 6" });
      await gap.click();
      const d = page.locator("dialog[open] .publicPackages");
      await d.getByText(/Регион и начало действия не подтверждены/).waitFor();
      const plans = d.locator("details.sourceContext");
      assert.equal(await plans.count(), 6);
      const item = plans.filter({ hasText: "Лёгкий старт" });
      await item.locator(":scope > summary").click();
      await item.getByText("Как читать таблицу").click();
      const text = (await item.innerText()).replace(/\s+/g, "");
      assert(text.includes(fee));
      assert(
        text.includes(
          tag === "monthly"
            ? "50000₽"
            : "5включённыхплатежейзапериодобслуживания",
        ),
      );
      assert.equal(
        await item
          .locator(
            'a[href="https://www.sberbank.ru/common/img/uploaded/mmb/tariffs/package.pdf"]',
          )
          .count(),
        1,
      );
      assert((await item.locator('a[href^="/api/file/"]').count()) >= 3);
      await expectFit();
      await shot("sber-" + tag);
      await page.setViewportSize({ width: 390, height: 844 });
      await expectFit();
      await shot("sber-" + tag + "-phone");
      await page.setViewportSize({ width: 1480, height: 940 });
      await page.keyboard.press("Escape");
      await d.waitFor({ state: "hidden" });
    }
    await choose(page, "Все регионы", "Все регионы");
    console.log(
      "Сбер · шесть справочных пакетов, льгота за поступления и общий лимит переводов с переходом в оригинал",
    );
  }
  if (process.argv.includes("--fora")) {
    const today = new Intl.DateTimeFormat("sv-SE", {
      timeZone: "Europe/Moscow",
    }).format(new Date());
    await choose(page, "Банки в матрице", "Все банки");
    await choose(page, "Все регионы", "Казань");
    await input.fill(today);
    const ready = page.locator(
      'table.matrix[aria-busy="false"][data-as-of="' + today + '"]',
    );
    await ready
      .locator('button.gapButton[aria-label^="ФОРА-БАНК"]')
      .filter({ hasText: "В сборнике · 2" })
      .click();
    const popup = page.locator("dialog[open] .publicPackages");
    const details = popup.locator("details.sourceContext");
    await details.first().waitFor();
    assert.equal(await details.count(), 2);
    for (const [plan, fee, stamp] of [
      ["Фора-Всё включено", "7900₽/мес.", "01.11.2026"],
      ["Удачный", "990₽/мес.", "01.12.2026"],
    ]) {
      const item = details.filter({ hasText: plan });
      await item.locator(":scope > summary").click();
      await item.locator(".bookPassages > summary").click();
      const text = (await item.innerText()).replace(/\s+/g, "");
      assert(text.includes(fee) && text.includes(stamp));
      assert.equal(
        await item
          .locator('a[href^="https://www.forabank.ru/user-upload/rko-fayly/"]')
          .count(),
        1,
      );
    }
    assert.match(
      await popup.innerText(),
      /Начало действия и регион не подтверждены/,
    );
    await expectFit();
    await shot("fora");
    await page.setViewportSize({ width: 390, height: 844 });
    await expectFit();
    await shot("fora-phone");
    await page.setViewportSize({ width: 1480, height: 940 });
    await page.keyboard.press("Escape");
    await popup.waitFor({ state: "hidden" });
    await choose(page, "Все регионы", "Все регионы");
    console.log(
      "Фора · две справочные цены с датами обновления и условиями в оригиналах",
    );
  }
  if (process.argv.includes("--closed")) {
    const today = new Intl.DateTimeFormat("sv-SE", {
      timeZone: "Europe/Moscow",
    }).format(new Date());
    await choose(page, "Банки в матрице", "Все банки");
    await input.fill(today);
    const ready = page.locator(
      'table.matrix[aria-busy="false"][data-as-of="' + today + '"]',
    );
    const gap = ready
      .locator('button.gapButton[aria-label^="Совкомбанк"]')
      .filter({ hasText: "План закрыт" });
    // Changing region after the Fora dialog refreshes the matrix asynchronously.
    await gap.waitFor();
    assert.equal(await gap.count(), 1);
    await gap.click();
    const popup = page.locator("dialog[open] .publicPackages");
    await popup.locator("details.sourceContext > summary").click();
    await popup.locator(".bookPassages > summary").click();
    const text = (await popup.innerText()).replace(/\s+/g, "");
    for (const fragment of [
      "03.02.2025",
      "02.03.2026",
      "16900₽/год",
      "16900рублейежегодно",
      "16900рублейвгод",
      "Корпоративный",
    ]) {
      assert(text.includes(fragment), fragment);
    }
    assert(!text.includes("₽/мес."));
    assert.equal(
      await popup
        .locator('a[href="https://sovcombank.ru/document/17708"]')
        .count(),
      1,
    );
    await expectFit();
    await shot("closed");
    await page.setViewportSize({ width: 390, height: 844 });
    await expectFit();
    await shot("closed-phone");
    await page.setViewportSize({ width: 1480, height: 940 });
    await page.keyboard.press("Escape");
    await popup.waitFor({ state: "hidden" });
    console.log(
      "Совкомбанк · закрытое подключение и годовая плата по двум фрагментам",
    );
  }
  if (process.argv.includes("--paired-prices")) {
    const today = new Intl.DateTimeFormat("sv-SE", {
      timeZone: "Europe/Moscow",
    }).format(new Date());
    await choose(page, "Банки в матрице", "Все банки");
    await choose(page, "Все регионы", "Москва");
    await input.fill(today);
    const grid = page.locator(
      'table.matrix[aria-busy="false"][data-as-of="' + today + '"]',
    );
    const cell = (bank, service) =>
      grid.locator(
        'button.gapButton[aria-label^="' + bank + " · " + service + '"]',
      );
    const toggle = page.getByRole("checkbox", {
      name: "Показать справочные цены",
    });
    await grid.waitFor();
    assert(!(await toggle.isChecked()));
    const compared = grid.locator("button:not(.gapButton)");
    const before = await compared.allTextContents();
    await toggle.check();
    const sber = cell("Сбер", "Ведение счёта").locator(".referencePreview");
    await sber.waitFor();
    const sberText = (await sber.textContent()).replace(/\s+/g, "");
    assert(
      sberText.includes("0или490₽/мес.") &&
        sberText.includes("поступленияхот50000₽"),
    );
    assert.equal(
      await grid
        .locator('button[aria-label^="Совкомбанк"] .referencePreview')
        .count(),
      0,
    );
    assert.deepEqual(await compared.allTextContents(), before);
    for (const [service, price, linked] of [
      ["Ведение счёта", "950₽/мес.", "75₽/платёж"],
      ["Платёж в другой банк", "75₽/платёж", "950₽/мес."],
    ]) {
      const item = cell("Точка", service).locator(".referencePreview");
      await item.waitFor();
      assert.equal(await item.locator(".referenceLine").count(), 3);
      const summary = (await item.innerText()).replace(/\s+/g, "");
      assert(
        summary.includes("Безсравнения") && summary.includes("Начало" + price),
      );
      assert(
        summary.includes(
          service === "Ведение счёта" ? "ЛицензияАО«Точка»" : "Сверх30платежей",
        ),
      );
      await item.scrollIntoViewIfNeeded();
      await shot(
        "paired-" + (service === "Ведение счёта" ? "monthly" : "payment"),
      );
      await item.click();
      const popup = page.locator("dialog[open] .publicPackages");
      const plan = popup
        .locator("details.sourceContext")
        .filter({ hasText: "Начало" })
        .filter({
          has: page.locator("summary").filter({ hasText: /^Начало ·/ }),
        });
      await plan.locator(":scope > summary").click();
      const companion = plan.locator(".bookPassages").filter({
        has: page
          .locator("summary")
          .filter({ hasText: /Лицензия АО|Платёж в другой банк/ }),
      });
      await companion.locator("summary").click();
      assert(
        (await companion.innerText()).replace(/\s+/g, "").includes(linked),
      );
      const urls = await plan
        .locator('a[href^="/api/file/"][href$="#page=2"]')
        .evaluateAll((links) => links.map((link) => link.getAttribute("href")));
      assert.equal(new Set(urls).size, 2);
      for (const path of new Set(urls)) {
        const file = await page.request.get(origin + path, { maxRedirects: 0 });
        assert.equal(file.status(), 200);
        assert.equal((await file.body()).subarray(0, 5).toString(), "%PDF-");
      }
      await expectFit();
      await page.setViewportSize({ width: 390, height: 844 });
      await expectFit();
      await shot(
        "paired-details-" +
          (service === "Ведение счёта" ? "monthly" : "payment"),
      );
      await page.setViewportSize({ width: 1480, height: 940 });
      await page.keyboard.press("Escape");
      await popup.waitFor({ state: "hidden" });
    }
    await toggle.uncheck();
    assert.equal(await grid.locator(".referencePreview").count(), 0);
    console.log(
      "Справочные цены · у Точки два оригинала, у Сбера льгота, у Совкомбанка закрыто подключение. Сравнение не изменилось",
    );
  }
  if (process.argv.includes("--deposits")) {
    await page.locator('a[href="#savings"]').click();
    const tab = async (name) =>
      page
        .locator(".plTabs")
        .getByRole("button", { name, exact: true })
        .click();
    if (process.argv.includes("--alfa-fees")) {
      await tab("Налоговая копилка");
      await checkAlfaFees(page, true);
      await tab("Накопительный счёт");
      await checkAlfaFees(page, false);
      console.log(
        "Альфа · 16 разделов, 8 пакетов, исключения для «Специального выбора»",
      );
    }
    if (process.argv.includes("--psb-archive")) {
      await tab("Накопительный счёт");
      await checkPsbArchive(page);
      console.log(
        "ПСБ · две архивные редакции после отказа, без заявлений об актуальности",
      );
    }
    if (process.argv.includes("--psb-grid")) {
      await tab("Накопительный счёт");
      await checkPsb(page);
      console.log(
        "ПСБ · базовые ставки, даты открытия, две редакции и оба оригинала",
      );
    }
    await tab("Депозит");
    const condition = page.locator(".plVariant select");
    await condition.waitFor();
    assert.equal(await condition.locator("option").count(), 8);
    const notices = process.argv.includes("--notices");
    if (notices) {
      const offer = page
        .locator(".plNotices .plNotice")
        .filter({ hasText: "Плавающая ставка для новых клиентов" });
      await offer.waitFor();
      assert((await offer.innerText()).includes("верхнюю границу"));
      if (process.argv.includes("--ubrr-grid")) {
        const grid = page
          .locator(".plNotices .plNotice")
          .filter({ hasText: "айДепозит" });
        await grid.waitFor();
        assert.match(await grid.innerText(), /1–180 дней/);
        await grid.locator(":scope > details > summary").click();
        assert.match(
          await grid.locator(".plProof").first().innerText(),
          /Онлайн депозит/,
        );
        await grid.locator(":scope > details > summary").click();
      }
    }
    const classic = page
      .locator(".plOffer")
      .filter({ hasText: "Классический" })
      .filter({ hasText: "Т-Банк" });
    assert.equal(await classic.count(), 2);
    await condition.selectOption({
      label: "Выплата в конце срока · без пополнения и изъятия",
    });
    await classic.filter({ hasText: "с пакетом" }).first().click();
    const detail = page.locator(".plDetail");
    await detail
      .getByText(/Прямой|пакетом/)
      .first()
      .waitFor();
    assert.match(await detail.innerText(), /Выплата в конце срока/i);
    await page.locator(".plResult").scrollIntoViewIfNeeded();
    await shot("deposit");
    await expectFit();
    await page.setViewportSize({ width: 390, height: 844 });
    await condition.scrollIntoViewIfNeeded();
    const current = page.locator(".plVariantChoice > span");
    await current.waitFor();
    assert.equal(await current.innerText(), await condition.inputValue());
    assert(
      await current.evaluate(
        (s) => s.clientHeight >= 60 && s.scrollWidth <= s.clientWidth + 1,
      ),
    );
    await expectFit();
    await shot("deposit-phone");
    await page.setViewportSize({ width: 1480, height: 940 });
    const extended = process.argv.includes("--extended");
    const calculate = async () => {
      const response = page.waitForResponse(
        (r) =>
          r.url().endsWith("/api/placements/compare") &&
          r.request().method() === "POST",
      );
      await page
        .getByRole("button", { name: "Сравнить условия", exact: true })
        .click();
      const result = await response;
      assert.equal(result.status(), 200);
      await page.locator(".plResult").waitFor();
      return result.json();
    };
    if (process.argv.includes("--ubrr-table")) {
      const grid = page
        .locator(".plNotices .plNotice")
        .filter({ hasText: "айДепозит" });
      const summary = grid.locator(".plGrid summary");
      await grid.getByText(/Сумма на границе двух диапазонов/).waitFor();
      assert.equal(await grid.locator(".plGrid li").count(), 2);
      await summary.click();
      assert.equal(await grid.locator("tbody tr").count(), 14);
      assert.equal(await grid.locator("mark").count(), 2);
      await page
        .getByLabel("Сумма размещения", { exact: true })
        .fill("2200000");
      await page.getByLabel("Срок", { exact: true }).fill("14");
      await calculate();
      await grid
        .getByText(/Для выбранной суммы/)
        .first()
        .waitFor();
      if (!(await grid.locator(".plGrid details").evaluate((d) => d.open)))
        await summary.click();
      assert.equal(await grid.locator("mark").count(), 1);
      assert.equal(await grid.locator("mark").innerText(), "10,45%");
      if (process.argv.includes("--ubrr-catalog-change")) {
        await checkUbrCatalogue(page, origin, grid);
      } else assert.match(await grid.innerText(), /Свои в прибыли/);
      await summary.scrollIntoViewIfNeeded();
      await shot("ubrr-table");
      await expectFit();
      await page.setViewportSize({ width: 390, height: 844 });
      await grid.locator("mark").scrollIntoViewIfNeeded();
      await expectFit();
      await shot("ubrr-table-phone");
      await page.setViewportSize({ width: 1480, height: 940 });
    }
    if (extended) {
      await choose(page, "Валюта", "CNY · юань");
      await page
        .getByLabel("Дата размещения", { exact: true })
        .fill("2027-01-15");
      await page
        .getByLabel("Сумма размещения", { exact: true })
        .fill("1000000");
      await page.getByLabel("Срок", { exact: true }).fill("181");
      await calculate();
      await classic
        .getByText(/Классический в юанях/i)
        .first()
        .waitFor();
      assert.equal(await classic.count(), 1);
      assert.equal(await condition.locator("option").count(), 2);
      for (const [label, amount] of [
        ["С капитализацией", "17482,13"],
        ["Выплата в конце срока", "17852,05"],
      ]) {
        await condition.selectOption({ label });
        await classic.first().click();
        await detail
          .getByRole("button", { name: "Расчёт", exact: true })
          .click();
        const stats = await detail.locator(".plStats").first().innerText();
        assert(
          stats.replace(/\s/g, "").includes(amount) && stats.includes("¥"),
          stats,
        );
        assert.match(await classic.innerText(), /Без даты/i);
      }
      await expectFit();
      await shot("yuan");
    }
    await tab("Овернайт");
    await page.locator(".plResult").waitFor();
    const night = page.locator(".plOffer").filter({ hasText: "Т-Банк" });
    assert.equal(await night.count(), 3);
    assert.match(
      await night.filter({ hasText: "Продвинутый" }).innerText(),
      /17:00/,
    );
    assert.equal(await night.filter({ hasText: "21:00" }).count(), 2);
    if (notices) {
      const publicTerms = page.locator(".plNotices");
      await publicTerms.getByText("Минимум зависит от подписки").waitFor();
      const auto = publicTerms
        .locator(".plNotice")
        .filter({ hasText: "Автоматический овернайт" });
      await auto.locator("summary").click();
      const publicText = await publicTerms.innerText();
      assert(
        publicText.includes("В рейтинг эти условия не входят") &&
          publicText.includes("резиденты РФ"),
      );
      assert.equal(
        (await auto
          .locator('.plProof a[href^="https://tochka.com/"]')
          .count()) >= 2,
        true,
      );
      if (process.argv.includes("--auto-rules")) {
        assert.match(await auto.innerText(), /п\. 1\.9/);
        assert.equal(
          await auto
            .locator(
              '.plProof a[href="https://tochka.com/links/autoplacement"]',
            )
            .count(),
          1,
        );
      }
      await auto.scrollIntoViewIfNeeded();
      await expectFit();
      await shot("notices");
      await page.setViewportSize({ width: 390, height: 844 });
      await auto.scrollIntoViewIfNeeded();
      await expectFit();
      await shot("notices-phone");
      await page.setViewportSize({ width: 1480, height: 940 });
      console.log(
        "Публичные ориентиры · есть источник, условия и оговорки на двух ширинах",
      );
    }
    const chooseDay = page.getByLabel("Дата размещения", { exact: true });
    await chooseDay.fill("2026-12-29");
    const dec29 = await calculate();
    const overnightGap = page
      .locator(".plGaps button")
      .filter({ hasText: "Т-Банк" });
    const early = dec29.rows.filter((row) => row.offer.bank === "tbank");
    if (early.length === 0) {
      assert(
        dec29.gaps.some(
          (g) => g.bank === "tbank" && g.reason.includes("30.12.2026"),
        ),
      );
      await overnightGap.waitFor({ state: "attached" });
      assert.match(await overnightGap.textContent(), /30\.12\.2026/);
      assert.equal(await night.count(), 0);
    } else {
      assert.equal(early.length, 3);
      assert(
        early.every(
          (row) => row.offer.estimateFrom === "2026-12-29" && row.rank === null,
        ),
      );
      await night.first().waitFor();
      assert.equal(await night.count(), 3);
    }
    await expectFit();
    if (notices) assert.equal(await page.locator(".plNotices").count(), 0);
    await chooseDay.fill("2026-12-30");
    const dec30 = await calculate();
    const packages = dec30.rows.filter((row) => row.offer.bank === "tbank");
    assert.equal(packages.length, 3);
    assert(
      packages.every(
        (row) =>
          row.offer.status === "undated" &&
          !row.offer.comparable &&
          row.rank === null,
      ),
    );
    await night.first().waitFor();
    assert.equal(await night.count(), 3);
    assert.equal(await overnightGap.count(), 0);
    await night.filter({ hasText: "Премиум" }).click();
    await page.locator(".plResult").scrollIntoViewIfNeeded();
    await shot("overnight");
    if (extended) {
      await chooseDay.fill("2027-01-15");
      await page
        .getByLabel("Сумма размещения", { exact: true })
        .fill("1000000");
      await page.getByLabel("Регистрация, МСК", { exact: true }).fill("16:59");
      await calculate();
      const friday = night.filter({ hasText: "Продвинутый" });
      await friday.click();
      assert.match(await friday.innerText(), /719,18/);
      assert.match(await detail.innerText(), /рабочего дня/);
      await shot("friday");
      await expectFit();
    }
    if (process.argv.includes("--sber")) {
      await tab("Налоговая копилка");
      const tax = page.locator(".plOffer").filter({ hasText: "Счёт-копилка" });
      await tax.waitFor();
      const fill = (label, v) =>
        page.getByLabel(label, { exact: true }).fill(v);
      await fill("Начало периода", "2026-12-29");
      await fill("Срок", "1");
      await fill("Сумма операции 1", "100000");
      await fill("Дата операции 1", "2026-12-29");
      await page.getByRole("button", { name: "Добавить операцию" }).click();
      await choose(page, "Тип операции 2", "Возврат из резерва");
      await fill("Сумма операции 2", "4000");
      await fill("Дата операции 2", "2026-12-30");
      await calculate();
      await tax.click();
      const diff = detail.locator(".plBalanceDiff");
      const proof = diff.locator(".plProof");
      await diff.getByText("0,77", { exact: false }).first().waitFor();
      const summary = (await detail.innerText()).replace(/\s/g, "");
      for (const n of [
        "6000",
        "98000",
        "1,15",
        "0,38",
        "0,77",
        "Напрямуюзаплатить",
      ])
        assert(summary.includes(n), n);
      await diff.locator("summary").click();
      assert.equal(await proof.count(), 2);
      assert.match(await proof.first().innerText(), /входящий остаток/);
      assert.match(await proof.last().innerText(), /минимальная сумма/);
      await diff.scrollIntoViewIfNeeded();
      await expectFit();
      await shot("sber");
      await detail.getByRole("button", { name: "Расчёт", exact: true }).click();
      await page.setViewportSize({ width: 390, height: 844 });
      await diff.scrollIntoViewIfNeeded();
      await expectFit();
      await shot("sber-phone");
      await page.setViewportSize({ width: 1480, height: 940 });
      console.log(
        "Сбер · 1,15 ₽ по вкладу и 0,38 ₽ по минимуму, обе ссылки проверены",
      );
    }
    if (process.argv.includes("--bspb-tax")) {
      if (!process.argv.includes("--sber")) await tab("Налоговая копилка");
      const transfer = page
        .locator(".plOffer")
        .filter({ hasText: "Налоговая копилка" })
        .filter({ hasText: "Санкт-Петербург" });
      await transfer.waitFor();
      await transfer.click();
      await detail
        .getByRole("button", { name: "Источники", exact: true })
        .click();
      const proof = detail.locator(".plProof");
      const collected = await detail.innerText();
      assert.match(collected, /05\.11\.2026/);
      assert.match(collected, /впервые увидели 29\.12\.2026/);
      assert.match(collected, /дату начала действия ставок/);
      assert.equal(
        await proof
          .locator(
            'a[href="https://www.bspb.ru/business/settlement-service/tariffs"]',
          )
          .count(),
        1,
      );
      for (const pageNumber of [37, 38, 39]) {
        assert.equal(
          await proof.locator('a[href$="#page=' + pageNumber + '"]').count(),
          1,
        );
      }
      await expectFit();
      await shot("bspb-tax");
      await page.setViewportSize({ width: 390, height: 844 });
      await expectFit();
      await shot("bspb-tax-phone");
      await page.setViewportSize({ width: 1480, height: 940 });
      console.log(
        "БСПБ · отдельно проверены даты отчислений и наблюдения шкалы, ссылки на три страницы",
      );
    }
    console.log(
      "Депозит · 8 вариантов и 2 группы пакетов. Овернайт · 3 пакета OK",
    );
  }
  await build();
  assert.deepEqual(errors, []);
} catch (e) {
  await shot("failure").catch(() => {});
  throw e;
} finally {
  try {
    let closed = false;
    for (const delay of [0, 2000, 6000, 10000]) {
      if (delay) await new Promise((resolve) => setTimeout(resolve, delay));
      const result = await page.request
        .post(origin + "/api/logout", {
          headers: { "X-Tariff": "local" },
          maxRedirects: 0,
          timeout: 6000,
        })
        .catch(() => null);
      if (!result || [502, 503, 504].includes(result.status())) continue;
      assert.equal(result.status(), 200);
      assert.equal((await result.json()).ok, true);
      closed = true;
      break;
    }
    assert(closed, "Не удалось завершить тестовую сессию");
  } finally {
    await browser.close();
  }
}
