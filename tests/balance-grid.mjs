import assert from "node:assert/strict";

async function checkSupplements(section) {
  const extra = section.locator(".plSupplement");
  await extra.waitFor();
  assert.match(await extra.innerText(), /сноске 3/);
  const open = extra.locator(":scope > details > summary");
  await open.click();
  assert.deepEqual(await extra.locator(".plBonusRates dd").allTextContents(), [
    "+3%",
    "+1,5%",
    "+3%",
  ]);
  assert.match(await extra.innerText(), /с 11\.01\.2027/);
  assert.match(await extra.innerText(), /не суммирует их/);
  const proof = extra.locator("details details > summary");
  await proof.click();
  assert.equal(await extra.locator("dt").count(), 29);
  assert.equal(await extra.locator(".plBalanceSource").count(), 2);
  assert.equal(
    await extra
      .locator(".plBalanceSource")
      .getByText("Таблица 6 · строка 4", { exact: true })
      .count(),
    2,
  );
  await proof.click();
  await open.click();
}

// Regression for the two published grids. A simulated preview must never
// be used as a stage receipt. Run against live evidence before 11 January.
export async function checkPsb(page) {
  const section = page
    .locator(".plNotices .plNotice")
    .filter({ hasText: "«Деньги в деле»" });
  const panel = section.locator(".plBalanceSheets");
  await panel.waitFor({ timeout: 19000 });
  await checkSupplements(section);
  const rates = panel.locator(".plBaseRates b");
  assert.deepEqual(await rates.allTextContents(), [
    "13,5%",
    "9%",
    "13,5%",
    "12%",
  ]);
  const versions = panel.locator("details");
  assert.equal(await versions.count(), 2);
  for (const [i, date] of ["28.12.2026", "11.01.2027"].entries()) {
    const row = versions.nth(i);
    const header = row.locator("summary");
    assert((await header.innerText()).includes(date));
    await header.click();
    assert.equal(await row.locator("tbody tr").count(), 4);
    assert.equal(await row.locator("thead th").count(), 4 + i);
  }
  assert.deepEqual(await panel.locator("mark").allTextContents(), [
    "13,5%",
    "9%",
  ]);
  const size = page.viewportSize();
  for (const width of [size.width, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await section.scrollIntoViewIfNeeded();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    for (const table of await section.locator(".plScroll").all()) {
      assert(
        await table.evaluate(
          (node) => node.scrollWidth <= node.clientWidth + 1,
        ),
      );
    }
    await section.screenshot({ path: ".local/reports/psb-" + width + ".png" });
  }
  await page.setViewportSize(size);
  await section.locator(":scope > details > summary").click();
  const originals = section.locator(":scope > details .plBalanceSource");
  assert.equal(await originals.count(), 2);
  assert.equal(await originals.locator("dl dt").count(), 24);
  for (const [i, start] of ["28122026", "11012027"].entries()) {
    const link = originals.nth(i).getByRole("link", { name: /Сайт банка/ });
    assert.equal(
      await link.getAttribute("href"),
      "https://www.psbank.ru/qpstorage/psb/images/business/deposits/dengi_v_dele/tarify_s_" +
        start +
        ".docx",
    );
  }
}

export async function checkPsbArchive(page) {
  const archive = page
    .locator(".plArchive")
    .filter({ hasText: "«Деньги в деле»" });
  const head = archive.locator(":scope > summary");
  await head.waitFor({ timeout: 19000 });
  assert.match(await head.innerText(), /Архив .*проверка/);
  assert.equal(await archive.evaluate((x) => x.open), false);
  assert.equal(
    await page
      .getByLabel("Ориентиры с сайтов банков", { exact: true })
      .getByText(/«Деньги в деле»/)
      .count(),
    0,
  );
  await head.click();
  assert.match(await archive.innerText(), /Актуальность не подтверждена/);
  assert.match(await archive.innerText(), /Последняя попытка/);
  assert.equal(await archive.locator("mark, .plBaseRates").count(), 0);
  await checkSupplements(archive);
  const versions = archive.locator(".plBalanceSheets > details");
  assert.equal(await versions.count(), 2);
  for (const [i, stamp] of ["28.12.2026", "11.01.2027"].entries()) {
    const row = versions.nth(i);
    const title = row.locator("summary");
    assert((await title.innerText()).includes("Редакция с " + stamp));
    await title.click();
    assert.equal(await row.locator("tbody tr").count(), 4);
    assert.equal(await row.locator("thead th").count(), 4 + i);
    assert.match(await row.innerText(), /13,5%/);
  }
  assert.doesNotMatch(
    await archive.innerText(),
    /Действует с|Открытие сегодня|действующей шкале/,
  );
  const size = page.viewportSize();
  for (const width of [size.width, 390, 320]) {
    await page.setViewportSize({ width, height: 860 });
    await archive.scrollIntoViewIfNeeded();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    for (const table of await archive.locator(".plScroll").all()) {
      assert(
        await table.evaluate(
          (node) => node.scrollWidth <= node.clientWidth + 1,
        ),
      );
    }
    await archive.screenshot({
      path: ".local/reports/psb-archive-" + width + ".png",
    });
  }
  await page.setViewportSize(size);
  await archive
    .getByText("Сохранённые документы и фрагменты", { exact: true })
    .click();
  assert.equal(
    await archive
      .locator(":scope > .plNotice > details .plBalanceSource dl dt")
      .count(),
    24,
  );
  const sources = await archive
    .locator(":scope > .plNotice > details")
    .getByRole("link", { name: /Сайт банка/ })
    .evaluateAll((items) => items.map((i) => i.href));
  assert.deepEqual(
    sources,
    ["28122026", "11012027"].map(
      (d) =>
        "https://www.psbank.ru/qpstorage/psb/images/business/deposits/dengi_v_dele/tarify_s_" +
        d +
        ".docx",
    ),
  );
  await head.click();
}

// Service tariffs in RKO books cannot establish an APR or a new connection.
export async function checkAlfaFees(page, tax) {
  const section = page.locator(".plNotices .plNotice").filter({
    hasText: tax
      ? "Налоговая копилка · комиссии"
      : "Накопительный счёт · комиссии",
  });
  const panel = section.locator(".plPackageFees");
  const head = panel.locator("summary");
  await head.waitFor({ timeout: 19000 });
  assert.match(await head.innerText(), /8 из 8/);
  const summary = await section.innerText();
  assert.match(summary, /Специальный выбор/);
  assert.match(summary, /электронных выписках/);
  assert.match(summary, /Операции тарифицируются отдельно/);
  if (tax) assert.match(summary, /ежедневный остаток/);
  await head.click();
  const rows = panel.locator("tbody tr");
  assert.equal(await rows.count(), 8);
  const closed = rows.first();
  assert.match(await closed.innerText(), /Специальный выбор/);
  assert.equal(
    await closed.locator("td").nth(1).innerText(),
    "Закрыто с 24.05.2024",
  );
  const paths = await panel
    .locator("td a")
    .evaluateAll((list) => list.map((a) => a.getAttribute("href")));
  assert.equal(new Set(paths).size, 8);
  assert(paths[0].endsWith(tax ? "#page=47" : "#page=48"));
  assert(
    paths.every((path) => /^\/api\/file\/[a-f0-9]{32}#page=\d+$/.test(path)),
  );
  const size = page.viewportSize();
  for (const width of [size.width, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await section.scrollIntoViewIfNeeded();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    assert(
      await panel
        .locator(".plScroll")
        .evaluate((node) => node.scrollWidth <= node.clientWidth + 1),
    );
    if (width !== 320)
      await section.screenshot({
        path:
          ".local/reports/alfa-" + (tax ? "tax-" : "savings-") + width + ".png",
      });
  }
  await page.setViewportSize(size);
  await section.locator(":scope > details > summary").click();
  const books = section.locator(".plBalanceSource");
  assert.equal(await books.count(), 8);
  assert.equal(await books.locator("dl dt").count(), tax ? 33 : 17);
  const links = await books.evaluateAll((nodes) =>
    nodes.map((node) => ({
      files: Array.from(
        node.querySelectorAll(':scope > .plProof a[href^="/api/file/"]'),
        (a) => a.getAttribute("href"),
      ),
      passages: Array.from(node.querySelectorAll(":scope > dl > dt"), (dt) =>
        Array.from(dt.querySelectorAll("a"), (a) => a.getAttribute("href")),
      ),
      total: node.querySelectorAll('a[href^="/api/file/"]').length,
    })),
  );
  assertAlfaEvidence(paths, links, tax);
  assert.match(
    await books
      .locator("dd")
      .allInnerTexts()
      .then((lines) => lines.join(" ")),
    tax ? /не подключается/ : /не открывается/,
  );
}

// A document can back multiple quotations. Match the eight document links
// separately and verify every clickable passage against its own package.
export function assertAlfaEvidence(paths, groups, tax) {
  assert.equal(paths.length, 8);
  assert.equal(new Set(paths).size, 8);
  assert.equal(groups.length, paths.length);
  const matched = new Set();
  for (const { files, passages, total } of groups) {
    assert.equal(files.length, 1, "Нужна одна ссылка на оригинал сборника");
    const [path] = files;
    assert(paths.includes(path), "Ссылка на сборник не совпала с таблицей");
    assert(!matched.has(path), "Сборник встретился дважды");
    matched.add(path);
    const count = (tax ? 4 : 2) + Number(path === paths[0]);
    assert.equal(passages.length, count, "Не совпало число цитат по пакету");
    assert.equal(total, count + 1, "Неверное число переходов к оригиналу");
    for (const links of passages) {
      assert.equal(links.length, 1, "У каждой цитаты должна быть одна ссылка");
      assert(
        links[0] === path,
        "Цитата указывает на другой сборник или страницу",
      );
    }
  }
}

// One release fixture keeps the advertised offer. A second fixture captures
// that its headline is no longer present in the observed catalogue text.
// Clipping precludes a conclusion that the bank withdrew the promotion.
const UBRR_DEPOSITS = "https://www.ubrr.ru/dlya-biznesa/depozity";
export function assertUbrCatalogue(previous, current, gridText) {
  assert(previous && current);
  for (const row of [previous, current]) {
    assert.equal(row.url, UBRR_DEPOSITS);
    assert.equal(row.bank, "ubrr");
    assert.match(row.id, /^[a-f0-9]{32}$/);
    assert(typeof row.text === "string" && row.text.includes("айДепозит"));
  }
  assert(previous.id !== current.id && current.previous === previous.id);
  assert(previous.active === false && current.active === true);
  assert(Date.parse(previous.last) < Date.parse(current.last));
  assert.equal(current.addressChanged, false);
  assert.equal(current.previousUnavailable, false);
  assert(
    previous.text.includes("Свои в прибыли") &&
      previous.text.includes("12,65%"),
  );
  assert(
    !current.text.includes("Свои в прибыли") &&
      !current.text.includes("12,65%"),
  );
  assert(gridText.includes("айДепозит"));
  assert(
    !/Свои в прибыли|12[.,]65\s*%|акция завершена|акция отменена/iu.test(
      gridText,
    ),
    "В таблице показана неподтверждённая акция или выдумана дата её окончания",
  );
}
export async function checkUbrCatalogue(page, origin, grid) {
  const read = async (path) => {
    const r = await page.request.get(origin + "/api/" + path, {
      maxRedirects: 0,
    });
    assert.equal(r.status(), 200);
    return r.json();
  };
  const version = async (id) => {
    assert(typeof id === "string" && /^[a-f0-9]{32}$/.test(id));
    const value = await read("sources/pages/" + id);
    assert(value.id === id);
    return value;
  };
  const pages = (await read("state?view=sources")).officialPages.filter(
    (p) => p.bank === "ubrr" && p.url === UBRR_DEPOSITS,
  );
  assert.equal(pages.length, 1);
  const current = await version(pages[0].id);
  const previous = await version(current.previous);
  assertUbrCatalogue(previous, current, await grid.innerText());
  assert.equal(await grid.locator(".plCampaign").count(), 0);
  console.log(
    "УБРиР · предыдущая редакция содержала предложение. В новой публикация акции не подтверждена",
  );
}
